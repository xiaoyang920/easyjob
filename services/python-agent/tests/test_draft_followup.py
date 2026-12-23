import json
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from app.graph import builder, native_main_agent as native, staged_runtime
from app.graph.native_workflows import draft_followup, workflow_plan
from app.graph.nodes import writing_worker
from app.models.draft import DraftOutput
from app.services import main_tools
from app.services.run_service import RunService, interrupt_payload
from fakes import RUN_ID, repository
from test_native_tool_loop import StreamingModel, runtime_payload
from test_native_workflows import response

ORIGINAL = '# 校园简介\n\n**第一段**  \n下一行。[ref:1]\n\n```py\nprint(42)\n```\n'
SOURCE = {'message_id': '17', 'content': ORIGINAL, 'citations': [
    {'id': 'ref:1', 'title': '学校介绍', 'url': 'https://example.org', 'excerpt': '第一段'}]}


class DraftFollowupTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.object(native.settings, 'AGENT_MAIN_LOOP_MODE', 'native_stream'))
        self.repo = repository()
        self.enterContext(patch.object(staged_runtime, 'run_repository', self.repo))
        self.model = self.enterContext(patch.object(native, 'get_llm', side_effect=AssertionError('Unexpected Main')))
        self.writer = self.enterContext(patch.object(writing_worker, 'generate_draft', AsyncMock(
            return_value=DraftOutput(title='修改稿', summary='摘要', content='修改稿正文。'))))
        self.save = self.enterContext(patch.object(writing_worker, 'save_approved_draft', AsyncMock(return_value=42)))
        self.review = self.enterContext(patch('app.services.grounding.review_text', AsyncMock(return_value=[])))
        self.graph = builder._build_graph().compile(checkpointer=InMemorySaver())

    async def prepare(self, text, source=SOURCE):
        conv = SimpleNamespace(resolve_origin=AsyncMock(return_value=None),
            get_context_for_llm=AsyncMock(return_value=[{'role': 'system', 'content': '只有压缩摘要'}]),
            draft_source=AsyncMock(return_value=source), add_message=AsyncMock(return_value=123))
        service = RunService(conv, SimpleNamespace(load_context=AsyncMock(return_value={})), self.repo,
            history=SimpleNamespace(previous=AsyncMock(return_value=({}, {})), public_directory=AsyncMock(return_value={})))
        request = SimpleNamespace(conversation_id=11, request_id='convert', user_id=7,
            origin_article_id=None, message=text, image_paths=[])
        _, self.config, state = await service.prepare_chat(request, None)
        conv.draft_source.assert_awaited_once_with(11, 7)
        return state

    async def preview(self, text):
        await self.graph.ainvoke(await self.prepare(text), self.config)
        approval = interrupt_payload(await self.graph.aget_state(self.config))
        self.assertEqual('confirm_save_draft', approval['action'])
        self.save.assert_not_awaited()
        return approval

    def test_only_whole_conversion_requests(self):
        for phrase in ('写成草稿', '你写成草稿', '请把上面的文章原样保存为草稿', '保存到草稿箱', '直接存为草稿吧',
                       '麻烦你把刚才写的文章保存到我的草稿箱'):
            self.assertEqual('verbatim', draft_followup(phrase), phrase)
        for phrase in ('先别保存为草稿', '如何保存为草稿？', '写成草稿，只查站内', '写一篇草稿',
                       '把小节2写成草稿', '把上一段写成草稿', '写成草稿后发布', '把这篇文章保存为草稿吗'):
            self.assertFalse(draft_followup(phrase), phrase)
        self.assertEqual('polish', draft_followup('帮我把刚才的回答润色一下，再保存到草稿箱'))
        self.assertEqual('rewrite', draft_followup('重写一份草稿'))

    async def test_preserve_markdown_without_model_then_save_only_after_approval(self):
        approval = await self.preview('写成草稿')
        self.assertEqual(ORIGINAL, approval['draft'])
        self.assertEqual('校园简介', approval['title'])
        self.assertEqual(SOURCE['citations'], approval['citations'])
        self.assertNotIn('ref:1', approval['summary'])
        self.assertIn('原文', approval['message'])
        self.assertIsNone(approval['targetArticleId'])
        result = await self.graph.ainvoke(Command(resume={
            'runId': RUN_ID, 'draftHash': approval['draftHash'], 'action': 'approve'}), self.config)
        self.assertEqual(42, result['draft_article_id'])
        self.assertEqual(ORIGINAL, self.save.await_args.args[1].content)
        self.assertEqual(approval['draftHash'], self.save.await_args.args[0]['draft_hash'])
        self.model.assert_not_called()
        self.writer.assert_not_awaited()
        self.review.assert_not_awaited()

    async def test_revision_uses_generation_then_can_be_rejected(self):
        original = await self.preview('保存为草稿')
        await self.graph.ainvoke(Command(resume={'runId': RUN_ID, 'draftHash': original['draftHash'],
                                                'action': '请精简正文'}), self.config)
        revised = interrupt_payload(await self.graph.aget_state(self.config))
        self.assertNotEqual(original['draftHash'], revised['draftHash'])
        self.assertEqual('修改稿正文。', revised['draft'])
        self.assertNotIn('原文', revised['message'])
        await self.graph.ainvoke(Command(resume='reject'), self.config)
        self.writer.assert_awaited_once()
        self.save.assert_not_awaited()

    async def test_missing_source_is_not_fabricated(self):
        result = await self.graph.ainvoke(await self.prepare('保存为草稿', {}), self.config)
        self.assertEqual('missing_draft_source', result['stop_reason'])
        self.assertIn('正文', result['final_reply'])
        self.model.assert_not_called()
        self.writer.assert_not_awaited()
        self.save.assert_not_awaited()

    async def test_unmatched_citations_do_not_trigger_generation(self):
        result = await self.graph.ainvoke(await self.prepare('你写成草稿', SOURCE | {'citations': []}), self.config)
        self.assertEqual('invalid_draft_source', result['stop_reason'])
        self.writer.assert_not_awaited()
        self.save.assert_not_awaited()

    async def test_polish_uses_full_original_and_existing_review(self):
        approval = await self.preview('润色后保存为草稿')
        self.assertEqual('修改稿正文。', approval['draft'])
        self.writer.assert_awaited_once()
        task, prompt = self.writer.await_args.args
        self.assertIn(json.dumps(ORIGINAL, ensure_ascii=False), task)
        self.assertIn('仅润色原文', prompt)
        self.model.assert_not_called()

    async def test_rewrite_requires_new_search_then_writes_from_results(self):
        model = StreamingModel(responses=[
            response('search_knowledge', 'new', {'query': '校园简介'}),
            response('create_article_draft', 'draft', {'instruction': '重写校园简介', 'depends_on': ['native_1_0']})])
        self.model.side_effect = None
        self.model.return_value = model
        evidence = {'status': 'succeeded', 'rag_context': '新检索到的内容', 'article_cards': [],
                    'citations': [{'id': 'native_1_0:1', 'title': '资料', 'excerpt': '新检索到的内容'}]}
        with patch.object(main_tools, 'retrieve_evidence', AsyncMock(return_value=evidence)) as search:
            approval = await self.preview('重新写一篇草稿')
        self.assertEqual('修改稿正文。', approval['draft'])
        self.assertTrue(search.await_args.args[0]['refresh_requested'])
        self.assertEqual('search_knowledge', runtime_payload(model.requests[0])['draft_workflow']['next_tool'])
        self.assertEqual('create_article_draft', runtime_payload(model.requests[1])['draft_workflow']['next_tool'])
        task, prompt = self.writer.await_args.args
        self.assertIn('新检索到的内容', task)
        self.assertIn('重新检索', prompt)

    async def test_rewrite_cannot_substitute_historical_result(self):
        state = await self.prepare('重新写一篇草稿')
        state['task_results'] = {'old': {'kind': 'search', 'status': 'succeeded',
                                          'retrieval_target': 'knowledge', 'previous_run_id': 'previous'}}
        with self.assertRaisesRegex(ValueError, '重新检索'):
            workflow_plan(state, {'name': 'create_article_draft', 'args': {
                'instruction': '重写', 'depends_on': ['old']}}, 1, state['task_results'])
