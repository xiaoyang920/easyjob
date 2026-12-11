"""QQ Mail connector backed by the authenticated user's IMAP/SMTP authorization code."""
import asyncio
from contextlib import contextmanager
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from html.parser import HTMLParser
import imaplib
import json
import re
import smtplib
import ssl
from uuid import uuid4

from cryptography.exceptions import InvalidTag
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError

from app.clients.mysql_client import db
from app.config import settings
from app.services.plugins import keyring, log_plugin_failure, seal, unseal
from app.services.tool_approval import UNKNOWN, approved_write, write_failure

QQ_MAIL_ID = 'qq_mail'
NAME = 'QQ 邮箱'
DESCRIPTION = '搜索和阅读 QQ 邮箱收件箱，经确认后发送邮件。'
IMAP_HOST = 'imap.qq.com'
SMTP_HOST = 'smtp.qq.com'
TIMEOUT = 8
SEARCH_WINDOW = 100
READ_BYTES = 49152
ADDRESS = r"^[A-Za-z0-9_+%=-]+(?:\.[A-Za-z0-9_+%=-]+)*@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$"
QQ_ADDRESS = r'^[a-zA-Z0-9_][a-zA-Z0-9_.-]*@[qQ][qQ]\.[cC][oO][mM]$'
MAIL_ERRORS = (OSError, imaplib.IMAP4.error, smtplib.SMTPException)


class MailArguments(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True, strict=True)


class QQMailConnection(MailArguments):
    email: str = Field(pattern=QQ_ADDRESS, max_length=160)
    code: SecretStr = Field(min_length=16, max_length=16)


class SearchMail(MailArguments):
    query: str = Field(default='', max_length=100, description='主题或发件人关键词。留空列出最近邮件。')
    limit: int = Field(default=8, ge=1, le=15)


class ReadMail(MailArguments):
    message_id: str = Field(pattern=r'^[1-9][0-9]{0,9}:[1-9][0-9]{0,9}$', description='搜索邮件返回的 message_id。')


class SendMail(MailArguments):
    to: str = Field(pattern=ADDRESS, max_length=254)
    subject: str = Field(min_length=1, max_length=160, pattern=r'^[^\r\n\x00]+$')
    body: str = Field(min_length=1, max_length=4000)


TOOLS = {
    'search_mail': (SearchMail, '列出最近邮件，或按主题和发件人搜索收件箱最近 100 封邮件。', 'read'),
    'read_mail': (ReadMail, '读取一封邮件的纯文本正文预览，不改变已读状态。', 'read'),
    'send_mail': (SendMail, '用户明确要求发信时，提交单收件人的纯文本邮件供确认。', 'write'),
}


def configured():
    try:
        key = settings.AGENT_PLUGIN_ACTIVE_KEY
        return 0 < len(key) <= 40 and len(keyring()[key]) == 32
    except (AttributeError, KeyError, TypeError, ValueError):
        return False


@contextmanager
def inbox(credentials):
    with imaplib.IMAP4_SSL(IMAP_HOST, timeout=TIMEOUT, ssl_context=ssl.create_default_context()) as mail:
        # QQ Mail requires an RFC 2971 client ID after authentication.
        mail.login(credentials['email'], credentials['code'])
        if 'ID' in mail.capabilities:
            mail.xatom('ID', '("name" "EasyJob" "version" "1")')
        status, counts = mail.select('INBOX', readonly=True)
        if status != 'OK':
            raise imaplib.IMAP4.error('Cannot open inbox')
        yield mail, int(counts[0])


def fetch_mail(command, *args):
    status, records = command(*args)
    if status != 'OK':
        raise imaplib.IMAP4.error('Cannot fetch email')
    return [record for record in records if isinstance(record, tuple)]


class MailText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ignored = []
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in ('head', 'script', 'style'):
            self.ignored.append(tag)
        elif not self.ignored and tag in ('p', 'br', 'div', 'li', 'tr'):
            self.parts.append('\n')

    def handle_endtag(self, tag):
        if self.ignored and tag == self.ignored[-1]:
            self.ignored.pop()

    def handle_data(self, data):
        if not self.ignored:
            self.parts.append(data)


def body_preview(message):
    part = message.get_body(preferencelist=('plain', 'html'))
    if part is None or part.get_filename():
        return ''
    body = part.get_payload(decode=True) or b''
    try:
        preview = body.decode(part.get_content_charset() or 'utf-8', errors='replace')
    except LookupError:
        preview = body.decode('utf-8', errors='replace')
    if part.get_content_type() == 'text/html':
        parser = MailText()
        parser.feed(preview)
        preview = ''.join(parser.parts)
    return preview.strip()


def read_operation(credentials, arguments=None):
    with inbox(credentials) as (mail, count):
        if arguments is None:
            return None
        validity = mail.response('UIDVALIDITY')[1][0]
        if not validity or not validity.isdigit():
            raise imaplib.IMAP4.error('Missing message identity')
        if isinstance(arguments, SearchMail):
            if not count:
                return {'messages': [], 'scanned': 0}
            start = max(1, count - SEARCH_WINDOW + 1)
            rows = fetch_mail(mail.fetch, f'{start}:{count}',
                              '(UID BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)]<0.2048>)')
            messages, query = [], arguments.query.casefold()
            for meta, raw in reversed(rows):
                uid = re.search(rb'\bUID (\d+)\b', meta)
                if not uid:
                    continue
                msg = BytesParser(policy=policy.default).parsebytes(raw[:2048], headersonly=True)
                sender, subject = str(msg.get('From', ''))[:240], str(msg.get('Subject', ''))[:240]
                if query in sender.casefold() or query in subject.casefold():
                    messages.append({'message_id': f'{validity.decode()}:{uid[1].decode()}',
                                     'from': sender, 'subject': subject, 'date': str(msg.get('Date', ''))[:100]})
                if len(messages) >= arguments.limit:
                    break
            return {'messages': messages, 'scanned': count - start + 1}
        identity, uid = arguments.message_id.split(':')
        if identity != validity.decode():
            raise HTTPException(409, '邮件标识已过期，请重新搜索。')
        rows = fetch_mail(mail.uid, 'FETCH', uid, f'(BODY.PEEK[]<0.{READ_BYTES}>)')
        if not rows:
            raise HTTPException(404, '收件箱中找不到这封邮件。')
        raw = rows[0][1]
        msg = BytesParser(policy=policy.default).parsebytes(raw[:READ_BYTES])
        preview = body_preview(msg)
        return {'subject': str(msg.get('Subject', ''))[:240], 'from': str(msg.get('From', ''))[:240],
                'date': str(msg.get('Date', ''))[:100], 'body': preview[:6000],
                'truncated': len(raw) >= READ_BYTES or len(preview) > 6000,
                'plain_text_available': bool(preview)}


def send_operation(credentials, args):
    msg = EmailMessage()
    msg['From'], msg['To'], msg['Subject'] = credentials['email'], args.to, args.subject
    msg.set_content(args.body)
    accepted = False
    try:
        with smtplib.SMTP_SSL(SMTP_HOST, 465, timeout=TIMEOUT, context=ssl.create_default_context()) as smtp:
            smtp.login(credentials['email'], credentials['code'])
            smtp.send_message(msg, from_addr=credentials['email'], to_addrs=[args.to])
            accepted = True
    except (smtplib.SMTPAuthenticationError, smtplib.SMTPRecipientsRefused,
            smtplib.SMTPSenderRefused, smtplib.SMTPDataError):
        if not accepted:
            return write_failure('WRITE_PROVIDER_REJECTED', 'QQ 邮箱拒绝发送，请检查授权和收件人。')
    except (OSError, smtplib.SMTPException):
        if not accepted:
            return UNKNOWN
    return {'status': 'succeeded', 'result': 'QQ 邮箱已接受发送请求。'}


class QQMail:
    async def connection(self, uid, *, lock=False):
        return await db.fetch_one('''SELECT enabled,credentials,key_id,connection_version FROM agent_plugin_connection
                                 WHERE user_id=:uid AND plugin_id='qq_mail' ''' + ('FOR UPDATE' if lock else ''), {'uid': uid})

    async def catalog(self, uid):
        row = await self.connection(uid)
        return [{'id': QQ_MAIL_ID, 'name': NAME, 'description': DESCRIPTION, 'available': configured(),
                 'authMode': 'mail_code', 'enabled': bool(row and row['enabled']),
                 'connected': bool(row and row['credentials'])}]

    async def connect(self, uid, args):
        if not configured():
            raise HTTPException(503, '站点尚未配置连接器凭据加密。')
        credentials = {'email': args.email.lower(), 'code': args.code.get_secret_value()}
        if not credentials['code'].isalnum() or not credentials['code'].isascii():
            raise HTTPException(422, '请填写 QQ 邮箱生成的 16 位授权码。')
        previous = await self.connection(uid)
        try:
            await asyncio.to_thread(read_operation, credentials)
        except imaplib.IMAP4.error:
            raise HTTPException(422, 'QQ 邮箱校验失败，请确认 IMAP 已开启且授权码有效。') from None
        except (OSError, ValueError):
            raise HTTPException(502, '暂时无法连接 QQ 邮箱，请稍后重试。') from None
        version = uuid4().hex
        key_id, ciphertext = seal(uid, version, credentials, plugin_id=QQ_MAIL_ID)
        async with db.transaction():
            await db.execute("INSERT IGNORE INTO agent_plugin_connection(user_id,plugin_id) VALUES(:uid,'qq_mail')",
                             {'uid': uid})
            current = await self.connection(uid, lock=True)
            if self.version(current) != self.version(previous):
                raise HTTPException(409, '连接状态已更新，请重新提交。')
            await db.execute("""UPDATE agent_plugin_connection SET connection_version=:version,key_id=:key_id,
                                credentials=UNHEX(:payload),enabled=:enabled WHERE user_id=:uid AND plugin_id='qq_mail'""",
                             {'uid': uid, 'version': version, 'key_id': key_id, 'payload': ciphertext.hex(),
                              'enabled': current['enabled'] if current['credentials'] else True})

    @staticmethod
    def version(row):
        return row['connection_version'] if row else None

    async def enabled(self, uid, enabled):
        await db.execute("""UPDATE agent_plugin_connection SET enabled=:enabled
                           WHERE user_id=:uid AND plugin_id='qq_mail'""", {'uid': uid, 'enabled': enabled})

    async def disconnect(self, uid):
        await db.execute("""INSERT INTO agent_plugin_connection(user_id,plugin_id,connection_version)
                           VALUES(:uid,'qq_mail',:version) ON DUPLICATE KEY UPDATE credentials=NULL,key_id=NULL,
                           connection_version=:version""", {'uid': uid, 'version': uuid4().hex})

    async def active(self, uid):
        row = await self.connection(uid)
        if not configured() or not row or not row['enabled'] or not row['credentials']:
            raise HTTPException(409, 'QQ 邮箱连接器已停用或尚未连接。')
        return row

    @staticmethod
    def grant(row):
        return {'plugin_id': QQ_MAIL_ID, 'version': '1', 'connection_version': row['connection_version']}

    async def model_catalog(self, uid, grants):
        try:
            row = await self.active(uid)
        except HTTPException:
            return {}
        entry = {'plugin_id': QQ_MAIL_ID, 'name': NAME, 'description': DESCRIPTION}
        if self.grant(row) not in grants:
            return {'available_plugins': [entry]}
        return {'available_plugin_tools': [{**entry, 'version': '1', 'tools': [
            {'tool_name': name, 'description': detail, 'argument_schema': schema.model_json_schema(), 'risk': risk}
            for name, (schema, detail, risk) in TOOLS.items()]}]}

    async def discover(self, context):
        empty = {'citations': [], 'article_cards': []}
        try:
            row = await self.active(context['user_id'])
        except HTTPException as error:
            return {**empty, 'status': 'tool_error', 'result': error.detail}
        return {**empty, 'status': 'succeeded', 'result': '已载入 QQ 邮箱工具。',
                'plugin_discovery': self.grant(row)}

    async def execute(self, context):
        task = context['current_task']['tool_args']
        uid = context['user_id']
        empty = {'citations': [], 'article_cards': [], 'plugin_version': '1', 'private_context': True}
        try:
            row = await self.active(uid)
            grant = self.grant(row)
            if grant not in context.get('plugin_discoveries', ()):
                raise HTTPException(409, 'QQ 邮箱授权已变更，请重新加载连接器。')
            args = TOOLS[task['tool_name']][0].model_validate_json(task['arguments_json'])
            if isinstance(args, SendMail):
                if not context.get('plugin_approval_node') or not context.get('run_id'):
                    raise HTTPException(409, '发送邮件必须先确认。')

                async def dispatch():
                    from app.services.mcp_plugins import builtin_acquired
                    try:
                        current = await self.active(uid)
                        if not await builtin_acquired(uid, QQ_MAIL_ID) or self.grant(current) != grant:
                            raise HTTPException(409, '授权已更改')
                        credentials = unseal(uid, current, plugin_id=QQ_MAIL_ID)
                    except (HTTPException, InvalidTag, ValueError, KeyError):
                        return write_failure('WRITE_AUTHORIZATION_UNAVAILABLE', 'QQ 邮箱授权已变更，邮件未提交。')
                    return await asyncio.to_thread(send_operation, credentials, args)

                return {**empty, **await approved_write(context, name='qq_mail.send_mail', label='发送 QQ 邮件',
                    arguments=args.model_dump(), binding=grant, target=args.to, dispatch=dispatch)}
            credentials = unseal(uid, row, plugin_id=QQ_MAIL_ID)
            result = await asyncio.to_thread(read_operation, credentials, args)
            if self.grant(await self.active(uid)) != grant:
                raise HTTPException(409, 'QQ 邮箱授权已变更，请重新查询。')
            output = json.dumps(result, ensure_ascii=False).replace(credentials['code'], '[已隐藏]')
            return {**empty, 'status': 'succeeded', 'result': output}
        except HTTPException as error:
            message = error.detail
        except ValidationError:
            message = '邮件工具参数无效。'
        except (*MAIL_ERRORS, ValueError, InvalidTag, KeyError, RecursionError) as error:
            log_plugin_failure(task['tool_name'] if task['tool_name'] in TOOLS else 'validate_tool',
                               error, integration='QQ Mail connector')
            message = 'QQ 邮箱暂不可用，请检查 IMAP 服务和授权码。'
        return {**empty, 'status': 'tool_error', 'result': message}


qq_mail = QQMail()
