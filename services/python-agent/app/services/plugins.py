"""First-party read-only integrations, scoped to the authenticated EasyJob account."""
import asyncio
import base64
import hashlib
import json
import logging
import re
import secrets
import zlib
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode, urlsplit

import httpx
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import HTTPException
from jsonschema import Draft202012Validator
from mcp import ClientSession, types
from mcp.client.streamable_http import streamablehttp_client

from app.clients.mysql_client import db
from app.config import settings

log = logging.getLogger(__name__)

PLUGIN_ID = 'github'
PLUGIN_VERSION = '2'
PLUGIN_TOOL = 'call_plugin_tool'
DISCOVER_PLUGIN_TOOLS = 'discover_plugin_tools'
CREATE_ISSUE = 'create_issue'
OWNER = {'type': 'string', 'maxLength': 39, 'pattern': '^[A-Za-z0-9][A-Za-z0-9-]*$'}
REPO = {'type': 'string', 'maxLength': 100, 'pattern': r'^(?!\.{1,2}$)[A-Za-z0-9_.-]+$'}
FIELDS = ['number', 'title', 'html_url', 'state', 'merged_at', 'updated_at']
TOOLS = {
    'list_pull_requests': '分页列出指定仓库的 PR。查已合并 PR 时筛选 closed，再根据 merged_at 判断时间范围。',
    'list_issues': '列出指定仓库的 Issue。使用前一页返回的 after 游标翻页。',
    'pull_request_files': '分页读取一个 PR 的变更文件和限长 diff 片段。填写 PR number 和 page。',
}
ARGUMENTS = {
    'type': 'object', 'required': ['owner', 'repo'], 'additionalProperties': False,
    'properties': {
        'owner': OWNER, 'repo': REPO, 'page': {'type': 'integer', 'minimum': 1, 'maximum': 20},
        'after': {'type': 'string', 'maxLength': 256, 'pattern': '^[A-Za-z0-9_/+=-]+$'},
        'number': {'type': 'integer', 'minimum': 1, 'maximum': 2_147_483_647},
        'state': {'enum': ['open', 'closed', 'all']},
    },
}
PARAMETERS = {
    'list_pull_requests': {'state': False, 'page': False},
    'list_issues': {'state': False, 'after': False},
    'pull_request_files': {'number': True, 'page': False},
}
WEEKLY_REPORT = {'name': 'GitHub 项目周报', 'description': '根据指定仓库在报告周期内合并的 PR 整理周报。'}
WEEKLY_REPORT_INSTRUCTIONS = (
    '从本轮请求和对话确定仓库及报告日期，仓库无法确定时询问。本周按周一开始计算，注明报告日期范围。'
    '使用 list_pull_requests 查询 closed 的 PR，按 merged_at 筛选日期范围并按 PR 编号去重。'
    '结果按更新时间排序，必要时翻页。查询受执行预算限制时，注明实际覆盖范围。'
    '仅在需要确认变更细节时查看对应 PR 文件。用已核验的 PR 链接支撑摘要，按主题归纳已交付变更，'
    '只从已读资料提取风险和待跟进事项。用户要求存为草稿时，走 EasyJob 的草稿写作和确认流程。'
)
PLUGIN_DIRECTORY = {'plugin_id': PLUGIN_ID, 'name': 'GitHub 仓库资料', 'description': '读取 GitHub Issue、PR 和变更文件。',
                    'skill': WEEKLY_REPORT}
VALIDATORS = {
    name: Draft202012Validator({
        **ARGUMENTS,
        'required': [*ARGUMENTS['required'], *(key for key, required in extra.items() if required)],
        'properties': {key: ARGUMENTS['properties'][key] for key in (*ARGUMENTS['required'], *extra)},
    })
    for name, extra in PARAMETERS.items()
}


ISSUE_SCHEMA = {
    'type': 'object', 'required': ['owner', 'repo', 'title', 'body'], 'additionalProperties': False,
    'properties': {'owner': OWNER, 'repo': REPO,
                   'title': {'type': 'string', 'minLength': 1, 'maxLength': 240, 'pattern': r'\S'},
                   'body': {'type': 'string', 'maxLength': 3200}},
}
ISSUE_VALIDATOR = Draft202012Validator(ISSUE_SCHEMA)


def discovery_grants(results):
    return [result['plugin_discovery'] for result in (results or {}).values()
            if result.get('tool_name') == DISCOVER_PLUGIN_TOOLS and result.get('status') == 'succeeded'
            and 'plugin_discovery' in result and not result.get('previous_run_id')]


def discovery_grant(connection_version):
    return {'plugin_id': PLUGIN_ID, 'version': PLUGIN_VERSION, 'connection_version': connection_version}


def model_tool_details():
    details = {
        'plugin_id': PLUGIN_ID, 'name': PLUGIN_DIRECTORY['name'], 'version': PLUGIN_VERSION,
        'skill': {**WEEKLY_REPORT, 'instructions': WEEKLY_REPORT_INSTRUCTIONS},
        'common_required': {key: ARGUMENTS['properties'][key] for key in ARGUMENTS['required']},
        'tools': [
            {'tool_name': name, 'description': TOOLS[name],
             'parameters': {key: ARGUMENTS['properties'][key] for key in extra},
             'required': [key for key, required in extra.items() if required]}
            for name, extra in PARAMETERS.items()
        ],
    }
    if settings.AGENT_GITHUB_ISSUE_WRITE_ENABLED:
        details['tools'].append({'tool_name': CREATE_ISSUE, 'argument_schema': ISSUE_SCHEMA, 'risk': 'write',
                                 'description': '创建 GitHub Issue。仅在用户要求提交时调用，由用户确认目标仓库、标题和正文。'})
    return details
MAX_RESPONSE_BYTES = 512 * 1024
TOKEN_URL = 'https://github.com/login/oauth/access_token'
CALLBACK_PATH = '/ai-plugins/callback'
OAUTH_TIMEOUT_SECONDS = 8
REFRESH_LEASE_SECONDS = 15
REFRESH_WAIT_SECONDS = 10


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def base64url(value):
    return base64.urlsafe_b64encode(value).decode().rstrip('=')


def state_hash(value):
    return hashlib.sha256(value.encode()).hexdigest()


def binding(uid, version, plugin_id=PLUGIN_ID):
    return f'{plugin_id}:{uid}:{version}'.encode()


def keyring():
    keys = json.loads(settings.AGENT_PLUGIN_KEYS_JSON)
    return {key: base64.b64decode(value, validate=True) for key, value in keys.items()}


def seal(uid, version, payload, *, plugin_id=PLUGIN_ID):
    key_id = settings.AGENT_PLUGIN_ACTIVE_KEY
    key = keyring()[key_id]
    if not 0 < len(key_id) <= 40 or len(key) != 32:
        raise ValueError('Invalid plugin encryption key configuration')
    nonce = secrets.token_bytes(12)
    return key_id, nonce + AESGCM(key).encrypt(
        nonce, json.dumps(payload).encode(), binding(uid, version, plugin_id))


def unseal(uid, row, *, plugin_id=PLUGIN_ID):
    data = row['credentials']
    return json.loads(AESGCM(keyring()[row['key_id']]).decrypt(
        data[:12], data[12:], binding(uid, row['connection_version'], plugin_id)))


def configured():
    callback = urlsplit(settings.AGENT_GITHUB_CALLBACK_URL)
    endpoint = urlsplit(settings.AGENT_GITHUB_MCP_URL)
    callback_allowed = callback.scheme == 'https' or (
        callback.scheme == 'http' and callback.hostname in {'localhost', '127.0.0.1', '::1'})
    if not (settings.AGENT_GITHUB_CLIENT_ID and settings.AGENT_GITHUB_CLIENT_SECRET
            and callback_allowed and callback.hostname and callback.path == CALLBACK_PATH
            and not (callback.username or callback.password or callback.query or callback.fragment)
            and endpoint.scheme == 'https' and endpoint.hostname
            and not (endpoint.username or endpoint.password or endpoint.query or endpoint.fragment)):
        return False
    try:
        key = settings.AGENT_PLUGIN_ACTIVE_KEY
        return 0 < len(key) <= 40 and len(keyring()[key]) == 32
    except (KeyError, ValueError, TypeError, AttributeError):
        return False


def parse_call(args):
    name = args['tool_name']
    validator = ISSUE_VALIDATOR if name == CREATE_ISSUE and settings.AGENT_GITHUB_ISSUE_WRITE_ENABLED else VALIDATORS.get(name)
    if args['plugin_id'] != PLUGIN_ID or validator is None:
        raise ValueError('请选择本轮可用的插件工具')
    try:
        value = json.loads(args['arguments_json'])
    except (ValueError, RecursionError):
        raise ValueError('插件参数必须是 JSON 对象') from None
    if not validator.is_valid(value):
        raise ValueError('插件参数不符合声明的格式')
    return value


class PluginResponseTooLarge(ValueError):
    pass


class PluginResponseEncodingError(ValueError):
    pass


def log_plugin_failure(operation, error, *, logger=log, integration='GitHub plugin'):
    # HTTPX and MCP exceptions can include the request URL, headers or body.
    while isinstance(error, BaseExceptionGroup):
        error = error.exceptions[0]
    status = error.response.status_code if isinstance(error, httpx.HTTPStatusError) else '-'
    logger.warning('%s operation=%s error=%s http_status=%s',
                   integration, operation, type(error).__name__, status)


class BoundedStream(httpx.AsyncByteStream):
    def __init__(self, stream):
        self.stream = stream

    async def __aiter__(self):
        size = 0
        async for chunk in self.stream:
            size += len(chunk)
            if size > MAX_RESPONSE_BYTES:
                raise PluginResponseTooLarge('插件响应超出大小上限')
            yield chunk

    async def aclose(self):
        await self.stream.aclose()


class BoundedGzipStream(BoundedStream):
    async def __aiter__(self):
        remaining = MAX_RESPONSE_BYTES
        decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
        async for chunk in super().__aiter__():
            # gzip may concatenate several members into one response.
            while chunk:
                if decoder.eof:
                    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
                try:
                    value = decoder.decompress(chunk, remaining + 1)
                except zlib.error:
                    raise PluginResponseEncodingError('gzip 响应格式无效') from None
                if len(value) > remaining:
                    raise PluginResponseTooLarge('插件解压后响应超出大小上限')
                remaining -= len(value)
                if value:
                    yield value
                chunk = decoder.unused_data
        if not decoder.eof:
            raise PluginResponseEncodingError('gzip 响应未传输完整')


async def bound_response(response):
    encoding = response.headers.get('content-encoding', 'identity').strip().lower()
    if encoding == 'identity':
        response.stream = BoundedStream(response.stream)
    elif encoding == 'gzip':
        # Decode here so httpx cannot inflate the entire body before our limit.
        response.stream = BoundedGzipStream(response.stream)
        del response.headers['content-encoding']
        response.headers.pop('content-length', None)
    else:
        await response.aclose()
        raise PluginResponseEncodingError('插件返回了未支持的压缩响应')


def mcp_http_client(*, headers=None, timeout=None, auth=None):
    return httpx.AsyncClient(headers={**(headers or {}), 'Accept-Encoding': 'identity'},
                             timeout=timeout, auth=auth, follow_redirects=False, trust_env=False,
                             event_hooks={'response': [bound_response]})


async def mcp_call(name, args, token):
    headers = {'Authorization': f'Bearer {token}', 'X-MCP-Readonly': 'true'}
    async with asyncio.timeout(20):
        async with streamablehttp_client(settings.AGENT_GITHUB_MCP_URL, headers=headers,
                                         timeout=8, sse_read_timeout=12,
                                         httpx_client_factory=mcp_http_client) as (receive, send, _):
            async with ClientSession(receive, send) as session:
                await session.initialize()
                request = types.CallToolRequest(params=types.CallToolRequestParams(name=name, arguments=args))
                result = await session.send_request(types.ClientRequest(request), types.CallToolResult)
    if result.isError:
        raise ValueError('插件调用被外部服务拒绝')
    if len(result.content) == 1 and result.content[0].type == 'text':
        try:
            return json.loads(result.content[0].text)
        except ValueError:
            if result.structuredContent is None:
                raise
    if result.structuredContent is not None:
        return result.structuredContent
    raise ValueError('插件返回格式无效')


async def exchange_token(grant):
    payload = {'client_id': settings.AGENT_GITHUB_CLIENT_ID,
               'client_secret': settings.AGENT_GITHUB_CLIENT_SECRET, **grant}
    try:
        async with asyncio.timeout(OAUTH_TIMEOUT_SECONDS), mcp_http_client(
                headers={'Accept': 'application/json'}, timeout=OAUTH_TIMEOUT_SECONDS) as client:
            response = await client.post(TOKEN_URL, data=payload)
            response.raise_for_status()
            result = response.json()
        access = result.get('access_token')
        refresh = result.get('refresh_token')
        seconds = result.get('expires_in')
        if (not isinstance(access, str) or not access or len(access) > 2048
                or (refresh is not None and (not isinstance(refresh, str) or len(refresh) > 2048))
                or (seconds is not None and (type(seconds) is not int or not 0 < seconds <= 31_536_000))):
            raise ValueError('invalid provider token')
    except (httpx.HTTPError, TimeoutError, ValueError, AttributeError) as exc:
        log_plugin_failure('refresh_token' if grant.get('grant_type') == 'refresh_token' else 'exchange_token', exc)
        raise HTTPException(502, 'GitHub 授权失败，请重新连接') from None
    expires = utcnow() + timedelta(seconds=seconds) if seconds else None
    return {'access_token': access, 'refresh_token': refresh}, expires


class PluginService:
    plugin_id = PLUGIN_ID
    provider_name = 'GitHub'

    def __init__(self, database=db, invoke=mcp_call):
        self.db = database
        self.invoke = invoke
        self.refresh_tasks = set()

    async def connection(self, uid, *, lock=False):
        suffix = ' FOR UPDATE' if lock else ''
        return await self.db.fetch_one(
            '''SELECT *, refresh_until > UTC_TIMESTAMP(6) AS refresh_reserved
               FROM agent_plugin_connection WHERE user_id=:uid AND plugin_id=:plugin''' + suffix,
            {'uid': uid, 'plugin': self.plugin_id})

    async def catalog(self, uid):
        ready = configured()
        row = await self.connection(uid) if ready else None
        return [{'id': PLUGIN_ID, 'version': PLUGIN_VERSION, 'name': 'GitHub 仓库资料',
                 'description': '读取已授权仓库的 Issue 和 PR。', 'available': ready,
                 'enabled': bool(row and row['enabled']), 'connected': bool(row and row['credentials']),
                 'skill': WEEKLY_REPORT, 'skillEnabled': bool(not row or row['skill_enabled'])}]

    async def enabled(self, uid, enabled):
        self.require_configuration()
        await self.db.execute(
            """INSERT INTO agent_plugin_connection(user_id,plugin_id,enabled) VALUES(:uid,:plugin,:enabled)
                ON DUPLICATE KEY UPDATE enabled=:enabled,
                oauth_state_hash=IF(:enabled,oauth_state_hash,NULL),
                oauth_verifier=IF(:enabled,oauth_verifier,NULL),oauth_expires_at=IF(:enabled,oauth_expires_at,NULL),
                oauth_payload=IF(:enabled,oauth_payload,NULL)""",
            {'uid': uid, 'plugin': self.plugin_id, 'enabled': enabled})

    @staticmethod
    def require_configuration():
        if not configured():
            raise HTTPException(503, 'GitHub 插件尚未配置')

    async def begin(self, uid):
        self.require_configuration()
        state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(36)
        target = await self.authorization_url(state, base64url(hashlib.sha256(verifier.encode()).digest()))
        async with self.db.transaction():
            row = await self.connection(uid, lock=True)
            if not row or not row['enabled']:
                raise HTTPException(409, f'请先启用 {self.provider_name} 连接器')
            await self.db.execute(
                """UPDATE agent_plugin_connection SET oauth_state_hash=:state,oauth_verifier=:verifier,
                    oauth_expires_at=:expires WHERE user_id=:uid AND plugin_id=:plugin""",
                {'uid': uid, 'plugin': self.plugin_id, 'state': state_hash(state), 'verifier': verifier,
                 'expires': utcnow() + timedelta(minutes=10)})
        return target

    async def authorization_url(self, state, challenge):
        query = urlencode({'client_id': settings.AGENT_GITHUB_CLIENT_ID, 'state': state,
                           'redirect_uri': settings.AGENT_GITHUB_CALLBACK_URL, 'code_challenge_method': 'S256',
                           'code_challenge': challenge})
        return 'https://github.com/login/oauth/authorize?' + query

    @property
    def callback_url(self):
        return settings.AGENT_GITHUB_CALLBACK_URL

    async def oauth_exchange(self, grant):
        return await exchange_token(grant)

    async def finish(self, uid, state, code):
        self.require_configuration()
        attempt = secrets.token_hex(16)
        async with self.db.transaction():
            row = await self.connection(uid, lock=True)
            if (not row or not row['enabled'] or not row['oauth_state_hash'] or not row['oauth_verifier']
                    or row['oauth_expires_at'] <= utcnow()
                    or not secrets.compare_digest(row['oauth_state_hash'], state_hash(state))):
                raise HTTPException(409, f'{self.provider_name} 授权已失效，请重新连接')
            verifier = row['oauth_verifier']
            # Keep a one-time completion marker separate from the live connection version.
            await self.db.execute(
                """UPDATE agent_plugin_connection SET oauth_state_hash=:attempt,
                    oauth_verifier=NULL,oauth_expires_at=NULL WHERE user_id=:uid AND plugin_id=:plugin""",
                {'attempt': attempt, 'uid': uid, 'plugin': self.plugin_id})
        credentials, expires = await self.oauth_exchange({
            'code': code, 'code_verifier': verifier, 'redirect_uri': self.callback_url})
        key_id, encrypted = seal(uid, attempt, credentials, plugin_id=self.plugin_id)
        async with self.db.transaction():
            row = await self.connection(uid, lock=True)
            if not row or not row['enabled'] or row['oauth_state_hash'] != attempt:
                raise HTTPException(409, f'{self.provider_name} 授权已结束，请重新连接')
            await self.db.execute(
                """UPDATE agent_plugin_connection SET connection_version=:version,key_id=:key_id,
                    credentials=UNHEX(:credentials),expires_at=:expires,oauth_state_hash=NULL,
                    refresh_attempt=NULL,refresh_until=NULL
                    WHERE user_id=:uid AND plugin_id=:plugin""",
                {'uid': uid, 'plugin': self.plugin_id, 'version': attempt, 'key_id': key_id,
                 'credentials': encrypted.hex(), 'expires': expires})

    async def disconnect(self, uid):
        await self.db.execute(
            """UPDATE agent_plugin_connection SET connection_version=NULL,key_id=NULL,credentials=NULL,
                expires_at=NULL,oauth_state_hash=NULL,oauth_verifier=NULL,oauth_expires_at=NULL,oauth_payload=NULL,
                refresh_attempt=NULL,refresh_until=NULL
                WHERE user_id=:uid AND plugin_id=:plugin""",
            {'uid': uid, 'plugin': self.plugin_id})

    async def model_catalog(self, uid, grants):
        row = await self.connection(uid) if uid and configured() else None
        if not row or not row['enabled'] or not row['credentials']:
            return {}
        expanded = discovery_grant(row['connection_version']) in grants
        details = model_tool_details() if expanded else dict(PLUGIN_DIRECTORY)
        if 'skill_enabled' in row.keys() and not row['skill_enabled']:
            details.pop('skill', None)
        return {'available_plugin_tools' if expanded else 'available_plugins': [details]}

    async def discover(self, context):
        result = {'citations': [], 'article_cards': []}
        try:
            if context['current_task']['tool_args']['plugin_id'] != PLUGIN_ID:
                raise HTTPException(404, '插件不可用')
            self.require_configuration()
            row = await self.connection(context['user_id'])
            self.require_connection(row)
        except HTTPException as exc:
            return {**result, 'status': 'tool_error', 'result': exc.detail}
        return {**result, 'status': 'succeeded', 'result': '已载入 GitHub 工具与项目周报流程。',
                'plugin_discovery': discovery_grant(row['connection_version'])}

    @staticmethod
    def connection_grant(version):
        return discovery_grant(version)

    def require_connection(self, row, grants=None):
        if not row or not row['enabled'] or not row['credentials']:
            raise HTTPException(409, f'{self.provider_name} 插件已停用或未连接')
        if grants is not None and not any(all(grant.get(key) == value for key, value in
                self.connection_grant(row['connection_version']).items()) for grant in grants):
            raise HTTPException(409, '请先载入当前连接的插件工具说明')

    @staticmethod
    def token_is_fresh(row):
        return row['expires_at'] is None or row['expires_at'] > utcnow() + timedelta(seconds=30)

    async def token(self, uid, *, grants=None):
        loop = asyncio.get_running_loop()
        deadline = loop.time() + REFRESH_WAIT_SECONDS
        delay = 0.15
        while True:
            row = await self.connection(uid)
            self.require_connection(row, grants)
            if self.token_is_fresh(row):
                return unseal(uid, row, plugin_id=self.plugin_id)['access_token'], row['connection_version']
            if not row['refresh_reserved']:
                token = await self.refresh(uid, grants)
                if token is not None:
                    return token
            elif row['refresh_attempt'] is None:
                raise HTTPException(503, f'{self.provider_name} 续签暂不可用，请稍后重试')
            if (remaining := deadline - loop.time()) <= 0:
                raise HTTPException(503, f'{self.provider_name} 正在续签，请稍后重试')
            await asyncio.sleep(min(delay, remaining))
            delay = min(0.8, delay * 2)

    async def refresh(self, uid, grants):
        attempt = secrets.token_hex(16)
        async with self.db.transaction():
            row = await self.connection(uid, lock=True)
            self.require_connection(row, grants)
            if row['refresh_reserved']:
                return None
            credentials = unseal(uid, row, plugin_id=self.plugin_id)
            version = row['connection_version']
            if self.token_is_fresh(row):
                return credentials['access_token'], version
            if not credentials.get('refresh_token'):
                raise HTTPException(409, f'{self.provider_name} 授权已过期，请重新连接')
            lease = {'uid': uid, 'plugin': self.plugin_id, 'version': version, 'attempt': attempt}
            await self.db.execute(
                '''UPDATE agent_plugin_connection SET refresh_attempt=:attempt,
                    refresh_until=TIMESTAMPADD(SECOND,:lease_seconds,UTC_TIMESTAMP(6))
                    WHERE user_id=:uid AND plugin_id=:plugin AND connection_version=:version''',
                {**lease, 'lease_seconds': REFRESH_LEASE_SECONDS})

        # Other requests use the same credential after this run ends. Let
        # the exchange and persistence finish even if this caller cancels.
        task = asyncio.create_task(self.complete_refresh(lease, grants, credentials))
        self.refresh_tasks.add(task)
        task.add_done_callback(self.refresh_finished)
        return await asyncio.shield(task)

    def refresh_finished(self, task):
        self.refresh_tasks.discard(task)
        if not task.cancelled():
            task.exception()

    async def refresh_credentials(self, current):
        return await self.oauth_exchange({'grant_type': 'refresh_token', 'refresh_token': current['refresh_token']})

    async def complete_refresh(self, lease, grants, credentials):
        uid, version, attempt = lease['uid'], lease['version'], lease['attempt']
        committed = False
        try:
            updated, expires = await self.refresh_credentials(credentials)
            updated['refresh_token'] = updated['refresh_token'] or credentials['refresh_token']
            key_id, encrypted = seal(uid, version, updated, plugin_id=self.plugin_id)
            async with self.db.transaction():
                current = await self.connection(uid, lock=True)
                if (not current or current['connection_version'] != version
                        or current['refresh_attempt'] != attempt or not current['refresh_reserved']):
                    raise HTTPException(409, f'{self.provider_name} 连接已更改，请重新查询')
                await self.db.execute(
                    '''UPDATE agent_plugin_connection SET key_id=:key_id,credentials=UNHEX(:credentials),expires_at=:expires,
                        refresh_attempt=NULL,refresh_until=NULL
                        WHERE user_id=:uid AND plugin_id=:plugin AND connection_version=:version AND refresh_attempt=:attempt''',
                    {**lease, 'key_id': key_id, 'credentials': encrypted.hex(), 'expires': expires})
            committed = True
            # Pausing a plugin keeps its connection and its rotated credential.
            # A disabled plugin still cannot dispatch an MCP request.
            self.require_connection(current, grants)
            return updated['access_token'], version
        finally:
            if not committed:
                await asyncio.shield(self.release_refresh(lease))

    async def release_refresh(self, lease):
        try:
            # Keep a short cooldown after an uncertain or failed exchange.
            await self.db.execute(
                '''UPDATE agent_plugin_connection SET refresh_attempt=NULL
                    WHERE user_id=:uid AND plugin_id=:plugin AND connection_version=:version AND refresh_attempt=:attempt''',
                lease)
        except Exception as exc:
            # The lease has an expiry even if the database is temporarily unavailable.
            log_plugin_failure('release_refresh', exc)

    async def create_issue(self, context, query):
        from app.services.tool_approval import approved_write, write_failure
        uid = context['user_id']
        grants = context.get('plugin_discoveries', ())
        grant = next((grant for grant in reversed(grants)
                      if grant['plugin_id'] == PLUGIN_ID and grant['version'] == PLUGIN_VERSION), None)
        if not grant or not grant.get('connection_version') or not context.get('run_id'):
            raise HTTPException(409, '请先载入当前 GitHub 插件')
        owner, repo = query['owner'], query['repo']
        if not re.fullmatch(OWNER['pattern'], owner) or not re.fullmatch(REPO['pattern'], repo):
            raise ValueError('GitHub 仓库格式无效')

        async def dispatch():
            try:
                token, _ = await self.token(uid, grants=[grant])
            except (HTTPException, InvalidTag, KeyError, ValueError, httpx.HTTPError, TimeoutError):
                return write_failure('WRITE_AUTHORIZATION_UNAVAILABLE', 'GitHub 授权已变更或暂不可用，Issue 未提交。')
            return await post_issue(query, token)

        outcome = await approved_write(
            context, name='github.create_issue', label='创建 GitHub Issue', arguments=query,
            binding=grant, target=f'{owner}/{repo}', dispatch=dispatch)
        url = outcome.get('url')
        if not url:
            return outcome
        citation = {'id': context['current_task']['task_id'] + ':1', 'title': query['title'],
                    'url': url, 'sourceType': 'github', 'excerpt': 'GitHub 已确认创建此 Issue。'}
        return {**outcome, 'result': f"GitHub 已创建 Issue [{citation['id']}] {url}", 'citations': [citation]}

    async def execute(self, context):
        task = context['current_task']
        args = task['tool_args']
        uid = context['user_id']
        empty = {'citations': [], 'article_cards': [], 'plugin_version': PLUGIN_VERSION}
        operation = 'validate_tool'
        try:
            self.require_configuration()
            query = parse_call(args)
            if args['tool_name'] == CREATE_ISSUE:
                return empty | await self.create_issue(context, query)
            operation = 'load_credential'
            token, version = await self.token(uid, grants=context.get('plugin_discoveries', ()))
            query['perPage'] = 10
            name = args['tool_name']
            if name == 'list_pull_requests':
                query.update(fields=FIELDS, sort='updated', direction='desc')
            elif name == 'pull_request_files':
                query.update(method='get_files', pullNumber=query.pop('number'), perPage=5)
            else:
                query['fields'] = ['number', 'title', 'state', 'updated_at']
                state = query.pop('state', 'all')
                if state != 'all':
                    query['state'] = state.upper()
            operation = name
            data = await self.invoke('pull_request_read' if name == 'pull_request_files' else name, query, token)
            operation = 'normalize_' + name
            current = await self.connection(uid)
            self.require_connection(current)
            if current['connection_version'] != version:
                raise HTTPException(409, 'GitHub 连接已更改，请重新查询')
            return empty | normalize_result(task['task_id'], name, query, data)
        except HTTPException as exc:
            message = exc.detail
        except (ValueError, KeyError, InvalidTag, httpx.HTTPError, TimeoutError, ExceptionGroup) as exc:
            log_plugin_failure(operation, exc)
            message = 'GitHub 工具暂不可用，请检查授权或稍后重试。'
        return empty | {'status': 'tool_error', 'result': message}


async def post_issue(query, token):
    from app.services.tool_approval import UNKNOWN, write_failure
    repository = f"{query['owner']}/{query['repo']}"
    path = f'/repos/{repository}/issues'
    headers = {'Authorization': f'Bearer {token}', 'Accept': 'application/vnd.github+json'}
    try:
        async with asyncio.timeout(12), mcp_http_client(headers=headers, timeout=8) as client:
            response = await client.post('https://api.github.com' + path,
                                         json={'title': query['title'], 'body': query['body']})
        if response.status_code in (400, 401, 403, 404, 410, 422, 429):
            return write_failure('WRITE_PROVIDER_REJECTED', 'GitHub 拒绝了请求，Issue 未提交。请检查仓库和 Issues 写入权限。')
        if response.status_code == 201:
            result = response.json()
            number = result.get('number') if isinstance(result, dict) else None
            if type(number) is int and number > 0:
                link = f'https://github.com/{repository}/issues/{number}'
                if str(result.get('html_url')).lower() == link.lower():
                    return {'status': 'succeeded', 'url': link}
    except (httpx.HTTPError, TimeoutError, ValueError) as error:
        log_plugin_failure(CREATE_ISSUE, error)
    return UNKNOWN


def normalize_result(task_id, tool_name, query, data):
    if tool_name == 'pull_request_files':
        return normalize_files(task_id, query, data)
    cursor = None
    if isinstance(data, dict):
        page_info = data.get('pageInfo') or data.get('page_info') or {}
        if isinstance(page_info, dict) and page_info.get('hasNextPage'):
            candidate = page_info.get('endCursor')
            if isinstance(candidate, str) and re.fullmatch(r'[A-Za-z0-9_/+=-]{1,256}', candidate):
                cursor = candidate
        data = data.get('items', data.get('issues', data.get('pull_requests')))
    if not isinstance(data, list):
        raise ValueError('unexpected GitHub list')
    citations = []
    kind = 'pull' if tool_name == 'list_pull_requests' else 'issues'
    for item in data[:10]:
        if not isinstance(item, dict):
            continue
        number = item.get('number')
        title = item.get('title')
        if type(number) is not int or number <= 0 or not isinstance(title, str) or not title.strip():
            continue
        source = f"https://github.com/{query['owner']}/{query['repo']}/{kind}/{number}"
        url = item.get('html_url') or item.get('url')
        if url is not None and (not isinstance(url, str) or url.rstrip('/').lower() != source.lower()):
            continue
        excerpt = json.dumps({key: str(item[key])[:200] for key in ('state', 'merged_at', 'updated_at', 'updatedAt')
                              if item.get(key) is not None}, ensure_ascii=False)
        citations.append({'id': f'{task_id}:{len(citations) + 1}', 'title': title[:200],
                          'url': source, 'excerpt': excerpt, 'sourceType': 'github'})
    if data and not citations:
        raise ValueError('GitHub response did not contain verifiable source URLs')
    summary = '\n'.join(f"[{c['id']}] {c['title']} {c['excerpt']}" for c in citations)
    if cursor:
        summary += '\n下一页 Issue 游标：' + cursor
    return {'status': 'succeeded', 'citations': citations, 'result': summary or '该页没有匹配的资料。'}


def normalize_files(task_id, query, data):
    if isinstance(data, dict):
        data = data.get('files')
    if not isinstance(data, list):
        raise ValueError('unexpected GitHub file list')
    files = []
    for item in data[:5]:
        if not isinstance(item, dict) or not isinstance(item.get('filename'), str):
            continue
        files.append({key: str(item[key])[:limit] for key, limit in
                      (('filename', 300), ('status', 30), ('additions', 20), ('deletions', 20), ('patch', 1200))
                      if item.get(key) is not None})
    if not files:
        return {'status': 'succeeded', 'citations': [], 'result': '该页没有变更文件。'}
    root = f"https://github.com/{query['owner']}/{query['repo']}/pull/{query['pullNumber']}"
    source = {'id': f'{task_id}:1', 'title': f"PR #{query['pullNumber']} 变更文件",
              'url': root + '/files', 'excerpt': json.dumps(files, ensure_ascii=False), 'sourceType': 'github'}
    return {'status': 'succeeded', 'citations': [source],
            'result': f"[{source['id']}] 第 {query.get('page', 1)} 页的变更文件与截取的 diff：\n" + source['excerpt']}


plugin_service = PluginService()
