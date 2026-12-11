"""Feishu OAuth and reviewed read-only commands for the official Lark CLI."""
import asyncio
from datetime import datetime, timedelta
import json
import logging
import os
import re
import secrets
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from cryptography.exceptions import InvalidTag
from fastapi import HTTPException

from app.config import settings
from app.services import feishu_authorization as authorization
from app.services.plugins import PluginService, keyring, log_plugin_failure, seal, unseal, utcnow

FEISHU_ID = 'feishu'
log = logging.getLogger(__name__)
NAME = '飞书'
DESCRIPTION = '通过飞书官方 CLI 搜索和读取授权范围内的飞书文档与消息。'
VERSION = '3'
SETUP_BINDING = 'feishu-setup'
TOOL_TIMEOUT = 18
MAX_CLI_OUTPUT = 2 * 1024 * 1024
MAX_RESULT_CHARS = 16000
SCOPES = {
    'search_doc': (('search:docs:read',), '按关键词搜索飞书云文档'),
    'fetch_doc': (('docx:document:readonly',), '读取飞书文档正文，传入 docx 或 wiki 链接，也可传入 docx 文档 token'),
    'search_messages': (('search:message', 'im:message:readonly', 'im:message.group_msg:get_as_user',
                         'im:message.p2p_msg:get_as_user'), '按关键词搜索飞书聊天消息'),
}
READ_SCOPES = frozenset(scope for scopes, _ in SCOPES.values() for scope in scopes)
SCOPE = ' '.join(sorted(READ_SCOPES | {'offline_access'}))
TOOL_INPUTS = {
    'search_doc': ('query', 30),
    'fetch_doc': ('doc', 512),
    'search_messages': ('query', 200),
}
DOC_TOKEN = re.compile(r'[A-Za-z0-9_-]{1,128}')


def configured():
    try:
        key_id = settings.AGENT_PLUGIN_ACTIVE_KEY
        cli = settings.AGENT_FEISHU_CLI_PATH
        return bool(os.path.isabs(cli) and os.path.isfile(cli) and os.access(cli, os.X_OK)
                    and 0 < len(key_id) <= 40 and len(keyring()[key_id]) == 32)
    except (KeyError, TypeError, ValueError):
        return False


def tool_catalog(scopes):
    tools = []
    for name, (required_scopes, description) in SCOPES.items():
        if not scopes.issuperset(required_scopes):
            continue
        field, max_length = TOOL_INPUTS[name]
        tools.append({'tool_name': name, 'description': description, 'argument_schema': {
            'type': 'object', 'required': [field], 'additionalProperties': False,
            'properties': {field: {'type': 'string', 'minLength': 1, 'maxLength': max_length}},
        }})
    return tools


def document_reference(value):
    if DOC_TOKEN.fullmatch(value) and not value.startswith('-'):
        return value
    url = urlsplit(value)
    host = url.hostname or ''
    path = re.fullmatch(r'/(?:docx|wiki)/[A-Za-z0-9_-]{1,128}/?', url.path)
    if (url.scheme != 'https' or not (host.endswith('.feishu.cn') or host.endswith('.larkoffice.com'))
            or url.username or url.password or url.port not in (None, 443) or not path):
        raise HTTPException(400, '请提供飞书 docx 或 wiki 文档链接，或 docx 文档 token。')
    return f'https://{host}{path.group().rstrip("/")}'


def cli_arguments(tool, args):
    field, _ = TOOL_INPUTS[tool]
    value = args[field].strip()
    if not value or '\x00' in value:
        raise HTTPException(400, '请提供有效的飞书检索关键词或文档链接。')
    if tool == 'fetch_doc':
        return ['docs', '+fetch', f'--doc={document_reference(value)}', '--doc-format=markdown']
    if tool == 'search_doc':
        return ['drive', '+search', f'--query={value}', '--doc-types=docx,wiki', '--page-size=10']
    return ['im', '+messages-search', f'--query={value}', '--page-size=10', '--no-reactions']


async def invoke_cli(app_id, token, arguments):
    # Give the CLI only this user's short-lived token and an empty profile.
    # Do not inherit service secrets or any CLI configuration from the parent.
    async with asyncio.timeout(TOOL_TIMEOUT):
        with TemporaryDirectory(prefix='easyjob-feishu-') as profile:
            env = {
                'LARKSUITE_CLI_APP_ID': app_id, 'LARKSUITE_CLI_USER_ACCESS_TOKEN': token,
                'LARKSUITE_CLI_BRAND': 'feishu', 'LARKSUITE_CLI_STRICT_MODE': 'user',
                'LARKSUITE_CLI_CONFIG_DIR': profile, 'LARKSUITE_CLI_NO_UPDATE_NOTIFIER': '1',
                'HOME': profile, 'XDG_CONFIG_HOME': profile, 'XDG_CACHE_HOME': profile,
            }
            process = await asyncio.create_subprocess_exec(
                settings.AGENT_FEISHU_CLI_PATH, *arguments, '--as=user', '--format=json',
                stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
                env=env, cwd=profile)
            try:
                output = bytearray()
                while chunk := await process.stdout.read(65536):
                    output.extend(chunk)
                    if len(output) > MAX_CLI_OUTPUT:
                        raise HTTPException(413, '飞书返回的内容过长，请缩小查询范围。')
                if await process.wait():
                    raise HTTPException(502, '飞书调用未成功，请检查文档或消息的访问权限与连接授权。')
            finally:
                if process.returncode is None:
                    try:
                        process.kill()
                    except ProcessLookupError:
                        pass
                    # Drain the pipe after stopping the child, including when the
                    # run exceeded the output limit or the caller cancelled.
                    await process.communicate()
    response = json.loads(output)
    if not isinstance(response, dict) or response.get('ok') is not True or 'data' not in response:
        raise ValueError('Unrecognized Feishu CLI result')
    return response['data']


class FeishuConnector(PluginService):
    plugin_id = FEISHU_ID
    provider_name = NAME

    @staticmethod
    def require_configuration():
        if not configured():
            raise HTTPException(503, '站点尚未安装飞书 CLI 或配置连接器凭据加密。')

    def pending_setup(self, uid, row):
        if (not row or not row['enabled'] or not row['oauth_payload'] or not row['oauth_state_hash']
                or not row['oauth_expires_at'] or row['oauth_expires_at'] <= utcnow()):
            return None
        encrypted = row['oauth_payload']
        end = 1 + encrypted[0]
        return unseal(uid, {'credentials': encrypted[end:], 'key_id': encrypted[1:end].decode(),
                            'connection_version': row['oauth_state_hash']}, plugin_id=SETUP_BINDING)

    async def save_setup(self, uid, setup_id, pending, expires):
        key_id, encrypted = seal(uid, setup_id, pending, plugin_id=SETUP_BINDING)
        key = key_id.encode()
        payload = bytes([len(key)]) + key + encrypted
        await self.db.execute(
            """UPDATE agent_plugin_connection SET oauth_state_hash=:setup_id, oauth_verifier=NULL,
                oauth_payload=UNHEX(:payload), oauth_expires_at=:expires
                WHERE user_id=:uid AND plugin_id=:plugin""",
            {'uid': uid, 'plugin': self.plugin_id, 'setup_id': setup_id, 'payload': payload.hex(), 'expires': expires})

    @staticmethod
    def setup_view(setup_id, pending):
        retry_ms = int((datetime.fromisoformat(pending['next_poll']) - utcnow()).total_seconds() * 1000)
        return {'setupId': setup_id, 'stage': pending['stage'], 'authorizationUrl': pending.get('url'),
                'userCode': pending.get('user_code'), 'retryAfterMs': max(500, retry_ms)}

    async def begin(self, uid):
        self.require_configuration()
        async with self.db.transaction():
            row = await self.connection(uid, lock=True)
            if not row or not row['enabled']:
                raise HTTPException(409, '请先启用飞书连接器。')
            pending = self.pending_setup(uid, row)
            if pending and pending['stage'] != 'retry':
                return self.setup_view(row['oauth_state_hash'], pending)
            setup_id = secrets.token_hex(16)
            if pending:
                pending, expires = await authorization.start_device(pending, SCOPE)
            elif row['credentials']:
                data = unseal(uid, row, plugin_id=self.plugin_id)
                app = authorization.application(data['app_id'], data['app_secret'])
                pending, expires = await authorization.start_device(app, SCOPE)
            else:
                pending, expires = await authorization.start_registration()
            await self.save_setup(uid, setup_id, pending, expires)
            return self.setup_view(setup_id, pending)

    async def fail_setup(self, uid, message, *, setup_id=None, app=None):
        if app:
            retry = {'app_id': app['app_id'], 'app_secret': app['app_secret'],
                     'stage': 'retry', 'message': message}
            await self.save_setup(uid, setup_id, retry, utcnow() + timedelta(minutes=10))
            return {'stage': 'failed', 'message': message}
        await self.db.execute(
            """UPDATE agent_plugin_connection SET oauth_state_hash=NULL, oauth_payload=NULL, oauth_expires_at=NULL
                WHERE user_id=:uid AND plugin_id=:plugin""",
            {'uid': uid, 'plugin': self.plugin_id})
        return {'stage': 'failed', 'message': message}

    async def status(self, uid, setup_id):
        self.require_configuration()
        # Lock the user's connection while polling. This prevents competing
        # tabs or replicas from consuming the same one-time provider response.
        async with self.db.transaction():
            row = await self.connection(uid, lock=True)
            if row and row['enabled'] and row['credentials'] and row['connection_version'] == setup_id:
                return {'stage': 'connected'}
            if not row or row['oauth_state_hash'] != setup_id:
                raise HTTPException(409, '本次飞书授权已结束，请重新连接。')
            pending = self.pending_setup(uid, row)
            if not pending:
                return await self.fail_setup(uid, '飞书授权已过期，请重新连接。')
            if pending['stage'] == 'retry':
                return {'stage': 'failed', 'message': pending['message']}
            if datetime.fromisoformat(pending['next_poll']) > utcnow():
                return self.setup_view(setup_id, pending)
            if pending['stage'] == 'prepare':
                pending, expires = await authorization.start_device(pending, SCOPE)
                await self.save_setup(uid, setup_id, pending, expires)
                return self.setup_view(setup_id, pending)
            register = pending['stage'] == 'register'
            result = (await authorization.poll_registration(pending['device_code']) if register
                      else await authorization.poll_device(pending))
            error = result.get('error')
            if error in ('authorization_pending', 'slow_down') or (
                    register and not error and not result.get('code') and not result.get('client_id')):
                if error == 'slow_down':
                    pending['interval'] = min(60, pending['interval'] + 5)
                pending['next_poll'] = (utcnow() + timedelta(seconds=pending['interval'])).isoformat()
                await self.save_setup(uid, setup_id, pending, row['oauth_expires_at'])
                return self.setup_view(setup_id, pending)
            if error == 'access_denied':
                return await self.fail_setup(uid, '飞书授权已取消，可重新连接。')
            if error or result.get('code', 0) != 0:
                return await self.fail_setup(uid, '飞书未完成授权，请检查组织权限后重新连接。')
            if register:
                user = result.get('user_info') or {}
                if not isinstance(user, dict) or user.get('tenant_brand') not in (None, '', 'feishu'):
                    return await self.fail_setup(uid, '请使用飞书中国版账号完成授权。')
                try:
                    app = authorization.application(result.get('client_id'), result.get('client_secret'))
                except HTTPException as error_response:
                    return await self.fail_setup(uid, error_response.detail)
                # Persist the app before initiating OAuth. A subsequent request
                # can resume the second step even if Feishu's endpoint is busy.
                pending = {**app, 'stage': 'prepare', 'next_poll': utcnow().isoformat()}
                await self.save_setup(uid, setup_id, pending, utcnow() + timedelta(minutes=10))
                return self.setup_view(setup_id, pending)
            try:
                credentials, expires = self.token_response(result, pending)
            except HTTPException as error_response:
                return await self.fail_setup(uid, error_response.detail, setup_id=setup_id, app=pending)
            key_id, encrypted = seal(uid, setup_id, credentials, plugin_id=self.plugin_id)
            await self.db.execute(
                """UPDATE agent_plugin_connection SET connection_version=:version,key_id=:key_id,
                    credentials=UNHEX(:credentials),expires_at=:expires,oauth_state_hash=NULL,
                    oauth_payload=NULL,oauth_expires_at=NULL,refresh_attempt=NULL,refresh_until=NULL
                    WHERE user_id=:uid AND plugin_id=:plugin""",
                {'uid': uid, 'plugin': self.plugin_id, 'version': setup_id, 'key_id': key_id,
                 'credentials': encrypted.hex(), 'expires': expires})
            return {'stage': 'connected'}

    @staticmethod
    def token_response(data, app):
        access, refresh, scope = (data.get(field) for field in ('access_token', 'refresh_token', 'scope'))
        lifetime = data.get('expires_in')
        if lifetime is None:
            lifetime = 7200  # Default used by the official CLI device flow.
        token_type = data.get('token_type')
        invalid = []
        if not isinstance(access, str) or not authorization.TOKEN_PATTERN.fullmatch(access):
            invalid.append('access_token')
        if refresh not in (None, '') and (
                not isinstance(refresh, str) or not authorization.TOKEN_PATTERN.fullmatch(refresh)):
            invalid.append('refresh_token')
        if token_type not in (None, '') and (not isinstance(token_type, str) or token_type.lower() != 'bearer'):
            invalid.append('token_type')
        if type(lifetime) is not int or not 0 < lifetime <= 31_536_000:
            invalid.append('expires_in')
        if not isinstance(scope, str):
            invalid.append('scope')
        if invalid:
            log.warning('Feishu CLI invalid OAuth fields: %s (access_token=%s/%s, refresh_token=%s/%s)',
                        ','.join(invalid), type(access).__name__, len(access) if isinstance(access, str) else None,
                        type(refresh).__name__, len(refresh) if isinstance(refresh, str) else None)
            raise HTTPException(502, '飞书已确认授权，但返回的凭据不完整或格式不受支持。请重试权限授权。')
        scopes = READ_SCOPES.intersection(scope.split())
        if not tool_catalog(scopes):
            raise HTTPException(409, '本次飞书授权没有可用的只读工具，请检查授权时勾选的权限。')
        return {'access_token': access, 'refresh_token': refresh or None, 'app_id': app['app_id'],
                'app_secret': app['app_secret'], 'scope': ' '.join(sorted(scopes))}, utcnow() + timedelta(seconds=lifetime)

    async def refresh_credentials(self, current):
        result = await authorization.post(authorization.TOKEN, {
            'grant_type': 'refresh_token', 'refresh_token': current['refresh_token'],
            'client_id': current['app_id'], 'client_secret': current['app_secret'],
        })
        if result.get('error') or result.get('code', 0) != 0:
            raise HTTPException(409, '飞书授权已失效，请重新连接。')
        result.setdefault('scope', current['scope'])
        return self.token_response(result, current)

    async def connection(self, uid, *, lock=False):
        row = await super().connection(uid, lock=lock)
        if not row or not row['credentials']:
            return row
        row = dict(row)
        try:
            credentials = unseal(uid, row, plugin_id=self.plugin_id)
            if credentials.get('app_id') and credentials.get('app_secret'):
                row['feishu_app_id'] = credentials['app_id']
                row['feishu_scopes'] = READ_SCOPES.intersection(credentials.get('scope', '').split())
                return row
        except (InvalidTag, KeyError, TypeError, ValueError) as error:
            log_plugin_failure('read_connection', error, integration='Feishu CLI')
        row['credentials'] = None
        return row

    async def catalog(self, uid):
        ready = configured()
        row = await self.connection(uid) if ready else None
        return [{'id': FEISHU_ID, 'name': NAME, 'description': DESCRIPTION, 'available': ready, 'authMode': 'oauth2',
                 'enabled': bool(row and row['enabled']), 'connected': bool(row and row['credentials'])}]

    @staticmethod
    def connection_grant(version):
        return {'plugin_id': FEISHU_ID, 'version': VERSION, 'connection_version': version}

    async def model_catalog(self, uid, grants):
        row = await self.connection(uid) if uid and configured() else None
        if not row or not row['enabled'] or not row['credentials']:
            return {}
        tools = tool_catalog(row['feishu_scopes'])
        if not tools:
            return {}
        directory = {'plugin_id': FEISHU_ID, 'name': NAME, 'description': DESCRIPTION}
        if self.connection_grant(row['connection_version']) in grants:
            return {'available_plugin_tools': [{**directory, 'version': VERSION, 'tools': tools}]}
        return {'available_plugins': [directory]}

    async def discover(self, context):
        empty = {'citations': [], 'article_cards': []}
        try:
            self.require_configuration()
            row = await self.connection(context['user_id'])
            self.require_connection(row)
            if not tool_catalog(row['feishu_scopes']):
                raise HTTPException(409, '请重新授权飞书只读工具。')
            return {**empty, 'status': 'succeeded', 'result': '已载入飞书只读工具。',
                    'plugin_discovery': self.connection_grant(row['connection_version'])}
        except HTTPException as error:
            return {**empty, 'status': 'tool_error', 'result': error.detail}

    async def execute(self, context):
        from app.services.mcp_plugins import parse_remote_args

        task = context['current_task']['tool_args']
        uid = context['user_id']
        empty = {'citations': [], 'article_cards': [], 'plugin_version': VERSION}
        try:
            self.require_configuration()
            grants = context.get('plugin_discoveries', ())
            token, version = await self.token(uid, grants=grants)
            grant = self.connection_grant(version)
            row = await self.connection(uid)
            self.require_connection(row, [grant])
            tool = next((item for item in tool_catalog(row['feishu_scopes'])
                         if item['tool_name'] == task['tool_name']), None)
            if not tool:
                raise HTTPException(409, '当前飞书连接没有授权这个只读工具。')
            args = parse_remote_args(task['arguments_json'], tool['argument_schema'])
            result = await invoke_cli(row['feishu_app_id'], token, cli_arguments(tool['tool_name'], args))
            self.require_connection(await self.connection(uid), [grant])
            if not result:
                return {**empty, 'status': 'succeeded', 'result': '飞书未返回内容。'}
            content = json.dumps(result, ensure_ascii=False).replace(token, '[已隐藏]')
            if len(content) > MAX_RESULT_CHARS:
                content = content[:MAX_RESULT_CHARS] + '\n（内容过长，已截断）'
            return {**empty, 'status': 'succeeded', 'result': content}
        except HTTPException as error:
            message = error.detail
        except (OSError, TimeoutError, RecursionError, ValueError, InvalidTag, KeyError) as error:
            log_plugin_failure('run_command', error, integration='Feishu CLI')
            message = '飞书工具暂不可用，请检查授权或查询参数。'
        return {**empty, 'status': 'tool_error', 'result': message}


feishu = FeishuConnector()
