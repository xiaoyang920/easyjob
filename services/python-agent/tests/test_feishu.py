import asyncio
import base64
from datetime import timedelta
import json
import sys
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlsplit

from fastapi import HTTPException
import httpx

from app.services import feishu, feishu_authorization as authorization, plugins
from test_agent_plugins import Connections


class FeishuConnections(Connections):
    async def execute(self, sql, values):
        row = self.rows.get(values['uid'])
        if 'oauth_payload=UNHEX(:payload)' in sql:
            row.update(oauth_state_hash=values['setup_id'], oauth_payload=bytes.fromhex(values['payload']),
                       oauth_expires_at=values['expires'])
        elif 'oauth_payload=NULL' in sql and 'credentials' not in values and 'connection_version=NULL' not in sql:
            row.update(oauth_state_hash=None, oauth_payload=None, oauth_expires_at=None)
        else:
            await super().execute(sql, values)
            if row and ('oauth_payload=NULL' in sql or values.get('enabled') is False):
                row.update(oauth_state_hash=None, oauth_payload=None, oauth_expires_at=None)


class FeishuTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.multiple(plugins.settings, AGENT_PLUGIN_ACTIVE_KEY='test',
            AGENT_PLUGIN_KEYS_JSON=json.dumps({'test': base64.b64encode(bytes(32)).decode()}),
            AGENT_FEISHU_CLI_PATH=sys.executable))
        self.db = FeishuConnections()
        self.service = feishu.FeishuConnector(self.db)

    def connect(self, uid, token, *scopes, expires=None, legacy=False):
        version = f'connection-{uid}'
        credentials = {'access_token': token, 'refresh_token': f'{token}-refresh'}
        if not legacy:
            credentials.update(app_id=f'cli_fixture{uid}', app_secret=f'app-secret-{uid}', scope=' '.join(scopes))
        key, encrypted = plugins.seal(uid, version, credentials, plugin_id=feishu.FEISHU_ID)
        self.db.rows[uid] = {'enabled': True, 'connection_version': version, 'credentials': encrypted,
                             'key_id': key, 'expires_at': expires, 'oauth_state_hash': None,
                             'oauth_payload': None, 'oauth_expires_at': None}

    @staticmethod
    def context(uid=1, tool='search_doc', args=None):
        return {'user_id': uid, 'current_task': {'tool_args': {
            'plugin_id': 'feishu', 'tool_name': tool, 'arguments_json': json.dumps(args or {'query': '周报'})}}}

    async def test_self_service_uses_two_official_steps_and_keeps_credentials_server_side(self):
        for uid in (1, 2):
            await self.service.enabled(uid, True)
            self.db.rows[uid].update(credentials=None, oauth_state_hash=None, oauth_payload=None, oauth_expires_at=None)
        registration_polls = 0
        registration_code = 'opaque:v1.abc-123_def'
        access_token = 'uat:only-account-one.' + 'a' * 7000
        refresh_token = 'refresh:opaque.' + 'b' * 7000

        def exchange(request):
            nonlocal registration_polls
            fields = parse_qs(request.content.decode())
            if str(request.url) == authorization.REGISTRATION:
                if fields['action'] == ['begin']:
                    self.assertEqual(['PersonalAgent'], fields['archetype'])
                    return httpx.Response(200, json={'device_code': registration_code, 'user_code': 'ABCD'})
                self.assertEqual([registration_code], fields['device_code'])
                registration_polls += 1
                if registration_polls == 1:
                    return httpx.Response(400, json={'error': 'authorization_pending'})
                return httpx.Response(200, json={'client_id': 'cli_created', 'client_secret': 'owner-secret'})
            if str(request.url) == authorization.DEVICE_AUTHORIZATION:
                self.assertEqual(['cli_created'], fields['client_id'])
                self.assertIn('search:docs:read', fields['scope'][0])
                self.assertTrue(request.headers['authorization'].startswith('Basic '))
                return httpx.Response(200, json={'device_code': 'private-device',
                    'verification_uri_complete': 'https://accounts.feishu.cn/oauth/device?code=public'})
            self.assertEqual(authorization.TOKEN, str(request.url))
            self.assertEqual(['private-device'], fields['device_code'])
            self.assertEqual(['owner-secret'], fields['client_secret'])
            return httpx.Response(200, json={'access_token': access_token, 'refresh_token': refresh_token,
                                             'token_type': None, 'scope': 'search:docs:read offline_access'})

        clock = plugins.utcnow()
        with (patch.object(authorization, 'mcp_http_client', side_effect=lambda **kwargs:
                  httpx.AsyncClient(transport=httpx.MockTransport(exchange), **kwargs)),
              patch.object(authorization, 'utcnow', side_effect=lambda: clock),
              patch.object(feishu, 'utcnow', side_effect=lambda: clock)):
            registration = await self.service.begin(1)
            setup_id = registration['setupId']
            self.assertEqual('/page/cli', urlsplit(registration['authorizationUrl']).path)
            self.assertNotIn(registration_code, str(registration))
            self.assertNotIn(registration_code.encode(), self.db.rows[1]['oauth_payload'])
            self.assertEqual(setup_id, (await self.service.begin(1))['setupId'])
            with self.assertRaises(HTTPException):
                await self.service.status(2, setup_id)
            self.assertEqual('register', (await self.service.status(1, setup_id))['stage'])
            self.assertEqual(0, registration_polls)
            clock += timedelta(seconds=6)
            self.assertEqual('register', (await self.service.status(1, setup_id))['stage'])
            clock += timedelta(seconds=6)
            self.assertEqual('prepare', (await self.service.status(1, setup_id))['stage'])
            device = await self.service.status(1, setup_id)
            self.assertEqual('authorize', device['stage'])
            self.assertNotIn('private-device', str(device))
            self.assertNotIn(b'owner-secret', self.db.rows[1]['oauth_payload'])
            clock += timedelta(seconds=6)
            with patch.object(authorization, 'poll_device', AsyncMock(return_value={'access_token': 'unusable'})):
                with self.assertLogs(feishu.log, 'WARNING') as events:
                    failed = await self.service.status(1, setup_id)
                self.assertIn('scope', events.output[0])
                self.assertNotIn('unusable', events.output[0])
            self.assertEqual('failed', failed['stage'])
            self.assertEqual(failed, await self.service.status(1, setup_id))
            retry_id = (await self.service.begin(1))['setupId']
            self.assertNotEqual(setup_id, retry_id)
            clock += timedelta(seconds=6)
            self.assertEqual({'stage': 'connected'}, await self.service.status(1, retry_id))
            self.assertEqual({'stage': 'connected'}, await self.service.status(1, retry_id))
        self.assertEqual(access_token, (await self.service.token(1))[0])
        self.assertEqual(refresh_token, plugins.unseal(1, self.db.rows[1], plugin_id=feishu.FEISHU_ID)['refresh_token'])
        self.assertNotIn(b'only-account-one', self.db.rows[1]['credentials'])
        self.assertEqual({}, await self.service.model_catalog(2, []))

    async def test_only_current_account_and_scope_can_dispatch_reviewed_commands(self):
        self.connect(1, 'account-one', 'search:docs:read')
        self.connect(2, 'account-two', 'search:docs:read')
        first, second = self.context(1, args={'query': '--as=bot'}), self.context(2)
        for context in (first, second):
            discovered = await self.service.discover(context)
            self.assertEqual('succeeded', discovered['status'])
            context['plugin_discoveries'] = [discovered['plugin_discovery']]
        catalog = await self.service.model_catalog(1, first['plugin_discoveries'])
        self.assertEqual(['search_doc'], [item['tool_name'] for item in catalog['available_plugin_tools'][0]['tools']])
        with patch.object(feishu, 'invoke_cli', AsyncMock(return_value={'title': '周报 account-one'})) as invoke:
            result = await self.service.execute(first)
            self.assertIn('周报 [已隐藏]', result['result'])
            invoke.assert_awaited_once_with('cli_fixture1', 'account-one',
                ['drive', '+search', '--query=--as=bot', '--doc-types=docx,wiki', '--page-size=10'])
            self.assertEqual('succeeded', (await self.service.execute(second))['status'])
            self.assertEqual('account-two', invoke.await_args.args[1])
            self.assertEqual('tool_error', (await self.service.execute({**first, 'user_id': 2}))['status'])
            await self.service.disconnect(1)
            self.assertEqual('tool_error', (await self.service.execute(first))['status'])
            self.assertEqual(2, invoke.await_count)

    async def test_legacy_credentials_and_grants_require_new_authorization(self):
        self.connect(1, 'mcp-token', legacy=True)
        self.assertFalse((await self.service.catalog(1))[0]['connected'])
        self.assertEqual({}, await self.service.model_catalog(1, []))
        self.connect(1, 'new-token', 'search:docs:read')
        old_grant = {**self.service.connection_grant('connection-1'), 'version': '2'}
        self.assertEqual('tool_error', (await self.service.execute({**self.context(),
                         'plugin_discoveries': [old_grant]}))['status'])

    def test_token_response_rejects_header_controls_and_proof_bound_tokens(self):
        app = {'app_id': 'cli_fixture', 'app_secret': 'fixture'}
        approved = {'access_token': 'uat:some-token', 'scope': 'search:docs:read'}
        for override, field in (({'access_token': 'token\r\nHeader: value'}, 'access_token'),
                                ({'refresh_token': 'a' * 16001}, 'refresh_token'),
                                ({'token_type': 'DPoP'}, 'token_type')):
            with self.assertLogs(feishu.log, 'WARNING') as events, self.assertRaises(HTTPException):
                feishu.FeishuConnector.token_response({**approved, **override}, app)
            self.assertIn(field, events.output[0])

    async def test_refresh_uses_platform_token_and_persists_rotated_user_credential(self):
        self.connect(1, 'expired-token', 'search:docs:read', expires=plugins.utcnow() - timedelta(seconds=1))
        context = self.context()
        context['plugin_discoveries'] = [(await self.service.discover(context))['plugin_discovery']]

        def exchange(request):
            fields = parse_qs(request.content.decode())
            self.assertEqual(['refresh_token'], fields['grant_type'])
            self.assertEqual(['expired-token-refresh'], fields['refresh_token'])
            self.assertEqual(['cli_fixture1'], fields['client_id'])
            self.assertEqual(['app-secret-1'], fields['client_secret'])
            return httpx.Response(200, json={'access_token': 'new-token', 'refresh_token': 'new-refresh',
                                             'expires_in': 3600, 'scope': 'search:docs:read offline_access'})

        with (patch.object(authorization, 'mcp_http_client', side_effect=lambda **kwargs:
                  httpx.AsyncClient(transport=httpx.MockTransport(exchange), **kwargs)),
              patch.object(feishu, 'invoke_cli', AsyncMock(return_value={'items': []})) as invoke):
            self.assertEqual('succeeded', (await self.service.execute(context))['status'])
            self.assertEqual('new-token', invoke.await_args.args[1])
        credentials = plugins.unseal(1, self.db.rows[1], plugin_id=feishu.FEISHU_ID)
        self.assertEqual('new-refresh', credentials['refresh_token'])

    async def test_cli_subprocess_uses_isolated_user_credentials_and_validated_json(self):
        script = ('import json, os, sys; print(json.dumps({"ok": True, "data": ['
                  'os.environ["LARKSUITE_CLI_APP_ID"], os.environ["LARKSUITE_CLI_USER_ACCESS_TOKEN"],'
                  'os.environ["LARKSUITE_CLI_STRICT_MODE"], os.getcwd(), sorted(os.environ), sys.argv[1:]]}))')
        with patch.dict('os.environ', {'TEST_OTHER_SERVICE_SECRET': 'never-pass'}):
            first, second = await asyncio.gather(feishu.invoke_cli('cli_fixture', 'first-token', ['-c', script]),
                                                 feishu.invoke_cli('cli_fixture', 'second-token', ['-c', script]))
        self.assertEqual(['cli_fixture', 'first-token', 'user'], first[:3])
        self.assertEqual('second-token', second[1])
        self.assertNotEqual(first[3], second[3])
        self.assertNotIn('TEST_OTHER_SERVICE_SECRET', first[4])
        self.assertEqual(['--as=user', '--format=json'], first[5])

    async def test_fetch_rejects_arbitrary_urls_and_preserves_known_document_reference(self):
        self.assertEqual(['docs', '+fetch', '--doc=https://example.feishu.cn/wiki/WikiToken', '--doc-format=markdown'],
            feishu.cli_arguments('fetch_doc', {'doc': 'https://example.feishu.cn/wiki/WikiToken?share=abc'}))
        for url in ('https://internal.example/docx/abc', 'https://example.feishu.cn@elsewhere.test/docx/abc',
                    'https://example.feishu.cn/docx/../../abc', '--json', 'https://example.feishu.cn:81/docx/abc'):
            with self.assertRaises(HTTPException):
                feishu.cli_arguments('fetch_doc', {'doc': url})
