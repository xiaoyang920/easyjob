import json
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from langchain_core.messages import AIMessageChunk

from app.config import settings
from app.graph import native_main_agent as native
from app.graph.tool_selection import DISCOVER_TOOLS, select_schemas
from app.rpc import blog_client
from app.security.delegation import current_identity
from app.services.answer_stream import DirectAnswerStream
from app.services.run_metrics import RunMetrics
from app.tools.public_queries import BUSINESS_TOOLS, business_catalog, check_reserved_names
from test_native_tool_loop import StreamingModel, streamed_graph, tool, tool_receipts
from test_native_workflows import workflow_state, response


def offered(state):
    return {s['name']: s for s in select_schemas(state, native.tool_schemas(state))}


class DynamicToolTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.multiple(settings, DYNAMIC_TOOLS_ENABLED=True, AGENT_WEB_SEARCH_ENABLED=True,
                                         PRIVATE_TOOLS_ENABLED=True, COINS_ENABLED=True, ORDERS_ENABLED=True,
                                         NOTIFICATIONS_ENABLED=True, FAVORITES_ENABLED=True))
        self.addCleanup(current_identity.reset,
                        current_identity.set({'user_id': 7, 'sid': 'a' * 64, 'version': 1}))

    def test_multiple_intents_and_generic_chat(self):
        selected = offered(workflow_state('钱包里还有多少？顺便看下我买过什么、有几条未读、最近的书签'))
        self.assertTrue({'get_my_coins', 'get_my_orders', 'get_my_notifications', 'get_my_favorites'} <= selected.keys())
        plain = offered(workflow_state('解释一下虚拟线程'))
        self.assertTrue(BUSINESS_TOOLS.keys().isdisjoint(plain))
        self.assertTrue({'search_knowledge', 'discover_workflow', DISCOVER_TOOLS} <= plain.keys())
        self.assertIn('查询我的订单', plain[DISCOVER_TOOLS]['description'])

    def test_only_recent_user_turns_help_followups(self):
        state = workflow_state('下一页', history_messages=[
            {'role': 'user', 'content': '看我的订单'}, {'role': 'assistant', 'content': '查看余额和收藏'}])
        self.assertIn('get_my_orders', offered(state))
        self.assertNotIn('get_my_coins', offered(state))
        self.assertNotIn('get_my_favorites', offered(state))

    def test_workflow_dependencies_and_source_readers(self):
        state = workflow_state('记住我的偏好，以后只用中文', native_workflows=['drafts'], editor_context={'id': 42})
        self.assertTrue({'read_editor', 'propose_editor_edits', 'read_draft', 'create_article_draft',
                         'save_memory', 'read_memory', 'update_task_context'} <= offered(state).keys())
        self.assertIn(native.BROWSER_TASK, offered(workflow_state('帮我打开网页', browser_on_demand=True)))
        private = {'kind': 'tool', 'status': 'succeeded', 'private_context': True, 'tool_name': 'get_my_orders'}
        public = {'kind': 'search', 'status': 'succeeded'}
        self.assertTrue(native.RESULT_READS.isdisjoint(offered(state | {'task_results': {'a': private}})))
        for extra in ({'task_results': {'a': public}}, {'public_source_index': {'history': {}}},
                      {'previous_run': {'reusable_results': {'prev': public}}}):
            self.assertTrue(native.RESULT_READS <= offered(state | extra).keys())

    def test_rechecks_policy_after_expansion_and_never_hints_forbidden_tools(self):
        state = workflow_state('只查站内的余额', browser_on_demand=True)
        self.assertIn('get_my_coins', offered(state))
        with patch.object(settings, 'COINS_ENABLED', False):
            for expanded in (False, True):
                schemas = offered(state | {'native_tools_expanded': expanded})
                self.assertTrue({'web_search', 'read_webpage', 'get_my_coins', native.BROWSER_TASK}.isdisjoint(schemas))
                self.assertNotIn('查询我的硬币余额', json.dumps(schemas, ensure_ascii=False))
                self.assertNotIn('allow_web', schemas['search_knowledge']['parameters']['properties'])

    def test_no_selection_in_legacy_or_disabled_mode_and_full_retry(self):
        state = workflow_state('读一下评论')
        allowed = native.tool_schemas(state)
        self.assertIn('get_article_comments', offered(state))
        for extra in ({'native_full': False}, {'native_invalid_call': True}, {'correction_count': 1},
                      {'native_tools_expanded': True}):
            self.assertEqual(allowed, select_schemas(state | extra, allowed))
        with patch.object(settings, 'DYNAMIC_TOOLS_ENABLED', False):
            self.assertEqual(allowed, select_schemas(state, allowed))

    def test_registration_is_extensible_and_discovery_reserved(self):
        from dataclasses import replace
        sample = BUSINESS_TOOLS['get_my_orders']
        extra = replace(sample, name='library_items', label='查询我的书架', keywords=('藏书',))
        catalog = business_catalog(extra)
        with patch('app.graph.tool_selection.BUSINESS_TOOLS', catalog):
            for text in ('看看书架', '找藏书', 'library_items'):
                schemas = [{'name': extra.name}]
                self.assertEqual(schemas, select_schemas(workflow_state(text), schemas))
        with self.assertRaises(ValueError):
            business_catalog(replace(sample, keywords=(' ',)))
        with patch('app.tools.public_queries.PRIVATE_QUERY_TOOLS', frozenset({DISCOVER_TOOLS})):
            with self.assertRaises(ValueError):
                check_reserved_names(native.CONTROL_TOOLS)

    async def test_discovery_is_one_control_round_then_real_tool_and_stream(self):
        state = workflow_state('帮忙看一下还有多少')
        self.assertNotIn('get_my_coins', offered(state))
        model = StreamingModel(responses=[response(DISCOVER_TOOLS, 'discover', {}),
            response('get_my_coins', 'coins', {}), [AIMessageChunk(content='还有137枚硬币。')]])
        metrics = RunMetrics()
        with patch.object(native, 'native_model', return_value=model), \
                patch.object(blog_client, 'read_coins', AsyncMock(return_value={'balance': 137})) as read:
            frames, result = await streamed_graph(state, DirectAnswerStream(), metrics)
        read.assert_awaited_once_with(7)
        self.assertEqual(['discover'], [m.tool_call_id for m in tool_receipts(model.requests[1])])
        self.assertEqual('还有137枚硬币。', result['final_reply'])
        self.assertTrue(any(frame['type'] == 'delta' for frame in frames))
        self.assertEqual(1, len(result['task_results']))
        self.assertNotIn(DISCOVER_TOOLS, offered(result))
        self.assertIn(DISCOVER_TOOLS, offered(workflow_state('新一轮')))
        counts = [x['deferred_schema_count'] for x in metrics.snapshot()['token_calibration']]
        self.assertGreater(counts[0], 0)
        self.assertEqual([0, 0], counts[1:])

    async def test_guessed_mixed_and_invalid_requests_do_not_execute(self):
        for calls in ([tool('get_my_coins', 'coins', {})],
                      [tool(DISCOVER_TOOLS, 'bad', {'user_id': 8})],
                      [tool(DISCOVER_TOOLS, 'mixed', {}), tool('save_memory', 'write', {})]):
            model = StreamingModel(responses=[[AIMessageChunk(content='', tool_calls=calls)]])
            with patch.object(native, 'native_model', return_value=model):
                step = await native.native_main_node(workflow_state('还有多少'))
            self.assertEqual('native_retry', step['main_action'])
            self.assertNotIn('native_pending_calls', step)
