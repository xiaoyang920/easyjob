"""Both model contracts share the server-owned account policy and fresh public projections."""
import json
import unittest
from unittest.mock import AsyncMock, patch

from pydantic import ValidationError

from app.config import settings
from app.graph import action_runtime, main_agent, native_main_agent
from app.graph.state_factory import create_initial_state
from app.models.main_tool import tool_call_adapter
from app.rpc import blog_client
from app.security.delegation import current_identity
from app.services.run_history import public_result, readable_result
from app.services.tool_cache import tool_cache
from app.tools.public_queries import BUSINESS_TOOLS
from test_tool_cache import RedisStub

PRIVATE = {
    'get_my_orders': ('ORDERS_ENABLED', 'ListOrders'),
    'get_my_coins': ('COINS_ENABLED', 'ReadCoins'),
    'get_my_notifications': ('NOTIFICATIONS_ENABLED', 'ListNotifications'),
}


class AccountQueries(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.multiple(settings, PRIVATE_TOOLS_ENABLED=True, TOOL_CACHE_ENABLED=True,
                                         AGENT_SERVICE_KEY='offline-key-' * 4, ORDERS_ENABLED=True,
                                         COINS_ENABLED=True, NOTIFICATIONS_ENABLED=True))
        self.cache = RedisStub()
        self.enterContext(patch.object(tool_cache, 'redis', self.cache))
        self.rpc = self.enterContext(patch.object(blog_client, 'call', AsyncMock()))
        self.user = {'user_id': 7, 'version': 2, 'sid': 'a' * 64}
        self.addCleanup(current_identity.reset, current_identity.set(self.user))
        self.state = create_initial_state(7, '查询账户资料', []) | {'conversation_id': 11}

    def plan(self, name, **args):
        choice = main_agent.MainDecision(action='call_tool', tool_call={'name': name, 'task_id': 'query', 'args': args})
        return self.state | main_agent.validate_action(self.state, choice, 1) | {'main_round': 1, 'main_action': 'call_tool'}

    async def execute(self, name, **args):
        native_main_agent.prepare_task(self.state, name, args, 'query')
        output = await action_runtime.execute_tool_node(self.plan(name, **args))
        return output['task_results']['query']

    def visible(self, name, allowed):
        self.assertEqual(allowed, name in {s['name'] for s in native_main_agent.tool_schemas(self.state)})
        self.assertEqual(allowed, name in json.dumps(main_agent.decision_schema(self.state).model_json_schema()))

    async def test_live_private_results_and_delegated_identity(self):
        for name, (_, method) in PRIVATE.items():
            with self.subTest(name=name):
                self.visible(name, True)
                self.assertIsNone(BUSINESS_TOOLS[name].cache)
                for response in ({'balance': 0}, {'balance': 42}) if name == 'get_my_coins' else (
                        {'items': [], 'has_more': False}, {'items': [{'title': '变更后'}], 'has_more': False}):
                    self.rpc.return_value = response
                    record = await self.execute(name)
                    self.assertEqual(json.loads(record['result']), response)
                    self.assertTrue(record['private_context'])
                    self.assertFalse(public_result(record) or readable_result(record))
                    actual, request = self.rpc.await_args.args
                    self.assertEqual(actual, method)
                    self.assertEqual((request.identity.user_id, request.identity.auth_session_id,
                                      request.identity.auth_version), (7, 'a' * 64, 2))
        self.assertEqual(self.rpc.await_count, 6)
        self.assertEqual(self.cache.calls, 0)

    async def test_filters_pass_through_both_contracts(self):
        self.rpc.return_value = {'items': []}
        await self.execute('get_my_orders', category='decoration', state='PAID', order_id='id-1', page=2, limit=4)
        req = self.rpc.await_args.args[1]
        self.assertEqual((req.category, req.state, req.order_id, req.page, req.limit), ('decoration', 'PAID', 'id-1', 2, 4))
        await self.execute('get_my_notifications', unread_only=True, notification_type=6)
        notes = self.rpc.await_args.args[1]
        self.assertEqual((notes.unread_only, notes.notification_type), (True, 6))

    async def test_revocation_and_module_switches_apply_after_planning(self):
        for name, (flag, _) in PRIVATE.items():
            plan = self.plan(name)
            with patch.object(settings, flag, False):
                self.visible(name, False)
                with self.assertRaises(PermissionError):
                    await action_runtime.execute_tool_node(plan)
            for identity in (None, self.user | {'user_id': 8}, self.user | {'sid': ''}):
                token = current_identity.set(identity)
                try:
                    self.visible(name, False)
                    with self.assertRaises(PermissionError):
                        await action_runtime.execute_tool_node(plan)
                finally:
                    current_identity.reset(token)
        self.rpc.assert_not_awaited()

    def test_no_model_owner_or_unsafe_filters(self):
        for name in PRIVATE:
            for key in ('user_id', 'userId', 'context', 'auth_session_id', 'identity'):
                with self.assertRaises(ValidationError):
                    tool_call_adapter.validate_python({'name': name, 'args': {key: 8}})
        for name, args in [('get_my_orders', {'category': 'other'}), ('get_my_orders', {'order_id': "x' OR 1"}),
                           ('get_my_orders', {'page': 0}), ('get_my_notifications', {'limit': 21}),
                           ('get_my_notifications', {'unread_only': 1}), ('get_my_notifications', {'notification_type': 9})]:
            with self.assertRaises(ValidationError):
                tool_call_adapter.validate_python({'name': name, 'args': args})

    async def test_shared_results_reauthorized_and_excluded_from_history(self):
        for name, arg, field in [('get_article_detail', 'article_id', 'articleId'),
                                 ('get_user_profile', 'author_id', 'authorId')]:
            with self.subTest(name=name):
                data = {'available': True, 'item': {field: '42', 'cacheVersion': 'v1', 'title': '公开资料'}}
                self.rpc.side_effect = [data, 'v1', '', {'available': False}]
                self.state['user_id'] = 7
                initial = await self.execute(name, **{arg: 42})
                self.assertNotIn('cacheVersion', initial['result'])
                self.assertFalse(public_result(initial))
                self.assertTrue(readable_result(initial))
                self.assertFalse(readable_result({**initial, 'previous_run_id': 'old'}))
                self.state['user_id'] = 9
                hit = await self.execute(name, **{arg: 42})
                self.assertEqual(hit['tool_cache']['status'], 'hit')
                self.assertEqual(hit['result'], initial['result'])
                removed = await self.execute(name, **{arg: 42})
                self.assertEqual(json.loads(removed['result']), {'available': False})

    async def test_failed_visibility_check_never_returns_previous_body(self):
        self.rpc.side_effect = [{'available': True, 'item': {'articleId': '4', 'cacheVersion': 'v1',
                                                              'title': 'old-title'}}, blog_client.ServiceError(503)]
        await self.execute('get_article_detail', article_id=4)
        failed = await self.execute('get_article_detail', article_id=4)
        self.assertEqual(failed['status'], 'tool_error')
        self.assertNotIn('old-title', failed['result'])

    async def test_coalesced_refresh_is_rechecked_if_article_changes_twice(self):
        def cached(version):
            return json.dumps({'available': True, 'item': {
                'articleId': '4', 'cacheVersion': version, 'title': 'old-title'}}), {'status': 'coalesced'}

        self.rpc.side_effect = ['changed', '']
        with patch.object(tool_cache, 'read', AsyncMock(side_effect=[cached('old'), cached('changed')])):
            result = await self.execute('get_article_detail', article_id=4)
        self.assertEqual(result['status'], 'tool_error')
        self.assertNotIn('old-title', result['result'])
        self.assertEqual(self.rpc.await_count, 2)
