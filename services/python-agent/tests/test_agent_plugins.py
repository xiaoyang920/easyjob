import asyncio
import base64
import gzip
import json
from contextlib import asynccontextmanager
from datetime import timedelta
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlsplit

import httpx
from cryptography.exceptions import InvalidTag
from fastapi import HTTPException

from app.graph import action_runtime, main_agent, staged_runtime
from app.graph.state_factory import create_initial_state
from app.services.main_tools import MAIN_TOOLS, MainToolSpec
from app.models.main_tool import CallPluginTool, task_fields
from app.services import plugins
from app.services.gemini_decision import gemini_decision_schema


def context(user=1, *, tool='list_pull_requests', arguments=None, discovered=True):
    call = CallPluginTool(name='call_plugin_tool', args={
        'plugin_id': 'github', 'tool_name': tool,
        'arguments_json': json.dumps({'owner': 'example', 'repo': 'project'} if arguments is None else arguments)})
    return {'user_id': user, 'current_task': {'task_id': 'github_pr', 'actor': 'main', **task_fields(call)},
            'plugin_discoveries': [plugins.discovery_grant(f'connection-{user}')] if discovered else []}


class Connections:
    def __init__(self):
        self.rows = {}
        self.lock = asyncio.Lock()

    @asynccontextmanager
    async def transaction(self):
        async with self.lock:
            yield

    async def fetch_one(self, sql, values):
        row = self.rows.get(values['uid'])
        if row is None:
            return None
        until = row.get('refresh_until')
        return {**row, 'refresh_reserved': bool(until and until > plugins.utcnow())}

    async def execute(self, sql, values):
        uid = values['uid']
        row = self.rows.get(uid)
        if 'connection_version=NULL' in sql:
            if row:
                row.update(connection_version=None, key_id=None, credentials=None, expires_at=None,
                           oauth_state_hash=None, oauth_verifier=None, oauth_expires_at=None,
                           refresh_attempt=None, refresh_until=None)
            return
        if 'ON DUPLICATE KEY UPDATE enabled' in sql:
            self.rows.setdefault(uid, {})['enabled'] = values['enabled']
            return
        if 'refresh_attempt=:attempt' in sql and 'lease_seconds' in values:
            row.update(refresh_attempt=values['attempt'],
                       refresh_until=plugins.utcnow() + timedelta(seconds=values['lease_seconds']))
            return
        if 'AND refresh_attempt=:attempt' in sql:
            if not row or row['connection_version'] != values['version'] or row['refresh_attempt'] != values['attempt']:
                return
            row['refresh_attempt'] = None
            if 'credentials' not in values:
                return
            row['refresh_until'] = None
        if 'oauth_verifier=:verifier' in sql:
            row.update(oauth_state_hash=values['state'], oauth_verifier=values['verifier'],
                       oauth_expires_at=values['expires'])
        elif 'oauth_state_hash=:attempt' in sql:
            row.update(oauth_state_hash=values['attempt'], oauth_verifier=None, oauth_expires_at=None)
        else:
            row.update(credentials=values['credentials'], key_id=values['key_id'], expires_at=values['expires'])
            if 'connection_version=:version' in sql:
                row.update(connection_version=values['version'], oauth_state_hash=None,
                           refresh_attempt=None, refresh_until=None)


class AgentPluginTests(IsolatedAsyncioTestCase):
    def setUp(self):
        key = base64.b64encode(bytes(range(32))).decode()
        self.enterContext(patch.multiple(plugins.settings, AGENT_PLUGIN_ACTIVE_KEY='v1',
            AGENT_PLUGIN_KEYS_JSON=json.dumps({'v1': key}), AGENT_GITHUB_CLIENT_ID='app',
            AGENT_GITHUB_CLIENT_SECRET='secret', AGENT_GITHUB_CALLBACK_URL='https://example.test/ai-plugins/callback',
            AGENT_GITHUB_MCP_URL='https://mcp.example.test/mcp'))
        self.database = Connections()
        self.invoke = AsyncMock(return_value=[{'number': 17, 'title': 'Reduce SQL writes',
            'html_url': 'https://github.com/example/project/pull/17', 'merged_at': '2026-12-04T12:00:00Z'}])
        self.service = plugins.PluginService(self.database, self.invoke)

    def connect(self, uid, token, *, expired=False):
        version = f'connection-{uid}'
        kid, encrypted = plugins.seal(uid, version, {'access_token': token, 'refresh_token': token + '-refresh'})
        self.database.rows[uid] = {'enabled': True, 'credentials': encrypted, 'key_id': kid,
            'connection_version': version,
            'expires_at': plugins.utcnow() - timedelta(seconds=1) if expired else None,
            'oauth_state_hash': None, 'oauth_verifier': None, 'oauth_expires_at': None,
            'refresh_attempt': None, 'refresh_until': None}

    async def test_hidden_without_grant_and_each_account_uses_only_its_token(self):
        self.connect(1, 'account-a')
        self.assertEqual({}, await self.service.model_catalog(2, []))
        self.assertEqual('tool_error', (await self.service.execute(context(2)))['status'])
        self.invoke.assert_not_awaited()
        self.connect(2, 'account-b')
        first, second = await asyncio.gather(self.service.execute(context(1)), self.service.execute(context(2)))
        self.assertEqual({'account-a', 'account-b'}, {call.args[2] for call in self.invoke.await_args_list})
        self.assertEqual('succeeded', second['status'])
        self.assertEqual('https://github.com/example/project/pull/17', first['citations'][0]['url'])
        with self.assertRaises(InvalidTag):
            plugins.unseal(2, self.database.rows[1])

    async def test_revocation_before_and_during_dispatch(self):
        self.connect(1, 'account-a')
        self.database.rows[1]['enabled'] = False
        self.assertEqual('tool_error', (await self.service.execute(context()))['status'])
        self.invoke.assert_not_awaited()
        self.database.rows[1]['enabled'] = True

        async def revoke(*_):
            await self.service.disconnect(1)
            return self.invoke.return_value

        self.invoke.side_effect = revoke
        result = await self.service.execute(context())
        self.assertEqual('tool_error', result['status'])
        self.assertEqual([], result['citations'])

    async def test_timeout_and_invalid_arguments_leave_agent_usable(self):
        self.connect(1, 'account-a')
        result = await self.service.execute(context(arguments={'owner': 'example', 'repo': '../repo'}))
        self.assertEqual('tool_error', result['status'])
        self.invoke.assert_not_awaited()
        self.invoke.side_effect = ExceptionGroup('redacted-body', [TimeoutError('redacted-token')])
        with self.assertLogs(plugins.log, 'WARNING') as recorded:
            self.assertEqual('tool_error', (await self.service.execute(context()))['status'])
        self.assertIn('operation=list_pull_requests error=TimeoutError', recorded.output[0])
        self.assertNotIn('redacted-', recorded.output[0])
        self.invoke.side_effect = None
        self.assertEqual('succeeded', (await self.service.execute(context()))['status'])

    async def test_disconnect_preserves_enablement_and_rejects_oauth_completion(self):
        self.connect(1, 'account-a')
        url = await self.service.begin(1)
        state = parse_qs(urlsplit(url).query)['state'][0]

        async def interrupted_exchange(_):
            await self.service.disconnect(1)
            return {'access_token': 'must-not-be-saved'}, None

        with patch.object(plugins, 'exchange_token', interrupted_exchange):
            with self.assertRaises(HTTPException):
                await self.service.finish(1, state, 'one-time-code')
        row = self.database.rows[1]
        self.assertTrue(row['enabled'])
        self.assertTrue(all(row[field] is None for field in (
            'credentials', 'key_id', 'connection_version', 'expires_at',
            'oauth_state_hash', 'oauth_verifier', 'oauth_expires_at')))
        self.assertIn('state=', await self.service.begin(1))

    async def test_oauth_logs_status_without_exchange_input_or_response(self):
        def client_factory(**kwargs):
            return httpx.AsyncClient(**kwargs, transport=httpx.MockTransport(
                lambda _: httpx.Response(401, json={'message': 'private-response'})))

        with patch.object(plugins, 'mcp_http_client', client_factory), self.assertLogs(plugins.log, 'WARNING') as logs:
            with self.assertRaises(HTTPException) as failure:
                await plugins.exchange_token({'grant_type': 'refresh_token', 'refresh_token': 'private-credential'})
        self.assertEqual(502, failure.exception.status_code)
        self.assertIn('operation=refresh_token error=HTTPStatusError http_status=401', logs.output[0])
        self.assertNotIn('private-', logs.output[0])

    async def test_simultaneous_calls_share_one_refresh_without_holding_a_db_connection(self):
        self.connect(1, 'account-a', expired=True)
        other_instance = plugins.PluginService(self.database, self.invoke)
        started, release = asyncio.Event(), asyncio.Event()

        async def exchange(grant):
            self.assertFalse(self.database.lock.locked())
            self.assertEqual('account-a-refresh', grant['refresh_token'])
            started.set()
            await release.wait()
            return {'access_token': 'new-a', 'refresh_token': 'rotated-a'}, None

        with patch.object(plugins, 'exchange_token', AsyncMock(side_effect=exchange)) as remote:
            first = asyncio.create_task(self.service.token(1))
            await asyncio.wait_for(started.wait(), 1)
            follower = asyncio.create_task(other_instance.token(1))
            await asyncio.sleep(0)
            self.assertFalse(follower.done())
            release.set()
            self.assertEqual([('new-a', 'connection-1')] * 2, await asyncio.wait_for(
                asyncio.gather(first, follower), 2))
            remote.assert_awaited_once()
        self.assertEqual('rotated-a', plugins.unseal(1, self.database.rows[1])['refresh_token'])
        self.assertIsNone(self.database.rows[1]['refresh_until'])

    async def test_disable_and_disconnect_finish_while_refresh_is_waiting_for_github(self):
        for action in ('disable', 'disconnect'):
            with self.subTest(action=action):
                self.connect(1, 'account-a', expired=True)
                started, release = asyncio.Event(), asyncio.Event()

                async def exchange(_):
                    started.set()
                    await release.wait()
                    return {'access_token': 'new-a', 'refresh_token': 'rotated-a'}, None

                with patch.object(plugins, 'exchange_token', exchange):
                    renewing = asyncio.create_task(self.service.token(1))
                    await asyncio.wait_for(started.wait(), 1)
                    update = self.service.enabled(1, False) if action == 'disable' else self.service.disconnect(1)
                    await asyncio.wait_for(update, 1)
                    self.assertFalse(self.database.lock.locked())
                    release.set()
                    with self.assertRaises(HTTPException):
                        await renewing
                if action == 'disable':
                    self.assertEqual('rotated-a', plugins.unseal(1, self.database.rows[1])['refresh_token'])
                else:
                    self.assertIsNone(self.database.rows[1]['credentials'])

    async def test_cancelled_caller_keeps_the_shared_rotation_alive(self):
        self.connect(1, 'account-a', expired=True)
        started, release = asyncio.Event(), asyncio.Event()

        async def exchange(_):
            started.set()
            await release.wait()
            return {'access_token': 'new-a', 'refresh_token': 'rotated-a'}, None

        with patch.object(plugins, 'exchange_token', AsyncMock(side_effect=exchange)) as remote:
            caller = asyncio.create_task(self.service.token(1))
            await asyncio.wait_for(started.wait(), 1)
            caller.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await caller
            release.set()
            self.assertEqual(('new-a', 'connection-1'), await asyncio.wait_for(self.service.token(1), 2))
            remote.assert_awaited_once()

    async def test_failed_refresh_cools_down_and_only_a_current_lease_can_commit(self):
        self.connect(1, 'account-a', expired=True)
        with patch.object(plugins, 'exchange_token', AsyncMock(
                side_effect=HTTPException(502, 'unavailable'))) as remote:
            with self.assertRaises(HTTPException):
                await self.service.token(1)
            with self.assertRaises(HTTPException) as failure:
                await self.service.token(1)
            self.assertEqual(503, failure.exception.status_code)
            remote.assert_awaited_once()

        self.database.rows[1]['refresh_until'] = plugins.utcnow() - timedelta(seconds=1)
        started, release = asyncio.Event(), asyncio.Event()

        async def suspended_exchange(_):
            started.set()
            await release.wait()
            return {'access_token': 'expired-owner', 'refresh_token': 'expired-refresh'}, None

        with patch.object(plugins, 'exchange_token', suspended_exchange):
            old = asyncio.create_task(self.service.token(1))
            await asyncio.wait_for(started.wait(), 1)
            self.database.rows[1]['refresh_until'] = plugins.utcnow() - timedelta(seconds=1)
            with patch.object(plugins, 'exchange_token', AsyncMock(
                    return_value=({'access_token': 'current-owner', 'refresh_token': 'current-refresh'}, None))):
                self.assertEqual(('current-owner', 'connection-1'), await self.service.token(1))
            release.set()
            with self.assertRaises(HTTPException):
                await old
        self.assertEqual(('current-owner', 'connection-1'), await self.service.token(1))

    async def test_gzip_is_bounded_before_httpx_reads_the_body(self):
        class Chunks(httpx.AsyncByteStream):
            def __init__(self, *parts):
                self.parts = parts

            async def __aiter__(self):
                for part in self.parts:
                    yield part

        async def read(encoding, *parts):
            transport = httpx.MockTransport(lambda _: httpx.Response(200, stream=Chunks(*parts), headers={
                'Content-Encoding': encoding, 'Content-Length': str(sum(map(len, parts))),
            }))
            async with httpx.AsyncClient(transport=transport, event_hooks={'response': [plugins.bound_response]}) as client:
                return (await client.get('https://plugin.test')).content

        compressed = gzip.compress(b'plugin output')
        self.assertEqual(b'plugin output', await read('gzip', compressed[:8], compressed[8:]))
        self.assertEqual(b'firstsecond', await read('gzip', gzip.compress(b'first') + gzip.compress(b'second')))
        compressed_overflow = gzip.compress(b'a' * 1000)
        with patch.object(plugins, 'MAX_RESPONSE_BYTES', 64):
            with self.assertRaises(plugins.PluginResponseTooLarge):
                await read('gzip', compressed_overflow)
            with self.assertRaises(plugins.PluginResponseTooLarge):
                await read('identity', bytes(65))
        with self.assertRaises(plugins.PluginResponseEncodingError):
            await read('gzip', compressed[:-5])
        with self.assertRaises(plugins.PluginResponseEncodingError):
            await read('br', compressed)

    async def test_main_discovers_the_plugin_then_calls_it_with_source_links(self):
        self.connect(1, 'account-a')
        catalog = await self.service.model_catalog(1, [])
        state = {**create_initial_state(1, 'Read recent PRs from example/project', []),
                 **catalog, 'main_round': 1}
        prompt = json.loads(main_agent.decision_context(state))
        self.assertEqual([plugins.PLUGIN_DIRECTORY], prompt['available_plugins'])
        self.assertNotIn('available_plugin_tools', prompt)
        self.assertEqual('tool_error', (await self.service.execute(context(discovered=False)))['status'])
        self.invoke.assert_not_awaited()
        discovery = main_agent.PluginDiscoveryDecision(action='call_tool',
            tool_call={'name': 'discover_plugin_tools', 'task_id': 'load_github', 'args': {'plugin_id': 'github'}})
        main_agent.preflight_action(state, discovery, 1)
        plan = main_agent.compile_action_plan(discovery, 1)
        planned = {**state, 'main_action': 'call_tool', 'plan': plan.model_dump()}
        spec = MainToolSpec('plugin_read', '载入插件工具说明', self.service.discover)
        with patch.dict(MAIN_TOOLS, {'discover_plugin_tools': spec}):
            discovered = await action_runtime.execute_tool_node(planned)
        grants = plugins.discovery_grants(discovered['task_results'])
        self.invoke.assert_not_awaited()
        expanded = await self.service.model_catalog(1, grants)
        state = {**create_initial_state(1, 'Read recent PRs from example/project', []),
                 **expanded, 'task_results': discovered['task_results'], 'main_round': 2}
        prompt = json.loads(main_agent.decision_context(state))
        self.assertNotIn('available_plugins', prompt)
        self.assertEqual({}, prompt['successful_tasks'])
        self.assertEqual(set(plugins.TOOLS),
                         {entry['tool_name'] for entry in prompt['available_plugin_tools'][0]['tools']})
        self.assertNotIn('connection-1', json.dumps(prompt))
        args = context()['current_task']['tool_args']
        decision = main_agent.PluginMainDecision(action='call_tool',
            tool_call={'name': 'call_plugin_tool', 'task_id': 'github_pr', 'args': args})
        main_agent.preflight_action(state, decision, 2)
        plan = main_agent.compile_action_plan(decision, 2)
        planned = {**state, 'main_action': 'call_tool', 'plan': plan.model_dump()}
        spec = MainToolSpec('plugin_read', '读取已授权插件资料', self.service.execute)
        with patch.dict(MAIN_TOOLS, {'call_plugin_tool': spec}):
            update = await action_runtime.execute_tool_node(planned)
        result = update['task_results']['github_pr']
        self.assertEqual('succeeded', result['status'])
        self.assertEqual('1', result['plugin_version'])
        citations, _ = main_agent.answer_evidence(update, ['github_pr'])
        self.assertEqual(result['citations'], citations)

    async def test_discovery_is_limited_to_current_connection_and_current_run(self):
        self.connect(1, 'account-a')
        self.connect(2, 'account-b')
        result = await self.service.discover({'user_id': 1, 'current_task': {'tool_args': {'plugin_id': 'github'}}})
        result['tool_name'] = 'discover_plugin_tools'
        grants = plugins.discovery_grants({'load': result})
        self.assertIn('available_plugins', await self.service.model_catalog(2, grants))
        self.assertEqual([], plugins.discovery_grants({'load': {**result, 'previous_run_id': 'prior'}}))
        self.database.rows[1]['enabled'] = False
        self.assertEqual({}, await self.service.model_catalog(1, grants))
        self.database.rows[1]['enabled'] = True
        self.database.rows[1]['connection_version'] = 'reconnected'
        self.assertIn('available_plugins', await self.service.model_catalog(1, grants))
        self.assertEqual('tool_error', (await self.service.execute(context()))['status'])
        self.invoke.assert_not_awaited()

    async def test_oauth_state_checks_owner_and_prevents_replaying_code(self):
        self.connect(1, 'account-a')
        self.connect(2, 'account-b')
        url = await self.service.begin(1)
        query = parse_qs(urlsplit(url).query)
        state = query['state'][0]
        verifier = self.database.rows[1]['oauth_verifier']
        self.assertEqual('S256', query['code_challenge_method'][0])
        with patch.object(plugins, 'exchange_token', AsyncMock(return_value=({'access_token': 'new'}, None))) as exchange:
            with self.assertRaises(HTTPException):
                await self.service.finish(2, state, 'test-code')
            exchange.assert_not_awaited()
            await self.service.finish(1, state, 'test-code')
            self.assertEqual(verifier, exchange.await_args.args[0]['code_verifier'])
            self.assertEqual('new', (await self.service.token(1))[0])
            with self.assertRaises(HTTPException):
                await self.service.finish(1, state, 'test-code')
            exchange.assert_awaited_once()

    async def test_http_mcp_protocol_passes_credential_and_closes_session(self):
        requests = []

        async def server(request):
            self.assertEqual('Bearer account-a', request.headers['Authorization'])
            if request.method == 'GET':
                return httpx.Response(405)
            if request.method == 'DELETE':
                return httpx.Response(204)
            body = json.loads(request.content)
            requests.append(body['method'])
            if body['method'] == 'initialize':
                result = {'protocolVersion': body['params']['protocolVersion'],
                          'capabilities': {'tools': {}}, 'serverInfo': {'name': 'fixture', 'version': '1'}}
            elif body['method'] == 'tools/call':
                self.assertEqual({'name': 'list_pull_requests', 'arguments': {'owner': 'example'}}, body['params'])
                result = {'content': [{'type': 'text', 'text': json.dumps(self.invoke.return_value)}]}
            else:
                return httpx.Response(202)
            return httpx.Response(200, json={'jsonrpc': '2.0', 'id': body['id'], 'result': result},
                                  headers={'Mcp-Session-Id': 'isolated-fixture'})

        def client_factory(**kwargs):
            return httpx.AsyncClient(**kwargs, transport=httpx.MockTransport(server))

        with patch.object(plugins, 'mcp_http_client', client_factory):
            result = await plugins.mcp_call('list_pull_requests', {'owner': 'example'}, 'account-a')
        self.assertEqual(self.invoke.return_value, result)
        self.assertEqual(['initialize', 'notifications/initialized', 'tools/call'], requests)

    def test_static_and_gemini_provider_contracts_and_grounded_evidence(self):
        unavailable = main_agent.MainDecision.model_json_schema()
        discovery = main_agent.PluginDiscoveryDecision.model_json_schema()
        available = main_agent.PluginMainDecision.model_json_schema()
        self.assertNotIn('discover_plugin_tools', json.dumps(unavailable))
        self.assertNotIn('call_plugin_tool', json.dumps(unavailable))
        self.assertIn('discover_plugin_tools', json.dumps(discovery))
        self.assertNotIn('call_plugin_tool', json.dumps(discovery))
        discovery_wire = gemini_decision_schema(main_agent.PluginDiscoveryDecision, excluded_tools={'browser_open'})
        self.assertIn('discover_plugin_tools', json.dumps(discovery_wire))
        self.assertNotIn('call_plugin_tool', json.dumps(discovery_wire))
        self.assertIn('call_plugin_tool', json.dumps(available))
        self.assertIn('call_plugin_tool', json.dumps(
            gemini_decision_schema(main_agent.PluginMainDecision, excluded_tools={'browser_open'})))
        evidence = plugins.normalize_result('github_pr', 'list_pull_requests',
            {'owner': 'example', 'repo': 'project'}, self.invoke.return_value)
        result = staged_runtime.task_result({**context(), 'private_context': True}, {
            'worker_results': [{'status': 'succeeded', 'result': evidence['result']}],
            'citations': evidence['citations']})
        self.assertTrue(result['private_context'])
        self.assertEqual(evidence['citations'], result['citations'])
        self.assertFalse(staged_runtime.invalid_references('已合并 [github_pr:1]', result['citations']))
