import asyncio
import json
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from langchain_core.messages import AIMessageChunk
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from app.graph import native_main_agent as native, staged_runtime
from app.graph.builder import _build_graph
from app.rpc import blog_client
from app.security.delegation import current_identity
from app.services import plugins, tool_approval
from app.services.run_service import RunService, interrupt_payload
from test_native_phase_two import phase_two, ISSUE, ISSUE_CALL, ISSUE_URL
from test_native_tool_loop import StreamingModel, tool
from test_tool_approval import ApprovalRepository


def issue(i):
    return tool('call_plugin_tool', f'issue-{i}', ISSUE_CALL['args'] | {
        'arguments_json': json.dumps(ISSUE | {'title': f'Issue {i}'})})


class BatchApprovalTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.repo = ApprovalRepository()
        self.repo.event = AsyncMock()
        self.state = phase_two('查询热门话题并帮我创建三个 GitHub Issue', 'stream') | {
            'run_id': 'run-id', 'conversation_id': 42, 'execution_token': 'current-executor'}
        self.cfg = {'configurable': {'thread_id': 'batch', 'execution_token': 'current-executor'}}
        self.saver = InMemorySaver()
        self.post = AsyncMock(return_value={'status': 'succeeded', 'url': ISSUE_URL})
        approval = tool_approval.approved_write

        async def approve_with_receipts(*args, **kwargs):
            return await approval(*args, **kwargs, repository=self.repo)

        async def catalog(user_id, grants):
            return await plugins.plugin_service.model_catalog(user_id, grants)

        connection = {'enabled': True, 'credentials': b'encrypted', 'connection_version': 'linked'}
        self.enterContext(patch.multiple(native.settings, AGENT_GITHUB_ISSUE_WRITE_ENABLED=True,
                                         RETRIEVAL_CONCURRENCY=2))
        self.enterContext(patch.object(native, 'agent_plugin_catalog', side_effect=catalog))
        self.enterContext(patch('app.services.mcp_plugins.github_acquired', new=AsyncMock(return_value=True)))
        self.enterContext(patch.object(staged_runtime, 'run_repository', self.repo))
        self.enterContext(patch.object(tool_approval, 'approved_write', side_effect=approve_with_receipts))
        self.enterContext(patch.object(plugins, 'configured', return_value=True))
        self.enterContext(patch.object(plugins.plugin_service, 'connection', new=AsyncMock(return_value=connection)))
        self.enterContext(patch.object(plugins.plugin_service, 'token', new=AsyncMock(return_value=('token', 'linked'))))
        self.enterContext(patch.object(plugins, 'post_issue', self.post))

    async def prepare(self, calls):
        discover = tool('discover_plugin_tools', 'discover', {'plugin_id': 'github'})
        model = StreamingModel(responses=[[AIMessageChunk(content='', tool_calls=[discover])],
                                          [AIMessageChunk(content='', tool_calls=calls)],
                                          [AIMessageChunk(content='热门话题是 Redis。')]])
        self.enterContext(patch.object(native, 'get_llm', return_value=model))
        graph = _build_graph().compile(checkpointer=self.saver)
        await graph.ainvoke(self.state, self.cfg)
        snapshot = await graph.aget_state(self.cfg)
        self.post.assert_not_awaited()
        self.assertFalse(self.repo.receipts)
        return snapshot

    async def test_partial_approval_parallel_dispatch_rebuild_and_idempotence(self):
        execute = native.execute_tool_node
        reads = []
        async def run(state):
            task = state['plan']['tasks'][0]
            if task['tool_name'] != 'get_trending_topics':
                return await execute(state)
            reads.append(task['task_id'])
            return {'task_results': {task['task_id']: {**task, 'status': 'succeeded', 'result': 'Redis',
                                                       'citations': [], 'article_cards': []}}}
        self.enterContext(patch.object(native, 'execute_tool_node', side_effect=run))
        snapshot = await self.prepare([issue(1), tool('get_trending_topics', 'read', {}), issue(2), issue(3)])
        payload = interrupt_payload(snapshot)
        self.assertEqual('热门话题是 Redis。', payload['readSummary'])
        self.assertEqual(['Issue 1', 'Issue 2', 'Issue 3'], [item['arguments']['title'] for item in payload['items']])
        self.assertNotIn('connection_version', json.dumps(payload))
        ids = [item['approvalId'] for item in payload['items']]
        self.assertEqual(3, len(set(ids)))
        decision = {'action': 'decide', 'approvalId': payload['approvalId'], 'runId': 'run-id',
                    'decisions': dict(zip(ids, ('approve', 'reject', 'approve')))}
        barrier = asyncio.Barrier(2)
        async def post(query, token):
            await asyncio.wait_for(barrier.wait(), 2)
            return {'status': 'succeeded', 'url': ISSUE_URL}
        self.post.side_effect = post
        graph = _build_graph().compile(checkpointer=self.saver)
        result = await graph.ainvoke(Command(resume=decision), self.cfg)
        self.assertEqual((), (await graph.aget_state(self.cfg)).next)
        self.assertEqual(2, result['final_reply'].count('已创建 Issue'))
        self.assertIn('用户拒绝', result['final_reply'])
        self.assertIn('Redis', result['final_reply'])
        self.assertEqual(2, len({c['id'] for c in result['citations']}))
        with patch('langgraph.types.interrupt', return_value=decision):
            repeated = await native.native_execute_write(snapshot.values)
        self.assertEqual(result['final_reply'], repeated['final_reply'])
        self.assertEqual(1, len(reads))
        self.assertCountEqual(['Issue 1', 'Issue 3'], [c.args[0]['title'] for c in self.post.await_args_list])

    async def test_proxy_balance_and_issue_share_one_turn_without_repeating_private_read(self):
        self.addCleanup(current_identity.reset, current_identity.set({'user_id': 1, 'sid': 'a'*64, 'version': 1}))
        self.enterContext(patch.multiple(native.settings, DYNAMIC_TOOLS_ENABLED=True, COINS_ENABLED=True,
                                       PRIVATE_TOOLS_ENABLED=True, DEEPSEEK_RESPONSES_ENABLED=False))
        read = self.enterContext(patch.object(blog_client, 'read_coins', AsyncMock(return_value={'balance': 137})))
        discover = [tool('discover_plugin_tools', 'plugin', {'plugin_id': 'github'}),
                    tool('search_tools', 'business', {'query': '余额'})]
        calls = [tool('execute_tool', 'coins', {'name': 'get_my_coins', 'arguments_json': '{}'}), issue(1)]
        model = StreamingModel(responses=[[AIMessageChunk(content='', tool_calls=discover)],
                                          [AIMessageChunk(content='', tool_calls=calls)],
                                          [AIMessageChunk(content='余额 137 枚硬币。')]])
        self.enterContext(patch.object(native, 'get_llm', return_value=model))
        graph = _build_graph().compile(checkpointer=self.saver)
        await graph.ainvoke(self.state | {'native_full': True, 'user_message': '查询余额并创建一个 Issue'}, self.cfg)
        payload = interrupt_payload(await graph.aget_state(self.cfg))
        self.assertIn('137', payload['readSummary'])
        self.assertEqual(1, len(payload['items']))
        self.assertNotIn('137', json.dumps(payload['items'][0]['arguments']))
        self.post.assert_not_awaited()
        result = await graph.ainvoke(Command(resume={'action': 'decide', 'runId': 'run-id',
            'approvalId': payload['approvalId'], 'decisions': {payload['items'][0]['approvalId']: 'approve'}}), self.cfg)
        self.assertIn('137', result['final_reply'])
        self.assertIn('已创建 Issue', result['final_reply'])
        read.assert_awaited_once_with(1)
        self.post.assert_awaited_once()

    async def test_refuse_duplicate_or_incomplete_decisions_and_stale_batch(self):
        snapshot = await self.prepare([issue(1), issue(2)])
        payload = interrupt_payload(snapshot)
        first, second = [item['approvalId'] for item in payload['items']]
        with self.assertRaises(ValueError):
            tool_approval.batch_payload([payload['items'][0]] * 2)
        for choice in (None, {first:'approve'}, {first:'approve', 'extra':'approve'},
                       {first:'approve', second:'approve', 'extra':'reject'}, {first:'yes', second:'reject'}):
            with self.assertRaises(ValueError):
                tool_approval.validate_decisions(payload, 'decide', choice)
        with patch('langgraph.types.interrupt', return_value={'runId': 'run-id', 'approvalId': first,
                'action':'decide', 'decisions': {first:'approve', second:'approve'}}):
            with self.assertRaises(PermissionError):
                await native.native_execute_write(snapshot.values)
        self.post.assert_not_awaited()
        self.assertFalse(self.repo.receipts)

    async def test_all_rejected(self):
        snapshot = await self.prepare([issue(1), issue(2)])
        payload = interrupt_payload(snapshot)
        graph = _build_graph().compile(checkpointer=self.saver)
        result = await graph.ainvoke(Command(resume={'action':'decide', 'runId':'run-id',
            'approvalId':payload['approvalId'], 'decisions':{i['approvalId']:'reject' for i in payload['items']}}), self.cfg)
        self.assertEqual(2, result['final_reply'].count('用户拒绝'))
        self.assertEqual(2, len(self.repo.receipts))
        self.post.assert_not_awaited()

    async def test_missing_item_old_client_and_stale_id_do_not_claim_run(self):
        snapshot = await self.prepare([issue(1), issue(2)])
        payload = interrupt_payload(snapshot)
        first, second = [item['approvalId'] for item in payload['items']]
        graph = SimpleNamespace(aget_state=AsyncMock(return_value=snapshot))
        self.repo.get = AsyncMock(return_value=self.state)
        self.repo.claim_resume = AsyncMock(return_value=self.state)
        service = RunService(AsyncMock(), AsyncMock(), self.repo)
        request = SimpleNamespace(user_id=self.state['user_id'], conversation_id=42, run_id='run-id',
                                  draft_hash=None, approval_id=payload['approvalId'], action='approve')
        for action, decisions, aid, code in (
                ('approve', None, payload['approvalId'], 422),
                ('decide', {first:'approve'}, payload['approvalId'], 422),
                ('decide', {first:'approve', second:'reject'}, first, 409)):
            request.action, request.decisions, request.approval_id = action, decisions, aid
            with self.assertRaises(HTTPException) as err:
                await service.prepare_resume(request, graph)
            self.assertEqual(code, err.exception.status_code)
        self.repo.claim_resume.assert_not_awaited()
        request.approval_id = payload['approvalId']
        await service.prepare_resume(request, graph)
        self.repo.claim_resume.assert_awaited_once()

    async def test_unknown_is_reported_per_item_never_retried(self):
        snapshot = await self.prepare([issue(1), issue(2)])
        payload = interrupt_payload(snapshot)
        self.post.side_effect = [tool_approval.UNKNOWN, {'status': 'succeeded', 'url': ISSUE_URL}]
        decision = {'action':'decide', 'runId':'run-id', 'approvalId':payload['approvalId'],
                    'decisions':{i['approvalId']:'approve' for i in payload['items']}}
        with patch('langgraph.types.interrupt', return_value=decision):
            for _ in range(2):
                result = await native.native_execute_write(snapshot.values)
                self.assertIn('结果未确认', result['final_reply'])
                self.assertEqual(1, result['final_reply'].count('已创建 Issue'))
                self.assertTrue(result['stop_reason'])
        self.assertEqual(2, self.post.await_count)

    async def test_permission_revoked_before_resume_blocks_dispatch(self):
        snapshot = await self.prepare([issue(1), issue(2)])
        payload = interrupt_payload(snapshot)
        graph = _build_graph().compile(checkpointer=self.saver)
        with patch.object(native.settings, 'AGENT_GITHUB_ISSUE_WRITE_ENABLED', False):
            result = await graph.ainvoke(Command(resume={'action':'decide', 'runId':'run-id',
                'approvalId':payload['approvalId'], 'decisions':{i['approvalId']:'approve' for i in payload['items']}}), self.cfg)
        self.assertIn('未执行', result['final_reply'])
        self.post.assert_not_awaited()

    async def test_missing_read_answer_does_not_discard_writes(self):
        query = tool('get_trending_topics', 'read', {})
        failed = {'final_reply': '不应显示', 'citations': None, 'article_cards': None, 'stop_reason': '超时'}
        with patch.object(native, 'native_answer_node', new=AsyncMock(return_value=failed)):
            answer = await native.batch_read_answer(self.state | {'native_pending_calls': [query]},
                {'task_results': {'read': {'status': 'succeeded'}}})
        self.assertNotIn('不应显示', answer['final_reply'])
        snapshot = await self.prepare([issue(1), issue(2)])
        batch = snapshot.values['native_write_batch']
        payload = batch['payload']
        decision = {'action': 'decide', 'runId': 'run-id', 'approvalId': payload['approvalId'],
                    'decisions': {i['approvalId']: 'approve' for i in payload['items']}}
        with patch('langgraph.types.interrupt', return_value=decision):
            result = await native.execute_approved_batch(snapshot.values, batch | {'answer': answer})
        self.assertTrue(result['stop_reason'])
        self.assertIn('本批查询没有可核实的结果', result['final_reply'])
        self.assertEqual(2, result['final_reply'].count('已创建 Issue'))

    async def test_approval_cannot_be_reused_with_changed_arguments(self):
        snapshot = await self.prepare([issue(1), issue(2)])
        payload = interrupt_payload(snapshot)
        decision = {'action': 'decide', 'runId': 'run-id', 'approvalId': payload['approvalId'],
                    'decisions': {i['approvalId']: 'approve' for i in payload['items']}}
        with patch('langgraph.types.interrupt', return_value=decision):
            result = await native.native_execute_write(snapshot.values | {'native_pending_calls': [issue(3), issue(2)]})
        self.post.assert_awaited_once()
        self.assertEqual('Issue 2', self.post.await_args.args[0]['title'])
        self.assertTrue(result['stop_reason'])

    async def test_batch_interrupt_payload_preserves_read_citations(self):
        citation = {'id': 'native_2_1:1', 'title': 'Redis 实战', 'url': 'https://example.com/redis', 'sourceType': 'web'}
        read_answer = {'final_reply': '参考 **Redis 实战**[native_2_1:1]。', 'citations': [citation], 'article_cards': []}
        with patch.object(native, 'batch_read_answer', new=AsyncMock(return_value=read_answer)):
            execute = native.execute_tool_node
            async def run(state):
                task = state['plan']['tasks'][0]
                if task['tool_name'] != 'get_trending_topics':
                    return await execute(state)
                return {'task_results': {task['task_id']: {**task, 'status': 'succeeded', 'result': 'Redis',
                                                           'citations': [citation], 'article_cards': []}}}
            self.enterContext(patch.object(native, 'execute_tool_node', side_effect=run))
            snapshot = await self.prepare([issue(1), tool('get_trending_topics', 'read', {})])
        payload = interrupt_payload(snapshot)
        self.assertEqual(read_answer['final_reply'], payload['readSummary'])
        self.assertEqual([citation], payload['citations'])
