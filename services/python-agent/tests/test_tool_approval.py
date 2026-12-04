import asyncio
from contextlib import asynccontextmanager
from typing import TypedDict
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from app.services import tool_approval


class State(TypedDict, total=False):
    outcome: dict


class ApprovalRepository:
    def __init__(self):
        self.receipts = {}
        self.lock = asyncio.Lock()
        self.db = self

    @asynccontextmanager
    async def checkpoint_writer(self, run_id, token):
        async with self.lock:
            yield

    async def assert_executor(self, run_id, token):
        if token != 'current-executor':
            raise PermissionError('stale executor')

    async def fetch_val(self, sql, values):
        return self.receipts.get(values['path'])

    async def execute(self, sql, values):
        self.receipts[values['path']] = values['result']


class ToolApprovalTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.repo = ApprovalRepository()
        self.context = {'run_id': 'run-id', 'execution_token': 'current-executor', 'user_id': 7}
        self.arguments = {'title': 'Exact title', 'body': 'Exact body'}
        self.outcome = {'status': 'succeeded', 'url': 'https://github.com/example/repo/issues/9'}
        self.dispatch = AsyncMock(return_value=self.outcome)

    async def write(self):
        return await tool_approval.approved_write(
            self.context, name='github.create_issue', label='Create issue', arguments=self.arguments,
            binding={'connection_version': 'linked-account'}, target='example/repo',
            dispatch=self.dispatch, repository=self.repo)

    async def suspended(self):
        async def tool_node(_state):
            return {'outcome': await self.write()}

        graph = StateGraph(State)
        graph.add_node('tool', tool_node)
        graph.add_edge(START, 'tool')
        graph.add_edge('tool', END)
        app = graph.compile(checkpointer=InMemorySaver())
        config = {'configurable': {'thread_id': 'run-id'}}
        result = await app.ainvoke({}, config)
        return app, config, result['__interrupt__'][0].value

    async def test_checkpoint_preview_approval_and_receipt_replay(self):
        graph, config, payload = await self.suspended()
        self.dispatch.assert_not_awaited()
        self.assertFalse(self.repo.receipts)
        self.assertEqual(self.arguments, payload['arguments'])
        self.assertNotIn('connection_version', payload)
        result = await graph.ainvoke(Command(resume={**payload, 'action': 'approve'}), config)
        self.assertEqual(self.outcome, result['outcome'])
        self.assertEqual(self.outcome, await self.write())
        self.dispatch.assert_awaited_once()

    async def test_rejection_and_ambiguous_failure_do_not_dispatch_twice(self):
        graph, config, payload = await self.suspended()
        with self.assertRaises(PermissionError):
            await graph.ainvoke(Command(resume={**payload, 'approvalId': 'other', 'action': 'approve'}), config)
        self.dispatch.assert_not_awaited()
        with patch.object(tool_approval, 'interrupt', return_value={**payload, 'action': 'reject'}):
            self.assertEqual(tool_approval.REJECTED, await self.write())
        self.assertEqual(tool_approval.REJECTED, await self.write())
        self.dispatch.assert_not_awaited()

        self.context['run_id'] = 'second-run'
        self.dispatch.side_effect = TimeoutError
        _, _, payload = await self.suspended()
        with patch.object(tool_approval, 'interrupt', return_value={**payload, 'action': 'approve'}):
            with self.assertRaises(TimeoutError):
                await self.write()
        self.assertEqual(tool_approval.UNKNOWN, await self.write())
        self.dispatch.assert_awaited_once()
