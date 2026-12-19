"""Business tool registration, identity and data flow through both Main interfaces."""
from dataclasses import replace
import json
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from pydantic import ValidationError

from app.config import settings
from app.clients.mysql_client import db
from app.graph import action_runtime, main_agent, native_main_agent
from app.graph.staged_plan import ExecutionTask
from app.graph.staged_runtime import task_context
from app.graph.state_factory import create_initial_state
from app.models.main_tool import tool_call_adapter
from app.security.delegation import current_identity
from app.services.checkpoint_recovery import validate_snapshot
from app.services.conversation import ConversationService
from app.services.run_history import public_result, readable_result
from app.services.tool_cache import CachePolicy, tool_cache
from app.services.tool_registry import tool_registry
from app.tools.agent_tool import ToolContext, ToolResult, agent_tool
from app.tools.public_queries import BUSINESS_TOOLS, PUBLIC_QUERIES, business_catalog

READ = 'read_conversation_messages'
ARGS = {'message_ids': [42]}


class RegistrationTests(unittest.TestCase):
    def test_explicit_policy_and_registration(self):
        @agent_tool(label='我的记录', capability='own_private_read')
        async def my_records(context: ToolContext, limit: int = 5) -> str | ToolResult:
            """只查询当前账号的记录。"""
            return ToolResult(data=[limit])

        self.assertNotIn('my_records', BUSINESS_TOOLS)
        self.assertIs(business_catalog(my_records)['my_records'], my_records)
        self.assertEqual(my_records.visibility, 'private')
        self.assertEqual(my_records.args.model_validate({}).model_dump(), {'limit': 5})
        for override in (dict(capability='unknown_read'), dict(capability='platform_read'),
                         dict(visibility='public'), dict(cache=CachePolicy('user', 5))):
            with self.subTest(override=override), self.assertRaises(ValueError):
                business_catalog(replace(my_records, **override))
        with self.assertRaises(ValueError):
            business_catalog(my_records, my_records)

    def test_public_and_web_tools(self):
        @agent_tool(label='公开', capability='platform_read', visibility='public')
        async def example() -> str:
            return 'example'

        web = replace(example, capability='web_search', visibility='run_only', cache=CachePolicy('run', 30))
        self.assertEqual(business_catalog(example)['example'].args.model_fields, {})
        self.assertEqual(business_catalog(web)['example'].cache.scope, 'run')
        with self.assertRaises(ValueError):
            business_catalog(replace(web, cache=CachePolicy('global', 30)))
        with self.assertRaises(ValueError):
            agent_tool(label='私有', capability='own_private_read')(example.handler)

    def test_reserved_or_disguised_context_rejected(self):
        async def wrong(context: ToolContext, conversationId: int) -> str:
            return 'wrong'

        async def leaked(other: ToolContext | None) -> str:
            return 'wrong'

        async def identity(user_id: int) -> str:
            return 'wrong'

        for function in (wrong, leaked, identity):
            with self.subTest(function=function.__name__), self.assertRaisesRegex(ValueError, 'reserved'):
                agent_tool(label='无效', capability='own_private_read')(function)
        with self.assertRaises(ValueError):
            agent_tool(label='无效', capability='platform_read', visibility='public')(BUSINESS_TOOLS[READ].handler)

    def test_structured_data_cannot_assign_result_controls(self):
        with self.assertRaises(ValidationError):
            ToolResult(data=[], private_context=False)
        with self.assertRaises(ValidationError):
            ToolResult(data={'value': object()})
        with self.assertRaises(ValueError):
            ToolResult(data=float('nan')).render()
        self.assertEqual(json.loads(ToolResult(data={'标题': ['一', 2]}).render()), {'标题': ['一', 2]})


class BusinessDispatchTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.object(settings, 'AUTH_DELEGATION_ENABLED', True))
        self.enterContext(patch.object(settings, 'PRIVATE_TOOLS_ENABLED', True))
        token = current_identity.set({'user_id': 7, 'sid': 'a' * 64, 'version': 1})
        self.addCleanup(current_identity.reset, token)
        self.state = create_initial_state(7, '读取当前会话消息', []) | {'conversation_id': 11}
        choice = main_agent.MainDecision(action='call_tool', tool_call={'name': READ, 'args': ARGS, 'task_id': 'read'})
        self.state.update(main_agent.validate_action(self.state, choice, 1), main_round=1, main_action='call_tool')

    def assert_visible(self, expected):
        schemas = {item['name']: item for item in native_main_agent.tool_schemas(self.state)}
        self.assertEqual(READ in schemas, expected)
        contract = json.dumps(main_agent.decision_schema(self.state).model_json_schema())
        self.assertEqual(READ in contract, expected)
        if expected:
            self.assertEqual(set(schemas[READ]['parameters']['properties']), {'message_ids', 'start_char', 'max_chars'})

    def test_identity_injected_only_on_server(self):
        self.assert_visible(True)
        self.assertNotIn(READ, PUBLIC_QUERIES)
        with self.assertRaises(KeyError):
            tool_registry.get_local_tool(READ)
        for name in ('context', 'user_id', 'conversation_id', 'run_id', 'capabilities'):
            with self.subTest(name=name), self.assertRaises(ValidationError):
                tool_call_adapter.validate_python({'name': READ, 'args': {**ARGS, name: 999}})

    async def test_policy_rechecked_after_planning(self):
        with patch.object(ConversationService, 'require_owner', AsyncMock()) as owner:
            for uid in (8, None, 7):
                current_identity.set({'user_id': uid} if uid else None)
                with patch.object(settings, 'PRIVATE_TOOLS_ENABLED', uid != 7):
                    self.assert_visible(False)
                    with self.assertRaises(PermissionError):
                        await action_runtime.execute_tool_node(self.state)
            self.state['restricted_capabilities'] = ['conversation_read']
            self.assert_visible(False)
            with self.assertRaises(PermissionError):
                await action_runtime.execute_tool_node(self.state)
            owner.assert_not_awaited()

    async def test_service_key_alone_cannot_authorize_private_tools(self):
        current_identity.set(None)
        with patch.multiple(settings, AUTH_DELEGATION_ENABLED=False, GATEWAY_IDENTITY_PUBLIC_KEY_FILE=''):
            self.assert_visible(False)
            with self.assertRaises(PermissionError):
                native_main_agent.prepare_task(self.state, READ, ARGS, 'read')

    async def execute(self, *, native=False):
        row = SimpleNamespace(_mapping={'message_id': 42, 'content': '仅限本轮', 'total_chars': 4, 'role': 'user'})
        with patch.object(ConversationService, 'require_owner', AsyncMock()) as owner, \
             patch.object(db, 'fetch_all', AsyncMock(return_value=[row])) as query, \
             patch.object(tool_cache, 'redis', AsyncMock()) as redis:
            if native:
                from test_native_tool_loop import experiment, pending
                calls = [{'id': 'read_call', 'name': READ, 'args': ARGS}]
                state = experiment() | {'user_id': 7, 'conversation_id': 11}
                result = await native_main_agent.native_execute_tools(pending(state, calls))
                self.assertNotIn('仅限本轮', json.dumps(result['native_messages'], ensure_ascii=False))
            else:
                result = await action_runtime.execute_tool_node(self.state)
            owner.assert_awaited_once_with(11, 7)
            self.assertEqual(query.await_args.args[1]['cid'], 11)
            redis.eval.assert_not_awaited()
        record, = result['task_results'].values()
        return record

    async def test_private_results_not_reusable_or_replayable(self):
        result = await self.execute()
        native = await self.execute(native=True)
        self.assertTrue(native['private_context'])
        self.assertEqual(native['result'], result['result'])
        self.assertTrue(result['private_context'])
        self.assertEqual(json.loads(result['result'])['messages'][0]['content'], '仅限本轮')
        self.assertFalse(public_result(result))
        self.assertFalse(readable_result(result))
        self.assertFalse(readable_result({**result, 'kind': 'analysis', 'private_context': False}))
        task = ExecutionTask(task_id='summary', instruction='摘要', actor='subagent', kind='analysis',
                             depends_on=['read'])
        legacy = {k: v for k, v in result.items() if k != 'private_context'}
        self.assertTrue(task_context({**self.state, 'task_results': {'read': legacy}}, task)['private_context'])
        run = {'user_id': 7, 'conversation_id': 11, 'run_id': 'r'}
        for mode, node in (('native_tools', 'native_main_node'), ('legacy', 'main_agent')):
            snapshot = SimpleNamespace(next=[node], tasks=[], values={**run, 'main_loop_mode': mode,
                'native_answer_strategy': 'direct', 'task_results': {'read': result}})
            self.assertFalse(await validate_snapshot(snapshot, run, None))

    async def test_serialized_data_obeys_result_budget(self):
        with patch.object(settings, 'TASK_RESULT_MAX_CHARS', 32):
            result = await self.execute()
        self.assertEqual(result['tool_failure']['code'], 'QUERY_RESULT_TOO_LARGE')
        self.assertNotIn('仅限本轮', json.dumps(result, ensure_ascii=False))
