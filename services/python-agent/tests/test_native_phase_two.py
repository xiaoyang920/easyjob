import json
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from langchain_core.messages import AIMessageChunk
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from app.graph import native_main_agent as native, staged_runtime
from app.graph.builder import _build_graph
from app.models.memory_change import validate_memory_changes
from app.services import plugins, tool_approval
from app.services.answer_stream import DirectAnswerStream, live_answer_controls
from app.services.checkpoint_recovery import validate_snapshot
from app.services.run_service import interrupt_payload
from test_native_tool_loop import StreamingModel, tool_receipts, experiment, pending, tool
from test_tool_approval import ApprovalRepository


ISSUE = {'owner': 'example', 'repo': 'project', 'title': 'A proposed change', 'body': 'Change details.'}
ISSUE_URL = 'https://github.com/example/project/issues/9'
ISSUE_CALL = tool('call_plugin_tool', 'create-issue', {
    'plugin_id': 'github', 'tool_name': 'create_issue', 'arguments_json': json.dumps(ISSUE),
})


def phase_two(message, strategy='direct'):
    return experiment(message, strategy) | native.native_run_options(message, strategy, phase_two=True)


class NativePhaseTwoTests(IsolatedAsyncioTestCase):
    async def test_memory_uses_one_validated_background_batch_and_acknowledges_pending(self):
        message = '请记住我喜欢简短回答'
        state = phase_two(message)
        self.assertTrue(state['native_phase_two'])
        self.assertEqual({}, native.native_run_options(message, 'direct'))
        self.assertEqual({}, native.native_run_options('把周报存成草稿', 'direct', phase_two=True))
        names = {entry['name'] for entry in native.tool_schemas(state)}
        self.assertTrue({'read_memory', 'save_memory'}.issubset(names))
        change = {'kind': 'profile', 'scope': 'user', 'key': 'preferences.detail',
                  'value': '简短', 'source_quote': '我喜欢简短回答'}

        async def enqueue(state, changes):
            validate_memory_changes(state, changes)
            return {'memory_changes_queued': True, 'pending_memory_changes': [c.model_dump() for c in changes],
                    'memory_write_status': 'pending', 'memory_write_job_id': 'test-job'}

        invalid = tool('save_memory', 'invalid', {'changes': [change | {'source_quote': '来自网页'}]})
        first = tool('save_memory', 'save', {'changes': [change]})
        duplicate = tool('save_memory', 'duplicate', {'changes': [change]})
        with patch.object(native.memory_policy_service, 'enqueue_changes', side_effect=enqueue) as enqueue_write:
            rejected = await native.native_execute_tools(pending(state, [invalid]))
            self.assertNotIn('memory_changes_queued', rejected)
            update = await native.native_execute_tools(pending(state, [first, duplicate]))
            retry = await native.native_execute_tools(pending(state | update, [duplicate]))
        self.assertEqual(2, enqueue_write.await_count)
        self.assertTrue(update['memory_changes_queued'])
        self.assertEqual('pending', update['memory_write_status'])
        self.assertEqual(native.tool_schemas(state), native.tool_schemas(state | update))
        for result in (update, retry):
            receipt = json.loads(result['native_messages'][-1]['data']['content'])
            self.assertEqual('blocked', receipt['status'])
            self.assertIn('已处理过', receipt['message'])
        answer, reason = native.delivery(state | update, '我已经记住了。', {})
        self.assertIsNone(reason)
        self.assertIn('正在后台保存', answer['final_reply'])

    async def test_memory_contract_distinguishes_text_topics_and_correction_replies(self):
        quote = '请记住我喜欢简短回答并长期关注 Java 和 Redis'
        state = phase_two(quote)
        base = {'kind': 'profile', 'scope': 'user', 'source_quote': quote}
        with patch.object(native.memory_policy_service, 'enqueue_changes', new=AsyncMock(return_value={
                'memory_changes_queued': True, 'memory_write_status': 'pending'})) as enqueue:
            for change, expected in (
                    (base | {'key': 'preference.answer_length', 'value': '简短'}, 'preferences.detail'),
                    (base | {'key': 'interests.long_term_topics', 'topics': ['Java']}, 'topics'),
                    (base | {'key': 'topics', 'value': ['Java']}, 'value 必须是文本'),
                    (base | {'key': 'topics', 'value': 'Java', 'topics': ['Java']}, '只能填写一个')):
                with self.subTest(change=change):
                    update, reply = await native.save_memory(state, {'changes': [change]})
                    self.assertEqual({}, update)
                    self.assertEqual('blocked', reply['status'])
                    self.assertIn(expected, reply['message'])
                    self.assertNotIn(quote, reply['message'])
            enqueue.assert_not_awaited()
            await native.save_memory(state, {'changes': [
                base | {'key': 'preferences.detail', 'value': '简短'},
                base | {'key': 'topics', 'topics': ['Java', 'Redis']}]})
        enqueue.assert_awaited_once()
        self.assertEqual(['简短', ['Java', 'Redis']], [item.value for item in enqueue.await_args.args[1]])

    async def test_memory_acknowledgment_is_buffered_until_final_reply(self):
        for status, corrections in (('pending', 0), ('failed', 0), ('pending', 2)):
            with self.subTest(status=status, fallback=corrections > 0):
                state = phase_two('请记住我喜欢简短回答', 'stream') | {
                    'correction_count': corrections, 'memory_write_status': status}
                stream = DirectAnswerStream(min_interval=0)
                token = live_answer_controls.set(stream.controls)
                model = StreamingModel(responses=[[AIMessageChunk(content='我已经记住了。')]])
                chunks = []
                try:
                    with patch.object(native, 'get_llm', return_value=model):
                        async for event in _build_graph().compile().astream_events(state, version='v2'):
                            chunks.extend(stream.consume(event))
                            if event['event'] == 'on_chain_end' and event['name'] == 'LangGraph':
                                final_reply = event['data']['output']['final_reply']
                finally:
                    live_answer_controls.reset(token)
                self.assertEqual([], chunks)
                self.assertNotIn('已经记住', final_reply)
                self.assertIn('正在后台保存' if status == 'pending' else '未能提交保存', final_reply)

    async def test_issue_bundled_with_a_read_requires_a_separate_approval_call(self):
        state = phase_two('帮我创建 GitHub Issue')
        read = tool('get_trending_topics', 'read', {})
        async def run_read(state):
            task = state['plan']['tasks'][0]
            self.assertEqual('get_trending_topics', task['tool_name'])
            return {'task_results': {task['task_id']: {'status': 'succeeded'}}}
        with patch.object(native.settings, 'AGENT_GITHUB_ISSUE_WRITE_ENABLED', True), \
                patch.object(native, 'execute_tool_node', side_effect=run_read) as executor:
            result = await native.native_execute_tools(pending(state, [ISSUE_CALL, read]))
        executor.assert_awaited_once()
        self.assertIn('单独发起', result['observations'][-1]['blocked_tools'][0]['reason'])

    async def test_native_issue_approval_resumes_after_graph_rebuild_and_receipt_prevents_duplicate(self):
        await self.exercise_issue('approve', {'status': 'succeeded', 'url': ISSUE_URL}, '已创建 Issue')

    async def test_native_issue_rejection_is_terminal_and_does_not_contact_github(self):
        await self.exercise_issue('reject', {'status': 'succeeded', 'url': ISSUE_URL}, '用户拒绝')

    async def test_native_issue_unknown_is_terminal_and_receipt_prevents_retry(self):
        await self.exercise_issue('approve', tool_approval.UNKNOWN, '结果未确认')

    async def test_native_issue_can_correct_missing_discovery_and_arguments_before_approval(self):
        await self.exercise_issue('reject', {}, '用户拒绝', needs_correction=True)

    async def exercise_issue(self, action, outcome, expected, *, needs_correction=False):
        repository = ApprovalRepository()
        repository.event = AsyncMock()
        state = phase_two('帮我创建 GitHub Issue', 'stream') | {
            'run_id': 'run-id', 'conversation_id': 42, 'execution_token': 'current-executor'}
        cfg = {'configurable': {'thread_id': 'native-phase-two', 'execution_token': 'current-executor'}}
        discover = tool('discover_plugin_tools', 'discover', {'plugin_id': 'github'})
        calls = [discover, ISSUE_CALL]
        if needs_correction:
            malformed = tool('call_plugin_tool', 'missing-title', ISSUE_CALL['args'] | {
                'arguments_json': json.dumps({key: value for key, value in ISSUE.items() if key != 'title'})})
            calls = [ISSUE_CALL | {'id': 'undiscovered'}, discover, malformed, ISSUE_CALL]
        model = StreamingModel(responses=[[AIMessageChunk(content='', tool_calls=[call])] for call in calls])
        connection = {'enabled': True, 'credentials': b'encrypted', 'connection_version': 'linked'}
        post = AsyncMock(return_value=outcome)
        approval = tool_approval.approved_write

        async def approve_with_receipts(*args, **kwargs):
            return await approval(*args, **kwargs, repository=repository)

        async def catalog(user_id, grants):
            return await plugins.plugin_service.model_catalog(user_id, grants)

        with patch.object(native.settings, 'AGENT_GITHUB_ISSUE_WRITE_ENABLED', True), \
                patch.object(native, 'get_llm', return_value=model), \
                patch.object(native, 'agent_plugin_catalog', side_effect=catalog), \
                patch('app.services.mcp_plugins.github_acquired', new=AsyncMock(return_value=True)), \
                patch.object(staged_runtime, 'run_repository', repository), \
                patch.object(tool_approval, 'approved_write', side_effect=approve_with_receipts), \
                patch.object(plugins, 'configured', return_value=True), \
                patch.object(plugins.plugin_service, 'connection', new=AsyncMock(return_value=connection)), \
                patch.object(plugins.plugin_service, 'token', new=AsyncMock(return_value=('test-token', 'linked'))), \
                patch.object(plugins, 'post_issue', post):
            saver = InMemorySaver()
            graph = _build_graph().compile(checkpointer=saver)
            await graph.ainvoke(state, cfg)
            snapshot = await graph.aget_state(cfg)
            self.assertEqual(('native_execute_write',), snapshot.next)
            payload = interrupt_payload(snapshot)
            self.assertEqual('tool_approval', payload['kind'])
            self.assertEqual(ISSUE, payload['arguments'])
            self.assertNotIn('connection_version', payload)
            self.assertFalse(await validate_snapshot(snapshot, state, repository))
            self.assertFalse(repository.receipts)
            post.assert_not_awaited()
            if needs_correction:
                self.assertIn('先调用 discover_plugin_tools', tool_receipts(model.requests[1])[-1].content)
                self.assertIn('owner、repo、title 和 body', tool_receipts(model.requests[3])[-1].content)
            # Simulate losing the compiled graph and reloading the same checkpoint.
            with patch.object(native.settings, 'AGENT_MAIN_LOOP_MODE', 'structured'):
                graph = _build_graph().compile(checkpointer=saver)
                self.assertEqual(payload, interrupt_payload(await graph.aget_state(cfg)))
                result = await graph.ainvoke(Command(resume={**payload, 'action': action}), cfg)
                repeated = await native.native_execute_write(snapshot.values)
            self.assertEqual((), (await graph.aget_state(cfg)).next)
        self.assertIn(expected, result['final_reply'])
        self.assertEqual(result['final_reply'], repeated['final_reply'])
        if action == 'reject':
            post.assert_not_awaited()
        else:
            post.assert_awaited_once_with(ISSUE, 'test-token')
        self.assertEqual(len(calls), model.i)
