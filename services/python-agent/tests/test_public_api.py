"""Browser contract and gateway trust boundary; no network, models or database."""
import asyncio
import time
import unittest
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from starlette.responses import StreamingResponse

from app import public_api
from app.security import gateway, delegation
from app.security.stream_sessions import StreamSessions, guarded_frames

BIG = 9007199254740993
RUN = 'b914ff83-cc73-4a1a-90f1-5908c8265326'


class PublicApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def setUp(self):
        self.application = SimpleNamespace(ChatRequest=SimpleNamespace, ResumeRequest=SimpleNamespace)
        self.app = FastAPI()
        public_api.install(self.app, self.application)
        self.client = TestClient(self.app, raise_server_exceptions=False)
        key = patch.object(gateway, 'public_key', return_value=self.key.public_key())
        key.start(); self.addCleanup(key.stop)

    def token(self, target_path, target_method='GET', **changes):
        now = int(time.time())
        claims = dict(iss='easyjob-gateway', aud='easyjob-agent', sub='7', sid='a'*64,
                      ver=2, kind='user', token_use='gateway', iat=now, nbf=now-1,
                      exp=now+15, jti='test', method=target_method, path=target_path, trace='trace-12345678')
        claims.update(changes)
        return jwt.encode(claims, self.key, algorithm='RS256')

    def call(self, method, path, *, changes=None, **kwargs):
        return self.client.request(method, path, headers={'X-Easyjob-Identity': self.token(path.split('?')[0], method, **(changes or {}))}, **kwargs)

    def test_qq_mail_reports_invalid_fields_without_returning_credentials(self):
        path = '/api/agent/plugins/qq_mail/connection'
        with patch.object(public_api, 'builtin_acquired', AsyncMock(return_value=True)), \
                patch.object(public_api.qq_mail, 'connect', AsyncMock()) as connect, \
                patch.object(public_api, 'user_plugin_catalog', AsyncMock(return_value=[])):
            invalid = self.call('PUT', path, json={'email': 'test@qq.com', 'code': 'fake1234'})
            self.assertEqual(422, invalid.status_code)
            self.assertIn('16 位授权码', invalid.json()['message'])
            self.assertNotIn('fake1234', invalid.text)
            invalid_address = self.call('PUT', path, json={'email': 'test@example.com', 'code': 'abcdefghijklmnop'})
            self.assertEqual(422, invalid_address.status_code)
            self.assertIn('完整的 QQ 邮箱地址', invalid_address.json()['message'])
            connect.assert_not_awaited()
            valid = self.call('PUT', path, json={'email': 'test@QQ.COM', 'code': 'abcdefghijklmnop'})
            self.assertEqual(200, valid.status_code)
            connect.assert_awaited_once()

    def test_stream_replay_accepts_legacy_and_redis_cursors(self):
        async def replay(*args):
            return StreamingResponse(iter(['data:[DONE]\n\n']), media_type='text/event-stream')

        self.application.replay_events = AsyncMock(side_effect=replay)
        path = f'/api/agent/runs/{RUN}/events'
        with patch.object(public_api, 'stream', side_effect=lambda response, request: response):
            for cursor in ('0', '314', f'r:{"a" * 32}:2'):
                response = self.call('GET', path, params={'after': cursor})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(self.application.replay_events.call_args.args[1], cursor)
            invalid = self.call('GET', path, params={'after': 'r:invalid:2'})
            self.assertEqual(invalid.status_code, 422)
            self.assertEqual(self.application.replay_events.await_count, 3)

    def test_model_catalog_requires_identity_and_exposes_only_available_choices(self):
        path = '/api/agent/models'
        self.assertEqual(self.client.get(path).status_code, 401)
        with (patch.object(public_api.settings, 'LLM_PROVIDER', 'gemini'),
              patch.object(public_api.settings, 'AGENT_WEB_SEARCH_ENABLED', True),
              patch.object(public_api.capability_switches, 'sync', AsyncMock()),
              patch.object(public_api.capability_switches, 'is_enabled', return_value=True),
              patch.object(public_api, 'available_chat_models', return_value={'deepseek': 'DeepSeek'})):
            response = self.call('GET', path)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['data'], {
            'defaultProvider': 'deepseek',
            'webSearchAvailable': True,
            'models': [
                {'provider': 'deepseek', 'label': 'DeepSeek', 'thinkingLevels': [], 'defaultThinkingLevel': None},
            ],
        })
        with (patch.object(public_api.settings, 'LLM_PROVIDER', 'gemini'),
              patch.object(public_api.settings, 'GEMINI_THINKING_LEVEL', 'medium'),
              patch.object(public_api.settings, 'AGENT_WEB_SEARCH_ENABLED', True),
              patch.object(public_api.capability_switches, 'sync', AsyncMock()),
              patch.object(public_api.capability_switches, 'is_enabled', return_value=False),
              patch.object(public_api, 'available_chat_models', return_value={
                  'deepseek': 'DeepSeek', 'gemini': 'Gemini 4 Hydrogen', 'gemini-neon': 'Gemini 4 Neon'})):
            gemini_response = self.call('GET', path)
        self.assertEqual(gemini_response.status_code, 200)
        self.assertEqual(gemini_response.json()['data'], {
            'defaultProvider': 'gemini',
            'webSearchAvailable': False,
            'models': [
                {'provider': 'deepseek', 'label': 'DeepSeek', 'thinkingLevels': [], 'defaultThinkingLevel': None},
                {'provider': 'gemini', 'label': 'Gemini 4 Hydrogen',
                 'thinkingLevels': ['low', 'medium', 'high', 'xhigh'], 'defaultThinkingLevel': 'medium'},
                {'provider': 'gemini-neon', 'label': 'Gemini 4 Neon',
                 'thinkingLevels': ['low', 'medium', 'high', 'xhigh'], 'defaultThinkingLevel': 'low'},
            ],
        })

    def test_admin_capability_switches_and_chat_allow_web(self):
        self.application.chat = AsyncMock(return_value={})
        with patch.object(public_api.mcp_directory, 'require_admin', AsyncMock()) as require_admin, \
                patch.object(public_api.capability_switches, 'sync', AsyncMock()), \
                patch.object(public_api.capability_switches, 'list_items', return_value=[
                    {'key': 'web_search', 'label': '联网搜索', 'enabled': True, 'effectiveEnabled': True},
                ]), \
                patch.object(public_api.capability_switches, 'set_enabled', AsyncMock(return_value={
                    'key': 'web_search', 'label': '联网搜索', 'enabled': False, 'effectiveEnabled': False,
                })) as set_enabled:
            listed = self.call('GET', '/api/agent/admin/capabilities')
            self.assertEqual(listed.status_code, 200)
            self.assertEqual(listed.json()['data'][0]['key'], 'web_search')
            updated = self.call('PUT', '/api/agent/admin/capabilities/web_search', json={'enabled': False})
            self.assertEqual(updated.status_code, 200)
            self.assertFalse(updated.json()['data']['enabled'])
            set_enabled.assert_awaited_once_with('web_search', False)
            self.assertEqual(require_admin.await_count, 2)

        response = self.call('POST', '/api/agent/chat', json={'message': '你好', 'allowWeb': False})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.application.chat.call_args.args[0].allow_web)

    def test_context_usage_endpoints_pass_authenticated_owner(self):
        from app.services.context_usage import context_usage
        self.application.context_usage_status = AsyncMock(return_value=context_usage({'total_tokens': 1024}))
        for path, cid in (('/api/agent/context-usage', None),
                          ('/api/agent/conversations/101/context-usage', 101)):
            response = self.call('GET', path)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()['data']['usedTokens'], 1024)
            args = self.application.context_usage_status.call_args.args
            self.assertEqual((args[0], args[1].user_id), (cid, 7))
            self.assertEqual(self.client.get(path).status_code, 401)
        self.application.context_usage_status.side_effect = HTTPException(404, '会话不存在或无权访问')
        self.assertEqual(self.call('GET', '/api/agent/conversations/102/context-usage').status_code, 404)

    def test_signed_identity_is_required_and_external_token_or_headers_do_not_work(self):
        path = '/api/agent/run-overview'
        for headers in ({}, {'X-User-Id':'7'}, {'X-Agent-Key':'secret','X-Agent-User':'7'},
                        {'Authorization':'Bearer '+self.token(path)}):
            self.assertEqual(self.client.get(path, headers=headers).status_code, 401)
        self.assertEqual(self.client.get(path, headers=[('X-Easyjob-Identity', self.token(path))]*2).status_code, 401)

    def test_browser_probe_and_chat_require_live_proof(self):
        from app.services.browser_control import BrowserControl
        broker = BrowserControl()
        self.application.chat = AsyncMock(return_value={})
        with patch.object(public_api, 'browser', broker), patch.object(public_api.settings, 'BROWSER_EXTENSION_ID', ''):
            path = '/api/agent/browser'
            self.assertEqual(self.call('POST', path, json={}).status_code, 404)
            self.assertNotIn('presenceTicket', self.call('GET', path).json()['data'])
            probe = self.call('GET', path + '?probe=true')
            self.assertEqual(probe.headers['cache-control'], 'no-store')
            ticket = probe.json()['data']['presenceTicket']
            identity = broker.presence_tickets[ticket][1]
            proof = 'p' * 43
            broker.presences[proof] = (identity, asyncio.Event())
            for value, expected in [(None, False), (ticket, False), (proof, True)]:
                response = self.call('POST', '/api/agent/chat', json={
                    'message': '打开网页', 'browserOnDemand': True, 'browserPresenceId': value})
                self.assertEqual(response.status_code, 200)
                data = self.application.chat.call_args.args[0]
                self.assertEqual(data.browser_on_demand, expected)
                self.assertFalse(hasattr(data, 'browser_presence_id'))

    def test_browser_routes_use_verified_owner_and_session(self):
        from app.config import settings
        from app.services.browser_control import BrowserControl
        path = '/api/agent/browser'
        self.application.get_conversation = AsyncMock(return_value={'data': {'conversationId': BIG}})
        with (patch.object(settings, 'BROWSER_EXTENSION_ID', 'a' * 32),
              patch.object(public_api, 'browser', BrowserControl())):
            self.assertEqual(self.client.post(path, json={}).status_code, 401)
            response = self.call('POST', path, json={'conversationId': str(BIG)})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(self.application.get_conversation.call_args.args[:2], (BIG, 7))
            grant = response.json()['data']
            status = self.call('GET', path).json()['data']
            self.assertEqual(status['state'], 'pending')
            self.assertNotIn('ticket', status)
            self.assertEqual(self.call('GET', path, changes={'ver': 3}).json()['data']['state'], 'disconnected')
            self.assertEqual(self.call('DELETE', path + '?sessionId=' + grant['sessionId']).status_code, 200)
            self.assertEqual(self.call('GET', path).json()['data']['state'], 'disconnected')

    def test_wrong_issuer_audience_method_path_lifetime_and_session_rejected(self):
        path = '/api/agent/run-overview'
        for changes in ({'iss':'easyjob-blog'}, {'aud':'easyjob-blog'}, {'method':'POST'},
                        {'path':'/api/agent/memory'}, {'token_use':'delegation'}, {'kind':'anonymous'},
                        {'exp':int(time.time())-20}, {'exp':int(time.time())+120},
                        {'sub':'0'}, {'sid':'bad'}, {'ver':True}, {'iat':int(time.time())+60}):
            with self.subTest(changes=changes):
                self.assertEqual(self.call('GET', path, changes=changes).status_code, 401)

    def test_replaced_signature_rejected(self):
        other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        with patch.object(gateway, 'public_key', return_value=other.public_key()):
            self.assertEqual(self.call('GET', '/api/agent/run-overview').status_code, 401)

    def test_chat_uses_authenticated_user_and_camel_case_body(self):
        async def chat(request, principal):
            self.assertEqual((request.user_id, principal.user_id), (7,7))
            self.assertEqual(request.conversation_id, BIG)
            self.assertEqual(request.model_provider, 'gemini')
            self.assertEqual(request.thinking_level, 'high')
            self.assertEqual(delegation.current_identity.get()['sid'], 'a'*64)
            return {'conversationId': BIG, 'reply': '中文', 'runId': RUN}
        self.application.chat = AsyncMock(side_effect=chat)
        response = self.call('POST', '/api/agent/chat', json={
            'conversationId': str(BIG), 'message': '你好', 'mode': 'agent',
            'modelProvider': 'gemini', 'thinkingLevel': 'high',
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['data']['conversationId'], str(BIG))
        self.assertEqual(response.json()['code'], 200)
        self.assertIsNone(delegation.current_identity.get())
        bad = self.call('POST', '/api/agent/chat', json={'message': '你好', 'thinkingLevel': 'minimal'})
        self.assertEqual(bad.status_code, 422)

    def test_user_identity_cannot_be_supplied_in_chat_body(self):
        self.application.chat = AsyncMock()
        for name in ('userId', 'user_id'):
            result = self.call('POST', '/api/agent/chat', json={'message':'hello',name:8})
            self.assertEqual(result.status_code, 422)
            self.assertNotIn('hello', result.text)
        self.application.chat.assert_not_awaited()

    def test_location_is_taken_only_from_the_signed_gateway_assertion(self):
        path = '/api/agent/chat'
        city = '中国 / 浙江省 / 杭州市'
        self.application.chat = AsyncMock(return_value={'reply': 'ok'})
        body = {'message': '我这里天气如何'}
        response = self.call('POST', path, changes={'approximate_location': city}, json=body)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.application.chat.await_args.args[0].approximate_location, city)

        response = self.client.post(path, json=body, headers={
            'X-Easyjob-Identity': self.token(path, 'POST'),
            'X-Easyjob-Client-IP': '1.2.3.4', 'X-Forwarded-For': '1.2.3.4',
        })
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(self.application.chat.await_args.args[0].approximate_location)

        response = self.call('POST', path, json={**body, 'approximateLocation': city})
        self.assertEqual(response.status_code, 422)

    def test_resume_preserves_approval_hash_and_request_identity(self):
        self.application.chat_resume = AsyncMock(return_value={'reply':'ok'})
        reply = self.call('POST','/api/agent/chat/resume',json={'conversationId':str(BIG),'action':'approve','runId':RUN,'draftHash':'c'*64})
        self.assertEqual(reply.status_code, 200)
        body, user = self.application.chat_resume.call_args.args
        self.assertEqual((body.draft_hash,body.user_id,user.user_id), ('c'*64,7,7))

    def test_tool_approval_accepts_only_a_decision_for_the_pending_id(self):
        self.application.chat_resume = AsyncMock(return_value={'reply': 'ok'})
        path = '/api/agent/chat/resume'
        body = {'conversationId': str(BIG), 'runId': RUN, 'approvalId': 'f'*64, 'action': 'approve'}
        reply = self.call('POST', path, json=body)
        self.assertEqual(200, reply.status_code)
        self.assertEqual('f'*64, self.application.chat_resume.call_args.args[0].approval_id)
        self.assertEqual(422, self.call('POST', path, json={**body, 'draftHash': 'c'*64}).status_code)
        self.assertEqual(422, self.call('POST', path, json={**body, 'action': 'rewrite'}).status_code)
        self.application.chat_resume.assert_awaited_once()

    def test_batch_approval_only_forwards_item_decisions(self):
        self.application.chat_resume = AsyncMock(return_value={'reply': 'ok'})
        path = '/api/agent/chat/resume'
        decisions = {'a'*64: 'approve', 'b'*64: 'reject'}
        body = {'conversationId': str(BIG), 'runId': RUN, 'approvalId': 'f'*64, 'action': 'decide',
                'decisions': decisions}
        self.assertEqual(200, self.call('POST', path, json=body).status_code)
        self.assertEqual(decisions, self.application.chat_resume.call_args.args[0].decisions)
        for changes in ({'action': 'approve'}, {'decisions': {}}, {'decisions': {'a'*64: 'yes'}},
                        {'arguments': {'title': 'changed'}}, {'approvalId': None, 'draftHash': 'b'*64}):
            self.assertEqual(422, self.call('POST', path, json=body | changes).status_code)
        self.application.chat_resume.assert_awaited_once()

    def test_metadata_filters_private_fields_and_preserves_large_ids(self):
        row = {'conversationId':BIG,'userId':7,'title':'标题','summary':'private summary','contextHash':'private'}
        self.application.list_conversations = AsyncMock(return_value={'data':[row]})
        self.application.get_conversation = AsyncMock(return_value={'data':row})
        for path in ('/api/agent/conversations','/api/agent/conversations/42'):
            response = self.call('GET',path)
            self.assertEqual(response.status_code,200)
            self.assertNotIn('private',response.text)
            self.assertIn('"'+str(BIG)+'"',response.text)

    def test_pagination_parameters_reach_application_without_precision_loss(self):
        self.application.get_messages = AsyncMock(return_value={'data':{'items':[],'beforeCursor':str(BIG)}})
        response = self.call('GET',f'/api/agent/conversations/42/messages?limit=30&before={BIG}')
        self.assertEqual(response.status_code,200)
        args=self.application.get_messages.call_args.args
        self.assertEqual((args[0],args[1],args[3],args[4]),(42,7,30,BIG))
        self.assertEqual(response.json()['data']['beforeCursor'], str(BIG))

    def test_business_error_and_validation_use_existing_envelope(self):
        self.application.cancel_chat=AsyncMock(side_effect=HTTPException(409,'运行状态已改变'))
        response=self.call('POST','/api/agent/chat/42/cancel')
        self.assertEqual((response.status_code,response.json()['code']), (409,409))
        self.assertEqual(self.call('GET','/api/agent/runs/not-a-uuid').status_code,422)
        self.application.cancel_chat.side_effect=RuntimeError('secret diagnostic')
        response=self.call('POST','/api/agent/chat/42/cancel')
        self.assertEqual(response.status_code,503)
        self.assertNotIn('secret',response.text)

    def test_internal_endpoints_cannot_be_selected_by_browser(self):
        for path in ('/api/agent/internal/metrics','/api/agent/ServiceQuery','/api/agent/mcp/reload','/api/agent/health'):
            self.assertEqual(self.call('GET',path).status_code,404)

    def test_feature_operations_are_fixed_and_owner_scoped(self):
        with patch('app.services.service_queries.query',new_callable=AsyncMock,return_value=True) as query:
            response=self.call('POST',f'/api/agent/runs/{RUN}/delivery-metrics',json={'firstAnswerMs':123})
            self.assertEqual(response.status_code,200)
            q,uid=query.call_args.args
            self.assertEqual((q.kind,q.name,uid),('delivery_metrics',RUN,7))
            self.assertEqual(self.call('POST',f'/api/agent/runs/{RUN}/delivery-metrics',json={'firstAnswerMs':True}).status_code,422)
            query.reset_mock()
            for path, body in ((f'/api/agent/runs/{RUN}/delivery-metrics', {'firstAnswerMs': -1}),
                               (f'/api/agent/runs/{RUN}/delivery-metrics', {'firstAnswerMs': None}),
                               ('/api/agent/runs/bad/delivery-metrics', {'firstAnswerMs': 1})):
                self.assertEqual(self.call('POST', path, json=body).status_code, 422)
            query.assert_not_awaited()

    def test_memory_identity_and_validation_stay_at_the_public_python_boundary(self):
        self.application.memory_overview = AsyncMock(return_value={'memories': []})
        self.application.remove_memory_record = AsyncMock(return_value=True)
        self.assertEqual(self.call('GET', '/api/agent/memory?user_id=8').status_code, 200)
        self.assertEqual(self.application.memory_overview.call_args.args[-1].user_id, 7)
        self.application.memory_overview.reset_mock()
        for path in ('/api/agent/memory?limit=1000', '/api/agent/memory?kind=unknown',
                     '/api/agent/memory?before=0'):
            self.assertEqual(self.call('GET', path).status_code, 422)
        self.assertEqual(self.call('DELETE', '/api/agent/memory/records/19?version=invalid').status_code, 422)
        self.application.memory_overview.assert_not_awaited()
        self.application.remove_memory_record.assert_not_awaited()

    def test_stream_frames_remain_byte_compatible(self):
        async def source():
            yield 'data:__RUN_ID__:'+RUN+'\n\n'
            yield 'data:中文\n\n'
            yield 'data:[DONE]\n\n'
        @asynccontextmanager
        async def subscribe(identity):
            self.assertEqual(identity['user_id'],7)
            yield asyncio.Event()
        self.application.chat_stream=AsyncMock(return_value=StreamingResponse(source(),media_type='text/event-stream'))
        with patch.object(public_api.sessions,'subscribe',subscribe):
            reply=self.call('POST','/api/agent/chat/stream',json={
                'message':'hello', 'modelProvider':'gemini-neon', 'thinkingLevel':'xhigh'})
        self.assertEqual(reply.status_code,200)
        self.assertEqual(reply.text,f'data:__RUN_ID__:{RUN}\n\ndata:中文\n\ndata:[DONE]\n\n')
        self.assertEqual(self.application.chat_stream.call_args.args[0].model_provider, 'gemini-neon')
        self.assertEqual(self.application.chat_stream.call_args.args[0].thinking_level, 'xhigh')
        reply=self.call('POST','/api/agent/chat/stream',json={'message':'hello', 'modelProvider':'custom'})
        self.assertEqual(reply.status_code, 422)
        self.application.chat_stream.assert_awaited_once()


class StreamSessionTests(unittest.IsolatedAsyncioTestCase):
    async def test_revocation_closes_following_and_finalizes_source(self):
        revoked,closed=asyncio.Event(),asyncio.Event()
        async def source():
            try:
                yield 'first'
                await asyncio.Event().wait()
            finally:
                closed.set()
        frames=guarded_frames(source(),revoked)
        self.assertEqual(await anext(frames),'first')
        next_frame=asyncio.create_task(anext(frames))
        await asyncio.sleep(0)
        revoked.set()
        with self.assertRaises(StopAsyncIteration):
            await asyncio.wait_for(next_frame,1)
        self.assertTrue(closed.is_set())

    async def test_batch_checks_deduplicate_sessions_and_close_only_invalid(self):
        registry=StreamSessions()
        events=[asyncio.Event() for _ in range(3)]
        a={'user_id':7,'sid':'a'*64,'version':2}
        b={'user_id':8,'sid':'b'*64,'version':1}
        registry.entries={'1':(a,events[0]),'2':(a,events[1]),'3':(b,events[2])}
        registry.valid=AsyncMock(return_value={a['sid']:False,b['sid']:True})
        await registry.check()
        self.assertEqual(len(registry.valid.call_args.args[0]),2)
        self.assertEqual([e.is_set() for e in events],[True,True,False])

    async def test_logout_event_is_scoped_to_user_and_session(self):
        registry=StreamSessions()
        events=[asyncio.Event(),asyncio.Event()]
        registry.entries={'a':({'user_id':7,'sid':'a'},events[0]),'b':({'user_id':7,'sid':'b'},events[1])}
        registry.revoke({'userId':'7','sid':'a'})
        self.assertEqual([e.is_set() for e in events],[True,False])

    async def test_existing_stream_tolerates_transient_check_failure_with_bounded_grace(self):
        registry = StreamSessions()
        revoked = asyncio.Event()
        identity = {'user_id': 7, 'sid': 'a', 'version': 1}
        registry.entries['subscriber'] = (identity, revoked)
        registry.valid = AsyncMock(side_effect=[None, {'a': True}, None, None, None])
        with patch('app.security.stream_sessions.monotonic', side_effect=[0, 5, 20, 49, 50]):
            for _ in range(4):
                await registry.check()
                self.assertFalse(revoked.is_set())
            await registry.check()
        self.assertTrue(revoked.is_set())

    async def test_initial_session_failure_does_not_become_unauthorized(self):
        registry=StreamSessions()
        identity={'user_id':7,'sid':'a','version':0}
        for validity,status in ((None,503),({},401)):
            registry.valid=AsyncMock(return_value=validity)
            with self.assertRaises(HTTPException) as raised:
                async with registry.subscribe(identity):
                    self.fail('must reject before streaming')
            self.assertEqual(raised.exception.status_code,status)
            self.assertFalse(registry.entries)

    async def test_public_business_queries_do_not_inherit_private_user_routing(self):
        from app.rpc import blog_client
        token=delegation.current_identity.set({'user_id':7,'sid':'a'*64,'version':2})
        try:
            with patch.object(blog_client.settings,'AGENT_SERVICE_KEY','x'*32),patch.object(blog_client,'call',new_callable=AsyncMock,return_value=[]) as call:
                await blog_client.public_read('user_sources',ids=[7])
                identity=call.call_args.args[1].identity
                self.assertEqual(identity.user_id,1)
                self.assertEqual(identity.auth_session_id,'')
                self.assertEqual(blog_client.identity(7).auth_session_id,'a'*64)
                with self.assertRaises(blog_client.ServiceError):
                    blog_client.identity(8)
        finally:
            delegation.current_identity.reset(token)
