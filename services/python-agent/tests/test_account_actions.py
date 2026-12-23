from functools import partial
import json
import hashlib
import hmac
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import START, END, StateGraph
from langgraph.types import Command

from app.config import settings
from app.graph import native_main_agent as native
from app.graph.state import AgentState
from app.graph.tool_selection import business_call, search_receipt, select_schemas
from app.rpc import blog_client
from app.security.delegation import current_identity
from app.services.tool_approval import approved_write
from app.tools import account_actions
from test_native_workflows import workflow_state
from test_tool_approval import ApprovalRepository


class AccountActionTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.multiple(settings, PRIVATE_TOOLS_ENABLED=True, ACCOUNT_WRITES_ENABLED=True,
                                         FAVORITES_ENABLED=True, NOTIFICATIONS_ENABLED=True, DYNAMIC_TOOLS_ENABLED=True))
        self.addCleanup(current_identity.reset, current_identity.set({'user_id': 7, 'sid': 'a' * 64, 'version': 1}))
        self.state = workflow_state('帮我收藏编号42的文章', run_id='run-id', execution_token='previous',
                                    native_messages=[], native_pending_calls=[{'name': 'set_favorite', 'id': 'a',
                                                                              'args': {'article_id': 42, 'active': True}}])
        self.repo = ApprovalRepository()
        self.enterContext(patch.object(account_actions, 'approved_write', partial(approved_write, repository=self.repo)))
        self.wire = blog_client.apply_approved_action
        self.rpc = self.enterContext(patch.object(blog_client, 'apply_approved_action', AsyncMock(return_value={'applied': True})))

    def test_dynamic_policy_and_schema(self):
        def names(state):
            return {s['name'] for s in select_schemas(state, native.tool_schemas(state))}
        self.assertTrue(account_actions.ACTIONS.keys() <= names(self.state))
        self.assertEqual(names(self.state), names(self.state | {'user_message': '帮我关注用户 17'}))
        self.assertNotIn('set_follow', names(self.state | {'restricted_capabilities': ['follow_write']}))
        self.assertTrue(account_actions.ACTIONS.keys().isdisjoint(names(self.state | {'user_id': 8})))
        with patch.object(settings, 'ACCOUNT_WRITES_ENABLED', False):
            self.assertTrue(account_actions.ACTIONS.keys().isdisjoint(names(self.state)))
        for name, args in [('set_favorite', {'article_id': 42, 'active': True, 'user_id': 8}),
                           ('set_follow', {'author_id': 7, 'active': True}),
                           ('update_profile', {'avatar': '/file'}), ('update_profile', {}),
                           ('wear_decoration', {'slot': 'avatarPendant'}),
                           ('mark_notification_read', {'notification_id': -1})]:
            self.assertTrue(native.approval_preflight_error(self.state, {'name': name, 'args': args}))

    def test_writes_require_approval_and_cannot_use_read_proxy(self):
        allowed = native.tool_schemas(self.state)
        for name in account_actions.ACTIONS:
            with self.subTest(name=name):
                self.assertTrue(native.requires_approval(self.state, {'name': name, 'args': {}}))
                receipt = search_receipt({'query': name}, allowed)
                self.assertNotIn(name, receipt.get('catalog', {}))
                self.assertNotIn(name, [tool['name'] for tool in receipt.get('tools', [])])
                with self.assertRaises(PermissionError):
                    business_call(self.state | {'native_discovered_tools': [name]},
                                  {'args': {'name': name, 'arguments_json': '{}'}})

    async def pause(self):
        graph = StateGraph(AgentState)
        graph.add_node('write', native.native_execute_write)
        graph.add_edge(START, 'write')
        graph.add_edge('write', END)
        app = graph.compile(checkpointer=InMemorySaver())
        config = {'configurable': {'thread_id': 'test', 'execution_token': 'current-executor'}}
        result = await app.ainvoke(self.state, config)
        payload = result['__interrupt__'][0].value
        self.assertEqual('收藏文章', payload['toolLabel'])
        self.assertEqual({'文章编号': '42'}, payload['arguments'])
        self.rpc.assert_not_awaited()
        return app, config, payload

    async def test_resume_uses_current_token_and_binds_permit_to_body(self):
        app, config, payload = await self.pause()

        async def dispatch(state, approval, body):
            self.assertEqual(state['execution_token'], 'current-executor')
            self.assertEqual(approval, payload['approvalId'])
            self.assertEqual(json.loads(body), ['set_favorite', {'article_id': 42, 'active': True}])
            pending = json.loads(self.repo.receipts['$.tool_write_' + approval])
            self.assertEqual(pending['tool_failure']['code'], 'WRITE_RESULT_UNKNOWN')
            return {'applied': True}
        self.rpc.side_effect = dispatch
        result = await app.ainvoke(Command(resume={**payload, 'action': 'approve'}), config)
        self.assertEqual(result['final_reply'], '已完成「收藏文章」。')
        await native.native_execute_write(self.state)
        self.rpc.assert_awaited_once()

    async def test_rejection(self):
        app, config, payload = await self.pause()
        result = await app.ainvoke(Command(resume={**payload, 'action': 'reject'}), config)
        self.assertIn('没有修改', result['final_reply'])
        self.rpc.assert_not_awaited()

    async def test_wire_signature_includes_actor_executor_and_exact_utf8(self):
        action = self.wire
        body = '["update_profile",{"nickname":"云杉"}]'
        with patch.object(settings, 'AGENT_SERVICE_KEY', 'test-key-' * 5), \
                patch.object(blog_client, 'call', AsyncMock(return_value={'applied': True})) as invoke:
            await action(self.state, 'a' * 64, body)
        method, req = invoke.await_args.args
        self.assertEqual('ApplyApprovedAction', method)
        payload = '\n'.join(['account-v1', '7', 'a' * 64, '1', 'run-id', 'previous', 'a' * 64,
                             str(req.expires), hashlib.sha256(body.encode()).hexdigest()])
        self.assertEqual(hmac.digest(('test-key-' * 5).encode(), payload.encode(), 'sha256').hex(), req.signature)

    async def test_withdrawn_access(self):
        app, config, payload = await self.pause()
        with patch.object(settings, 'FAVORITES_ENABLED', False):
            result = await app.ainvoke(Command(resume={**payload, 'action': 'approve'}), config)
        self.assertTrue(result['stop_reason'])
        self.rpc.assert_not_awaited()
