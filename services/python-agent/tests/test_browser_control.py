import asyncio
import json
import time
import unittest
import httpx
from langchain_core.messages import AIMessage
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

from fastapi import HTTPException
from starlette.websockets import WebSocketDisconnect

from app.config import settings, use_llm_provider
from app.graph.action_runtime import observe
from app.graph.main_agent import (ActionContractError, BrowserDecision, MainDecision, decide_main_action,
                                  preflight_action, valid_backend_boundary, validate_action,
                                  validate_answer_stream_controls)
from app.graph.state_factory import create_initial_state
from app.security.delegation import current_identity
from app.security.stream_sessions import sessions
from app.services.browser_control import BrowserControl, USER_TAKEOVER, browser_tool, locate, send_action


IDENTITY = {'user_id': 7, 'sid': 'a' * 64, 'version': 1}
ORIGIN = 'chrome-extension://' + 'a' * 32


class VisionModelTests(unittest.IsolatedAsyncioTestCase):
    async def test_deepseek_returns_coordinates_without_spending_budget_on_reasoning(self):
        captured = []
        def respond(request):
            captured.append(json.loads(request.content))
            return httpx.Response(200, json={'choices': [{'finish_reason': 'stop',
                'message': {'content': '{"x": 0.4, "y": 0.5}'}}]})
        client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        with (patch.object(settings, 'BROWSER_VISION_URL', 'https://vision.test/chat/completions'),
              patch.object(settings, 'BROWSER_VISION_MODEL', 'deepseek-flash'),
              patch('app.services.browser_control.httpx.AsyncClient', return_value=client)):
            point = await locate('data:image/jpeg;base64,AAAA', '汉族选项')
        self.assertEqual(point, {'x': .4, 'y': .5})
        self.assertEqual(captured[0]['thinking'], {'type': 'disabled'})
        self.assertEqual(captured[0]['response_format'], {'type': 'json_object'})
        self.assertEqual(captured[0]['messages'][1]['content'][1]['type'], 'image_url')

    async def test_compatibility_model_can_wrap_coordinates_in_a_json_fence(self):
        def respond(request):
            return httpx.Response(200, json={'choices': [{'finish_reason': 'stop',
                'message': {'content': '```json\n{"x": 0.25, "y": 0.75}\n```'}}]})

        client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        with (patch.object(settings, 'BROWSER_VISION_URL', 'https://vision.test/chat/completions'),
              patch.object(settings, 'BROWSER_VISION_MODEL', 'compatibility-model'),
              patch('app.services.browser_control.httpx.AsyncClient', return_value=client)):
            self.assertEqual(await locate('data:image/jpeg;base64,AAAA', '选项'), {'x': .25, 'y': .75})

    async def test_invalid_or_truncated_coordinates_never_reach_the_browser(self):
        for content, finish in [('{"x": true, "y": 0.5}', 'stop'),
                                ('{"x": 1.2, "y": 0.5}', 'stop'),
                                ('{"x": 0.4, "y": 0.5}', 'length'),
                                ('{}', 'stop'), ('not json', 'stop')]:
            with self.subTest(content=content, finish=finish):
                def respond(request):
                    self.assertNotIn('thinking', json.loads(request.content))
                    return httpx.Response(200, json={'choices': [{'finish_reason': finish,
                        'message': {'content': content}}]})
                client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
                with (patch.object(settings, 'BROWSER_VISION_URL', 'https://vision.test/chat/completions'),
                      patch.object(settings, 'BROWSER_VISION_MODEL', 'another-vision-model'),
                      patch('app.services.browser_control.httpx.AsyncClient', return_value=client)):
                    self.assertIsNone(await locate('data:image/jpeg;base64,AAAA', '发送'))


class Socket:
    def __init__(self, origin=ORIGIN):
        self.headers = {'origin': origin}
        self.sent = asyncio.Queue()
        self.incoming = asyncio.Queue()
        self.closed = None

    async def accept(self):
        pass

    async def close(self, code):
        self.closed = code

    async def send_json(self, value):
        self.sent.put_nowait(value)

    async def receive_text(self):
        value = await self.incoming.get()
        if value is None:
            raise WebSocketDisconnect()
        if isinstance(value, OSError):
            raise value
        return json.dumps(value)


class BrowserControlTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.broker = BrowserControl()
        self.identity = current_identity.set(IDENTITY)
        self.addCleanup(current_identity.reset, self.identity)

    async def test_presence_is_live_session_bound_single_use_and_grants_no_control(self):
        revoked = asyncio.Event()

        @asynccontextmanager
        async def subscribe(identity):
            self.assertEqual(identity, IDENTITY)
            yield revoked

        with patch.object(settings, 'BROWSER_EXTENSION_ID', 'a' * 32), patch.object(sessions, 'subscribe', subscribe):
            ticket = self.broker.probe(IDENTITY)
            hello = {'type': 'presence', 'version': 1, 'ticket': ticket}
            wrong = Socket('https://example.org')
            wrong.incoming.put_nowait(hello)
            await self.broker.socket(wrong)
            self.assertEqual(wrong.closed, 1008)
            socket = Socket()
            socket.incoming.put_nowait(hello)
            task = asyncio.create_task(self.broker.socket(socket))
            ready = await asyncio.wait_for(socket.sent.get(), 2)
            proof = ready['presenceId']
            self.assertTrue(self.broker.present(IDENTITY, proof))
            self.assertFalse(self.broker.links or self.broker.tickets)
            for change in ({'sid': 'b' * 64}, {'version': 2}, {'user_id': 8}):
                self.assertFalse(self.broker.present({**IDENTITY, **change}, proof))
            replay = Socket()
            replay.incoming.put_nowait(hello)
            await self.broker.socket(replay)
            self.assertTrue(replay.sent.empty())
            revoked.set()
            self.assertFalse(self.broker.present(IDENTITY, proof))
            socket.incoming.put_nowait(None)
            await task
            self.assertFalse(self.broker.presences)

            expired = Socket()
            self.broker.presence_tickets[ticket] = (0, IDENTITY)
            expired.incoming.put_nowait(hello)
            await self.broker.socket(expired)
            self.assertTrue(expired.sent.empty())

    async def test_scoped_auth_survives_reload_and_resumes_the_original_results_once(self):
        from langgraph.checkpoint.memory import InMemorySaver
        from langgraph.types import Command
        from app.graph.builder import _build_graph
        from app.services.run_service import RunService, interrupt_payload
        from app.services.browser_control import Result, browser_request

        for decision, deadline in [('allow', 300), ('deny', 300), ('deny', -1)]:
            with self.subTest(decision=decision, deadline=deadline):
                self.broker = BrowserControl()
                rid = str(uuid4())
                origin = 'https://task.example'
                row = {'run_id': rid, 'conversation_id': 10, 'user_id': 7, 'status': 'running',
                       'execution_token': 'first', 'auth_sid': IDENTITY['sid'], 'result_json': '{}'}
                repo = SimpleNamespace(get=AsyncMock(side_effect=lambda _: dict(row)),
                    expire_browser_pause=AsyncMock(), assert_executor=AsyncMock(), bind_admission=AsyncMock(),
                    fail=AsyncMock())
                service = RunService(SimpleNamespace(require_owner=AsyncMock()), None, repository=repo)

                async def claim(cid, uid, run, pause):
                    await asyncio.sleep(0)
                    self.assertEqual((cid, uid, run, pause), (10, 7, rid, payload['pauseId']))
                    if row['status'] != 'awaiting_browser_resume':
                        raise HTTPException(409, 'already claimed')
                    row.update(status='running', execution_token='second')
                    return dict(row)

                repo.claim_browser_resume = AsyncMock(side_effect=claim)

                async def main(state):
                    self.assertEqual(state['task_results']['search']['result'], '站内借期为14天')
                    if state.get('browser_authorization'):
                        self.assertEqual(state['browser_authorization']['outcome'],
                                         'allowed' if decision == 'allow' else 'declined')
                        if decision == 'allow':
                            self.assertEqual(self.broker.for_run(state).allowed_origins, {origin})
                        else:
                            self.assertFalse(state['browser_session_id'])
                        return {'main_action': 'answer', 'final_reply': '站内借期为14天'}
                    return {'main_round': 2, 'main_action': 'request_browser',
                            'browser_request': browser_request(origin + '/guide', '核对借期')}

                with (patch('app.graph.builder.guard_node', side_effect=lambda _name, fn: fn),
                      patch('app.graph.builder.main_agent_node', side_effect=main),
                      patch('app.graph.builder.final_gate', new_callable=AsyncMock, return_value={}),
                      patch('app.services.browser_control.browser', self.broker),
                      patch('app.graph.browser_authorization.AUTHORIZATION_SECONDS', deadline),
                      patch('app.graph.browser_authorization.assert_run', new_callable=AsyncMock),
                      patch.object(settings, 'BROWSER_EXTENSION_ID', 'a' * 32),
                      patch('app.services.browser_control.send_action', new_callable=AsyncMock,
                            return_value=Result(type='result', actionId='a', status='ok')) as send):
                    graph = _build_graph().compile(checkpointer=InMemorySaver())
                    config = service.config(row)
                    await graph.ainvoke({**create_initial_state(7, '先站内搜索再核对网页', []), 'run_id': rid,
                        'conversation_id': 10, 'browser_on_demand': True, 'llm_provider': 'gemini-neon',
                        'task_results': {'search': {'status': 'succeeded', 'result': '站内借期为14天'}}}, config)
                    paused = await graph.aget_state(config)
                    payload = interrupt_payload(paused)
                    self.assertEqual(paused.next, ('browser_authorization',))
                    self.assertEqual(payload['target'], {'origin': origin})
                    send.assert_not_awaited()
                    row.update(status='awaiting_browser_resume', result_json=json.dumps({'interrupted': payload}))
                    self.assertEqual(await service.reconcile_browser_pause(row), row)
                    repo.expire_browser_pause.assert_not_awaited()
                    request = SimpleNamespace(conversation_id=10, run_id=rid, pause_id=payload['pauseId'],
                                              decision=decision)
                    with self.assertRaises(HTTPException):
                        await service.prepare_browser_resume(request, IDENTITY, graph, 'wrong-route')
                    repo.expire_browser_pause.assert_not_awaited()
                    if deadline < 0:
                        with self.assertRaises(HTTPException):
                            await service.browser_authorization_ticket(request, IDENTITY)
                    if decision == 'allow':
                        grant = await service.browser_authorization_ticket(request, IDENTITY)
                        self.assertEqual(await service.browser_authorization_ticket(request, IDENTITY), grant)
                        link = self.broker.owned(IDENTITY)
                        self.assertAlmostEqual((time.time() + link.expires - time.monotonic()) * 1000,
                                               payload['expiresAt'], delta=30)
                        link.socket = object()
                        self.assertEqual(link.allowed_origins, set())
                    outcomes = await asyncio.gather(*(service.prepare_browser_authorization(request, IDENTITY, graph, t)
                        for t in ('first', 'duplicate')), return_exceptions=True)
                    configs = [value for value in outcomes if isinstance(value, dict)]
                    self.assertEqual(len(configs), 1)
                    self.assertEqual([value.status_code for value in outcomes if isinstance(value, HTTPException)], [409])
                    self.assertEqual(configs[0]['configurable']['llm_provider'], 'gemini-neon')
                    finished = await graph.ainvoke(Command(resume={'pauseId': payload['pauseId']}), configs[0])
                    self.assertEqual(finished['final_reply'], '站内借期为14天')
                    if decision == 'allow':
                        send.assert_awaited_once_with(link, {'kind': 'grant_target', 'origin': origin, 'url': origin + '/guide'})
                    else:
                        send.assert_not_awaited()

    async def test_same_graph_run_pauses_and_only_one_request_can_resume_before_reobserving(self):
        from langgraph.checkpoint.memory import InMemorySaver
        from langgraph.types import Command
        from app.graph.builder import _build_graph
        from app.graph.main_agent import browser_text_answer, decision_context, execution_task_count
        from app.services.run_service import RunService, interrupt_payload

        rid, pause_id = str(uuid4()), str(uuid4())
        observation_id = 'resume_' + pause_id.replace('-', '')
        fresh_page = {'id': 'fresh', 'tabId': 1, 'title': '表单回执', 'path': '/receipt',
                      'text': '提交成功', 'links': [{'id': 'l0', 'label': '查看回执', 'path': '/receipt/details'}]}
        grant = self.broker.prepare(IDENTITY, 10)
        link = self.broker.owned(IDENTITY)
        link.socket = object()
        link.supports_resume = True
        self.broker.bind(IDENTITY, grant['sessionId'], 10, rid)
        row = {'run_id': rid, 'conversation_id': 10, 'user_id': 7, 'status': 'running',
               'execution_token': 'first', 'result_json': '{}'}
        repo = SimpleNamespace(get=AsyncMock(side_effect=lambda _: dict(row)), expire_existing=AsyncMock(),
                               expire_browser_pause=AsyncMock(), assert_executor=AsyncMock(),
                               bind_admission=AsyncMock(), fail=AsyncMock())
        calls = []

        async def claim(_cid, _uid, requested_run, requested_pause):
            await asyncio.sleep(0)
            if row['status'] != 'awaiting_browser_resume':
                raise HTTPException(409, 'already claimed')
            self.assertEqual((requested_run, requested_pause), (rid, pause_id))
            row.update(status='running', execution_token='second')
            return dict(row)

        repo.claim_browser_resume = AsyncMock(side_effect=claim)
        service = RunService(SimpleNamespace(require_owner=AsyncMock()), None, repository=repo)

        async def main(state):
            calls.append('main')
            if state.get('browser_resume_context'):
                self.assertEqual(state['run_id'], rid)
                self.assertEqual(link.snapshot['id'], 'fresh')
                self.assertEqual(state['browser_resume_context']['lastAction']['status'], 'dispatched_unknown')
                self.assertEqual(state['action_task_ids'], [observation_id])
                context = json.loads(decision_context(state))
                self.assertEqual(json.loads(context['successful_tasks'][observation_id]['result'])['data'], fresh_page)
                self.assertNotIn('提交成功', state['task_results'][observation_id]['result'])
                self.assertEqual(execution_task_count(state['task_results']), 0)
                answer = browser_text_answer(state, {'raw': SimpleNamespace(content='网页显示提交成功。')})
                self.assertEqual(answer.answer_dependencies, [observation_id])
                return {'main_action': 'answer', 'final_reply': '暂停后已继续'}
            return {'main_action': 'call_tool'}

        async def tool(_state):
            calls.append('press')
            link.last_action = {'actionId': 'a' * 43, 'kind': 'press', 'status': 'dispatched_unknown'}
            link.pause(pause_id)
            return {}

        async def browser_command(target, action):
            self.assertIs(target, link)
            if action == {'kind': 'observe'}:
                calls.append('browser_observe')
                return SimpleNamespace(status='ok', snapshot=fresh_page)
            self.assertEqual(action, {'kind': 'resume', 'pauseId': pause_id})
            link.paused = False
            link.pause_signal.clear()
            return SimpleNamespace(status='ok')

        with (patch('app.graph.builder.guard_node', side_effect=lambda _name, function: function),
              patch('app.graph.builder.main_agent_node', side_effect=main),
              patch('app.graph.builder.execute_tool_node', side_effect=tool),
              patch('app.graph.builder.final_gate', new_callable=AsyncMock, return_value={}),
              patch('app.services.browser_control.browser', self.broker),
              patch('app.graph.staged_runtime.assert_run', new_callable=AsyncMock),
              patch('app.services.browser_control.send_action', side_effect=browser_command) as send):
            graph = _build_graph().compile(checkpointer=InMemorySaver())
            config = service.config(row)
            await graph.ainvoke({**create_initial_state(7, '提交表单', []), 'run_id': rid, 'conversation_id': 10,
                                 'browser_session_id': link.id}, config)
            paused = await graph.aget_state(config)
            payload = interrupt_payload(paused)
            self.assertEqual(payload['pauseId'], pause_id)
            self.assertEqual(paused.next, ('browser_pause',))
            row.update(status='awaiting_browser_resume', result_json=json.dumps({'interrupted': payload}))
            request = SimpleNamespace(conversation_id=10, run_id=rid, pause_id=pause_id)
            outcomes = await asyncio.gather(*(service.prepare_browser_resume(request, IDENTITY, graph, ticket)
                for ticket in ('one', 'two')), return_exceptions=True)
            configs = [item for item in outcomes if isinstance(item, dict)]
            self.assertEqual(len(configs), 1)
            self.assertEqual([item.status_code for item in outcomes if isinstance(item, HTTPException)], [409])
            self.assertEqual(configs[0]['configurable']['execution_token'], 'second')
            send.assert_awaited_once()
            finished = await graph.ainvoke(Command(resume={'pauseId': pause_id}), configs[0])
            self.assertEqual(finished['final_reply'], '暂停后已继续')
            self.assertEqual(calls, ['main', 'press', 'browser_observe', 'main'])

    async def test_failed_extension_confirmation_terminates_the_claimed_run(self):
        from app.services.run_service import RunService

        rid, pause_id = str(uuid4()), str(uuid4())
        grant = self.broker.prepare(IDENTITY, 10)
        link = self.broker.owned(IDENTITY)
        link.socket = object()
        link.supports_resume = True
        self.broker.bind(IDENTITY, grant['sessionId'], 10, rid)
        link.pause(pause_id)
        payload = self.broker.pause_payload({'browser_session_id': link.id, 'conversation_id': 10,
                                             'user_id': 7, 'run_id': rid})
        row = {'run_id': rid, 'conversation_id': 10, 'user_id': 7, 'status': 'awaiting_browser_resume',
               'execution_token': 'old', 'result_json': json.dumps({'interrupted': payload})}
        repo = SimpleNamespace(get=AsyncMock(return_value=row), expire_existing=AsyncMock(),
            claim_browser_resume=AsyncMock(return_value={**row, 'execution_token': 'claimed', 'status': 'running'}),
            bind_admission=AsyncMock(), assert_executor=AsyncMock(), fail=AsyncMock())
        service = RunService(SimpleNamespace(require_owner=AsyncMock()), None, repository=repo)
        graph = SimpleNamespace(aget_state=AsyncMock(return_value=SimpleNamespace(next=('browser_pause',),
            tasks=[SimpleNamespace(interrupts=[SimpleNamespace(value=payload)])])))
        request = SimpleNamespace(conversation_id=10, run_id=rid, pause_id=pause_id)
        with (patch('app.services.browser_control.browser', self.broker),
              patch('app.services.browser_control.send_action', side_effect=ConnectionError)):
            with self.assertRaises(HTTPException) as error:
                await service.prepare_browser_resume(request, IDENTITY, graph, 'ticket')
        self.assertEqual(error.exception.status_code, 409)
        repo.fail.assert_awaited_once_with(rid, 'claimed')
        self.assertFalse(link.live())

    async def test_ticket_is_single_use_and_observation_stays_in_memory(self):
        @asynccontextmanager
        async def subscribe(identity):
            self.assertEqual(identity, IDENTITY)
            yield asyncio.Event()

        with (patch.object(settings, 'BROWSER_EXTENSION_ID', 'a' * 32),
                patch.object(sessions, 'subscribe', subscribe),
                patch('app.services.browser_control.browser', self.broker),
                patch('app.graph.staged_runtime.assert_run', new_callable=AsyncMock)):
            pending = self.broker.prepare(IDENTITY, 10)
            hello = {'type': 'hello', 'version': 1, 'ticket': pending['ticket']}
            invalid = Socket('https://example.test')
            await self.broker.socket(invalid)
            self.assertEqual(invalid.closed, 1008)
            socket = Socket()
            socket.incoming.put_nowait(hello)
            connected = asyncio.create_task(self.broker.socket(socket))
            self.assertEqual((await asyncio.wait_for(socket.sent.get(), 1))['type'], 'ready')
            replay = Socket()
            replay.incoming.put_nowait(hello)
            await self.broker.socket(replay)
            self.assertEqual(replay.closed, 1008)
            with self.assertRaises(HTTPException):
                self.broker.bind(IDENTITY, pending['sessionId'], 11, 'r1')
            with self.assertRaises(HTTPException):
                self.broker.bind({**IDENTITY, 'version': 2}, pending['sessionId'], 10, 'r1')
            self.broker.bind(IDENTITY, pending['sessionId'], 10, 'r1')
            state = {'browser_session_id': pending['sessionId'], 'conversation_id': 10,
                     'user_id': 7, 'run_id': 'r1', 'current_task': {
                         'tool_name': 'browser_observe', 'tool_args': {}, 'task_id': 'read'}}
            tool = asyncio.create_task(browser_tool(state))
            command = await asyncio.wait_for(socket.sent.get(), 1)
            self.assertEqual(command['action'], {'kind': 'observe'})
            socket.incoming.put_nowait({'type': 'result', 'actionId': command['actionId'],
                                       'status': 'ok', 'snapshot': {'id': 'a', 'text': 'page-only body'}})
            result = await asyncio.wait_for(tool, 1)
            self.assertNotIn('page-only body', result['result'])
            link = self.broker.for_run(state)
            self.assertIn('page-only body', link.results['read'])
            self.assertIsNone(self.broker.for_run({**state, 'run_id': 'r2'}))
            self.assertIsNone(self.broker.for_run({**state, 'conversation_id': 11}))
            link.close()
            self.assertEqual(link.results, {})
            connected.cancel()
            await asyncio.gather(connected, return_exceptions=True)

    async def test_takeover_is_reported_without_waiting_for_the_next_action(self):
        @asynccontextmanager
        async def subscribe(identity):
            yield asyncio.Event()

        with (patch.object(settings, 'BROWSER_EXTENSION_ID', 'a' * 32),
                patch.object(sessions, 'subscribe', subscribe),
                patch('app.services.browser_control.browser', self.broker)):
            grant = self.broker.prepare(IDENTITY, 10)
            socket = Socket()
            socket.incoming.put_nowait({'type': 'hello', 'version': 1, 'ticket': grant['ticket'], 'runFinished': True})
            connected = asyncio.create_task(self.broker.socket(socket))
            try:
                self.assertTrue((await asyncio.wait_for(socket.sent.get(), 1))['pauseEvents'])
                self.broker.bind(IDENTITY, grant['sessionId'], 10, 'r1')
                state = {'browser_session_id': grant['sessionId'], 'conversation_id': 10, 'user_id': 7,
                         'run_id': 'r1', 'current_task': {'tool_name': 'browser_observe', 'tool_args': {}, 'task_id': 'read'}}
                socket.incoming.put_nowait({'type': 'user_takeover'})
                for _ in range(25):
                    if self.broker.status(IDENTITY)['state'] == 'paused':
                        break
                    await asyncio.sleep(0)
                self.assertEqual(self.broker.status(IDENTITY)['state'], 'paused')
                self.assertEqual((await browser_tool(state))['browser_outcome'], 'user_takeover')
                with self.assertRaisesRegex(HTTPException, '接手'):
                    self.broker.bind(IDENTITY, grant['sessionId'], 10, 'r2')
                self.broker.notify_run_finished(state)
                self.assertEqual(await asyncio.wait_for(socket.sent.get(), 1), {'type': 'run_finished', 'runId': 'r1'})
            finally:
                connected.cancel()
                await asyncio.gather(connected, return_exceptions=True)

    async def test_finished_notification_uses_the_socket_writer(self):
        @asynccontextmanager
        async def subscribe(identity):
            yield asyncio.Event()

        command_started = asyncio.Event()
        release_command = asyncio.Event()

        class SlowSocket(Socket):
            async def send_json(self, value):
                if value['type'] == 'action':
                    command_started.set()
                    await release_command.wait()
                await super().send_json(value)

        with (patch.object(settings, 'BROWSER_EXTENSION_ID', 'a' * 32), patch.object(sessions, 'subscribe', subscribe)):
            grant = self.broker.prepare(IDENTITY, 10)
            socket = SlowSocket()
            socket.incoming.put_nowait({'type': 'hello', 'version': 1, 'ticket': grant['ticket'], 'runFinished': True})
            connected = asyncio.create_task(self.broker.socket(socket))
            async def close_socket():
                connected.cancel()
                await asyncio.gather(connected, return_exceptions=True)
            self.addAsyncCleanup(close_socket)
            await asyncio.wait_for(socket.sent.get(), 1)
            self.broker.bind(IDENTITY, grant['sessionId'], 10, 'r1')
            state = {'browser_session_id': grant['sessionId'], 'conversation_id': 10, 'user_id': 7, 'run_id': 'r1'}
            pending = asyncio.create_task(send_action(self.broker.for_run(state), {'kind': 'observe'}))
            await asyncio.wait_for(command_started.wait(), 1)
            self.broker.notify_run_finished(state)
            await asyncio.sleep(0)
            self.assertTrue(socket.sent.empty())
            release_command.set()
            command = await asyncio.wait_for(socket.sent.get(), 1)
            socket.incoming.put_nowait({'type': 'result', 'actionId': command['actionId'], 'status': 'ok'})
            await asyncio.wait_for(pending, 1)
            self.assertEqual(await asyncio.wait_for(socket.sent.get(), 1), {'type': 'run_finished', 'runId': 'r1'})

    async def test_transport_oserror_unblocks_an_in_flight_browser_action(self):
        @asynccontextmanager
        async def subscribe(identity):
            yield asyncio.Event()

        with (patch.object(settings, 'BROWSER_EXTENSION_ID', 'a' * 32), patch.object(sessions, 'subscribe', subscribe)):
            grant = self.broker.prepare(IDENTITY, 10)
            socket = Socket()
            socket.incoming.put_nowait({'type': 'hello', 'version': 1, 'ticket': grant['ticket']})
            connected = asyncio.create_task(self.broker.socket(socket))
            try:
                await asyncio.wait_for(socket.sent.get(), 1)
                pending = asyncio.create_task(send_action(self.broker.owned(IDENTITY), {'kind': 'observe'}))
                await asyncio.wait_for(socket.sent.get(), 1)
                socket.incoming.put_nowait(ConnectionResetError('test transport reset'))
                with self.assertRaises(ConnectionError):
                    await asyncio.wait_for(pending, 1)
                await asyncio.wait_for(connected, 1)
                self.assertEqual(self.broker.status(IDENTITY)['state'], 'disconnected')
            finally:
                connected.cancel()
                await asyncio.gather(connected, return_exceptions=True)

    async def test_takeover_after_a_tool_failure_does_not_consume_recovery_or_call_the_model(self):
        state = {**create_initial_state(7, '填写网页', []), 'browser_session_id': 'browser',
                 'correction_count': 1, 'main_round': 2, 'main_action': 'call_tool', 'action_task_ids': ['browser_2']}
        result = {'status': 'tool_error', 'browser_outcome': 'user_takeover', 'result': USER_TAKEOVER}
        state.update(observe(state, {'browser_2': result}))
        self.assertEqual(state['correction_count'], 1)
        with patch('app.graph.main_agent.get_llm') as model:
            reply = await decide_main_action({**state, 'correction_count': 2})
        model.assert_not_called()
        self.assertIn(USER_TAKEOVER, reply['final_reply'])
        self.assertTrue(valid_backend_boundary(state | reply, reply['final_reply'], []))

    def test_browser_protection_reports_the_block_without_consuming_recovery(self):
        state = {'correction_count': 1, 'main_round': 2, 'main_action': 'call_tool'}
        for code in ('user_edited_field', 'submission_unconfirmed', 'stale_snapshot'):
            with self.subTest(code=code):
                result = {'status': 'tool_error', 'browser_outcome': code}
                update = observe(state, {'browser_2': result})
                self.assertEqual(update['task_results']['browser_2'], result)
                self.assertEqual(update['correction_count'], 2 if code == 'stale_snapshot' else 1)

    async def test_press_uses_session_authorization_and_reports_click(self):
        grant = self.broker.prepare(IDENTITY, 10)
        link = self.broker.owned(IDENTITY)
        link.socket = SimpleNamespace()
        self.broker.bind(IDENTITY, grant['sessionId'], 10, 'r1')
        link.snapshot = {'id': 'fresh', 'origin': 'https://example.test',
                         'buttons': [{'id': 'b0', 'label': '发送'}]}
        state = {'browser_session_id': link.id, 'conversation_id': 10, 'user_id': 7, 'run_id': 'r1',
                 'current_task': {'tool_name': 'browser_press', 'task_id': 'press',
                                  'tool_args': {'snapshotId': 'fresh', 'elementId': 'b0'}}}
        with (patch('app.services.browser_control.browser', self.broker),
              patch('app.graph.staged_runtime.assert_run', new_callable=AsyncMock),
              patch('app.services.browser_control.send_action', new_callable=AsyncMock) as send):
            send.return_value = SimpleNamespace(status='clicked', snapshot=None)
            result = await browser_tool(state)
        self.assertIn('尚未读到页面反馈', result['result'])
        self.assertEqual(result['browser_outcome'], 'clicked')
        send.assert_awaited_once_with(link, {'kind': 'press', 'snapshotId': 'fresh', 'elementId': 'b0'})

    async def test_dropdown_does_not_toggle_twice_and_refreshes_stale_option(self):
        grant = self.broker.prepare(IDENTITY, 10)
        link = self.broker.owned(IDENTITY)
        link.socket = SimpleNamespace()
        self.broker.bind(IDENTITY, grant['sessionId'], 10, 'r1')
        trigger = {'id': 'b0', 'label': '民族', 'type': 'combobox'}
        option = {'id': 'b1', 'label': '汉族', 'type': 'option'}
        link.snapshot = {'id': 'initial', 'tabId': 1, 'buttons': [trigger]}
        opened = {**link.snapshot, 'id': 'opened', 'buttons': [trigger, option]}
        refreshed = {**opened, 'id': 'refreshed', 'buttons': [trigger, {**option, 'id': 'b2'}]}
        state = {'browser_session_id': link.id, 'conversation_id': 10, 'user_id': 7, 'run_id': 'r1'}

        async def press(task_id, snapshot_id, element_id):
            return await browser_tool({**state, 'current_task': {
                'tool_name': 'browser_press', 'task_id': task_id,
                'tool_args': {'snapshotId': snapshot_id, 'elementId': element_id}}})

        with (patch('app.services.browser_control.browser', self.broker),
              patch('app.graph.staged_runtime.assert_run', new_callable=AsyncMock),
              patch('app.services.browser_control.send_action', new_callable=AsyncMock) as send):
            send.side_effect = [SimpleNamespace(status='ok', snapshot=opened),
                                SimpleNamespace(status='stale_snapshot', snapshot=refreshed),
                                SimpleNamespace(status='ok', snapshot={**opened, 'id': 'done', 'buttons': [trigger]})]
            self.assertEqual((await press('open', 'initial', 'b0'))['browser_outcome'], 'dropdown_opened')
            self.assertEqual((await press('repeat', 'opened', 'b0'))['browser_outcome'], 'dropdown_repeated')
            retry = await press('option', 'opened', 'b1')
            self.assertEqual((retry['status'], retry['browser_outcome']), ('succeeded', 'page_refreshed'))
            self.assertEqual(link.snapshot['id'], 'refreshed')
            self.assertEqual((await press('option_retry', 'refreshed', 'b2'))['browser_outcome'], 'option_clicked')
            self.assertEqual(send.await_count, 3)

    async def test_enabled_vision_captures_and_clicks_without_waiting_for_approval(self):
        grant = self.broker.prepare(IDENTITY, 10)
        link = self.broker.owned(IDENTITY)
        link.socket = SimpleNamespace()
        link.vision = True
        self.broker.bind(IDENTITY, grant['sessionId'], 10, 'r1')
        state = {'browser_session_id': link.id, 'conversation_id': 10, 'user_id': 7, 'run_id': 'r1',
                 'current_task': {'tool_name': 'browser_visual_click', 'task_id': 'click',
                                  'tool_args': {'target': '展开目录'}}}
        point = {'x': 0.4, 'y': 0.5}
        with (patch('app.services.browser_control.browser', self.broker),
              patch.object(settings, 'BROWSER_VISION_URL', 'https://example.test'),
              patch.object(settings, 'BROWSER_VISION_MODEL', 'vision'),
              patch('app.graph.staged_runtime.assert_run', new_callable=AsyncMock),
              patch('app.services.browser_control.locate', new=AsyncMock(return_value=point)),
              patch('app.services.browser_control.send_action', new_callable=AsyncMock) as send):
            send.side_effect = [SimpleNamespace(status='ok', image='data:image/jpeg;base64,AAAA', shotId='shot'),
                                SimpleNamespace(status='ok', snapshot=None)]
            result = await browser_tool(state)
        self.assertEqual(result['status'], 'succeeded')
        self.assertEqual([call.args[1] for call in send.await_args_list],
                         [{'kind': 'capture'}, {'kind': 'click_at', 'shotId': 'shot', **point}])

    async def test_visual_click_keeps_new_observation_and_follows_opened_tab(self):
        for status, expected in (('ok', 'clicked'), ('opened_tab', 'opened_tab')):
            with self.subTest(status=status):
                grant = self.broker.prepare(IDENTITY, 10)
                link = self.broker.owned(IDENTITY)
                link.socket = SimpleNamespace()
                link.vision = True
                self.broker.bind(IDENTITY, grant['sessionId'], 10, 'r1')
                link.snapshot = {'id': 'old', 'tabId': 1}
                link.filled_fields = [{'elementId': 'f0', 'label': '问题', 'text': '测试'}]
                snapshot = {'id': 'new', 'tabId': 2 if status == 'opened_tab' else 1,
                            'text': '页面已显示操作结果', 'buttons': []}
                state = {'browser_session_id': link.id, 'conversation_id': 10, 'user_id': 7, 'run_id': 'r1',
                         'current_task': {'tool_name': 'browser_visual_click', 'task_id': 'visual',
                                          'tool_args': {'target': '发送'}}}
                with (patch('app.services.browser_control.browser', self.broker),
                      patch.object(settings, 'BROWSER_VISION_URL', 'https://example.test'),
                      patch.object(settings, 'BROWSER_VISION_MODEL', 'vision'),
                      patch('app.graph.staged_runtime.assert_run', new_callable=AsyncMock),
                      patch('app.services.browser_control.locate', new=AsyncMock(return_value={'x': .5, 'y': .5})),
                      patch('app.services.browser_control.send_action', new_callable=AsyncMock) as send):
                    send.side_effect = [SimpleNamespace(status='ok', image='data:image/jpeg;base64,AAAA', shotId='shot'),
                                        SimpleNamespace(status=status, snapshot=snapshot)]
                    result = await browser_tool(state)
                self.assertEqual((result['status'], result['browser_outcome']), ('succeeded', expected))
                self.assertEqual(link.snapshot, snapshot)
                self.assertEqual(json.loads(link.results['visual'])['data'], snapshot)
                self.assertEqual(link.filled_fields, [])

    async def test_expired_session_cannot_fill_or_dispatch_an_action(self):
        from app.services.agent_events import publish_task_result
        grant = self.broker.prepare(IDENTITY, 10)
        link = self.broker.owned(IDENTITY)
        link.socket = SimpleNamespace()
        self.broker.bind(IDENTITY, grant['sessionId'], 10, 'r1')
        link.snapshot = {'id': 'initial', 'origin': 'https://example.test', 'fields': [{'id': 'f0', 'label': '问题'}]}
        state = {**create_initial_state(7, '发送问题', []), 'browser_session_id': link.id,
                 'conversation_id': 10, 'run_id': 'r1', 'action_task_ids': ['fill'],
                 'current_task': {'tool_name': 'browser_fill', 'task_id': 'fill',
                                  'tool_args': {'snapshotId': 'initial', 'fields': [{'elementId': 'f0', 'text': '测试'}]}}}
        link.close()
        with (patch('app.services.browser_control.browser', self.broker),
              patch('app.graph.staged_runtime.assert_run', new_callable=AsyncMock),
              patch('app.services.browser_control.send_action', new_callable=AsyncMock) as send):
            result = await browser_tool(state)
        send.assert_not_awaited()
        self.assertEqual(result['status'], 'tool_error')
        with patch('app.services.agent_events.publish_event', new_callable=AsyncMock) as publish:
            await publish_task_result('fill', result)
        self.assertIn('授权不可用', publish.await_args.args[0]['text'])

    async def test_repeat_fill_uses_fresh_snapshot_without_a_second_write(self):
        from app.graph.main_agent import decision_context
        grant = self.broker.prepare(IDENTITY, 10)
        link = self.broker.owned(IDENTITY)
        link.socket = SimpleNamespace()
        self.broker.bind(IDENTITY, grant['sessionId'], 10, 'r1')
        link.snapshot = {'id': 'initial', 'origin': 'https://example.test', 'fields': [{'id': 'f0', 'label': '问题'}]}
        fresh = {**link.snapshot, 'id': 'fresh', 'buttons': [{'id': 'b0', 'label': '发送'}]}
        state = {**create_initial_state(7, '发送问题', []), 'browser_session_id': link.id,
                 'conversation_id': 10, 'run_id': 'r1',
                 'current_task': {'tool_name': 'browser_fill', 'task_id': 'fill',
                                  'tool_args': {'snapshotId': 'initial', 'fields': [{'elementId': 'f0', 'text': '测试'}]}}}
        with (patch('app.services.browser_control.browser', self.broker),
              patch('app.graph.staged_runtime.assert_run', new_callable=AsyncMock),
              patch('app.services.browser_control.send_action', new=AsyncMock(
                  return_value=SimpleNamespace(status='ok', snapshot=fresh))) as send):
            result = await browser_tool(state)
            state['current_task']['tool_args']['snapshotId'] = 'fresh'
            repeated = await browser_tool(state)
            context = json.loads(decision_context(state))['browser_context']
        self.assertEqual(result['browser_outcome'], 'filled')
        self.assertEqual(repeated['browser_outcome'], 'already_filled')
        self.assertEqual(context['latest_page']['buttons'], fresh['buttons'])
        self.assertEqual(context['latest_page']['snapshotId'], 'fresh')
        send.assert_awaited_once()

    async def test_page_context_cannot_trigger_other_tools(self):
        decision = MainDecision(action='call_tool', tool_call={'name': 'web_search', 'args': {'query': 'text'}})
        with self.assertRaises(ActionContractError):
            preflight_action({'browser_session_id': 'session'}, decision, 1)

    async def test_keyboard_targets_fields_and_live_observations_survive_projection(self):
        from app.graph.main_agent import decision_context
        grant = self.broker.prepare(IDENTITY, 10)
        link = self.broker.owned(IDENTITY)
        link.socket = SimpleNamespace()
        self.broker.bind(IDENTITY, grant['sessionId'], 10, 'r1')
        link.snapshot = {'id': 'filled', 'fields': [{'id': 'f0', 'label': '消息'}], 'buttons': []}
        state = {**create_initial_state(7, '发给 DeepSeek：杭州最近天气', []),
                 'browser_session_id': link.id, 'conversation_id': 10, 'run_id': 'r1',
                 'current_task': {'tool_name': 'browser_keypress', 'task_id': 'send',
                     'tool_args': {'snapshotId': 'filled', 'elementId': 'f0', 'key': 'Enter'}}}
        fresh = {'id': 'sent', 'text': '问题已收到'}
        with (patch('app.services.browser_control.browser', self.broker),
              patch('app.graph.staged_runtime.assert_run', new_callable=AsyncMock),
              patch('app.services.browser_control.send_action', new=AsyncMock(
                  return_value=SimpleNamespace(status='ok', snapshot=fresh))) as send,
              patch.object(settings, 'CONTEXT_TOOL_INLINE_TOKENS', 1),
              patch.object(settings, 'CONTEXT_RESULT_ACCESS_ENABLED', True)):
            result = await browser_tool(state)
            self.assertEqual(result['browser_outcome'], 'key_pressed')
            self.assertEqual(send.await_args.args[1]['key'], 'Enter')
            state['task_results'] = {'send': {**result, 'tool_name': 'browser_keypress', 'kind': 'tool', 'actor': 'main'}}
            context = json.loads(decision_context(state))
            self.assertIn('问题已收到', context['successful_tasks']['send']['result'])
            state['current_task']['tool_args'].update(snapshotId='sent', elementId='missing')
            denied = await browser_tool(state)
            self.assertEqual(denied['browser_outcome'], 'target_unavailable')
            send.assert_awaited_once()

    async def test_tab_discovery_is_visible_and_does_not_repeat_before_opening(self):
        from app.graph.main_agent import decision_context
        grant = self.broker.prepare(IDENTITY, 10)
        link = self.broker.owned(IDENTITY)
        link.socket = SimpleNamespace()
        link.multi_tab = True
        self.broker.bind(IDENTITY, grant['sessionId'], 10, 'r1')
        state = {**create_initial_state(7, '让 DeepSeek 查询杭州天气', []),
                 'browser_session_id': link.id, 'conversation_id': 10, 'run_id': 'r1',
                 'current_task': {'tool_name': 'browser_tabs', 'task_id': 'tabs', 'tool_args': {}}}
        tabs = [{'id': 1, 'title': 'EasyJob', 'origin': 'http://localhost:3000'}]
        page = {'id': 'new', 'tabId': 2, 'fields': [], 'buttons': []}
        with (patch('app.services.browser_control.browser', self.broker),
              patch('app.graph.staged_runtime.assert_run', new_callable=AsyncMock),
              patch('app.services.browser_control.send_action', new=AsyncMock(side_effect=[
                  SimpleNamespace(status='ok', snapshot={'tabs': tabs}),
                  SimpleNamespace(status='ok', snapshot=page),
                  SimpleNamespace(status='ok', snapshot={'tabs': []})])) as send,
              patch.object(settings, 'CONTEXT_TOOL_INLINE_TOKENS', 1)):
            self.assertIsNone(json.loads(decision_context(state))['browser_context']['latest_tabs'])
            first = await browser_tool(state)
            repeated = await browser_tool(state)
            self.assertEqual(first['browser_outcome'], 'tabs')
            self.assertEqual(repeated['browser_outcome'], 'tabs_unchanged')
            send.assert_awaited_once()
            context = json.loads(decision_context(state))['browser_context']
            self.assertEqual(context['latest_tabs'], tabs)
            self.assertIsNone(context['latest_page'])
            state['current_task'] = {'tool_name': 'browser_open', 'task_id': 'open',
                                     'tool_args': {'url': 'https://chat.deepseek.com/'}}
            await browser_tool(state)
            self.assertEqual(send.await_args.args[1], {'kind': 'open', 'url': 'https://chat.deepseek.com/'})
            self.assertEqual(json.loads(decision_context(state))['browser_context']['latest_page']['tabId'], 2)
            state['current_task'] = {'tool_name': 'browser_tabs', 'task_id': 'tabs2', 'tool_args': {}}
            await browser_tool(state)
            self.assertEqual(send.await_count, 3)
            self.assertEqual(json.loads(decision_context(state))['browser_context']['latest_tabs'], [])
        self.broker.bind(IDENTITY, grant['sessionId'], 10, 'r2')
        self.assertIsNone(link.tabs)
        link.tabs = tabs
        link.close()
        self.assertIsNone(link.tabs)

    async def test_plain_model_reply_after_observation_completes_the_turn(self):
        from langchain_core.messages import AIMessage
        grant = self.broker.prepare(IDENTITY, 10)
        link = self.broker.owned(IDENTITY)
        link.socket = SimpleNamespace()
        self.broker.bind(IDENTITY, grant['sessionId'], 10, 'r1')
        link.results['read'] = json.dumps({'source': 'browser_observation', 'data': {'text': '库存明细'}})
        state = {**create_initial_state(7, '总结当前网页', []), 'browser_session_id': link.id,
                 'conversation_id': 10, 'run_id': 'r1', 'main_round': 1, 'task_results': {
                     'read': {'status': 'succeeded', 'kind': 'tool', 'actor': 'main',
                              'tool_name': 'browser_observe', 'result': '观察完成', 'private_context': True}}}
        text = '当前页面展示库存明细。'
        structured = SimpleNamespace(ainvoke=AsyncMock(return_value={
            'raw': AIMessage(content=text), 'parsed': None, 'parsing_error': None}))
        model = SimpleNamespace(with_structured_output=lambda *a, **k: structured)
        with (patch('app.services.browser_control.browser', self.broker),
              patch('app.graph.main_agent.get_llm', return_value=model),
              patch('app.graph.main_agent.assert_run', new_callable=AsyncMock)):
            update = await decide_main_action(state, visual={})
        self.assertEqual(update['main_action'], 'answer')
        self.assertEqual(update['final_reply'], text)
        self.assertEqual(update['main_decision']['answer_dependencies'], ['read'])
        structured.ainvoke.assert_awaited_once()
        structured.ainvoke.reset_mock()
        structured.ainvoke.return_value['raw'] = AIMessage(content='')
        model.ainvoke = AsyncMock(return_value=AIMessage(content=text))
        with (patch('app.services.browser_control.browser', self.broker),
              patch('app.graph.main_agent.get_llm', return_value=model),
              patch('app.graph.main_agent.assert_run', new_callable=AsyncMock)):
            recovered = await decide_main_action(state, visual={})
        self.assertEqual(recovered['final_reply'], text)
        self.assertEqual(structured.ainvoke.await_count, 2)
        model.ainvoke.assert_awaited_once()

        structured.ainvoke.reset_mock()
        structured.ainvoke.return_value = BrowserDecision(action='answer', user_reply=text)
        model.ainvoke.reset_mock()
        with (patch('app.services.browser_control.browser', self.broker),
              patch('app.graph.main_agent.get_llm', return_value=model),
              patch('app.graph.main_agent.assert_run', new_callable=AsyncMock)):
            normalized = await decide_main_action(state, visual={})
        self.assertEqual(normalized['final_reply'], text)
        self.assertEqual(normalized['main_decision']['answer_dependencies'], ['read'])
        self.assertIsNone(normalized['main_decision']['evidence_assessment'])
        structured.ainvoke.assert_awaited_once()
        model.ainvoke.assert_not_awaited()

    async def test_form_request_retries_with_only_browser_tools(self):
        grant = self.broker.prepare(IDENTITY, 10)
        self.broker.owned(IDENTITY).socket = SimpleNamespace()
        self.broker.bind(IDENTITY, grant['sessionId'], 10, 'r1')
        state = {**create_initial_state(7, '帮我填牛客那个页面的表格，姓名张三，汉族', []),
                 'browser_session_id': grant['sessionId'], 'conversation_id': 10, 'run_id': 'r1'}
        structured = SimpleNamespace(ainvoke=AsyncMock(side_effect=[
            {'action': 'call_tool', 'tool_call': {'name': 'read_editor', 'args': {}}},
            {'action': 'call_tool', 'tool_call': {'name': 'browser_tabs', 'args': {}}},
        ]))
        model = SimpleNamespace(with_structured_output=Mock(return_value=structured))
        with (patch('app.graph.main_agent.get_llm', return_value=model),
              patch('app.graph.main_agent.assert_run', new_callable=AsyncMock),
              patch('app.services.browser_control.browser', self.broker)):
            update = await decide_main_action(state, visual={})
        model.with_structured_output.assert_called_once_with(BrowserDecision, method='function_calling', include_raw=True)
        self.assertEqual(update['plan']['tasks'][0]['tool_name'], 'browser_tabs')
        self.assertEqual(update['decision_contract_audit']['last_outcome'], 'repaired')

    async def test_gemini_turn_searches_then_uses_browser_and_keeps_public_evidence(self):
        grant = self.broker.prepare(IDENTITY, 10)
        link = self.broker.owned(IDENTITY)
        link.socket = SimpleNamespace()
        self.broker.bind(IDENTITY, grant['sessionId'], 10, 'r1')
        state = {**create_initial_state(7, '先站内查借阅规则，再查看已打开的网页核对', []),
                 'browser_session_id': link.id, 'conversation_id': 10, 'run_id': 'r1'}
        citation = {'id': 'source:1', 'articleId': '42', 'excerpt': '站内资料显示借期为14天。'}
        assessment = {'reason': '站内资料与页面可组合使用', 'selected_ids': [citation['id']], 'adequacy': 'sufficient'}
        decisions = [
            MainDecision(action='call_tool', tool_call={'name': 'search_knowledge', 'args': {'query': '借阅规则'}}),
            MainDecision(action='call_tool', tool_call={'name': 'browser_observe', 'args': {}},
                         evidence_assessment=assessment),
            MainDecision(action='answer', user_reply='站内资料显示借期为14天[source:1]，网页也写了14天。',
                         answer_dependencies=['tool_1', 'tool_2'], evidence_assessment=assessment),
        ]
        structured = SimpleNamespace(ainvoke=AsyncMock(side_effect=[
            {'raw': AIMessage(content=decision.model_dump_json(by_alias=True), response_metadata={'finish_reason': 'STOP'})}
            for decision in decisions]))
        model = SimpleNamespace(with_structured_output=Mock(return_value=structured))
        with (use_llm_provider('gemini-neon'), patch('app.services.browser_control.browser', self.broker),
              patch('app.graph.main_agent.get_llm', return_value=model),
              patch('app.graph.main_agent.assert_run', new_callable=AsyncMock)):
            first = await decide_main_action(state, visual={})
            self.assertEqual(first['plan']['tasks'][0]['tool_name'], 'search_knowledge')
            public_result = {'status': 'succeeded', 'kind': 'search', 'actor': 'main', 'retrieval_target': 'knowledge',
                             'result': citation['excerpt'], 'citations': [citation],
                             'retrieval_report': {'assessment_owner': 'main', 'platform': {'status': 'found'}}}
            state.update(first, task_results={'tool_1': public_result})
            second = await decide_main_action(state, visual={})
            self.assertEqual(second['plan']['tasks'][0]['tool_name'], 'browser_observe')
            link.results['tool_2'] = json.dumps({'source': 'browser_observation', 'data': {'text': '借期14天'}})
            state.update(second, task_results={'tool_1': public_result, 'tool_2': {
                'status': 'succeeded', 'kind': 'tool', 'actor': 'main', 'tool_name': 'browser_observe',
                'result': '观察完成', 'browser_outcome': 'observe', 'private_context': True}})
            final = await decide_main_action(state, visual={})
            sent_context = json.loads(structured.ainvoke.await_args.args[0][1].content)
            controls = decisions[-1].model_dump(by_alias=True)
            streamed_citations, _ = validate_answer_stream_controls(state, sent_context, controls)
            self.assertEqual(streamed_citations, [citation])
            denied = {**state, 'browser_session_id': 'other'}
            with self.assertRaises(ActionContractError):
                preflight_action(denied, decisions[1], 3)
            with self.assertRaises(ActionContractError):
                preflight_action(state, decisions[-1].model_copy(update={'constraint_overrides': ['x']}), 3)
        self.assertEqual(final['main_decision']['answer_dependencies'], ['tool_1', 'tool_2'])
        self.assertEqual(final['citations'], [citation])
        self.assertIn('网页也写了14天', final['final_reply'])
        self.assertEqual(structured.ainvoke.await_count, 3)

    async def test_initial_browser_request_allows_validated_context_and_reports_specific_rejection_fields(self):
        from app.models.task_context import TaskContextPatch

        prev_result = {'status': 'succeeded', 'kind': 'search', 'actor': 'main', 'result': '上次的结论', 'citations': []}
        state = create_initial_state(7, '问下豆包呢', [])
        state.update(
            browser_on_demand=True,
            task_context={
                'version': 1, 'active_requirements': [], 'revoked_requirements': [], 'decisions': [],
                'pending_items': [{'text': '保留待办', 'confirmation': 'agent_proposal'}],
                'open_questions': [{'text': '保留未决问题', 'confirmation': 'agent_proposal'}],
            },
            previous_run={'reusable_results': {'prev_1': prev_result}},
        )
        assessment = {'adequacy': 'none', 'selected_ids': [], 'reason': '需要打开豆包网页确认'}
        follow_up = MainDecision(
            action='call_tool',
            tool_call={'name': 'browser_open', 'args': {'url': 'https://www.doubao.com/chat/'}},
            task_context_patch=TaskContextPatch(goal_quote='问下豆包呢'),
            reuse_previous_results=['prev_1'],
            progress_note='打开豆包网页继续提问',
            evidence_assessment=assessment,
        )
        structured = SimpleNamespace(ainvoke=AsyncMock(return_value={
            'raw': AIMessage(content=follow_up.model_dump_json(by_alias=True), response_metadata={'finish_reason': 'STOP'})
        }))
        model = SimpleNamespace(with_structured_output=Mock(return_value=structured))
        with (use_llm_provider('gemini-neon'), patch('app.services.browser_control.browser', self.broker),
              patch('app.graph.main_agent.get_llm', return_value=model),
              patch('app.graph.main_agent.assert_run', new_callable=AsyncMock)):
            out = await decide_main_action(state, visual={})
        self.assertEqual(out['main_action'], 'request_browser')
        self.assertEqual(out['browser_request']['origin'], 'https://www.doubao.com')
        self.assertEqual(out['task_context']['goal']['quote'], '问下豆包呢')
        for key in ('pending_items', 'open_questions'):
            self.assertEqual(out['task_context'][key], state['task_context'][key])
        self.assertIn('prev_1', out['task_results'])

        empty_patch_decision = follow_up.model_copy(update={'task_context_patch': TaskContextPatch(), 'reuse_previous_results': []})
        preflight_action(state, empty_patch_decision, 1)

        connected_state = {**state, 'browser_session_id': 'session-1'}
        preflight_action(connected_state, empty_patch_decision, 2)
        clear_pending = empty_patch_decision.model_copy(update={'task_context_patch': TaskContextPatch(pending_items=[])})
        with self.assertRaises(ActionContractError) as exc_clear:
            preflight_action(connected_state, clear_pending, 2)
        self.assertEqual(exc_clear.exception.fields, ('task_context_patch',))
        with self.assertRaises(ActionContractError) as exc_ctx:
            preflight_action(connected_state, follow_up, 2)
        self.assertEqual(exc_ctx.exception.reason, 'browser_session_restricted')
        self.assertEqual(exc_ctx.exception.fields, ('task_context_patch', 'reuse_previous_results'))

        bad_request = follow_up.model_copy(update={'constraint_overrides': ['c1']})
        bad_state = {**state, 'active_constraints': [{'id': 'c1', 'text': '仅参考站内资料'}]}
        failing = SimpleNamespace(ainvoke=AsyncMock(return_value={
            'raw': AIMessage(content=bad_request.model_dump_json(by_alias=True), response_metadata={'finish_reason': 'STOP'})
        }))
        failing_model = SimpleNamespace(with_structured_output=Mock(return_value=failing))
        with (use_llm_provider('gemini-neon'), patch('app.services.browser_control.browser', self.broker),
              patch('app.graph.main_agent.get_llm', return_value=failing_model),
              patch('app.graph.main_agent.assert_run', new_callable=AsyncMock)):
            stopped = await decide_main_action(bad_state, visual={})
        failure = stopped['decision_contract_audit']['failures'][0]
        self.assertEqual(failure['stage'], 'action_parameters')
        self.assertEqual(failure['issues'][0]['reason'], 'browser_request_restricted')
        self.assertEqual(failure['issues'][0]['fields'], ['constraint_overrides'])
        self.assertEqual(failure['controls']['constraint_overrides']['present'], True)
        self.assertEqual(failure['controls']['constraint_overrides']['length'], 1)

    async def test_browser_handover_pauses_with_reason_and_resumes_same_run(self):
        from langgraph.checkpoint.memory import InMemorySaver
        from langgraph.types import Command
        from app.graph.builder import _build_graph
        from app.services.run_service import interrupt_payload

        rid = str(uuid4())
        pause_id = str(uuid4())
        ws = Socket()

        @asynccontextmanager
        async def subscribe(identity):
            yield asyncio.Event()

        with (patch.object(settings, 'BROWSER_EXTENSION_ID', 'a' * 32),
              patch.object(sessions, 'subscribe', subscribe),
              patch('app.services.browser_control.browser', self.broker),
              patch('app.graph.staged_runtime.assert_run', new_callable=AsyncMock)):
            grant = self.broker.prepare(IDENTITY, 10, authorization=(rid, str(uuid4())))
            ws.incoming.put_nowait({
                'type': 'hello', 'version': 1, 'ticket': grant['ticket'], 'multiTab': True,
                'runFinished': True, 'browserResume': True, 'browserWait': True, 'browserScoped': True,
            })
            socket_task = asyncio.create_task(self.broker.socket(ws))
            try:
                ready = await asyncio.wait_for(ws.sent.get(), 2)
                self.assertEqual(ready['type'], 'ready')
                link = self.broker.owned(IDENTITY)
                link.allowed_origins.add('https://www.doubao.com')
                link.active_origin = 'https://www.doubao.com'
                self.broker.bind(IDENTITY, link.id, 10, rid)

                async def extension_responder():
                    # The first graph tool can initialize the tokenizer before dispatch.
                    cmd = await asyncio.wait_for(ws.sent.get(), 10)
                    self.assertEqual(cmd['action'], {'kind': 'handover'})
                    ws.incoming.put_nowait({'type': 'result', 'actionId': cmd['actionId'],
                                            'status': 'user_takeover', 'pauseId': pause_id})
                    resume_cmd = await asyncio.wait_for(ws.sent.get(), 2)
                    self.assertEqual(resume_cmd['action'], {'kind': 'resume', 'pauseId': pause_id})
                    ws.incoming.put_nowait({'type': 'result', 'actionId': resume_cmd['actionId'], 'status': 'ok'})
                    obs_cmd = await asyncio.wait_for(ws.sent.get(), 2)
                    self.assertEqual(obs_cmd['action']['kind'], 'observe')
                    ws.incoming.put_nowait({'type': 'result', 'actionId': obs_cmd['actionId'], 'status': 'ok', 'snapshot': {
                        'id': 'snap-after-login', 'tabId': 9, 'documentId': 'doc-2', 'origin': 'https://www.doubao.com',
                        'path': '/chat/', 'title': '豆包', 'fields': [{'id': 'f1', 'label': '输入框', 'type': 'textarea'}],
                        'buttons': [{'id': 'b1', 'label': '发送', 'type': 'button'}], 'text': '已登录',
                    }})

                responder = asyncio.create_task(extension_responder())
                calls = []

                async def fake_main(state):
                    calls.append(state.get('browser_resumed_pause_id'))
                    if not state.get('browser_resumed_pause_id'):
                        return {
                            'main_round': 1, 'main_action': 'call_tool',
                            'plan': {'tasks': [{'task_id': 'tool_1', 'kind': 'tool', 'actor': 'main',
                                                'tool_name': 'browser_handover',
                                                'tool_args': {'reason': '豆包需要先登录，请完成后交还继续'},
                                                'instruction': '暂停并请用户处理网页'}]},
                            'action_task_ids': ['tool_1'],
                        }
                    return {'main_action': 'answer', 'final_reply': '已登录并拿到豆包回答。'}

                with (patch('app.graph.builder.main_agent_node', side_effect=fake_main),
                      patch('app.graph.staged_runtime.run_repository', SimpleNamespace(event=AsyncMock()))):
                    graph = _build_graph().compile(checkpointer=InMemorySaver())
                    cfg = {'configurable': {'thread_id': 'handover-1'}}
                    state = create_initial_state(7, '问下豆包呢', [])
                    state.update(conversation_id=10, run_id=rid, browser_session_id=link.id, browser_on_demand=True)
                    await graph.ainvoke(state, cfg)
                    paused = await graph.aget_state(cfg)
                    payload = interrupt_payload(paused)
                    self.assertEqual(payload['kind'], 'browser_takeover')
                    self.assertEqual(payload['pauseId'], pause_id)
                    self.assertEqual(payload['message'], '豆包需要先登录，请完成后交还继续')
                    self.assertEqual(payload['target']['origin'], 'https://www.doubao.com')

                    ack = await send_action(link, {'kind': 'resume', 'pauseId': pause_id})
                    self.assertEqual(ack.status, 'ok')
                    self.assertIsNone(link.pause_reason)
                    resume_cfg = {'configurable': {'thread_id': 'handover-1', 'browser_resume_pause_id': pause_id}}
                    await graph.ainvoke(Command(resume={'pauseId': pause_id}), resume_cfg)
                    done = await graph.aget_state(resume_cfg)
                    self.assertEqual(done.values['final_reply'], '已登录并拿到豆包回答。')
                    self.assertEqual(calls, [None, pause_id])
                await responder
            finally:
                link = self.broker.owned(IDENTITY)
                if link:
                    link.close()
                ws.incoming.put_nowait(None)
                await socket_task

    async def test_scrolling_can_repeat_within_the_regular_round_budget(self):
        decision = MainDecision(action='call_tool', tool_call={'name': 'browser_scroll', 'args': {'dy': 400}})
        state = create_initial_state(7, '向下滚动两次', [])
        first = validate_action(state, decision, 1)
        second = validate_action({**state, 'action_history': first['action_history'],
                                  'task_results': {'tool_1': {'status': 'succeeded'}}}, decision, 2)
        self.assertEqual(second['action_task_ids'], ['tool_2'])

    async def test_wait_negotiates_extension_support_and_reads_streaming_page_updates(self):
        @asynccontextmanager
        async def subscribe(identity):
            yield asyncio.Event()

        for native in (False, True):
            with (self.subTest(native=native),
                  patch.object(settings, 'BROWSER_EXTENSION_ID', 'a' * 32),
                  patch.object(sessions, 'subscribe', subscribe),
                  patch('app.services.browser_control.browser', self.broker),
                  patch('app.graph.staged_runtime.assert_run', new_callable=AsyncMock)):
                grant = self.broker.prepare(IDENTITY, 10)
                socket = Socket()
                hello = {'type': 'hello', 'version': 1, 'ticket': grant['ticket']}
                if native:
                    hello['browserWait'] = True
                socket.incoming.put_nowait(hello)
                connection = asyncio.create_task(self.broker.socket(socket))
                try:
                    await asyncio.wait_for(socket.sent.get(), 2)
                    self.broker.bind(IDENTITY, grant['sessionId'], 10, 'r1')
                    state = {'browser_session_id': grant['sessionId'], 'conversation_id': 10,
                             'user_id': 7, 'run_id': 'r1', 'current_task': {
                                 'tool_name': 'browser_wait', 'task_id': 'wait', 'tool_args': {'durationMs': 2500},
                             }}
                    link = self.broker.for_run(state)
                    snapshot = {'id': 'old', 'tabId': 1, 'text': '正在生成'}
                    link.snapshot = snapshot
                    tool = asyncio.create_task(browser_tool(state))
                    try:
                        command = await asyncio.wait_for(socket.sent.get(), 2)
                        if native:
                            self.assertEqual(command['action'], {'kind': 'wait', 'durationMs': 2500})
                        else:
                            self.assertEqual(command['action'], {'kind': 'observe'})
                            socket.incoming.put_nowait({'type': 'result', 'actionId': command['actionId'],
                                                        'status': 'ok', 'snapshot': {**snapshot, 'id': 'same-content'}})
                            command = await asyncio.wait_for(socket.sent.get(), 2)
                            self.assertEqual(command['action'], {'kind': 'observe'})
                        socket.incoming.put_nowait({'type': 'result', 'actionId': command['actionId'],
                                                    'status': 'wait_changed' if native else 'ok',
                                                    'snapshot': {**snapshot, 'id': 'fresh', 'text': '回复已更新'}})
                        self.assertEqual((await asyncio.wait_for(tool, 2))['browser_outcome'], 'wait_changed')
                        self.assertIn('回复已更新', link.results['wait'])
                    finally:
                        tool.cancel()
                        await asyncio.gather(tool, return_exceptions=True)
                finally:
                    connection.cancel()
                    await asyncio.gather(connection, return_exceptions=True)

    async def test_unchanged_page_does_not_loop_on_new_snapshot_ids(self):
        grant = self.broker.prepare(IDENTITY, 10)
        link = self.broker.owned(IDENTITY)
        link.socket = SimpleNamespace()
        self.broker.bind(IDENTITY, grant['sessionId'], 10, 'r1')
        page = {'id': 'old', 'tabId': 1, 'text': '简历', 'fields': []}
        link.snapshot = page
        state = {**create_initial_state(7, '填写当前简历', []), 'browser_session_id': link.id,
                 'conversation_id': 10, 'run_id': 'r1', 'action_task_ids': ['read'],
                 'current_task': {'tool_name': 'browser_observe', 'task_id': 'read', 'tool_args': {}}}
        with (patch('app.services.browser_control.browser', self.broker),
              patch('app.graph.staged_runtime.assert_run', new_callable=AsyncMock),
              patch('app.services.browser_control.send_action', new_callable=AsyncMock) as send):
            send.side_effect = [SimpleNamespace(status='ok', snapshot={**page, 'id': key})
                                for key in ('new1', 'new2')]
            self.assertEqual((await browser_tool(state))['browser_outcome'], 'page_unchanged')
            self.assertEqual((await browser_tool(state))['browser_outcome'], 'page_unchanged')
            limited = await browser_tool(state)
            self.assertEqual(limited['browser_outcome'], 'observe_limit')
            self.assertEqual(send.await_count, 2)
            self.assertEqual(link.snapshot['id'], 'new2')
            state['task_results'] = {'read': limited}
            observe = MainDecision(action='call_tool', tool_call={'name': 'browser_observe', 'args': {}})
            scroll = MainDecision(action='call_tool', tool_call={'name': 'browser_scroll', 'args': {'dy': 400}})
            self.assertEqual(validate_action(state, observe, 4)['backend_boundary']['reason_code'],
                             'browser_observe_limit')
            self.assertEqual(validate_action(state, scroll, 4)['action_task_ids'], ['tool_4'])
            wait = MainDecision(action='call_tool', tool_call={'name': 'browser_wait', 'args': {'durationMs': 2000}})
            self.assertEqual(validate_action(state, wait, 4)['action_task_ids'], ['tool_4'])
            link.supports_wait = True
            send.side_effect = [SimpleNamespace(status='wait_changed', snapshot={**page, 'id': 'new3', 'text': '编辑简历'}),
                                SimpleNamespace(status='ok', snapshot={**page, 'id': 'new4', 'text': '姓名'})]
            state['current_task']['tool_name'] = 'browser_wait'
            state['current_task']['tool_args'] = {'durationMs': 2000}
            self.assertEqual((await browser_tool(state))['browser_outcome'], 'wait_changed')
            send.assert_awaited_with(link, {'kind': 'wait', 'durationMs': 2000})
            self.assertEqual(link.snapshot['id'], 'new3')
            state['current_task']['tool_name'] = 'browser_observe'
            state['current_task']['tool_args'] = {}
            self.assertEqual((await browser_tool(state))['browser_outcome'], 'observe')

    async def test_scroll_stops_after_two_moves_without_new_content(self):
        grant = self.broker.prepare(IDENTITY, 10)
        link = self.broker.owned(IDENTITY)
        link.socket = SimpleNamespace()
        self.broker.bind(IDENTITY, grant['sessionId'], 10, 'r1')
        page = {'id': 'old', 'tabId': 1, 'text': '同一屏内容'}
        link.snapshot = page
        task = {'tool_name': 'browser_scroll', 'task_id': 'scroll', 'tool_args': {'dy': 400}}
        state = {**create_initial_state(7, '读取网页', []), 'browser_session_id': link.id,
                 'conversation_id': 10, 'run_id': 'r1', 'current_task': task}
        with (patch('app.services.browser_control.browser', self.broker),
              patch('app.graph.staged_runtime.assert_run', new_callable=AsyncMock),
              patch('app.services.browser_control.send_action', new_callable=AsyncMock) as send):
            send.side_effect = [
                SimpleNamespace(status='ok', snapshot={**page, 'id': 'moved', 'scroll': {'top': 400}}),
                SimpleNamespace(status='no_change', snapshot=None),
                SimpleNamespace(status='ok', snapshot={**page, 'id': 'reverse', 'text': '另一屏内容'}),
                SimpleNamespace(status='ok', snapshot={**page, 'id': 'next', 'text': '新读到的段落'}),
            ]
            self.assertEqual((await browser_tool(state))['browser_outcome'], 'scroll_unchanged')
            self.assertEqual((await browser_tool(state))['browser_outcome'], 'no_change')
            self.assertEqual((await browser_tool(state))['browser_outcome'], 'scroll_stalled')
            self.assertEqual(send.await_count, 2)
            task['tool_args'] = {'dy': -400}
            self.assertEqual((await browser_tool(state))['browser_outcome'], 'scroll')
            task['tool_args'] = {'dy': 400}
            self.assertEqual((await browser_tool(state))['browser_outcome'], 'scroll')

    async def test_clock_updates_do_not_reopen_stalled_direction_without_scroll_progress(self):
        grant = self.broker.prepare(IDENTITY, 10)
        link = self.broker.owned(IDENTITY)
        link.socket = SimpleNamespace()
        self.broker.bind(IDENTITY, grant['sessionId'], 10, 'r1')
        page = {'id': 'old', 'tabId': 1, 'text': '时钟 10:00:00',
                'scroll': {'top': 400, 'max': 400, 'remaining': 0}}
        link.snapshot = page
        task = {'tool_name': 'browser_scroll', 'task_id': 'scroll', 'tool_args': {'dy': 400}}
        state = {**create_initial_state(7, '读取网页', []), 'browser_session_id': link.id,
                 'conversation_id': 10, 'run_id': 'r1', 'current_task': task}
        with (patch('app.services.browser_control.browser', self.broker),
              patch('app.graph.staged_runtime.assert_run', new_callable=AsyncMock),
              patch('app.services.browser_control.send_action', new_callable=AsyncMock) as send):
            send.side_effect = [
                SimpleNamespace(status='ok', snapshot={**page, 'id': 'tick1', 'text': '时钟 10:00:01'}),
                SimpleNamespace(status='no_change', snapshot=None),
                SimpleNamespace(status='ok', snapshot={**page, 'id': 'tick2', 'text': '时钟 10:00:02'}),
                SimpleNamespace(status='ok', snapshot={**page, 'id': 'expanded', 'text': '新增了一屏',
                                'scroll': {'top': 400, 'max': 800, 'remaining': 400}}),
                SimpleNamespace(status='ok', snapshot={**page, 'id': 'bottom', 'text': '新增段落',
                                'scroll': {'top': 800, 'max': 800, 'remaining': 0}}),
            ]
            self.assertEqual((await browser_tool(state))['browser_outcome'], 'scroll_unchanged')
            self.assertEqual((await browser_tool(state))['browser_outcome'], 'no_change')
            task.update(tool_name='browser_observe', tool_args={})
            self.assertEqual((await browser_tool(state))['browser_outcome'], 'observe')
            task.update(tool_name='browser_scroll', tool_args={'dy': 400})
            self.assertEqual((await browser_tool(state))['browser_outcome'], 'scroll_stalled')
            self.assertEqual(send.await_count, 3)
            task.update(tool_name='browser_observe', tool_args={})
            self.assertEqual((await browser_tool(state))['browser_outcome'], 'observe')
            task.update(tool_name='browser_scroll', tool_args={'dy': 400})
            self.assertEqual((await browser_tool(state))['browser_outcome'], 'scroll')

    async def test_long_wait_extends_deadline_and_propagates_wait_settled(self):
        import time
        from pydantic import ValidationError

        decision = MainDecision(action='call_tool', tool_call={'name': 'browser_wait', 'args': {'durationMs': 10000}})
        self.assertEqual(decision.tool_call.args.durationMs, 10000)
        with self.assertRaises(ValidationError):
            MainDecision(action='call_tool', tool_call={'name': 'browser_wait', 'args': {'durationMs': 10001}})

        @asynccontextmanager
        async def subscribe(identity):
            yield asyncio.Event()

        with (patch.object(settings, 'BROWSER_EXTENSION_ID', 'a' * 32),
              patch.object(sessions, 'subscribe', subscribe),
              patch('app.services.browser_control.browser', self.broker),
              patch('app.graph.staged_runtime.assert_run', new_callable=AsyncMock)):
            grant = self.broker.prepare(IDENTITY, 10)
            socket = Socket()
            socket.incoming.put_nowait({'type': 'hello', 'version': 1, 'ticket': grant['ticket'], 'browserWait': True})
            connection = asyncio.create_task(self.broker.socket(socket))
            try:
                await asyncio.wait_for(socket.sent.get(), 2)
                self.broker.bind(IDENTITY, grant['sessionId'], 10, 'r1')
                state = {'browser_session_id': grant['sessionId'], 'conversation_id': 10,
                         'user_id': 7, 'run_id': 'r1', 'current_task': {
                             'tool_name': 'browser_wait', 'task_id': 'wait', 'tool_args': {'durationMs': 10000},
                         }}
                before_ms = int(time.time() * 1000)
                tool = asyncio.create_task(browser_tool(state))
                try:
                    command = await asyncio.wait_for(socket.sent.get(), 2)
                    self.assertEqual(command['action'], {'kind': 'wait', 'durationMs': 10000})
                    self.assertGreaterEqual(command['deadlineMs'] - before_ms, 13000)
                    socket.incoming.put_nowait({'type': 'result', 'actionId': command['actionId'],
                                                'status': 'wait_settled',
                                                'snapshot': {'id': 'settled1', 'tabId': 1, 'text': '完整回复'}})
                    result = await asyncio.wait_for(tool, 2)
                    self.assertEqual(result['browser_outcome'], 'wait_settled')
                    self.assertIn('稳定', result['result'])
                finally:
                    tool.cancel()
                    await asyncio.gather(tool, return_exceptions=True)
            finally:
                connection.cancel()
                await asyncio.gather(connection, return_exceptions=True)

    async def test_duplicate_fill_after_submit_on_same_document_is_blocked(self):
        from app.graph.main_agent import decision_context

        grant = self.broker.prepare(IDENTITY, 10)
        link = self.broker.owned(IDENTITY)
        link.socket = SimpleNamespace()
        self.broker.bind(IDENTITY, grant['sessionId'], 10, 'r1')
        base_page = {
            'id': 's1', 'tabId': 1, 'documentId': 'doc-1', 'origin': 'https://chat.deepseek.com', 'path': '/a/chat/s/1',
            'title': 'DeepSeek', 'text': '对话页', 'scroll': {'top': 0, 'max': 2400, 'remaining': 2400},
            'fields': [{'id': 'f0', 'label': '给 DeepSeek 发送消息', 'type': 'textarea'}], 'buttons': [],
        }
        link.snapshot = base_page
        state = {**create_initial_state(7, '去 DeepSeek 问山东科技大学怎么样', []), 'browser_session_id': link.id,
                 'conversation_id': 10, 'run_id': 'r1', 'action_task_ids': ['t1'],
                 'current_task': {'tool_name': 'browser_fill', 'task_id': 't1',
                                  'tool_args': {'snapshotId': 's1', 'fields': [{'elementId': 'f0', 'text': '山东科技大学怎么样'}]}}}
        with (patch('app.services.browser_control.browser', self.broker),
              patch('app.graph.staged_runtime.assert_run', new_callable=AsyncMock),
              patch('app.services.browser_control.send_action', new_callable=AsyncMock) as send):
            send.side_effect = [
                SimpleNamespace(status='ok', snapshot={**base_page, 'id': 's2'}),
                SimpleNamespace(status='ok', snapshot={**base_page, 'id': 's3'}),
                SimpleNamespace(status='ok', snapshot={**base_page, 'id': 's4'}),
            ]
            self.assertEqual((await browser_tool(state))['browser_outcome'], 'filled')
            state['current_task'] = {'tool_name': 'browser_keypress', 'task_id': 't2',
                                     'tool_args': {'snapshotId': 's2', 'elementId': 'f0', 'key': 'Enter'}}
            self.assertEqual((await browser_tool(state))['browser_outcome'], 'key_pressed')
            ctx = json.loads(decision_context(state))
            self.assertEqual(ctx['browser_context']['submitted_inputs'],
                             [{'label': '给 DeepSeek 发送消息', 'text': '山东科技大学怎么样'}])
            self.assertEqual(ctx['browser_context']['latest_page']['scroll']['remaining'], 2400)

            state['current_task'] = {'tool_name': 'browser_fill', 'task_id': 't3',
                                     'tool_args': {'snapshotId': 's3', 'fields': [{'elementId': 'f0', 'text': '山东科技大学怎么样'}]}}
            blocked = await browser_tool(state)
            self.assertEqual(blocked['browser_outcome'], 'already_submitted')
            self.assertEqual(send.await_count, 2)

            state['current_task'] = {'tool_name': 'browser_fill', 'task_id': 't4',
                                     'tool_args': {'snapshotId': 's3', 'fields': [{'elementId': 'f0', 'text': '中国海洋大学怎么样'}]}}
            self.assertEqual((await browser_tool(state))['browser_outcome'], 'filled')
            self.assertEqual(send.await_count, 3)

    async def test_browser_step_budget_includes_a_final_main_decision(self):
        from app.graph.main_agent import decision_context, remaining_main_rounds

        decision = MainDecision(action='call_tool', tool_call={'name': 'browser_observe', 'args': {}})
        state = create_initial_state(7, '查看网页', [])
        result = {'status': 'succeeded', 'tool_name': 'browser_observe'}
        with (patch.object(settings, 'BROWSER_MAX_STEPS', 24),
              patch.object(settings, 'MAIN_MAX_ROUNDS', 8),
              patch.object(settings, 'MAIN_MAX_TASKS', 8)):
            state.update(main_round=8, task_results={f'tool_{i}': result for i in range(1, 9)})
            self.assertEqual(remaining_main_rounds(state), 0)
            self.assertIn('任务数量上限', validate_action(state, decision, 9)['stop_reason'])

            state['browser_session_id'] = 'browser-session'
            self.assertEqual(validate_action(state, decision, 9)['action_task_ids'], ['tool_9'])

            state.update(main_round=23, task_results={f'tool_{i}': result for i in range(1, 24)})
            self.assertEqual(validate_action(state, decision, 24)['action_task_ids'], ['tool_24'])
            state['task_results']['tool_24'] = result
            state['main_round'] = 24
            self.assertEqual(remaining_main_rounds(state), 1)
            self.assertIn('任务数量上限', validate_action(state, decision, 25)['stop_reason'])
            context = json.loads(decision_context({**state, 'task_results': {}}))
            self.assertEqual(context['remaining_rounds'], 1)
            self.assertEqual(context['remaining_tasks'], 24)
            state['main_round'] = 25
            self.assertEqual(remaining_main_rounds(state), 0)

    async def test_stale_fill_refreshes_snapshot_without_consuming_recovery(self):
        grant = self.broker.prepare(IDENTITY, 10)
        link = self.broker.owned(IDENTITY)
        link.socket = SimpleNamespace()
        self.broker.bind(IDENTITY, grant['sessionId'], 10, 'r1')
        link.snapshot = {'id': 'old', 'tabId': 1, 'path': '/chat', 'fields': [{'id': 'f0', 'label': '发消息'}]}
        refreshed = {'id': 'fresh', 'tabId': 1, 'path': '/chat/new', 'fields': [{'id': 'f0', 'label': '发消息'}]}
        state = {'browser_session_id': link.id, 'conversation_id': 10, 'user_id': 7, 'run_id': 'r1',
                 'correction_count': 0, 'main_round': 2, 'main_action': 'call_tool',
                 'current_task': {'tool_name': 'browser_fill', 'task_id': 'fill_1',
                                  'tool_args': {'snapshotId': 'old', 'fields': [{'elementId': 'f0', 'text': '测试问题'}]}}}
        with (patch('app.services.browser_control.browser', self.broker),
              patch('app.graph.staged_runtime.assert_run', new_callable=AsyncMock),
              patch('app.services.browser_control.send_action', new=AsyncMock(
                  return_value=SimpleNamespace(status='stale_snapshot', snapshot=refreshed)))):
            result = await browser_tool(state)
        self.assertEqual((result['status'], result['browser_outcome']), ('succeeded', 'page_refreshed'))
        self.assertIn('未填写表单', result['result'])
        self.assertEqual(link.snapshot['id'], 'fresh')
        self.assertEqual(observe(state, {'fill_1': result})['correction_count'], 0)
