"""Browser-based Feishu PersonalAgent registration and OAuth device authorization."""
import asyncio
from datetime import timedelta
import re
from urllib.parse import urlencode, urlsplit

from fastapi import HTTPException
import httpx

from app.services.plugins import log_plugin_failure, mcp_http_client, utcnow

ACCOUNTS = 'https://accounts.feishu.cn'
REGISTRATION = ACCOUNTS + '/oauth/v1/app/registration'
DEVICE_AUTHORIZATION = ACCOUNTS + '/oauth/v1/device_authorization'
TOKEN = ACCOUNTS + '/oauth/v3/token'
FEISHU_HOSTS = {'accounts.feishu.cn', 'open.feishu.cn', 'www.feishu.cn'}
APP_ID = re.compile(r'cli_[A-Za-z0-9]{1,120}')
SECRET = re.compile(r'[A-Za-z0-9_.~+/=-]{1,512}')
# Treat tokens as opaque while excluding whitespace and HTTP header controls.
# Two tokens still fit in the credentials BLOB after JSON escaping and encryption.
TOKEN_PATTERN = re.compile(r'[\x21-\x7e]{1,16000}')
DEVICE_CODE = re.compile(r'[A-Za-z0-9_.~+/=:-]{1,4096}')


async def post(url, data, *, auth=None):
    try:
        async with asyncio.timeout(8), mcp_http_client(headers={'Accept': 'application/json'}, timeout=8) as client:
            response = await client.post(url, data=data, auth=auth)
            if response.status_code >= 500:
                response.raise_for_status()
            payload = response.json()
        if not isinstance(payload, dict) or (response.is_error and not payload.get('error') and not payload.get('code')):
            raise ValueError('Invalid Feishu authorization response')
        return payload
    except (httpx.HTTPError, ValueError, TimeoutError) as error:
        log_plugin_failure('authorize', error, integration='Feishu CLI')
        raise HTTPException(502, '暂时无法访问飞书授权服务，请稍后重试。') from None


def verification_url(value):
    try:
        if isinstance(value, str) and len(value) <= 2048:
            parts = urlsplit(value)
            if (parts.scheme == 'https' and parts.hostname in FEISHU_HOSTS and parts.port in (None, 443)
                    and not (parts.username or parts.password) and not re.search(r'[\x00-\x20\\]', value)):
                return value
    except ValueError:
        pass
    raise HTTPException(502, '飞书返回了无效的授权链接。')


def application(app_id, app_secret):
    if (isinstance(app_id, str) and APP_ID.fullmatch(app_id)
            and isinstance(app_secret, str) and SECRET.fullmatch(app_secret)):
        return {'app_id': app_id, 'app_secret': app_secret}
    raise HTTPException(502, '飞书未返回有效的应用凭据，请重新连接。')


def bounded_int(value, default, maximum):
    return min(value, maximum) if type(value) is int and value > 0 else default


def pending_response(payload, stage, url, *, default_lifetime, app=None):
    code = payload.get('device_code')
    if payload.get('error') or payload.get('code', 0) != 0 or not isinstance(code, str) or not DEVICE_CODE.fullmatch(code):
        raise HTTPException(502, '飞书未能开启授权，请检查账号或组织权限。')
    now = utcnow()
    interval = max(5, bounded_int(payload.get('interval'), 5, 60))
    lifetime = bounded_int(payload.get('expires_in', payload.get('expire_in')), default_lifetime, 900)
    pending = {'stage': stage, 'device_code': code, 'url': verification_url(url), 'interval': interval,
               'next_poll': (now + timedelta(seconds=interval)).isoformat()}
    if app:
        pending.update(app_id=app['app_id'], app_secret=app['app_secret'])
    return pending, now + timedelta(seconds=lifetime)


async def start_registration():
    # Same server-side registration flow as lark-cli config init --new.
    payload = await post(REGISTRATION, {'action': 'begin', 'archetype': 'PersonalAgent',
                                       'auth_method': 'client_secret', 'request_user_info': 'open_id tenant_brand'})
    code = payload.get('user_code')
    if not isinstance(code, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,120}', code):
        raise HTTPException(502, '飞书未返回有效的应用初始化链接。')
    url = 'https://open.feishu.cn/page/cli?' + urlencode({
        'user_code': code, 'from': 'cli', 'lpv': '1.0.100', 'ocv': '1.0.100',
    })
    return pending_response(payload, 'register', url, default_lifetime=600)


async def start_device(app, scope):
    payload = await post(DEVICE_AUTHORIZATION, {'client_id': app['app_id'], 'scope': scope},
                         auth=(app['app_id'], app['app_secret']))
    url = payload.get('verification_uri_complete') or payload.get('verification_uri')
    pending, expires = pending_response(payload, 'authorize', url, default_lifetime=240, app=app)
    if not payload.get('verification_uri_complete'):
        code = payload.get('user_code')
        if isinstance(code, str) and re.fullmatch(r'[A-Za-z0-9_-]{1,120}', code):
            pending['user_code'] = code
    return pending, expires


async def poll_registration(code):
    return await post(REGISTRATION, {'action': 'poll', 'device_code': code})


async def poll_device(pending):
    return await post(TOKEN, {'grant_type': 'urn:ietf:params:oauth:grant-type:device_code',
                              'device_code': pending['device_code'], 'client_id': pending['app_id'],
                              'client_secret': pending['app_secret']})
