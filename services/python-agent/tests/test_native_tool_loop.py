import asyncio
from functools import partial
import json
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

import httpx
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage, ToolMessage, message_to_dict
from langchain_core.outputs import ChatGenerationChunk
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from pydantic import Field

from app.config import settings, use_llm_provider
from app.graph import native_main_agent as native
from app.graph.builder import _build_graph
from app.graph.state_factory import create_initial_state
from app.services.answer_stream import DirectAnswerStream, live_answer_controls
from app.services.checkpoint_recovery import validate_snapshot


def tool(name, call_id, args):
    return {'name': name, 'id': call_id, 'args': args}


def experiment(text='查资料', strategy='direct'):
    return {**create_initial_state(1, text, []), **native.native_run_options(text, strategy)}


def pending(state, calls):
    return {**state, 'main_round': 1, 'native_pending_calls': calls,
            'native_messages': [message_to_dict(AIMessage(content='', tool_calls=calls))]}


class StreamingModel(FakeListChatModel):
    responses: list[list[AIMessageChunk]]
    requests: list[list[BaseMessage]] = Field(default_factory=list)

    def bind_tools(self, tools, **kwargs):
        assert 'ready_to_answer' not in {tool.get('name', tool.get('type')) for tool in tools}
        return self.bind(tools=tools, **kwargs)

    async def _astream(self, messages, **kwargs):
        self.requests.append(messages)
        for chunk in self.responses[self.i]:
            yield ChatGenerationChunk(message=chunk)
        self.i += 1


def runtime_payload(messages):
    for message in messages:
        if message.name == 'easyjob_runtime':
            return json.loads(message.content)
        if isinstance(message.content, str) and message.content.startswith('easyjob_runtime\n'):
            return json.loads(message.content.split('\n', 1)[1])
    raise AssertionError('Missing runtime message')


def tool_receipts(messages):
    return [message for message in messages if isinstance(message, ToolMessage)]


async def streamed_graph(state, stream, metrics=None):
    config = {'callbacks': [metrics]} if metrics else None
    capture = []
    completed = None
    token = live_answer_controls.set(stream.controls)
    try:
        async for event in _build_graph().compile().astream_events(state, config=config, version='v2'):
            capture.extend(stream.consume(event))
            if event['event'] == 'on_chain_end' and event['name'] == 'LangGraph':
                completed = event['data']['output']
    finally:
        live_answer_controls.reset(token)
    return capture, completed


class NativeToolLoopTests(IsolatedAsyncioTestCase):
    async def test_standalone_skill_instructions_are_loaded_only_by_enabled_id(self):
        sid = 'skill_' + 'a' * 24
        unknown = 'skill_' + 'b' * 24
        skill = {'id': sid, 'name': '周报', 'description': '整理最近进度'}
        instructions = '先按项目分类，再汇总已完成事项。'
        state = experiment('用周报技能整理下工作', 'stream')
        self.assertNotIn(native.LOAD_SKILL, {spec['name'] for spec in native.tool_schemas(state)})

        async def catalog(current):
            loaded = current.get('loaded_standalone_skill_ids') or []
            return {**current, 'available_standalone_skills': [skill],
                    'loaded_standalone_skills': [skill | {'instructions': instructions}] if sid in loaded else []}

        load = [tool(native.LOAD_SKILL, 'unknown', {'skill_id': unknown}),
                tool(native.LOAD_SKILL, 'known', {'skill_id': sid})]
        model = StreamingModel(responses=[
            [AIMessageChunk(content='', tool_calls=load)],
            [AIMessageChunk(content='请提供工作记录。')],
        ])
        with patch.object(native, 'with_catalog', side_effect=catalog), patch.object(native, 'get_llm', return_value=model):
            result = await _build_graph().compile().ainvoke(state)
        first = runtime_payload(model.requests[0])
        self.assertEqual([skill], first['available_standalone_skills'])
        self.assertNotIn('loaded_standalone_skills', first)
        second = runtime_payload(model.requests[1])
        self.assertEqual([skill | {'instructions': instructions}], second['loaded_standalone_skills'])
        self.assertEqual('blocked', json.loads(tool_receipts(model.requests[1])[-2].content)['status'])
        self.assertEqual([sid], result['loaded_standalone_skill_ids'])
        self.assertFalse(result['task_results'])

    async def test_loaded_skill_limit_keeps_schema_and_blocks_repeated_loads(self):
        skills = [{'id': 'skill_' + f'{index:024x}', 'name': f'技能 {index}'}
                  for index in range(native.MAX_LOADED_SKILLS + 1)]
        state = experiment('用技能整理下工作', 'stream') | {'available_standalone_skills': skills}
        at_limit = state | {'loaded_standalone_skill_ids': [item['id'] for item in skills[:-1]]}
        self.assertEqual(native.tool_schemas(state), native.tool_schemas(at_limit))
        runtime = runtime_payload(native.render_request(at_limit, answering=False)([]).messages)
        self.assertEqual(0, runtime['remaining_skill_loads'])
        calls = [tool(native.LOAD_SKILL, 'repeat', {'skill_id': skills[0]['id']}),
                 tool(native.LOAD_SKILL, 'overflow', {'skill_id': skills[-1]['id']})]
        with patch.object(native, 'with_catalog', AsyncMock(return_value=pending(at_limit, calls))), \
                patch.object(native, 'activity', AsyncMock()) as activity:
            result = await native.native_execute_tools(pending(at_limit, calls))
        self.assertEqual(at_limit['loaded_standalone_skill_ids'], result['loaded_standalone_skill_ids'])
        repeated, over_limit = [json.loads(message['data']['content']) for message in result['native_messages'][-2:]]
        self.assertEqual(['blocked', 'blocked'], [repeated['status'], over_limit['status']])
        self.assertIn('已加载', repeated['message'])
        self.assertIn('上限', over_limit['message'])
        activity.assert_not_awaited()

    async def test_pending_editor_proposal_keeps_schema_and_blocks_repeat(self):
        from test_editor_tools import snapshot

        state = experiment('帮我修改正文', 'stream') | {'editor_context': snapshot()}
        awaiting = state | {'editor_edits': [{'target': 'body', 'after': '原建议'}]}
        self.assertEqual(native.tool_schemas(state), native.tool_schemas(awaiting))
        repeat = tool(native.PROPOSE_EDITOR_EDITS, 'again', {'edits': [
            {'source_task_id': 'native_1_0', 'target': 'body', 'replacement': '另一个建议'}]})
        with patch.object(native, 'build_editor_edits') as build, patch.object(native, 'activity', AsyncMock()) as activity:
            result = await native.native_execute_tools(pending(awaiting, [repeat]))
        reply = json.loads(result['native_messages'][-1]['data']['content'])
        self.assertEqual('blocked', reply['status'])
        self.assertIn('等待用户应用', reply['message'])
        self.assertNotIn('editor_edits', result)
        build.assert_not_called()
        activity.assert_not_awaited()

    async def test_editor_tool_reads_current_snapshot_and_delivers_only_validated_proposal(self):
        from app import main
        from app.services import grounding
        from app.services.run_history import public_result
        from app.services.run_service import RunService
        from fakes import repository, RUN_ID
        from test_editor_tools import snapshot

        state = experiment('帮我写个摘要', 'stream') | {'editor_context': snapshot()}
        editor_tools = {'read_editor', 'propose_editor_edits'}
        self.assertTrue(editor_tools <= {schema['name'] for schema in native.tool_schemas(state)})
        self.assertTrue(editor_tools.isdisjoint({schema['name'] for schema in native.tool_schemas(experiment())}))
        read = tool('read_editor', 'read', {'part': 'document'})
        edit = {'target': 'summary', 'replacement': '根据正文生成的摘要。'}
        stale = tool('propose_editor_edits', 'stale', {'edits': [edit | {'source_task_id': 'earlier_read'}]})
        valid = tool('propose_editor_edits', 'valid', {'edits': [edit | {'source_task_id': 'native_1_0'}]})
        model = StreamingModel(responses=[
            [AIMessageChunk(content='', tool_calls=[call])] for call in (read, stale, valid)
        ] + [[AIMessageChunk(content='摘要依据见 [999]。')],
             [AIMessageChunk(content='摘要建议已生成，请确认后应用。')]])
        repo = repository()
        conv = SimpleNamespace(add_message=AsyncMock(), invalidate_cache=AsyncMock())
        service = RunService(conv, None, repo)
        config = {'configurable': {'thread_id': 'native-editor', 'run_id': RUN_ID, 'execution_token': 't'}}
        with patch.object(native, 'get_llm', return_value=model), \
                patch.object(main, 'run_service', service), \
                patch.object(grounding, 'review_text', AsyncMock(return_value=[])):
            graph = _build_graph().compile(checkpointer=InMemorySaver())
            frames = [frame async for frame in main._stream_source(graph, state, 11, 1, config)]
            completed = (await graph.aget_state(config)).values
        self.assertFalse(any('"mode": "direct"' in frame for frame in frames))
        source_view = runtime_payload(model.requests[1])['successful_tasks']
        self.assertIn('原来的正文。', source_view['native_1_0']['result'])
        receipt = json.loads(tool_receipts(model.requests[1])[-1].content)
        self.assertEqual('native_1_0', receipt['task_id'])
        self.assertEqual('document', receipt['editor_part'])
        self.assertIn('successful_tasks.native_1_0.result', receipt['message'])
        self.assertIn('propose_editor_edits', receipt['message'])
        self.assertNotIn('原来的正文。', receipt['message'])
        self.assertIn('本轮成功读取', tool_receipts(model.requests[2])[-1].content)
        fallback = model.requests[-1]
        self.assertEqual([], tool_receipts(fallback))
        self.assertEqual({'status': 'awaiting_user', 'target': 'summary'}, runtime_payload(fallback)['editor_proposal'])
        self.assertIn('请确认后应用', completed['final_reply'])
        self.assertFalse(public_result(completed['task_results']['native_1_0']))
        self.assertEqual('根据正文生成的摘要。', completed['editor_edits'][0]['after'])
        self.assertEqual('', completed['editor_edits'][0]['before'])
        self.assertFalse(completed.get('draft_article_id'))
        self.assertFalse(any(frame.startswith('data:[ERROR]') for frame in frames))
        editor_frame = next(frame for frame in frames if frame.startswith('data:__EDITOR_EDITS__:'))
        self.assertEqual(completed['editor_edits'], json.loads(editor_frame.removeprefix('data:__EDITOR_EDITS__:')))
        self.assertEqual('succeeded', repo.settle.await_args.args[4])

    async def test_collab_document_read_is_limited_to_selection_and_delivers_only_a_proposal(self):
        from app.services import grounding
        from test_editor_tools import DOC, SNAP

        state = experiment('润色选中的文字', 'stream')
        state['editor_context'] = dict(document_id=DOC, snapshot_id=SNAP, title='', content='',
            selection='要改的原文', body_replaceable=False, content_complete=False,
            collaboration={'version': 4, 'hash': 'a' * 64})
        calls = [
            tool('read_editor', 'read', {'part': 'document'}),
            tool('propose_editor_edits', 'multiline', {'edits': [
                {'source_task_id': 'native_1_0', 'target': 'selection', 'replacement': '第一段\n第二段'}]}),
            tool('propose_editor_edits', 'edit', {'edits': [
                {'source_task_id': 'native_1_0', 'target': 'selection', 'replacement': '润色后的文字'}]}),
        ]
        model = StreamingModel(responses=[[AIMessageChunk(content='', tool_calls=[call])] for call in calls]
                               + [[AIMessageChunk(content='请确认后应用修改。')]])
        with patch.object(native, 'get_llm', return_value=model), patch.object(grounding, 'review_text', AsyncMock(return_value=[])):
            result = await _build_graph().compile().ainvoke(state)
        self.assertEqual(result['task_results']['native_1_0']['editor_part'], 'selection')
        blocked = json.loads(tool_receipts(model.requests[2])[-1].content)
        self.assertEqual(blocked['status'], 'blocked')
        self.assertIn('换行', blocked['message'])
        self.assertFalse(result.get('draft_article_id'))
        [edit] = result['editor_edits']
        self.assertEqual((edit['documentId'], edit['snapshotId'], edit['target'], edit['before'], edit['after']),
                         (DOC, SNAP, 'selection', '要改的原文', '润色后的文字'))

    async def test_editor_readbacks_redirect_twice_without_falling_back_before_proposal(self):
        from app.services import grounding
        from test_editor_tools import snapshot

        state = experiment('帮我修改选中的文字', 'stream') | {'editor_context': snapshot()}
        source_id = 'native_1_0'
        selection = {'source_task_id': source_id}
        calls = [
            tool('read_editor', 'read', {'part': 'selection'}),
            tool('read_task_result', 'readback', selection),
            tool('read_task_results', 'batch', {'requests': [selection]}),
            tool('propose_editor_edits', 'edit', {'edits': [
                selection | {'target': 'selection', 'replacement': '选区修改建议'}]}),
        ]
        model = StreamingModel(responses=[[AIMessageChunk(content='', tool_calls=[call])] for call in calls]
                               + [[AIMessageChunk(content='修改建议已生成。')]])
        with patch.object(native, 'get_llm', return_value=model), \
                patch.object(native, 'execute_tool_node', AsyncMock(wraps=native.execute_tool_node)) as execute, \
                patch.object(grounding, 'review_text', AsyncMock(return_value=[])):
            result = await _build_graph().compile().ainvoke(state)
        execute.assert_awaited_once()
        self.assertEqual('selection', result['editor_edits'][0]['target'])
        scoped_state = state | {'task_results': result['task_results']}
        for request_number in (2, 3):
            reply = json.loads(tool_receipts(model.requests[request_number])[-1].content)
            self.assertEqual('blocked', reply['status'])
            self.assertEqual('editor_result_already_loaded', reply['code'])
            self.assertIn(f'successful_tasks.{source_id}.result', reply['message'])
            self.assertIn('propose_editor_edits', reply['message'])
        self.assertEqual(native.tool_schemas(state), native.tool_schemas(scoped_state))
        self.assertTrue(native.RESULT_READS <= {schema['name'] for schema in native.tool_schemas(scoped_state)})
        public = {'status': 'succeeded', 'kind': 'search', 'result': '公开资料'}
        with_public = scoped_state | {'task_results': scoped_state['task_results'] | {'public': public}}
        self.assertEqual(native.tool_schemas(scoped_state), native.tool_schemas(with_public))

    async def test_browser_handoff_pauses_for_existing_authorization_and_denial_stays_on_browser_path(self):
        from app.graph import builder
        from app.services import browser_control
        from app.services.run_service import interrupt_payload

        state = experiment('在浏览器里打开用户指定的页面', 'stream') | {
            'conversation_id': 42, 'browser_on_demand': True}
        self.assertIn(native.BROWSER_HANDOFF, {schema['name'] for schema in native.tool_schemas(state)})
        restricted = state | {'restricted_capabilities': ['web_search']}
        self.assertNotIn(native.BROWSER_HANDOFF, {schema['name'] for schema in native.tool_schemas(restricted)})
        model = StreamingModel(responses=[[AIMessageChunk(content='', tool_calls=[
            tool(native.BROWSER_HANDOFF, 'browser', {})])]])
        request = browser_control.browser_request('https://example.org/', '访问指定网页')

        async def legacy(state):
            self.assertTrue(state['native_browser_handoff'])
            if state.get('browser_authorization', {}).get('outcome') == 'declined':
                return {'main_action': 'answer', 'final_reply': '本次网页访问未获授权。'}
            return {'main_action': 'request_browser', 'browser_request': request}

        config = {'configurable': {'thread_id': 'native-browser'}}
        with patch.object(native, 'get_llm', return_value=model), \
                patch.object(builder, 'main_agent_node', side_effect=legacy) as legacy_main, \
                patch.object(browser_control.browser, 'reusable', return_value=None), \
                patch.object(browser_control, 'send_action', new_callable=AsyncMock) as send:
            graph = _build_graph().compile(checkpointer=InMemorySaver())
            await graph.ainvoke(state, config)
            payload = interrupt_payload(await graph.aget_state(config))
            self.assertEqual('browser_authorization', payload['kind'])
            self.assertEqual({'origin': 'https://example.org'}, payload['target'])
            resume_config = {'configurable': {**config['configurable'],
                'browser_authorization_pause_id': payload['pauseId'], 'browser_authorization_decision': 'deny'}}
            result = await graph.ainvoke(Command(resume={'pauseId': payload['pauseId']}), resume_config)
        send.assert_not_awaited()
        self.assertEqual(2, legacy_main.await_count)
        self.assertEqual(1, model.i)
        self.assertEqual('本次网页访问未获授权。', result['final_reply'])

    async def test_direct_graph_round_trip_uses_native_calls_and_one_answer(self):
        calls = [tool('get_trending_topics', 't1', {'limit': 3})]
        invoke = AsyncMock(side_effect=[AIMessage(content='这句话不应交付', tool_calls=calls),
                                       AIMessage(content='已整理热门话题。')])

        def bind_tools(schemas):
            self.assertIn('get_trending_topics', {schema['name'] for schema in schemas})
            return SimpleNamespace(ainvoke=invoke)

        model = SimpleNamespace(bind_tools=bind_tools)
        rows = [{'tag_name': 'Agent', 'use_count': 3}]
        with patch.object(native, 'get_llm', return_value=model), \
             patch('app.tools.get_trending_topics.public_read', AsyncMock(return_value=rows)) as rpc:
            result = await _build_graph().compile().ainvoke(experiment())
        rpc.assert_awaited_once_with('trending', limit=3)
        self.assertIn('Agent', result['task_results']['native_1_0']['result'])
        self.assertEqual('已整理热门话题。', result['final_reply'])
        self.assertEqual(2, invoke.await_count)
        self.assertEqual(['t1'], [message.tool_call_id for message in tool_receipts(invoke.await_args.args[0])])

    async def test_independent_reads_overlap_and_restrictions_block_web_and_plugin(self):
        calls = [tool('get_trending_topics', 'topic', {}), tool('get_article_comments', 'comments', {'article_id': 1}),
                 tool('web_search', 'web', {'query': 'test'}),
                 tool('discover_plugin_tools', 'plugin', {'plugin_id': 'github'})]
        executing = []
        both = asyncio.Event()
        async def run_tool(state):
            task = state['plan']['tasks'][0]
            executing.append(task['tool_name'])
            if len(executing) == 2:
                both.set()
            await asyncio.wait_for(both.wait(), 2)
            return {'task_results': {task['task_id']: {'status': 'succeeded'}}}
        with patch.object(native, 'execute_tool_node', run_tool):
            output = await native.native_execute_tools(pending(experiment('本轮只查站内'), calls))
        self.assertCountEqual(executing, ['get_trending_topics', 'get_article_comments'])
        self.assertEqual(4, len(output['native_messages']) - 1)

    async def test_source_limits_are_inherited_and_recomputed_after_an_explicit_revocation(self):
        old = {'active_requirements': [{'id': 'only_site', 'quote': '只查站内'}]}
        self.assertEqual(['plugin_read', 'web_search'],
                         native.native_run_options('继续查', 'stream', old)['restricted_capabilities'])
        for message in ('不要联网查资料', '别联网查', '不要联网搜一下', '别联网 查一下'):
            with self.subTest(message=message):
                self.assertEqual({'web_search'}, native.source_restrictions(message))
        self.assertEqual({}, native.native_run_options('整理成项目周报，存成草稿', 'stream'))
        schema = next(item for item in native.tool_schemas(experiment('只查站内')) if item['name'] == 'search_knowledge')
        self.assertNotIn('allow_web', schema['parameters']['properties'])
        for message, expected in (
            ('取消「只查站内」限制', []),
            ('取消「只查站内」限制，但不要联网查', ['web_search']),
            ('可以联网吗？', ['plugin_read', 'web_search']),
            ('继续查找', ['plugin_read', 'web_search']),
        ):
            with self.subTest(message=message):
                state = {**experiment(message), **native.native_run_options(message, 'direct', old),
                         'task_context': old}
                quote = message.partition('，')[0]
                call = tool('update_task_context', 'scope', {'revoke_requirement_ids': ['only_site'],
                                                             'revocation_quote': quote})
                output = await native.native_execute_tools(pending(state, [call]))
                self.assertEqual(expected, output['restricted_capabilities'])
        add = tool('update_task_context', 'scope', {'requirements': [{'id': 'only_site', 'quote': '只查站内'}]})
        output = await native.native_execute_tools(pending(experiment('只查站内'), [add]))
        self.assertEqual('only_site', output['task_context']['active_requirements'][0]['id'])

    async def test_answer_request_sees_blocked_tools_without_their_arguments(self):
        state = experiment('只查站内', 'stream')
        known = ['web_search', 'discover_workflow', 'read_draft', 'create_article_draft',
                 'delegate_tasks', 'run_browser_task']
        unknown = 'unregistered_tool'
        private_argument = 'argument must not be rendered'
        calls = [tool(name, f'blocked_{index}', {'query': private_argument})
                 for index, name in enumerate([*known, unknown])]
        output = await native.native_execute_tools(pending(state, calls))
        messages = native.render_request({**state, **output}, answering=True)([]).messages
        body = runtime_payload(messages)
        blocked = body['observations'][-1]['blocked_tools']
        self.assertEqual([*known, 'unknown'], [item['tool'] for item in blocked])
        rendered = json.dumps(body, ensure_ascii=False)
        self.assertNotIn(unknown, rendered)
        self.assertNotIn(private_argument, rendered)

    async def test_web_read_opt_in_is_recoverable_for_current_and_historical_results(self):
        source = {'status': 'succeeded', 'kind': 'search', 'actor': 'main', 'tool_name': 'web_search',
                  'result': '公开网页的完整正文。', 'citations': [
                      {'id': 'web1', 'url': 'https://example.org/', 'title': '公开网页'}]}
        for tool_name, reference in (
            ('read_task_result', {'source_task_id': 'web'}),
            ('read_task_results', {'requests': [{'source_task_id': 'web'}]}),
        ):
            for from_history in (False, True):
                with self.subTest(tool=tool_name, from_history=from_history):
                    state = experiment()
                    if from_history:
                        state['previous_run'] = {'reusable_results': {'web': source}}
                    else:
                        state['task_results'] = {'web': source}
                    denied = pending(state, [tool(tool_name, 'missing_flag', reference)])
                    execute = AsyncMock(wraps=native.execute_tool_node)
                    with patch.object(native.settings, 'AGENT_WEB_SEARCH_ENABLED', True), \
                            patch.object(native, 'execute_tool_node', execute):
                        blocked = await native.native_execute_tools(denied)
                        execute.assert_not_awaited()
                        self.assertIn('allow_web=true',
                            blocked['observations'][-1]['blocked_tools'][0]['reason'])
                        retry = pending({**state, 'correction_count': blocked['correction_count']},
                                        [tool(tool_name, 'retry', {**reference, 'allow_web': True})])
                        output = await native.native_execute_tools(retry)
                        self.assertEqual('succeeded', output['task_results']['native_1_0']['status'])
                        self.assertEqual(0, output['correction_count'])

    async def test_restricted_web_read_never_suggests_enabling_web(self):
        source = {'status': 'succeeded', 'kind': 'search', 'tool_name': 'web_search',
                  'result': '网页结果', 'citations': []}
        state = {**experiment('只查站内'), 'task_results': {'web': source}}
        for args in ({'source_task_id': 'web'}, {'source_task_id': 'web', 'allow_web': True}):
            with self.subTest(args=args):
                execute = AsyncMock()
                with patch.object(native.settings, 'AGENT_WEB_SEARCH_ENABLED', True), \
                        patch.object(native, 'execute_tool_node', execute):
                    output = await native.native_execute_tools(pending(state, [tool('read_task_result', 'read', args)]))
                execute.assert_not_awaited()
                self.assertNotIn('allow_web=true', output['observations'][-1]['blocked_tools'][0]['reason'])

    def test_readback_parameters_preserve_guidance_and_source_restrictions(self):
        def read_parameters(state):
            return next(spec['parameters']['properties'] for spec in native.tool_schemas(state)
                        if spec['name'] == 'read_task_result')
        permitted = read_parameters(experiment())
        restricted = read_parameters(experiment('只查站内'))
        self.assertIn('优先用 query 或 queries 定位', permitted['query']['description'])
        self.assertIn('按章节或范围读取', permitted['source_task_id']['description'])
        self.assertIn('allow_web=true', permitted['allow_web']['description'])
        self.assertNotIn('allow_web', restricted)

    def test_stable_messages_precede_runtime_state_in_decision_and_answer(self):
        from test_editor_tools import snapshot

        history = [{'role': 'user', 'content': '已有历史问题'}, {'role': 'assistant', 'content': '已有回复。'}]
        state = {**experiment('改一下正文'), 'history_messages': history, 'editor_context': snapshot()}
        decision = native.render_request(state, answering=False)(history).messages
        fallback = native.render_request(state | {'editor_edits': [{'target': 'body'}]}, answering=True)(history).messages
        self.assertEqual(decision[:3], fallback[:3])
        self.assertEqual('easyjob_history', decision[1].name)
        self.assertEqual('decide', runtime_payload(decision)['response_mode'])
        self.assertEqual('final', runtime_payload(fallback)['response_mode'])
        edit_tool = next(schema for schema in native.tool_schemas(state) if schema['name'] == 'propose_editor_edits')
        fields = edit_tool['parameters']['$defs']['EditorEdit']['properties']
        self.assertIn('Markdown', fields['replacement']['description'])
        self.assertIn('read_editor', fields['source_task_id']['description'])

    async def test_native_model_view_blocks_unloaded_citations_and_draft_dependencies(self):
        from app.graph.native_workflows import workflow_plan

        source = {'status': 'succeeded', 'kind': 'search', 'actor': 'main', 'tool_name': 'search_knowledge',
                  'previous_run_id': 'prior', 'result': 'UNLOADED_BODY', 'citations': [{'id': 'source:1'}]}
        state = experiment('写成草稿', 'stream') | {'native_full': True, 'native_workflows': ['drafts'],
                                                 'task_results': {'source': source}}
        messages, visible, _, config = await native.model_request(state, native.tool_schemas(state))
        self.assertEqual(visible, runtime_payload(messages)['successful_tasks'])
        self.assertEqual('index_only', visible['source']['content_scope'])
        self.assertFalse(any('UNLOADED_BODY' in message.content for message in messages))
        self.assertEqual(1, config['metadata']['context_usage']['omitted_tool_results'])
        delivery, reason = native.delivery(state, '根据原文 [source:1]。', visible)
        self.assertIsNone(delivery)
        self.assertEqual('native_answer_invalid_reference', reason)
        with self.assertRaisesRegex(ValueError, '读取依赖资料'):
            workflow_plan(state, tool('create_article_draft', 'draft',
                                     {'instruction': '写文稿', 'depends_on': ['source']}), 1, visible)

    async def test_discovered_connector_remains_visible_after_incorrect_result_readback(self):
        directory = {'plugin_id': 'docs', 'name': 'Docs'}
        expanded = {**directory, 'tools': [{'tool_name': 'search-docs', 'argument_schema': {'type': 'object'}}]}
        discover = tool('discover_plugin_tools', 'discover', {'plugin_id': 'docs'})
        reads = [tool('read_task_result', f'read_{i}', {'source_task_id': 'native_1_0'}) for i in range(2)]
        model = StreamingModel(responses=[[AIMessageChunk(content='', tool_calls=[call])]
                                          for call in [discover, *reads]] + [[AIMessageChunk(content='Docs 已连接。')]])

        async def catalog(state):
            loaded = bool(native.discovery_grants(state.get('task_results')))
            return {**state, 'available_plugins': [] if loaded else [directory],
                    'available_plugin_tools': [expanded] if loaded else []}

        async def execute_discovery(state):
            task = state['plan']['tasks'][0]
            return {'task_results': {task['task_id']: {
                'kind': 'tool', 'actor': 'main', 'status': 'succeeded', 'tool_name': discover['name'],
                'result': '已载入插件工具说明。', 'plugin_discovery': {'plugin_id': 'docs', 'version': '1'},
            }}}

        with patch.object(native, 'with_catalog', side_effect=catalog), \
                patch.object(native, 'execute_tool_node', side_effect=execute_discovery) as execute, \
                patch.object(native, 'get_llm', return_value=model):
            result = await _build_graph().compile().ainvoke(experiment('Docs 连接了吗？', 'stream'))
        execute.assert_awaited_once()
        receipt = json.loads(tool_receipts(model.requests[1])[-1].content)
        self.assertEqual('docs', receipt['plugin_id'])
        self.assertNotIn('task_id', receipt)
        self.assertIn('available_plugin_tools', receipt['message'])
        rejection = json.loads(tool_receipts(model.requests[2])[-1].content)
        self.assertEqual('blocked', rejection['status'])
        self.assertIn('工具目录不能', rejection['message'])
        answer_context = runtime_payload(model.requests[3])
        self.assertEqual([directory], answer_context['available_plugin_tools'])
        self.assertIn('已启用且连接配置齐备', answer_context['connector_status_policy'])
        self.assertEqual('Docs 已连接。', result['final_reply'])

    async def test_tool_loop_closes_after_two_failed_batches(self):
        first = [tool('search_knowledge', 'read_1', {'query': 'first'}),
                 tool('search_knowledge', 'read_2', {'query': 'parallel'})]
        second = [tool('search_knowledge', 'read_3', {'query': 'retry'})]
        chooser = StreamingModel(responses=[[AIMessageChunk(content='', tool_calls=batch)] for batch in (first, second)])
        answer = FakeListChatModel(responses=['站内工具暂时不可用，本次未能查到资料。'])

        async def unavailable(state):
            tid = state['plan']['tasks'][0]['task_id']
            return {'task_results': {tid: {'status': 'tool_error',
                'tool_failure': {'code': 'TOOL_UNAVAILABLE'}}}}

        with patch.object(native, 'get_llm', side_effect=[chooser, chooser, answer]), \
                patch.object(native, 'execute_tool_node', side_effect=unavailable) as execute:
            result = await _build_graph().compile().ainvoke(experiment(strategy='stream'))
        self.assertEqual(2, chooser.i)
        self.assertEqual(3, execute.await_count)
        self.assertEqual(2, result['correction_count'])
        self.assertIn('暂时不可用', result['final_reply'])
        messages = native.render_request(result, answering=True)([]).messages
        self.assertIn('连续两批工具未取得新结果', json.dumps(runtime_payload(messages), ensure_ascii=False))

    def test_gemini_schema_removes_unsupported_keywords_and_keeps_nested_arguments(self):
        state = experiment(strategy='stream')
        with patch.object(native, 'active_llm_provider', return_value='gemini'):
            tools = {tool['name']: tool['parameters'] for tool in native.tool_schemas(state)}
        serialized = json.dumps(tools)
        for token in ('"$defs"', '"$ref"', '"additionalProperties"'):
            self.assertNotIn(token, serialized)
        requests = tools['read_task_results']['properties']['requests']
        self.assertIn('source_task_id', requests['items']['properties'])
        with self.assertRaises(native.ValidationError):
            native.prepare_task(state, 'read_task_result', {'source_task_id': 'web', 'unexpected': True}, 'read')

    async def test_direct_answer_retry_receives_a_correction_without_the_bad_reference(self):
        model = SimpleNamespace(bind_tools=lambda _: SimpleNamespace(ainvoke=AsyncMock(
            return_value=AIMessage(content='见 [999]。'))))
        state = experiment()
        with patch.object(native, 'get_llm', return_value=model):
            result = await native.native_main_node(state)
        self.assertEqual('native_answer', result['main_action'])
        messages = native.render_request({**state, **result}, answering=True)([]).messages
        self.assertIn('上一稿未通过', json.dumps(runtime_payload(messages), ensure_ascii=False))
        self.assertNotIn('[999]', json.dumps(runtime_payload(messages), ensure_ascii=False))

    async def test_split_tool_markup_is_never_streamed_or_saved_as_chat_text(self):
        leaked = '我先查一下。<｜｜DSML｜｜invoke name="discover_plugin_tools">{"query":"草稿"}'
        answer = '这次没有调用工具。'
        model = StreamingModel(responses=[[
            AIMessageChunk(content=leaked[:leaked.index('<') + 1]),
            AIMessageChunk(content='｜｜D'),
            AIMessageChunk(content=leaked.split('｜｜D', 1)[1]),
        ], [AIMessageChunk(content=answer)]])
        with patch.object(native, 'get_llm', return_value=model), \
                patch.object(native, 'native_execute_tools', AsyncMock()) as execute:
            frames, result = await streamed_graph(experiment('查资料', 'stream'), DirectAnswerStream(min_interval=0))
        self.assertEqual(answer, result['final_reply'])
        self.assertNotIn('DSML', str(frames))
        self.assertNotIn('<', ''.join(frame.get('content', '') for frame in frames))
        self.assertTrue(any(frame['type'] == 'reset' for frame in frames))
        self.assertIn('格式无效', model.requests[1][-1].content)
        execute.assert_not_awaited()

    async def test_editor_answer_retries_rejected_text_without_streaming_it(self):
        from test_editor_tools import snapshot

        state = experiment('概括当前文稿', 'stream') | {'editor_context': snapshot()}
        read = tool('read_editor', 'read', {'part': 'document'})
        answer = '文稿围绕原来的正文展开。'
        model = StreamingModel(responses=[
            [AIMessageChunk(content='', tool_calls=[read])],
            [AIMessageChunk(content='文稿引用见 [999]。')],
            [AIMessageChunk(content='已保存草稿。')],
            [AIMessageChunk(content=answer)],
        ])
        with patch.object(native, 'get_llm', return_value=model):
            frames, result = await streamed_graph(state, DirectAnswerStream(min_interval=0))
        self.assertEqual(answer, result['final_reply'])
        self.assertFalse(result.get('backend_boundary'))
        self.assertEqual(4, len(model.requests))
        cite_retry = runtime_payload(model.requests[2])
        execution_retry = runtime_payload(model.requests[3])
        self.assertIn('引用校验', cite_retry['answer_correction'])
        self.assertIn('执行事实校验', execution_retry['answer_correction'])
        self.assertIn('原来的正文。', execution_retry['successful_tasks']['native_1_0']['result'])
        self.assertNotIn('[999]', json.dumps(frames, ensure_ascii=False))
        self.assertNotIn('已保存草稿', json.dumps(frames, ensure_ascii=False))

    async def test_failed_editor_answers_report_generation_error_and_skip_citation_activity(self):
        from app.services import agent_events
        from test_editor_tools import snapshot

        state = experiment('概括当前文稿', 'stream') | {'editor_context': snapshot()}
        bad_citation = [AIMessageChunk(content='详见 [999]。')]
        clipped = [AIMessageChunk(content='尚未写完', response_metadata={'finish_reason': 'length'})]
        for drafts, reason in (
                ([bad_citation, bad_citation], 'native_answer_invalid_reference'),
                ([clipped], 'native_answer_incomplete')):
            with self.subTest(reason=reason):
                model = StreamingModel(responses=[bad_citation, *drafts])
                with patch.object(native, 'get_llm', return_value=model), \
                        patch.object(agent_events, 'publish_event', new_callable=AsyncMock) as publish:
                    _, result = await streamed_graph(state, DirectAnswerStream(min_interval=0))
                self.assertEqual(1 + len(drafts), len(model.requests))
                self.assertEqual(reason, result['backend_boundary']['reason_code'])
                events = [call.args[0] for call in publish.await_args_list if call.args[0]['kind'] == 'activity']
                self.assertTrue(any(event['step'] == 'native_answer_node' and event['status'] == 'error'
                                    for event in events))
                self.assertNotIn('核对引用与来源', {event['label'] for event in events})
                self.assertTrue(any(event['step'] == 'final_gate' and event['status'] == 'done'
                                    and event['label'] == '返回本轮处理状态' for event in events))

    async def test_plugin_discovery_is_required_and_write_is_blocked_with_flag_enabled(self):
        from app.services.plugins import model_tool_details
        from app.config import settings
        with patch.object(settings, 'AGENT_GITHUB_ISSUE_WRITE_ENABLED', True):
            details = model_tool_details()
        state = experiment()
        execute = AsyncMock()
        write = tool('call_plugin_tool', 'write', {'plugin_id': 'github', 'tool_name': 'create_issue',
            'arguments_json': '{"owner":"a","repo":"b","title":"x"}'})
        with patch.object(native, 'with_catalog', new=AsyncMock(return_value={
                **pending(state, [write]), **native.native_plugin_catalog({'available_plugin_tools': [details]})})), \
                patch.object(native, 'execute_tool_node', execute):
            await native.native_execute_tools(pending(state, [write]))
        execute.assert_not_awaited()
        self.assertTrue(any(item['tool_name'] == 'create_issue' for item in details['tools']))
        self.assertFalse(any(item['tool_name'] == 'create_issue' for item in
            native.native_plugin_catalog({'available_plugin_tools': [details]})['available_plugin_tools'][0]['tools']))
        discovery = native.prepare_task({**state, 'available_plugins': [{'plugin_id': 'github'}]},
            'discover_plugin_tools', {'plugin_id': 'github'}, 'discover')
        self.assertEqual('discover_plugin_tools', discovery.tool_name)
        args = {'plugin_id': 'github', 'tool_name': 'list_pull_requests', 'arguments_json': '{"owner":"a","repo":"b"}'}
        with self.assertRaises(ValueError):
            native.prepare_task(state, 'call_plugin_tool', args, 'lookup')
        self.assertEqual('call_plugin_tool', native.prepare_task({**state, 'available_plugin_tools': [details]},
            'call_plugin_tool', args, 'lookup').tool_name)

    async def test_remote_mcp_write_routes_to_approval_and_is_never_run_in_a_read_batch(self):
        state = experiment()
        args = {'plugin_id': 'personal_docs', 'tool_name': 'create_note', 'arguments_json': '{}'}
        write = tool('call_plugin_tool', 'write', args)
        read = tool('get_trending_topics', 'read', {})
        catalog = {'available_plugin_tools': [{'plugin_id': 'personal_docs', 'tools': [{
            'tool_name': 'create_note', 'risk': 'write', 'argument_schema': {'type': 'object'}
        }]}]}
        model = SimpleNamespace(bind_tools=lambda _: SimpleNamespace(ainvoke=AsyncMock(
            return_value=AIMessage(content='', tool_calls=[write]))))

        async def with_catalog(current):
            return {**current, **catalog}

        async def execute(current):
            task, = current['plan']['tasks']
            self.assertEqual('get_trending_topics', task['tool_name'])
            return {'task_results': {task['task_id']: {'status': 'succeeded'}}}

        with patch.object(native, 'with_catalog', side_effect=with_catalog), \
                patch.object(native, 'get_llm', return_value=model), \
                patch.object(native, 'execute_tool_node', side_effect=execute) as run:
            update = await native.native_main_node(state)
            self.assertEqual('native_execute_write', update['main_action'])
            result = await native.native_execute_tools(pending(state, [read, write]))
        run.assert_awaited_once()
        self.assertIn('单独发起', result['observations'][-1]['blocked_tools'][0]['reason'])

    async def test_checkpoint_resumes_original_graph_path_after_experiment_disabled(self):
        calls = [tool('search_knowledge', 'read', {'query': 'test'})]
        invoke = AsyncMock(side_effect=[AIMessage(content='', tool_calls=calls), AIMessage(content='测试完成。')])
        repository = SimpleNamespace(has_memory_write=AsyncMock(return_value=False))
        model = SimpleNamespace(bind_tools=lambda _: SimpleNamespace(ainvoke=invoke))
        cfg = {'configurable': {'thread_id': 'native-test'}}
        state = {**experiment(), 'conversation_id': 2}
        graph = _build_graph().compile(checkpointer=InMemorySaver(), interrupt_before=['native_execute_tools'])
        async def run_tool(state):
            tid = state['plan']['tasks'][0]['task_id']
            return {'task_results': {tid: {'status': 'tool_error'}}}
        with patch.object(native, 'get_llm', return_value=model), patch.object(native, 'execute_tool_node', run_tool):
            await graph.ainvoke(state, cfg)
            snapshot = await graph.aget_state(cfg)
            self.assertTrue(await validate_snapshot(snapshot, state, repository))
            with patch.object(native.settings, 'AGENT_MAIN_LOOP_MODE', 'structured'):
                result = await graph.ainvoke(None, cfg)
        self.assertEqual('native_tools', result['main_loop_mode'])
        self.assertEqual('direct', result['native_answer_strategy'])
        self.assertEqual('测试完成。', result['final_reply'])

    async def test_stream_strategy_publishes_plain_text_through_graph_events(self):
        from app.services.run_metrics import RunMetrics
        metrics = RunMetrics()
        model = StreamingModel(responses=[[
            AIMessageChunk(content='流式'),
            AIMessageChunk(content='正文。', usage_metadata={'input_tokens': 100, 'output_tokens': 10, 'total_tokens': 110}),
        ]])
        stream = DirectAnswerStream(min_interval=0)
        with patch.object(native, 'get_llm', return_value=model) as get_llm:
            frames, completed = await streamed_graph(experiment(strategy='stream'), stream, metrics)
        get_llm.assert_called_once()
        self.assertEqual(1, model.i)
        self.assertEqual((100, 10), next(iter(metrics.usage.values())))
        self.assertEqual(['start', 'delta', 'delta'], [frame['type'] for frame in frames])
        self.assertEqual('流式正文。', stream.text)
        self.assertEqual(stream.text, completed['final_reply'])

    async def test_deepseek_retries_connection_before_streaming_answer(self):
        requests = []

        def respond(request):
            requests.append(json.loads(request.content))
            if len(requests) == 1:
                raise httpx.ConnectError('TLS handshake failed', request=request)
            chunk = {'id': 'offline', 'object': 'chat.completion.chunk', 'created': 1,
                     'model': 'deepseek', 'choices': [{'index': 0, 'finish_reason': 'stop',
                         'delta': {'role': 'assistant', 'content': '连接恢复。'}}]}
            return httpx.Response(200, headers={'content-type': 'text/event-stream'},
                                  content=f'data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n')

        stream = DirectAnswerStream(min_interval=0)
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            with use_llm_provider('deepseek'), patch.object(settings, 'DEEPSEEK_API_KEY', 'offline-test'), \
                 patch.object(settings, 'DEEPSEEK_BASE_URL', 'https://offline.test/v1'), \
                 patch.object(native, 'get_llm', partial(native.get_llm, http_async_client=client)):
                _, completed = await streamed_graph(experiment(strategy='stream'), stream)

        self.assertEqual(2, len(requests))
        self.assertEqual(requests[0], requests[1])
        self.assertEqual('连接恢复。', completed['final_reply'])
        self.assertEqual(completed['final_reply'], stream.text)

    async def test_late_tool_call_discards_only_its_round_and_answers_on_next_request(self):
        model = StreamingModel(responses=[
            [AIMessageChunk(content='我来查一下。'),
             AIMessageChunk(content='', tool_call_chunks=[
                 {'index': 0, 'id': 'read1', 'name': 'get_trending_topics', 'args': '{"limit"'}]),
             AIMessageChunk(content='', tool_call_chunks=[
                 {'index': 0, 'id': None, 'name': None, 'args': ': 3}'}])],
            [AIMessageChunk(content='已整理热门话题。')],
        ])
        async def run_tool(state):
            task = state['plan']['tasks'][0]
            self.assertEqual(('get_trending_topics', 3), (task['tool_name'], task['tool_args']['limit']))
            return {'task_results': {task['task_id']: {**task, 'status': 'succeeded', 'result': '热门话题'}}}
        stream = DirectAnswerStream(min_interval=0)
        with patch.object(native, 'get_llm', return_value=model) as get_llm, \
                patch.object(native, 'execute_tool_node', side_effect=run_tool) as executor:
            frames, completed = await streamed_graph(experiment(strategy='stream'), stream)
        executor.assert_awaited_once()
        self.assertEqual(2, get_llm.call_count)
        self.assertEqual([('start', 1), ('delta', 1), ('reset', 1), ('start', 2), ('delta', 2)],
                         [(frame['type'], frame['round']) for frame in frames])
        self.assertEqual('已整理热门话题。', completed['final_reply'])
        self.assertEqual('已整理热门话题。', stream.text)
        self.assertNotIn('get_trending_topics', json.dumps(frames))

    async def test_truncated_tool_arguments_do_not_execute(self):
        model = StreamingModel(responses=[
            [AIMessageChunk(content='', tool_call_chunks=[
                {'index': 0, 'id': 'truncated', 'name': 'get_trending_topics', 'args': '{"limit": 3'}])],
            [AIMessageChunk(content='未执行查询。')],
        ])
        with patch.object(native, 'get_llm', return_value=model), patch.object(native, 'execute_tool_node') as executor:
            frames, completed = await streamed_graph(experiment(strategy='stream'), DirectAnswerStream(min_interval=0))
        executor.assert_not_called()
        self.assertEqual(2, model.i)
        self.assertEqual(['start', 'delta'], [frame['type'] for frame in frames])
        self.assertEqual('未执行查询。', completed['final_reply'])

    def test_only_loaded_sources_are_available_and_native_stream_is_fenced(self):
        visible = {'read': {'citations': [{'id': '1'}]}, 'index': {
            'content_scope': 'index_only', 'citations': [{'id': '2'}]}}
        _, citations, _ = native.evidence_for({}, visible)
        self.assertEqual([{'id': '1'}], citations)
        stream = DirectAnswerStream(min_interval=0)
        stream.controls[('native', 1)] = (citations, native.execution_facts({}))
        def chunk(text, node='native_answer_node', *, public=True):
            return {'event': 'on_chat_model_stream', 'run_id': 'x',
                'metadata': {'langgraph_node': node, 'public_native_answer_stream': public, 'context_round': 1},
                'data': {'chunk': AIMessageChunk(content=text)}}
        self.assertEqual([], stream.consume(chunk('无预览权限', 'native_main_node', public=False)))
        frames = stream.consume(chunk('公开资料[1'))
        self.assertEqual('公开资料', frames[-1]['content'])
        self.assertEqual([], stream.consume(chunk(']')))
        self.assertEqual([{'type': 'reset', 'round': 1}], stream.consume(chunk(' [2] 无效来源')))

    async def test_historical_result_is_used_only_through_its_read_fragment(self):
        citation = {'id': '1', 'title': 'Article', 'articleId': '5', 'sourceHash': 'hash'}
        source = {'status': 'succeeded', 'kind': 'search', 'result': '隐藏正文abc',
                  'previous_run_id': 'older-run', 'citations': [citation]}
        state = {**experiment(), 'previous_run': {'reusable_results': {'old_doc': source}}}
        messages = native.render_request(state, answering=False)([]).messages
        self.assertEqual('index_only', runtime_payload(messages)['previous_run']['reusable_results']['old_doc']['content_scope'])
        self.assertNotIn('隐藏正文abc', json.dumps(runtime_payload(messages), ensure_ascii=False))
        calls = [tool('read_task_result', 'read', {'source_task_id': 'old_doc'})]
        async def run_tool(state):
            self.assertEqual(source, state['task_results']['old_doc'])
            tid = state['plan']['tasks'][0]['task_id']
            fragment = {'source_task_id': 'old_doc', 'source_version': 'v1', 'field': 'result',
                        'start_char': 4, 'end_char': 7, 'citation_ids': ['1']}
            return {'task_results': {tid: {'status': 'succeeded', 'kind': 'tool',
                'tool_name': 'read_task_result', 'result': 'abc', 'citations': [citation], 'result_reads': [fragment]}}}
        state = pending(state, calls)
        with patch.object(native, 'execute_tool_node', run_tool):
            update = await native.native_execute_tools(state)
        messages = native.render_request({**state, **update}, answering=True)([]).messages
        self.assertNotIn('隐藏正文abc', json.dumps(runtime_payload(messages), ensure_ascii=False))
        view = runtime_payload(messages)['successful_tasks']
        scope, citations, _ = native.evidence_for(update, view)
        self.assertEqual([citation], citations)
        self.assertEqual(4, scope['1']['reads'][0]['start_char'])
