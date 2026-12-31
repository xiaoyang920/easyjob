import asyncio
import json
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from langchain_core.messages import AIMessage, AIMessageChunk
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from app.graph import action_runtime, builder, native_browser, native_main_agent as native, staged_runtime
from app.graph.nodes import writing_worker
from app.graph.native_workflows import requested_draft
from app.graph.state_factory import create_initial_state
from app.models.draft import DraftOutput
from app.services import browser_control, main_tools
from app.services.answer_stream import DirectAnswerStream
from app.services.result_access import result_version
from app.services.run_service import interrupt_payload
from fakes import RUN_ID, repository
from test_native_tool_loop import StreamingModel, runtime_payload, streamed_graph, tool, tool_receipts


def workflow_state(message, **values):
    return create_initial_state(7, message, []) | native.native_run_options(
        message, 'stream', full=True, phase_two=True) | values


def response(name, call_id, args):
    return [AIMessageChunk(content='', tool_calls=[tool(name, call_id, args)])]


class NativeWorkflowTests(IsolatedAsyncioTestCase):
    async def test_retry_of_draft_request_routes_chat_candidate_to_save_confirmation(self):
        from app.services.run_service import RunService

        history = [{'role': 'user', 'content': '介绍这部小说'}, {'role': 'assistant', 'content': '小说简介。'},
                   {'role': 'user', 'content': '写成草稿，只查站内'},
                   {'role': 'assistant', 'content': '草稿尚未生成。'},
                   {'role': 'user', 'content': '你再试一下'},
                   {'role': 'assistant', 'content': '< | | DSML | | calls>旧工具调用</ | | DSML | | calls>'}]
        conv = SimpleNamespace(resolve_origin=AsyncMock(return_value=None),
            get_context_for_llm=AsyncMock(return_value=history), add_message=AsyncMock(return_value=123))
        service = RunService(conv, SimpleNamespace(load_context=AsyncMock(return_value={})), repository(),
            history=SimpleNamespace(previous=AsyncMock(return_value=({}, {})), public_directory=AsyncMock(return_value={})))
        request = SimpleNamespace(conversation_id=11, request_id='retry-draft', user_id=7,
            origin_article_id=None, message='你重新试下', image_paths=[])
        abandoned = '这是一段没有交付到草稿流程的正文。'
        model = StreamingModel(responses=[[AIMessageChunk(content=abandoned)],
            response('create_article_draft', 'draft', {'instruction': '把小说简介写成草稿'})])
        content = DraftOutput(title='小说简介', summary='内容摘要', content='这是小说简介的草稿正文。')
        with patch.multiple(native.settings, AGENT_MAIN_LOOP_MODE='native_stream', TOOL_PILOT_USERS={'7'},
                            RESULT_READ_MODE='batch', TOOL_NAMESPACES_ENABLED=False, EDITOR_PATCH_ENABLED=False), \
                patch.object(native, 'get_llm', return_value=model), \
                patch.object(staged_runtime, 'run_repository', repository()), \
                patch.object(writing_worker, 'generate_draft', AsyncMock(return_value=content)) as generate, \
                patch.object(writing_worker, 'save_approved_draft', AsyncMock(return_value=42)) as save:
            _, config, state = await service.prepare_chat(request, None)
            graph = builder._build_graph().compile(checkpointer=InMemorySaver())
            await graph.ainvoke(state, config)
            approval = interrupt_payload(await graph.aget_state(config))
            self.assertEqual('confirm_save_draft', approval['action'])
            save.assert_not_awaited()
            saved = await graph.ainvoke(Command(resume={'runId': RUN_ID, 'draftHash': approval['draftHash'],
                                                       'action': 'approve'}), config)
        self.assertEqual(['batch_read'], saved['native_tool_features'])
        self.assertEqual('你重新试下', state['user_message'])
        self.assertEqual('写成草稿，只查站内', state['native_draft_request'])
        self.assertEqual(['plugin_read', 'web_search'], state['restricted_capabilities'])
        self.assertEqual(42, saved['draft_article_id'])
        self.assertEqual(native.tool_schemas(saved | {'business_complete': False}), native.tool_schemas(saved))
        self.assertIn('上一轮只返回了聊天正文', runtime_payload(model.requests[1])['draft_retry_notice'])
        self.assertIn('小说简介', model.requests[1][1].content)
        self.assertNotIn(abandoned, model.requests[1][1].content)
        self.assertNotIn('DSML', model.requests[1][1].content)
        generate.assert_awaited_once()
        save.assert_awaited_once()

    async def test_platform_draft_requests_recover_from_text_tool_markup(self):
        from app.services.run_service import RunService

        for message in ('你写一篇草稿', '我说的是能发布到我们平台的草稿', '我说写文章就是写草稿'):
            with self.subTest(message=message):
                history = [{'role': 'user', 'content': '写一篇小说介绍'},
                           {'role': 'assistant', 'content': '小说简介。'}]
                conv = SimpleNamespace(resolve_origin=AsyncMock(return_value=None),
                    get_context_for_llm=AsyncMock(return_value=history), add_message=AsyncMock(return_value=123))
                repo = repository()
                service = RunService(conv, SimpleNamespace(load_context=AsyncMock(return_value={})), repo,
                    history=SimpleNamespace(previous=AsyncMock(return_value=({}, {})),
                                            public_directory=AsyncMock(return_value={})))
                request = SimpleNamespace(conversation_id=11, request_id='platform-draft', user_id=7,
                    origin_article_id=None, message=message, image_paths=[])
                model = StreamingModel(responses=[[
                    AIMessageChunk(content='我先确认一下。< | | DSML | | invoke name="discover_plugin_tools">'),
                    AIMessageChunk(content='{"query": "创建文章草稿"}</ | | DSML | | invoke>'),
                ], response('create_article_draft', 'draft', {'instruction': '写一篇小说介绍'})])
                content = DraftOutput(title='小说介绍', summary='摘要', content='小说介绍正文。')
                with patch.object(native.settings, 'AGENT_MAIN_LOOP_MODE', 'native_stream'), \
                        patch.object(native, 'get_llm', return_value=model), \
                        patch.object(staged_runtime, 'run_repository', repo), \
                        patch.object(native, 'native_execute_tools', AsyncMock()) as execute, \
                        patch.object(writing_worker, 'generate_draft', AsyncMock(return_value=content)), \
                        patch.object(writing_worker, 'save_approved_draft', AsyncMock()) as save:
                    _, config, state = await service.prepare_chat(request, None)
                    graph = builder._build_graph().compile(checkpointer=InMemorySaver())
                    await graph.ainvoke(state, config)
                    approval = interrupt_payload(await graph.aget_state(config))
                self.assertEqual(message, state['native_draft_request'])
                self.assertEqual('create_article_draft', runtime_payload(model.requests[0])['draft_workflow']['next_tool'])
                self.assertEqual('confirm_save_draft', approval['action'])
                self.assertNotIn('DSML', str(model.requests[1]))
                execute.assert_not_awaited()
                save.assert_not_awaited()

    async def test_draft_without_tool_delivery_is_incomplete_and_does_not_stream_chat_text(self):
        text = '聊天里的草稿正文。'
        state = workflow_state('写成草稿', native_draft_request='写成草稿', native_workflows=['drafts'])
        model = StreamingModel(responses=[[AIMessageChunk(content=text)], [AIMessageChunk(content=text)]])
        with patch.object(native, 'get_llm', return_value=model):
            frames, result = await streamed_graph(state, DirectAnswerStream(min_interval=0))
        self.assertEqual(2, model.i)
        self.assertFalse(frames)
        self.assertEqual('native_draft_not_generated', result['backend_boundary']['reason_code'])
        self.assertNotIn(text, result['final_reply'])

    def test_draft_intent_does_not_resume_unrelated_or_completed_actions(self):
        history = [{'role': 'user', 'content': '写成草稿'}, {'role': 'assistant', 'content': '尚未生成。'}]
        for retry in ('重新试试', '你重新试下', '你再试下', '请你重试一下', '麻烦你再试一次？'):
            with self.subTest(retry=retry):
                self.assertEqual('写成草稿', requested_draft(retry, history, {}))
        self.assertEqual('把这篇文章写成草稿', requested_draft('把这篇文章写成草稿', [], {}))
        self.assertEqual('', requested_draft('重新试试', history, {'saved_draft_id': '42'}))
        for request in ('解释一下', '你重新试下网页搜索', '写草稿的方法', '写个草稿给我，不用保存', '写成草稿是什么意思？'):
            self.assertEqual('', requested_draft(request, history, {}))
        history.append({'role': 'user', 'content': '解释一下'})
        self.assertEqual('', requested_draft('重新试试', history, {}))

    def test_article_clarification_survives_consecutive_draft_retries_only(self):
        clarification = '我说写文章就是写草稿'
        history = [{'role': 'user', 'content': '你写个介绍齐鲁工业大学的文章'},
                   {'role': 'assistant', 'content': '文章正文'}]
        self.assertEqual('', requested_draft('你去试试啊', history, {}))
        for message in (clarification, '为什么不行，现在试试，写草稿的工具肯定有啊', '你去试试啊'):
            self.assertEqual(clarification, requested_draft(message, history, {}))
            history.extend([{'role': 'user', 'content': message}, {'role': 'assistant', 'content': '未生成'}])
        for message in ('我说写文章就是写草稿吗？', '写文章', '你去试试搜索网页', '现在试试，别写草稿', '只在聊天里写文章'):
            self.assertEqual('', requested_draft(message, history, {}))
        self.assertEqual('', requested_draft('你去试试啊', history, {'saved_draft_id': '42'}))

    async def test_previous_web_task_then_directory_redirect_to_real_read_before_draft(self):
        await self.check_draft_redirect(batch=False)

    async def test_single_web_source_uses_batch_reader_before_draft_approval_in_pilot(self):
        await self.check_draft_redirect(batch=True)

    async def check_draft_redirect(self, batch):
        from app.services.run_history import RunHistory

        row = SimpleNamespace(_mapping={'status': 'succeeded', 'run_id': 'prev', 'result_json': {}})
        previous, reusable = await RunHistory(SimpleNamespace(fetch_one=AsyncMock(return_value=row))).previous(
            11, 7, RUN_ID, summary_only=True)
        self.assertEqual({}, reusable)
        key = 'history_' + 'a' * 32
        source = {'status': 'succeeded', 'kind': 'search', 'actor': 'main', 'tool_name': 'web_search',
                  'result': '齐鲁工业大学学校简介', 'citations': [
                      {'id': 'native_1_1:web1', 'url': 'https://example.org/', 'title': '学校简介'}]}
        directory = source | {'directory_key': 'school', 'source_version': result_version(source),
                              'original_task_id': 'native_1_1', 'previous_run_id': 'prev',
                              'content_scope': 'index_only', 'result': ''}
        state = workflow_state('写成草稿', run_id=RUN_ID, execution_token='first', conversation_id=11,
            native_workflows=['drafts'], native_draft_request='写成草稿', previous_run=previous,
            public_source_index={key: directory})
        def draft_call(dep, cid):
            return response('create_article_draft', cid, {'instruction': '介绍齐鲁工业大学',
                            'depends_on': [dep], 'requires_evidence': True})
        reader = 'read_task_result'
        read = {'source_task_id': key, 'allow_web': True}
        if batch:
            state['native_tool_features'] = ['batch_read']
            directory['read_tool'] = reader
            reader = 'read_task_results'
            read = {'requests': [{'source_task_id': key}], 'allow_web': True}
        model = StreamingModel(responses=[draft_call('native_1_1', 'old'), draft_call(key, 'index'),
            response(reader, 'read', read), draft_call('native_3_0', 'draft')])
        config = {'configurable': {'thread_id': 'school-web', 'execution_token': 'first'}}
        draft = DraftOutput(title='学校介绍', summary='简介', content=source['result'] + '[native_1_1:web1]')
        with (patch.object(native.settings, 'AGENT_WEB_SEARCH_ENABLED', True),
              patch('app.services.grounding.review_text', AsyncMock(return_value=[])) as review,
              patch.object(native, 'get_llm', return_value=model),
              patch.object(native.public_sources, 'load', AsyncMock(return_value={key: source})) as load,
              patch.object(staged_runtime, 'run_repository', repository()),
              patch.object(writing_worker, 'generate_draft', AsyncMock(return_value=draft)) as generate,
              patch.object(writing_worker, 'save_approved_draft', AsyncMock()) as save):
            denied = state | {'restricted_capabilities': ['web_search']}
            self.assertEqual([], native.draft_read_redirect(denied, [key])['suggested_reads'])
            unrelated = state | {'previous_run': {'run_id': 'other'}}
            self.assertEqual([], native.draft_read_redirect(unrelated, ['native_1_1'])['suggested_reads'])
            graph = builder._build_graph().compile(checkpointer=InMemorySaver())
            await graph.ainvoke(state, config)
            approval = interrupt_payload(await graph.aget_state(config))
        if batch:
            self.assertEqual(reader, runtime_payload(model.requests[0])['public_source_index'][key]['read_tool'])
            self.assertEqual('read_task_result', directory['read_tool'])
        for request in model.requests[1:3]:
            receipt = json.loads(tool_receipts(request)[-1].content)
            self.assertEqual([read], receipt['suggested_reads'])
        self.assertIn('native_3_0', json.loads(tool_receipts(model.requests[3])[-1].content)['message'])
        self.assertEqual('confirm_save_draft', approval['action'])
        review.assert_awaited_once()
        self.assertIn('native_1_1:web1', generate.await_args.args[0])
        load.assert_awaited_once()
        generate.assert_awaited_once()
        save.assert_not_awaited()

    async def test_empty_batch_then_duplicate_can_recover_without_using_empty_evidence(self):
        source_id = 'history_school'
        source = {'status': 'succeeded', 'kind': 'search', 'actor': 'main', 'tool_name': 'search_knowledge',
                  'result': '齐鲁工业大学位于济南。', 'citations': []}
        directory = source | {'directory_key': 'school', 'source_version': result_version(source),
                              'content_scope': 'index_only', 'result': ''}
        message = '我说写文章就是写草稿'
        state = workflow_state(message, run_id=RUN_ID, execution_token='first', conversation_id=11,
            native_workflows=['drafts'], native_draft_request=message, public_source_index={source_id: directory})
        empty = {'requests': [{'source_task_id': source_id, 'query': '大学排名及专业介绍'}]}
        model = StreamingModel(responses=[
            response('read_task_results', 'empty', empty),
            response('read_task_results', 'duplicate', empty),
            response('read_task_result', 'source', {'source_task_id': source_id, 'max_chars': 1000}),
            response('create_article_draft', 'draft', {'instruction': '介绍齐鲁工业大学', 'depends_on': ['native_3_0']}),
        ])
        config = {'configurable': {'thread_id': 'school-draft', 'execution_token': 'first'}}
        draft = DraftOutput(title='学校介绍', summary='简介', content=source['result'])
        with (patch.object(native, 'get_llm', return_value=model),
              patch.object(native.public_sources, 'load', AsyncMock(return_value={source_id: source})) as load,
              patch.object(staged_runtime, 'run_repository', repository()),
              patch.object(writing_worker, 'generate_draft', AsyncMock(return_value=draft)) as generate,
              patch.object(writing_worker, 'save_approved_draft', AsyncMock()) as save):
            graph = builder._build_graph().compile(checkpointer=InMemorySaver())
            await graph.ainvoke(state, config)
            approval = interrupt_payload(await graph.aget_state(config))
        self.assertEqual('confirm_save_draft', approval['action'])
        receipt = json.loads(tool_receipts(model.requests[1])[-1].content)
        self.assertEqual([source_id], receipt['source_task_ids'])
        self.assertEqual('insufficient_evidence', receipt['status'])
        self.assertEqual(2, load.await_count)
        self.assertIn(source['result'], generate.await_args.args[0])
        save.assert_not_awaited()

    def test_single_and_batch_read_schemas_distinguish_literal_and_any_match(self):
        for name in ('read_task_result', 'read_task_results'):
            schema = next(item for item in native.tool_schemas(workflow_state('查资料')) if item['name'] == name)
            args = schema['parameters']
            locator = args if name == 'read_task_result' else args['$defs']['ResultSelection']
            self.assertIn('连续', locator['properties']['query']['description'])
            self.assertIn('命中任一', locator['properties']['queries']['description'])
            self.assertIn('allow_web=true', schema['description'])
            self.assertFalse(args['properties']['allow_web']['default'])
            restricted = next(item for item in native.tool_schemas(workflow_state('只查站内')) if item['name'] == name)
            self.assertNotIn('allow_web', str(restricted))

    async def test_draft_reaches_approval_after_an_empty_historical_read(self):
        from test_editor_tools import snapshot

        source_id = 'history_example'
        source = {'status': 'succeeded', 'kind': 'search', 'actor': 'main', 'tool_name': 'search_knowledge',
                  'result': '第一周完成接口联调。', 'citations': []}
        directory = source | {'directory_key': 'public-directory-entry', 'source_version': result_version(source),
                              'content_scope': 'index_only', 'result': ''}
        state = workflow_state('参考上次资料写一份周报草稿', run_id=RUN_ID, execution_token='first',
            conversation_id=11, native_workflows=['drafts'], editor_context=snapshot(),
            public_source_index={source_id: directory})
        discovery = next(schema for schema in native.tool_schemas(state) if schema['name'] == 'discover_workflow')
        self.assertEqual(['drafts', 'delegation'], discovery['parameters']['properties']['workflow']['enum'])
        model = StreamingModel(responses=[
            response('discover_workflow', 'duplicate', {'workflow': 'drafts'}),
            response('read_task_result', 'empty', {'source_task_id': source_id, 'queries': ['上线验收']}),
            response('read_task_result', 'alias', {'source_task_id': 'native_2_0', 'queries': ['上线验收']}),
            response('read_task_result', 'source', {'source_task_id': source_id, 'max_chars': 1000}),
            response('create_article_draft', 'draft', {'instruction': '整理项目周报', 'depends_on': ['native_4_0']}),
        ])
        config = {'configurable': {'thread_id': 'draft-after-empty-read', 'execution_token': 'first'}}
        draft = DraftOutput(title='项目周报', summary='阶段进展', content='第一周完成接口联调。')
        with patch.object(action_runtime, 'activity', AsyncMock()) as activity, \
                patch.object(native, 'get_llm', return_value=model), \
                patch.object(native.public_sources, 'load', AsyncMock(return_value={source_id: source})) as load, \
                patch.object(staged_runtime, 'run_repository', repository()), \
                patch.object(writing_worker, 'generate_draft', AsyncMock(return_value=draft)) as generate, \
                patch.object(writing_worker, 'save_approved_draft', AsyncMock()) as save:
            graph = builder._build_graph().compile(checkpointer=InMemorySaver())
            await graph.ainvoke(state, config)
            approval = interrupt_payload(await graph.aget_state(config))
        self.assertEqual('confirm_save_draft', approval['action'])
        self.assertEqual(2, load.await_count)
        generate.assert_awaited_once()
        self.assertIn(source['result'], generate.await_args.args[0])
        save.assert_not_awaited()
        discovery_receipt = json.loads(tool_receipts(model.requests[1])[-1].content)
        first_read = json.loads(tool_receipts(model.requests[2])[-1].content)
        self.assertTrue(any(call.args[1:4] == ('task', '回读任务结果', 'no_match')
                            for call in activity.await_args_list))
        alias_read = json.loads(tool_receipts(model.requests[3])[-1].content)
        self.assertEqual(native.WORKFLOW_ALREADY_LOADED, discovery_receipt['code'])
        self.assertEqual('insufficient_evidence', first_read['status'])
        self.assertEqual('blocked', alias_read['status'])
        self.assertEqual(native.RESULT_READ_NO_CONTENT, alias_read['code'])
        self.assertIn('原始来源 ID', alias_read['message'])

    async def test_draft_actions_wait_for_approval_and_keep_existing_version(self):
        doc = {'article_id': '42', 'revision_id': '5', 'lock_version': 3, 'title': '原文', 'summary': '',
               'content': '原文', 'content_type': 2, 'editable': True}
        for existing, decision in ((False, 'reject'), (True, 'approve')):
            with self.subTest(existing=existing, decision=decision):
                steps = [response('discover_workflow', 'load', {'workflow': 'drafts'})]
                args = {'instruction': '整理项目周报'}
                if existing:
                    steps.append(response('read_draft', 'read', {'article_id': 42}))
                    args |= {'draft_source_task_id': 'native_2_0', 'depends_on': ['native_2_0']}
                steps.append(response('create_article_draft', 'draft', args))
                state = workflow_state('生成或更新项目周报草稿', run_id=RUN_ID, execution_token='first')
                initial_tools = {schema['name'] for schema in native.tool_schemas(state)}
                self.assertTrue({'read_draft', 'create_article_draft'} <= initial_tools)
                self.assertEqual(native.tool_schemas(state), native.tool_schemas(state | {'native_workflows': ['drafts']}))
                with self.assertRaises(ValueError):
                    native.prepare_task(state, 'read_draft', {'article_id': 42}, 'read')
                with self.assertRaises(ValueError):
                    native.workflow_plan(state, tool('create_article_draft', 'draft', args), 1, {})
                state_read = {'status': 'succeeded', 'result': doc['content'], 'draft_document': doc,
                              'citations': [], 'article_cards': []}
                config = {'configurable': {'thread_id': f'draft-{decision}', 'execution_token': 'first'},
                          'recursion_limit': 80}
                model = StreamingModel(responses=steps)
                content = DraftOutput(title='项目周报', summary='摘要', content='周报正文。')
                with patch.object(native, 'get_llm', return_value=model), \
                        patch.object(native, 'agent_plugin_catalog', AsyncMock(return_value={
                            'available_plugins': [], 'available_plugin_tools': []})), \
                        patch.object(staged_runtime, 'run_repository', repository()), \
                        patch.object(main_tools, 'retrieve_drafts', AsyncMock(return_value=state_read)), \
                        patch.object(writing_worker, 'generate_draft', AsyncMock(return_value=content)), \
                        patch.object(writing_worker, 'save_approved_draft', AsyncMock(return_value=42)) as save:
                    saver = InMemorySaver()
                    graph = builder._build_graph().compile(checkpointer=saver)
                    await graph.ainvoke(state, config)
                    approval = interrupt_payload(await graph.aget_state(config))
                    self.assertEqual('confirm_save_draft', approval['action'])
                    self.assertEqual('42' if existing else None, approval['targetArticleId'])
                    save.assert_not_awaited()
                    config['configurable']['execution_token'] = 'resumed'
                    graph = builder._build_graph().compile(checkpointer=saver)
                    result = await graph.ainvoke(Command(resume={'runId': RUN_ID, 'draftHash': approval['draftHash'],
                                                                 'action': decision}), config)
                    if existing:
                        save.assert_awaited_once()
                        target = save.call_args.args[0]['target_draft']
                        self.assertEqual(('42', '5', 3), (target['article_id'], target['revision_id'], target['lock_version']))
                    else:
                        save.assert_not_awaited()
                self.assertEqual(model.i, len(steps))
                self.assertEqual(42 if existing else None, result['draft_article_id'])
                self.assertIn('已保存' if existing else '取消', result['final_reply'])

    async def test_delegation_uses_dependency_graph_then_returns_tool_result_to_main(self):
        calls = [
            response('discover_workflow', 'load', {'workflow': 'delegation'}),
            response('delegate_tasks', 'analysis', {'tasks': [
                {'task_id': 'source', 'subagent': 'analysis', 'instruction': '整理第一段'},
                {'task_id': 'combined', 'subagent': 'analysis', 'instruction': '组合总结', 'depends_on': ['source']},
            ]}),
            [AIMessageChunk(content='已完成分步整理。')],
        ]
        model = StreamingModel(responses=calls)
        executed = []

        async def worker(context, task):
            executed.append(task.task_id)
            if task.task_id == 'combined':
                self.assertIn('第一段结果', context['dependency_context'])
            return {task.task_id: {'status': 'succeeded', 'kind': 'analysis', 'actor': 'subagent',
                                   'result': '第一段结果' if task.task_id == 'source' else '整合结果'}}

        state = workflow_state('拆成有依赖的分析任务')
        with patch.object(native, 'get_llm', return_value=model), patch.object(action_runtime, 'run_subagent', worker):
            result = await builder._build_graph().compile().ainvoke(state)
        self.assertEqual(['source', 'combined'], executed)
        self.assertEqual('analysis', tool_receipts(model.requests[-1])[-1].tool_call_id)
        self.assertEqual({'tasks': {'source': 'succeeded', 'combined': 'succeeded'}},
                         json.loads(tool_receipts(model.requests[-1])[-1].content))
        self.assertEqual('已完成分步整理。', result['final_reply'])

    async def test_browser_authorization_can_resume_to_native_browser_node(self):
        state = workflow_state('请用浏览器打开 https://example.org/', browser_on_demand=True, conversation_id=42)
        model = StreamingModel(responses=[
            response('run_browser_task', 'browser', {'goal': '打开用户指定的页面', 'url': 'https://example.org/'}),
        ])
        config = {'configurable': {'thread_id': 'native-browser-denial'}}
        with patch.object(native, 'get_llm', return_value=model), \
                patch.object(browser_control.browser, 'reusable', return_value=None), \
                patch.object(browser_control, 'send_action', AsyncMock()) as action, \
                patch.object(builder, 'main_agent_node', AsyncMock()) as legacy:
            saver = InMemorySaver()
            graph = builder._build_graph().compile(checkpointer=saver)
            await graph.ainvoke(state, config)
            gate = interrupt_payload(await graph.aget_state(config))
            self.assertEqual('browser_authorization', gate['kind'])
            self.assertEqual('https://example.org', gate['target']['origin'])
            config['configurable'].update(browser_authorization_pause_id=gate['pauseId'],
                                          browser_authorization_decision='deny')
            graph = builder._build_graph().compile(checkpointer=saver)
            result = await graph.ainvoke(Command(resume={'pauseId': gate['pauseId']}), config)
        legacy.assert_not_awaited()
        action.assert_not_awaited()
        self.assertEqual('declined', result['native_browser_summary']['status'])
        self.assertIn('未授权', result['final_reply'])

    async def test_browser_observations_stay_in_subagent_while_summary_returns_to_main(self):
        state = workflow_state('读一下当前网页', browser_session_id='connected',
            native_browser_task={'goal': '读取页面标题', 'step': 0})
        link = SimpleNamespace(snapshot=None, tabs=None, results={}, multi_tab=False, vision=False, paused=False,
                               supports_resume=False, last_action=None, scroll_stalls={}, submitted_preview=lambda: [])
        browser_invoke = AsyncMock(side_effect=[
            AIMessage(content='', tool_calls=[tool('browser_observe', 'observe', {})]),
            AIMessage(content='页面标题是测试文档。'),
        ])
        seen_schemas = []

        def bind(schemas):
            seen_schemas.extend(schema['name'] for schema in schemas)
            return SimpleNamespace(ainvoke=browser_invoke)

        async def execute(state):
            tid = state['action_task_ids'][0]
            link.results[tid] = 'PRIVATE_DOM_MARKER'
            return {'task_results': {tid: {'status': 'succeeded', 'kind': 'tool', 'actor': 'main',
                'tool_name': 'browser_observe', 'browser_outcome': 'observed', 'result': '已读取页面',
                'private_context': True}}}

        main_model = StreamingModel(responses=[[AIMessageChunk(content='页面标题是测试文档。')]])
        browser_steps = {'active': [], 'done': []}
        with patch.object(browser_control.browser, 'for_run', return_value=link), \
                patch.object(browser_control.browser, 'pause_payload', return_value=None), \
                patch.object(native_browser, 'get_llm', return_value=SimpleNamespace(bind_tools=bind)), \
                patch.object(builder, 'execute_tool_node', execute), patch.object(native, 'get_llm', return_value=main_model):
            async for event in builder._build_graph().compile().astream_events(state, version='v2'):
                if event['event'] == 'on_custom_event' and event['name'] == 'agent_event':
                    data = event['data']
                    if data.get('label') == '规划浏览器操作':
                        browser_steps[data['status']].append(data['id'])
                if event['event'] == 'on_chain_end' and event['name'] == 'LangGraph':
                    result = event['data']['output']
        self.assertEqual(2, len(set(browser_steps['active'])))
        self.assertEqual(browser_steps['active'], browser_steps['done'])
        self.assertTrue(seen_schemas)
        self.assertTrue(set(seen_schemas) <= browser_control.BROWSER_TOOLS)
        self.assertIn('PRIVATE_DOM_MARKER', browser_invoke.await_args.args[0][1].content)
        self.assertNotIn('PRIVATE_DOM_MARKER', json.dumps(runtime_payload(main_model.requests[0]), ensure_ascii=False))
        self.assertIn('页面标题是测试文档', json.dumps(runtime_payload(main_model.requests[0]), ensure_ascii=False))
        self.assertEqual('页面标题是测试文档。', result['final_reply'])

    def test_browser_view_keeps_recent_unique_text_only_from_the_current_page(self):
        page = {'tabId': 1, 'documentId': 'doc', 'path': '/chat', 'text': '旧段落'}
        pages = [page, {**page, 'text': '前一屏'}, {**page, 'tabId': 2, 'text': '其他标签页内容'},
                 {**page, 'text': '前一屏'}, {**page, 'text': '当前屏'}]
        observations = [json.dumps({'data': snapshot}) for snapshot in pages]
        self.assertEqual(['旧段落', '前一屏'], native_browser.earlier_visible_text(observations, pages[-1]))

    async def test_stalled_scroll_explains_rejection_then_summarizes_existing_page(self):
        state = workflow_state('读取网页上的回答', native_browser_task={'goal': '读取回答', 'step': 2},
            task_results={'read': {'tool_name': 'browser_observe', 'browser_outcome': 'observed'}})
        snapshot = {'id': 'snap', 'tabId': 7, 'text': '当前读到的回答'}
        link = SimpleNamespace(snapshot=snapshot, tabs=None, results={'read': json.dumps({'data': snapshot})},
                               multi_tab=False, vision=False, last_action=None, scroll_stalls={'down': 2},
                               submitted_preview=lambda: [])
        scroll = AIMessage(content='', tool_calls=[tool('browser_scroll', 'scroll', {'dy': 400})])
        invoke = AsyncMock(side_effect=[scroll, scroll, AIMessage(content='已读到部分回答。')])
        model = SimpleNamespace(bind_tools=Mock(return_value=SimpleNamespace(ainvoke=invoke)), ainvoke=invoke)
        with patch.object(browser_control.browser, 'for_run', return_value=link), \
                patch.object(native_browser, 'get_llm', return_value=model):
            first = await native_browser.native_browser_node(state)
            second = await native_browser.native_browser_node(state | first)
            final = await native_browser.native_browser_node(state | second)
        self.assertEqual(['native_browser', 'native_browser', 'native_answer'],
                         [result['main_action'] for result in (first, second, final)])
        requests = [json.loads(call.args[0][1].content) for call in invoke.await_args_list]
        error = requests[1]['previous_action_error']
        self.assertEqual(('scroll_stalled', 'down', False), (error['code'], error['direction'], error['answer_only']))
        self.assertIn('本次滚动未执行', error['message'])
        self.assertTrue(requests[2]['previous_action_error']['answer_only'])
        self.assertEqual(2, model.bind_tools.call_count)
        self.assertIn('当前读到的回答', json.loads(requests[2]['browser_context']['latest_observation'])['data']['text'])
        self.assertEqual('已读到部分回答。', final['native_browser_summary']['text'])

    async def test_images_are_attached_only_to_model_messages(self):
        path = 'ai-chat/7/photo.png'
        image = {'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,ABCDEF'}}
        model = StreamingModel(responses=[[AIMessageChunk(content='我看到了图片。')]])
        state = workflow_state('描述图片', user_image_paths=[path])
        with patch.object(native, 'get_llm', return_value=model), \
                patch.object(native, 'prepare_visual_inputs', return_value={path: image}):
            result = await builder._build_graph().compile().ainvoke(state)
        self.assertIn(image, model.requests[0][2].content)
        self.assertNotIn('ABCDEF', json.dumps(result))
        self.assertEqual('我看到了图片。', result['final_reply'])

    async def test_takeover_reobserves_before_the_native_browser_continues(self):
        state = workflow_state('查看浏览器页面', browser_session_id='connected',
            native_browser_task={'goal': '在接管后核对页面', 'step': 0})
        link = SimpleNamespace(snapshot=None, tabs=None, results={}, multi_tab=False, vision=False, paused=False,
                               supports_resume=True, pause_signal=asyncio.Event(), last_action=None,
                               scroll_stalls={}, submitted_preview=lambda: [])
        pause = {'kind': 'browser_takeover', 'runId': '', 'pauseId': 'takeover', 'browserSessionId': 'connected'}
        model_invoke = AsyncMock(side_effect=[
            AIMessage(content='', tool_calls=[tool('browser_observe', 'observe', {})]),
            AIMessage(content='接管后已核对当前页面。'),
        ])
        model = SimpleNamespace(bind_tools=lambda _: SimpleNamespace(ainvoke=model_invoke))

        async def execute(state):
            link.paused = True
            link.pause_signal.set()
            return {}

        async def reobserve(context):
            task = context['current_task']
            self.assertEqual('browser_observe', task['tool_name'])
            link.results[task['task_id']] = '已接管后重新读取的内容'
            return {'status': 'succeeded', 'result': '已读取当前页面', 'browser_outcome': 'observed'}

        config = {'configurable': {'thread_id': 'native-browser-takeover'}}
        answer_model = StreamingModel(responses=[[AIMessageChunk(content='接管后已核对当前页面。')]])
        with patch.object(browser_control.browser, 'for_run', return_value=link), \
                patch.object(browser_control.browser, 'pause_payload', side_effect=lambda _: pause if link.paused else None), \
                patch.object(browser_control, 'browser_tool', side_effect=reobserve) as observation, \
                patch.object(native_browser, 'get_llm', return_value=model), \
                patch.object(builder, 'execute_tool_node', execute), patch.object(native, 'get_llm', return_value=answer_model):
            graph = builder._build_graph().compile(checkpointer=InMemorySaver())
            await graph.ainvoke(state, config)
            self.assertEqual(pause, interrupt_payload(await graph.aget_state(config)))
            observation.assert_not_awaited()
            link.paused = False
            link.pause_signal.clear()
            config['configurable']['browser_resume_pause_id'] = pause['pauseId']
            result = await graph.ainvoke(Command(resume={'pauseId': pause['pauseId']}), config)
        observation.assert_awaited_once()
        self.assertIn('重新读取的内容', model_invoke.await_args.args[0][1].content)
        self.assertEqual('接管后已核对当前页面。', result['final_reply'])

    async def test_browser_grant_reads_once_then_follows_exact_cross_origin_entry_with_consent(self):
        state = workflow_state('查看学籍', browser_session_id='connected',
            browser_authorization={'origin': 'https://www.example.org', 'outcome': 'allowed'},
            native_browser_task={'goal': '查看学籍', 'step': 0})
        link = SimpleNamespace(snapshot=None, tabs=None, results={}, multi_tab=True, vision=False,
            supports_resume=True, last_action=None, scroll_stalls={}, submitted_preview=lambda: [],
            scoped=True, allowed_origins={'https://www.example.org'}, unchanged_observations=2)
        url = 'https://my.example.org/'
        invoke = AsyncMock(return_value=AIMessage(content='', tool_calls=[tool('browser_open', 'open', {'url': url})]))
        model = SimpleNamespace(bind_tools=Mock(return_value=SimpleNamespace(ainvoke=invoke)))
        with patch.object(browser_control.browser, 'for_run', return_value=link), patch.object(native_browser, 'get_llm', return_value=model):
            first = await native_browser.native_browser_node(state)
            self.assertEqual('browser_observe', first['plan']['tasks'][0]['tool_name'])
            link.snapshot = {'id': 'snap', 'externalLinks': [{'label': '学籍查询', 'url': url}]}
            request = await native_browser.native_browser_node(state | first)
            self.assertEqual('request_browser', request['main_action'])
            self.assertEqual(url, request['browser_request']['url'])
            self.assertNotIn('browser_observe', [s['name'] for s in model.bind_tools.call_args.args[0]])
            self.assertIn(url, invoke.await_args.args[0][1].content)
            link.snapshot = {'id': 'login', 'authChallenge': True}
            pause = await native_browser.native_browser_node(state | request)
            self.assertEqual('browser_handover', pause['plan']['tasks'][0]['tool_name'])
            invoke.assert_awaited_once()

    async def test_navigation_loop_forces_summary_before_repeated_switch(self):
        state = workflow_state('报告入口标题和域名', native_browser_task={'goal': '核对入口', 'step': 5})
        a = {'tabId': 4, 'origin': 'https://a.example.org', 'path': '/', 'title': '首页'}
        b = {'tabId': 8, 'origin': 'https://b.example.org', 'path': '/landing', 'title': '档案'}
        link = browser_control.Link({}, 7, multi_tab=True, scoped=True, allowed_origins={a['origin'], b['origin']})
        link.tabs = [{'id': 4, 'selected': True}, {'id': 8, 'selected': False}]
        link.pending_entry = {'url': b['origin'] + '/', 'labels': ['查询']}
        for page, kind in [(b, 'observe'), (a, 'switch'), (a, 'observe'), (b, 'switch')]:
            link.remember_page(page, kind, {})
            link.snapshot = page
        self.assertEqual([False, True], [tab['selected'] for tab in link.tabs])
        self.assertEqual(b['origin'], link.active_origin)
        invoke = AsyncMock(side_effect=[
            AIMessage(content='', tool_calls=[tool('browser_switch', 'sw', {'tabId': 4})]),
            AIMessage(content='档案 b.example.org')])
        model = SimpleNamespace(bind_tools=Mock(return_value=SimpleNamespace(ainvoke=invoke)), ainvoke=invoke)
        with patch.object(browser_control.browser, 'for_run', return_value=link), patch.object(native_browser, 'get_llm', return_value=model):
            blocked = await native_browser.native_browser_node(state)
            self.assertEqual('native_browser', blocked['main_action'])
            self.assertNotIn('plan', blocked)
            done = await native_browser.native_browser_node(state | blocked)
        model.bind_tools.assert_called_once()
        view = json.loads(invoke.await_args.args[0][1].content)['browser_context']
        self.assertEqual('档案', view['latest_page']['title'])
        self.assertEqual(['查询'], view['visited_pages'][-1]['entry_labels'])
        self.assertEqual('档案 b.example.org', done['native_browser_summary']['text'])

    def test_redirect_reopen_and_switch_to_self_blocked_without_collapsing_distinct_destinations(self):
        link = browser_control.Link({}, 7)
        link.pending_entry = {'url': 'https://b.example.org/', 'labels': ['查询']}
        page = {'tabId': 8, 'origin': 'https://b.example.org', 'path': '/landing', 'title': '档案'}
        link.remember_page(page, 'observe', {})
        def guard(name, **args):
            return native_browser.navigation_guard(link, native_browser.tool_call_adapter.validate_python(
                {'name': name, 'args': args}))
        for suffix in ('', '/', '/landing'):
            self.assertTrue(guard('browser_open', url=page['origin'] + suffix))
        for suffix in ('/landing/', '/landing?q=1', '/other'):
            self.assertIsNone(guard('browser_open', url=page['origin'] + suffix))
        self.assertTrue(guard('browser_switch', tabId=8))
        self.assertIsNone(guard('browser_switch', tabId=7))
        link.clear_observations()
        self.assertFalse(link.navigation)
        self.assertIsNone(guard('browser_open', url=page['origin']))
