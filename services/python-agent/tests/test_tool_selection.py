import json
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from langchain_core.messages import AIMessageChunk

from app.config import settings
from app.graph import native_main_agent as native
from app.graph.tool_selection import EXECUTE_TOOL, SEARCH_TOOLS, search_receipt, select_schemas
from app.rpc import blog_client
from app.security.delegation import current_identity
from app.services.answer_stream import DirectAnswerStream
from app.services.run_metrics import RunMetrics
from app.tools.public_queries import BUSINESS_TOOLS, business_catalog, check_reserved_names
from test_native_tool_loop import StreamingModel, pending, streamed_graph, tool, tool_receipts
from test_native_workflows import workflow_state, response


def offered(state):
    return {s['name']: s for s in select_schemas(state, native.tool_schemas(state))}


class DynamicToolTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.multiple(settings, DEEPSEEK_RESPONSES_ENABLED=False, DYNAMIC_TOOLS_ENABLED=True, AGENT_WEB_SEARCH_ENABLED=True,
                                         PRIVATE_TOOLS_ENABLED=True, COINS_ENABLED=True, ORDERS_ENABLED=True,
                                         NOTIFICATIONS_ENABLED=True, FAVORITES_ENABLED=True))
        self.addCleanup(current_identity.reset,
                        current_identity.set({'user_id': 7, 'sid': 'a' * 64, 'version': 1}))

    def test_constant_native_prefix_including_high_frequency_tools(self):
        state = workflow_state('解释一下虚拟线程')
        selected = offered(state)
        self.assertTrue({'search_knowledge', 'web_search', 'read_webpage', 'read_task_result', 'read_task_results',
                         'read_memory', 'save_memory', 'update_task_context', 'discover_workflow', 'read_draft',
                         'create_article_draft', 'delegate_tasks', SEARCH_TOOLS, EXECUTE_TOOL} <= selected.keys())
        self.assertTrue(BUSINESS_TOOLS.keys().isdisjoint(selected))
        self.assertIn('查询我的订单', selected[SEARCH_TOOLS]['description'])
        baseline = json.dumps(list(selected.values()), ensure_ascii=False)
        for extra in ({'user_message': '余额、订单和收藏'}, {'user_message': '记住我的偏好'},
                      {'history_messages': [{'role': 'user', 'content': '看我的订单'}], 'user_message': '下一页'},
                      {'native_discovered_tools': ['get_my_coins'], 'native_invalid_call': True},
                      {'correction_count': 1, 'native_workflows': ['drafts', 'delegation']},
                      {'task_results': {'a': {'kind': 'search', 'status': 'succeeded'}}}):
            self.assertEqual(baseline, json.dumps(list(offered(state | extra).values()), ensure_ascii=False))
        self.assertTrue({'read_editor', 'propose_editor_edits'} <= offered(state | {'editor_context': {'id': 42}}).keys())
        self.assertIn(native.BROWSER_TASK, offered(state | {'browser_on_demand': True}))

    def test_restricted_catalog_and_no_match_do_not_grant_or_hint_blocked_tools(self):
        state = workflow_state('只查站内的余额', browser_on_demand=True)
        with patch.object(settings, 'COINS_ENABLED', False):
            schemas = offered(state)
            self.assertTrue({'web_search', 'read_webpage', native.BROWSER_TASK}.isdisjoint(schemas))
            self.assertNotIn('allow_web', schemas['search_knowledge']['parameters']['properties'])
            reply = search_receipt({'query': '余额'}, native.tool_schemas(state))
            self.assertEqual('no_match', reply['status'])
            self.assertNotIn('tools', reply)
            for hidden in ('查询我的硬币余额', 'get_my_coins'):
                self.assertNotIn(hidden, json.dumps([schemas, reply], ensure_ascii=False))

    def test_legacy_and_disabled_keep_direct_reads(self):
        state = workflow_state('读一下评论')
        allowed = native.tool_schemas(state)
        self.assertIn('get_article_comments', {s['name'] for s in allowed})
        self.assertEqual(allowed, select_schemas(state | {'native_full': False}, allowed))
        with patch.object(settings, 'DYNAMIC_TOOLS_ENABLED', False):
            self.assertEqual(allowed, select_schemas(state, allowed))

    def test_registration_is_extensible_and_proxy_names_reserved(self):
        from dataclasses import replace
        sample = BUSINESS_TOOLS['get_my_orders']
        extra = replace(sample, name='library_items', label='查询我的书架', keywords=('藏书',))
        with patch('app.graph.tool_selection.BUSINESS_TOOLS', business_catalog(extra)):
            for text in ('看看书架', '找藏书', 'library_items'):
                schemas = [{'name': extra.name}]
                self.assertEqual(schemas, search_receipt({'query': text}, schemas)['tools'])
        with self.assertRaises(ValueError):
            business_catalog(replace(sample, keywords=(' ',)))
        for name in (SEARCH_TOOLS, EXECUTE_TOOL):
            with patch('app.tools.public_queries.PRIVATE_QUERY_TOOLS', frozenset({name})):
                with self.assertRaises(ValueError):
                    check_reserved_names(native.CONTROL_TOOLS)

    async def test_discovery_appends_definition_then_executes_real_task_and_streams(self):
        state = workflow_state('帮忙看一下还有多少')
        model = StreamingModel(responses=[response(SEARCH_TOOLS, 'discover', {'query': '余额'}),
            response(EXECUTE_TOOL, 'coins', {'name': 'get_my_coins', 'arguments_json': '{}'}),
            [AIMessageChunk(content='还有137枚硬币。')]])
        metrics = RunMetrics()
        offered_prefixes = []

        def capture(current, allowed):
            schemas = select_schemas(current, allowed)
            offered_prefixes.append(json.dumps(schemas, ensure_ascii=False))
            return schemas

        with patch.object(native, 'native_model', return_value=model), patch('app.graph.tool_router.select_schemas', capture), \
                patch.object(blog_client, 'read_coins', AsyncMock(return_value={'balance': 137})) as read:
            frames, result = await streamed_graph(state, DirectAnswerStream(), metrics)
        read.assert_awaited_once_with(7)
        self.assertEqual(3, len(offered_prefixes))
        self.assertEqual(1, len(set(offered_prefixes)))
        self.assertFalse(tool_receipts(model.requests[0]))
        discovery, execution = tool_receipts(model.requests[2])
        self.assertEqual((SEARCH_TOOLS, 'discover'), (discovery.name, discovery.tool_call_id))
        self.assertEqual([native.registered_tool_schema('get_my_coins')], json.loads(discovery.content)['tools'])
        self.assertEqual((EXECUTE_TOOL, 'coins'), (execution.name, execution.tool_call_id))
        tid = json.loads(execution.content)['task_id']
        self.assertEqual('get_my_coins', result['task_results'][tid]['tool_name'])
        self.assertEqual('还有137枚硬币。', result['final_reply'])
        self.assertTrue(any(frame['type'] == 'delta' for frame in frames))
        self.assertEqual(['get_my_coins'], result['native_discovered_tools'])
        self.assertEqual([], workflow_state('新一轮')['native_discovered_tools'])
        counts = [x['deferred_schema_count'] for x in metrics.snapshot()['token_calibration']]
        self.assertGreater(counts[0], 0)
        self.assertEqual([counts[0]] * 3, counts)
        self.assertEqual({'discovery'}, {x['tool_protocol'] for x in metrics.snapshot()['token_calibration']})

    async def test_parallel_business_reads_reuse_and_deduplicate_real_arguments(self):
        state = workflow_state('查余额和订单')
        model = StreamingModel(responses=[response(SEARCH_TOOLS, 'discover', {'query': '余额和订单'})])
        with patch.object(native, 'native_model', return_value=model):
            state |= await native.native_main_node(state)
        self.assertEqual(['get_my_coins', 'get_my_orders'], state['native_discovered_tools'])
        first = tool(EXECUTE_TOOL, 'one', {'name': 'get_my_orders', 'arguments_json': '{}'})
        coins = tool(EXECUTE_TOOL, 'coins', {'name': 'get_my_coins', 'arguments_json': '{}'})
        second = tool(EXECUTE_TOOL, 'two', {'name': 'get_my_orders', 'arguments_json': '{"page":2}'})
        with patch.object(blog_client, 'list_orders', AsyncMock(return_value={'items': []})) as orders, \
                patch.object(blog_client, 'read_coins', AsyncMock(return_value={'balance': 137})) as read:
            update = await native.native_execute_tools(pending(state, [first, coins]))
            state |= update
            next_update = await native.native_execute_tools(pending(state, [second, first]) | {'main_round': 2})
        self.assertEqual([1, 2], [args.args[1] for args in orders.await_args_list])
        read.assert_awaited_once_with(7)
        replies = tool_receipts(native.messages_from_dict(next_update['native_messages']))
        self.assertEqual(['succeeded', 'blocked'], [json.loads(r.content)['status'] for r in replies])

    async def test_revoke_filters_previous_receipt_without_changing_remaining_grants(self):
        state = workflow_state('查余额和订单')
        model = StreamingModel(responses=[response(SEARCH_TOOLS, 'find', {'query': '余额和订单'}),
                                          response(SEARCH_TOOLS, 'find_more', {'query': '未读通知'})])
        with patch.object(native, 'native_model', return_value=model):
            state |= await native.native_main_node(state)
            with patch.object(settings, 'COINS_ENABLED', False):
                state |= await native.native_main_node(state)
        receipt, = tool_receipts(model.requests[1])
        self.assertEqual(['get_my_orders'], [item['name'] for item in json.loads(receipt.content)['tools']])
        self.assertEqual(['get_my_notifications', 'get_my_orders'], state['native_discovered_tools'])

    async def test_catalog_on_miss_and_guessed_direct_call_do_not_unlock_execution(self):
        state = workflow_state('查余额')
        model = StreamingModel(responses=[response(SEARCH_TOOLS, 'miss', {'query': 'xyz'}),
                                          response('get_my_coins', 'guess', {}),
                                          response(SEARCH_TOOLS, 'find', {'query': 'get_my_coins'})])
        with patch.object(native, 'native_model', return_value=model):
            state |= await native.native_main_node(state)
            self.assertEqual([], state['native_discovered_tools'])
            state |= await native.native_main_node(state)
            self.assertEqual([], state['native_discovered_tools'])
            state |= await native.native_main_node(state)
        self.assertEqual(['get_my_coins'], state['native_discovered_tools'])
        miss, denied = tool_receipts(model.requests[2])
        self.assertIn('get_my_coins', json.loads(miss.content)['catalog'])
        self.assertEqual('blocked', json.loads(denied.content)['status'])

    async def test_execution_rechecks_permission_discovery_identity_and_strict_parameters(self):
        state = workflow_state('查询')
        def proxy(name, params):
            return tool(EXECUTE_TOOL, 'x', {'name': name, 'arguments_json': params})

        with patch.object(native, 'execute_tool_node', AsyncMock()) as execute:
            for name, params, discovered in (
                    ('get_my_orders', '{}', []), ('get_my_orders', '{"page":"1"}', ['get_my_orders']),
                    ('get_my_orders', '{"user_id":8}', ['get_my_orders']), ('get_my_orders', '[]', ['get_my_orders']),
                    ('get_my_orders', 'bad', ['get_my_orders']), ('save_memory', '{}', ['save_memory']),
                    ('call_plugin_tool', '{}', ['call_plugin_tool']), ('create_article_draft', '{}', ['create_article_draft'])):
                request = pending(state | {'native_discovered_tools': discovered}, [proxy(name, params)])
                update = await native.native_execute_tools(request)
                receipt = native.messages_from_dict(update['native_messages'])[-1]
                self.assertEqual('blocked', json.loads(receipt.content)['status'])
            with patch.object(settings, 'COINS_ENABLED', False):
                request = pending(state | {'native_discovered_tools': ['get_my_coins']}, [proxy('get_my_coins', '{}')])
                update = await native.native_execute_tools(request)
                self.assertFalse(update['task_results'])
            execute.assert_not_awaited()

    async def test_guessed_mixed_and_invalid_requests_do_not_execute(self):
        for calls in ([tool('get_my_coins', 'coins', {})],
                      [tool(SEARCH_TOOLS, 'bad', {'user_id': 8})],
                      [tool(SEARCH_TOOLS, 'mixed', {'query': '订单'}), tool('save_memory', 'write', {})],
                      [tool(EXECUTE_TOOL, 'mixed', {}), tool('save_memory', 'write', {})]):
            model = StreamingModel(responses=[[AIMessageChunk(content='', tool_calls=calls)]])
            with patch.object(native, 'native_model', return_value=model):
                step = await native.native_main_node(workflow_state('还有多少'))
            self.assertEqual('native_retry', step['main_action'])
            self.assertNotIn('native_pending_calls', step)
            self.assertFalse(step.get('native_discovered_tools'))
