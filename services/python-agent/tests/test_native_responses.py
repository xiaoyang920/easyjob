"""Protocol tests for provider-native search, including the SDK's real wire format."""
import json
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

import httpx
from langchain_core.messages import AIMessageChunk, HumanMessage

from app.config import get_llm, settings, use_llm_provider
from app.graph import native_main_agent as native, native_responses
from app.rpc import blog_client
from app.security.delegation import current_identity
from app.services.answer_stream import DirectAnswerStream
from test_native_tool_loop import StreamingModel, streamed_graph, tool
from test_native_workflows import response, workflow_state


def search_block(query='余额', cid='search-1'):
    return {'type': 'tool_search_call', 'call_id': cid, 'execution': 'client',
            'status': 'completed', 'arguments': {'query': query}}


def search(query='余额', cid='search-1'):
    return [AIMessageChunk(content=[search_block(query, cid)])]


class NativeResponsesTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(use_llm_provider('deepseek'))
        self.enterContext(patch.multiple(settings, DEEPSEEK_MODEL='deepseek-flash', DEEPSEEK_API_KEY='offline',
            DEEPSEEK_BASE_URL='https://api.deepseek.com/v1', DEEPSEEK_RESPONSES_ENABLED=True,
            DYNAMIC_TOOLS_ENABLED=True, PRIVATE_TOOLS_ENABLED=True, COINS_ENABLED=True, ORDERS_ENABLED=True))
        self.addCleanup(current_identity.reset, current_identity.set({'user_id': 7, 'sid': 'a'*64, 'version': 1}))

    def test_model_endpoint_and_rollback(self):
        self.assertTrue(native_responses.supported())
        for opts in ({'DEEPSEEK_MODEL': 'deepseek-v4-pro'}, {'DEEPSEEK_RESPONSES_ENABLED': False},
                     {'DEEPSEEK_BASE_URL': 'https://other.invalid/v1'}):
            with patch.multiple(settings, **opts):
                self.assertFalse(native_responses.supported())
        with use_llm_provider('gemini'):
            self.assertFalse(native_responses.supported())

    async def test_real_sdk_pairs_search_and_direct_call_with_fixed_prefix(self):
        captured = []
        items = [search_block() | {'id': 'tsc_1'},
                 {'type': 'function_call', 'call_id': 'call-1', 'id': 'fc_1', 'status': 'completed',
                  'name': 'get_my_coins', 'arguments': '{}'},
                 {'type': 'message', 'id': 'msg_1', 'role': 'assistant', 'status': 'completed',
                  'content': [{'type': 'output_text', 'text': '137 枚硬币。', 'annotations': []}]}]

        def respond(request):
            self.assertEqual('/v1/responses', request.url.path)
            captured.append(json.loads(request.content))
            return httpx.Response(200, json={'id': 'resp_1', 'created_at': 1, 'object': 'response',
                'model': 'deepseek-flash', 'status': 'completed', 'output': [items[len(captured)-1]],
                'usage': {'input_tokens': 100, 'input_tokens_details': {'cached_tokens': 64},
                          'output_tokens': 10, 'output_tokens_details': {'reasoning_tokens': 0}, 'total_tokens': 110}})

        state = workflow_state('查询我的余额', native_answer_strategy='direct')
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            with patch.object(native, 'get_llm', side_effect=lambda **kw: get_llm(http_async_client=client, **kw)), \
                    patch.object(blog_client, 'read_coins', AsyncMock(return_value={'balance': 137})) as read:
                state |= await native.native_main_node(state)
                self.assertEqual(['get_my_coins'], state['native_discovered_tools'])
                state |= await native.native_main_node(state)
                self.assertEqual('get_my_coins', state['native_pending_calls'][0]['name'])
                state |= await native.native_execute_tools(state)
                state |= await native.native_main_node(state)
        read.assert_awaited_once_with(7)
        self.assertEqual('137 枚硬币。', state['final_reply'])
        self.assertEqual(3, len(captured))
        self.assertEqual(1, len({json.dumps(r['tools']) for r in captured}))
        first, second, third = captured
        self.assertFalse(first['store'])
        self.assertEqual({'effort': 'none'}, first['reasoning'])
        self.assertNotIn('thinking', first)
        names = [s.get('name', s['type']) for s in first['tools']]
        self.assertTrue({'search_knowledge', 'read_task_result', 'tool_search'} <= set(names))
        self.assertTrue({'execute_tool', 'search_tools', 'get_my_coins'}.isdisjoint(names))
        pair = second['input'][-3:-1]
        self.assertEqual(['tool_search_call', 'tool_search_output'], [item['type'] for item in pair])
        self.assertEqual(['search-1'] * 2, [item['call_id'] for item in pair])
        self.assertEqual([{'type': 'function', **native.registered_tool_schema('get_my_coins')}], pair[1]['tools'])
        self.assertEqual(pair, third['input'][-5:-3])
        self.assertEqual(['function_call', 'function_call_output'], [m['type'] for m in third['input'][-3:-1]])
        self.assertEqual(['call-1'] * 2, [m['call_id'] for m in third['input'][-3:-1]])

    async def test_stream_keeps_search_internal_and_uses_account_identity(self):
        model = StreamingModel(responses=[search(), response('get_my_coins', 'coins', {}),
                                          [AIMessageChunk(content='还有 137 枚硬币。')]])
        with patch.object(native, 'native_model', return_value=model), \
                patch.object(blog_client, 'read_coins', AsyncMock(return_value={'balance': 137})) as read:
            frames, result = await streamed_graph(workflow_state('余额'), DirectAnswerStream())
        read.assert_awaited_once_with(7)
        self.assertEqual('还有 137 枚硬币。', result['final_reply'])
        self.assertNotIn('tool_search', json.dumps(frames))
        self.assertTrue(any(f['type'] == 'delta' for f in frames))

    async def test_no_authority_from_unpaired_state_guessed_names_or_mixed_calls(self):
        state = workflow_state('余额', native_discovered_tools=['get_my_coins'])
        for reply in (response('get_my_coins', 'guess', {}), response('search_tools', 'fake', {'query':'余额'}),
                      response('execute_tool', 'proxy', {'name':'get_my_coins', 'arguments_json':'{}'}),
                      [AIMessageChunk(content=[search_block()], tool_calls=[tool('save_memory', 'write', {})])],
                      [AIMessageChunk(content=[search_block() | {'execution': 'server'}])]):
            with patch.object(native, 'native_model', return_value=StreamingModel(responses=[reply])):
                step = await native.native_main_node(state)
            self.assertEqual('native_retry', step['main_action'])
            self.assertNotIn('native_pending_calls', step)

    async def test_revocation_and_repeat_search_do_not_reinject_tools(self):
        model = StreamingModel(responses=[search('余额和订单'), search('订单', 'again'),
                                          response('get_my_coins', 'revoked', {})])
        state = workflow_state('余额和订单')
        with patch.object(native, 'native_model', return_value=model):
            state |= await native.native_main_node(state)
            state |= await native.native_main_node(state)
            with patch.object(settings, 'COINS_ENABLED', False):
                step = await native.native_main_node(state)
        self.assertEqual('native_retry', step['main_action'])
        outputs = [b for m in model.requests[-1] if isinstance(m, HumanMessage) and isinstance(m.content, list)
                   for b in m.content if b['type'] == 'tool_search_output']
        self.assertEqual([['get_my_orders'], []], [[s['name'] for s in out['tools']] for out in outputs])

    async def test_mixed_search_and_loaded_queries_preserve_wire_ids_and_parallelism(self):
        import asyncio

        captured = []
        def function(cid, name, args):
            return {'type': 'function_call', 'call_id': cid, 'id': 'fc_' + cid, 'status': 'completed',
                    'name': name, 'arguments': json.dumps(args)}
        outputs = [
            [search_block() | {'id': 'tsc_1'}, function('site', 'search_knowledge', {'query': 'Redis'})],
            [function('coins', 'get_my_coins', {}), function('site2', 'search_knowledge', {'query': 'Redis 缓存'})],
            [{'type': 'message', 'id': 'msg_1', 'role': 'assistant', 'status': 'completed',
              'content': [{'type': 'output_text', 'text': '查询完成', 'annotations': []}]}],
        ]
        def respond(request):
            captured.append(json.loads(request.content))
            return httpx.Response(200, json={'id': 'resp_1', 'created_at': 1, 'object': 'response',
                'model': 'deepseek-flash', 'status': 'completed', 'output': outputs[len(captured)-1]})

        started = []
        barrier = asyncio.Barrier(2)
        async def execute(state):
            task = state['plan']['tasks'][0]
            started.append(task['tool_name'])
            if state['main_round'] == 2:
                await asyncio.wait_for(barrier.wait(), 2)
            return {'task_results': {task['task_id']: {**task, 'status': 'succeeded', 'result': '查询完成',
                                                       'citations': [], 'article_cards': []}}}

        state = workflow_state('查询我的余额和 Redis', native_answer_strategy='direct')
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            with patch.object(native, 'get_llm', side_effect=lambda **kw: get_llm(http_async_client=client, **kw)), \
                    patch.object(native, 'execute_tool_node', side_effect=execute):
                for _ in range(2):
                    state |= await native.native_main_node(state)
                    self.assertEqual('native_execute_tools', state['main_action'])
                    state |= await native.native_execute_tools(state)
                await native.native_main_node(state)
        self.assertEqual(['search_knowledge', 'get_my_coins', 'search_knowledge'], started)
        self.assertEqual(captured[0]['tools'], captured[2]['tools'])
        self.assertEqual([('tool_search_call','search-1'), ('function_call','site'),
                          ('tool_search_output','search-1'), ('function_call_output','site'),
                          ('function_call','coins'), ('function_call','site2'),
                          ('function_call_output','coins'), ('function_call_output','site2')],
                         [(b['type'], b['call_id']) for b in captured[2]['input'] if 'call_id' in b])

    async def test_empty_search_notice_follows_all_parallel_outputs_on_wire(self):
        from langchain_core.messages import AIMessage, ToolMessage
        from app.graph.tool_router import build_tool_view

        state = workflow_state('查询天气')
        view = build_tool_view(state, native.tool_schemas(state))
        model = native.native_model(responses=True).bind_tools(view.schemas)
        for status in ('no_match', 'blocked', 'succeeded'):
            with self.subTest(status=status):
                receipt = {'status': status, 'tools': [{'name': 'get_my_coins'}] if status == 'succeeded' else []}
                messages = [AIMessage(content='', tool_calls=[
                    tool('search_tools', 'find', {'query': '天气'}),
                    tool('web_search', 'weather', {'query': '杭州'}),
                    tool('search_knowledge', 'articles', {'query': '杭州'})]),
                    ToolMessage(name='search_tools', content=json.dumps(receipt), tool_call_id='find'),
                    ToolMessage(name='web_search', content='{}', tool_call_id='weather'),
                    ToolMessage(name='search_knowledge', content='{}', tool_call_id='articles'),
                    HumanMessage(name='easyjob_runtime', content='{}')]
                replay, _ = view.bind_history(state, messages)
                wire = model.bound._get_request_payload(replay, **model.kwargs)['input']
                self.assertEqual(['tool_search_call', 'function_call', 'function_call',
                                  'tool_search_output', 'function_call_output', 'function_call_output',
                                  'message', 'message'], [item['type'] for item in wire])
                self.assertEqual(['find', 'weather', 'articles'] * 2, [item['call_id'] for item in wire[:6]])
                self.assertIn('tool_search_status', str(wire[6]))
                self.assertIn('easyjob_runtime', str(wire[7]))

    async def test_proxy_can_mix_reads_but_cannot_use_grant_from_same_batch(self):
        state = workflow_state('查余额和站内文章')
        proxy = tool('execute_tool', 'proxy', {'name': 'get_my_coins', 'arguments_json': '{}'})
        model = StreamingModel(responses=[
            [AIMessageChunk(content='', tool_calls=[tool('search_tools', 'find', {'query': '余额'}), proxy])],
            [AIMessageChunk(content='', tool_calls=[proxy | {'id': 'next'}, tool('search_knowledge', 'site', {'query':'Redis'})])],
        ])
        async def execute(state):
            task = state['plan']['tasks'][0]
            return {'task_results': {task['task_id']: {'status': 'succeeded'}}}
        with patch.object(settings, 'DEEPSEEK_RESPONSES_ENABLED', False), \
                patch.object(native, 'native_model', return_value=model), \
                patch.object(native, 'execute_tool_node', side_effect=execute) as executor:
            state |= await native.native_main_node(state)
            state |= await native.native_execute_tools(state)
            executor.assert_not_awaited()
            self.assertEqual(['get_my_coins'], state['native_discovered_tools'])
            state |= await native.native_main_node(state)
            state |= await native.native_execute_tools(state)
            self.assertEqual(['get_my_coins', 'search_knowledge'],
                [c.args[0]['plan']['tasks'][0]['tool_name'] for c in executor.await_args_list])
