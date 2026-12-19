"""Production routing and tool dispatch with fake providers; no network or live model calls."""
import asyncio
import json
import unittest
from unittest.mock import AsyncMock, patch

from test_main_agent import llm, run_updates, evidence
from grounding_fakes import setUpModule, tearDownModule
from langgraph.checkpoint.memory import InMemorySaver
from fastapi import HTTPException

from app.config import settings
from app.graph import main_agent as main, action_runtime as actions, builder, staged_runtime as runtime
from app.graph.staged_plan import ExecutionTask, DraftRequest
from app.graph.state_factory import create_initial_state
from app.models.main_tool import tool_call_adapter
from app.services import main_tools, agent_events
from app.services.execution_facts import execution_facts
from app.services.tool_registry import tool_registry
from app.tools.public_queries import PUBLIC_QUERIES, PublicQuery, business_catalog, public_catalog
from app.rpc.blog_client import ServiceError


def decision(name='get_article_comments', args=None, tid='read'):
    return main.MainDecision(action='call_tool', tool_call={'name': name, 'task_id': tid,
        'args': {'article_id': 42} if args is None else args})


def planned(choice):
    state = create_initial_state(7, '读取指定公开资料', [])
    return {**state, 'main_round': 1, 'main_action': 'call_tool', **main.validate_action(state, choice, 1)}


class ToolContractTests(unittest.TestCase):
    @patch.object(settings, 'AGENT_WEB_SEARCH_ENABLED', True)
    def test_public_queries_share_one_schema_policy_and_handler(self):
        from app.graph import native_main_agent as native
        state = create_initial_state(7, '查看公开资料', [])
        with patch.object(native, 'active_llm_provider', return_value='deepseek'):
            schemas = {schema['name']: schema for schema in native.tool_schemas(state)}
        for name, query in PUBLIC_QUERIES.items():
            with self.subTest(name=name):
                spec = tool_registry.main_tool(name)
                if isinstance(query, PublicQuery):
                    self.assertIs(query.tool, tool_registry.get_local_tool(name))
                    self.assertEqual(query.capability, tool_registry.policy_for(query.tool).capability)
                self.assertEqual((query.capability, query.timeout_seconds), (spec.capability, spec.timeout_seconds))
                self.assertEqual(query.args.model_json_schema(), schemas[name]['parameters'])
                self.assertEqual(query.description, schemas[name]['description'])
                self.assertEqual(query.label, spec.label)
                blocked = {**state, 'restricted_capabilities': [query.capability]}
                self.assertNotIn(name, {schema['name'] for schema in native.tool_schemas(blocked)})

    def test_public_query_contract_keeps_validation_and_rejects_unsafe_registration(self):
        from typing import Annotated
        from langchain_core.tools import tool
        from pydantic import Field

        @tool
        async def lookup_topics(limit: Annotated[int, Field(ge=1, le=3)] = 2) -> str:
            """Test query."""
            return str(limit)

        query = PublicQuery(lookup_topics, '查询话题', timeout_seconds=10)
        registered = public_catalog(query)['lookup_topics']
        self.assertEqual(registered.args.model_validate({}).limit, 2)
        for args in ({'limit': 4}, {'limit': '1'}, {'limit': True}, {'user_id': 9}):
            with self.assertRaises(ValueError):
                registered.args.model_validate(args)
        with self.assertRaises(ValueError):
            public_catalog(query, query)
        with self.assertRaises(ValueError):
            public_catalog(PublicQuery(lookup_topics, '查询话题', capability='browser_control'))
        with self.assertRaises(ValueError):
            public_catalog(PublicQuery(lookup_topics, '查询话题', timeout_seconds=0))

    def test_reserved_names_rejected_before_building_discriminator_or_handlers(self):
        from app.tools import public_queries
        for name in ('read_memory', 'search_knowledge', 'browser_open', 'call_plugin_tool'):
            with self.subTest(name=name), patch.object(public_queries, 'PUBLIC_QUERY_TOOLS', {name}):
                with self.assertRaisesRegex(ValueError, name):
                    public_queries.check_reserved_names(main_tools.MAIN_TOOLS)

    def test_rejects_lossy_schema_conversion_but_preserves_tool_args_validators(self):
        from langchain_core.tools import tool
        from pydantic import BaseModel, field_validator, model_validator
        from app.models.tool_args import ToolArgs

        class FieldCheck(BaseModel):
            number: int

            @field_validator('number')
            @classmethod
            def positive(cls, value):
                if value < 1:
                    raise ValueError('positive only')
                return value

        class ModelCheck(BaseModel):
            number: int

            @model_validator(mode='after')
            def positive(self):
                if self.number < 1:
                    raise ValueError('positive only')
                return self

        class StrictCheck(ToolArgs, ModelCheck):
            pass

        def checked(number: int) -> str:
            """Test query."""
            return str(number)

        for schema in (FieldCheck, ModelCheck):
            with self.subTest(schema=schema), self.assertRaisesRegex(ValueError, 'checked.*ToolArgs'):
                public_catalog(PublicQuery(tool(args_schema=schema)(checked), '验证'))
        query = PublicQuery(tool(args_schema=StrictCheck)(checked), '验证')
        self.assertIs(public_catalog(query)['checked'].args, StrictCheck)
        with self.assertRaisesRegex(ValueError, 'positive only'):
            query.args.model_validate({'number': -1})

    def test_no_arg_prompt_and_web_visibility_match_both_main_interfaces(self):
        from langchain_core.tools import tool
        from app.graph import native_main_agent as native
        from app.tools import public_queries

        @tool
        def online_lookup() -> str:
            """Return the current report."""
            return 'ok'

        catalog = business_catalog(*PUBLIC_QUERIES.values(), PublicQuery(online_lookup, '在线查询', 'web_search'))
        state = create_initial_state(7, '查询', [])
        for enabled, restricted in ((True, []), (False, []), (True, ['web_search'])):
            with (self.subTest(enabled=enabled, restricted=restricted),
                  patch.object(settings, 'AGENT_WEB_SEARCH_ENABLED', enabled),
                  patch.object(public_queries, 'BUSINESS_TOOLS', catalog)):
                current = state | {'restricted_capabilities': restricted}
                prompt = main.build_main_messages(current, visual={})[0].content
                native_names = {item['name'] for item in native.tool_schemas(current)}
                schema = main.decision_schema(current).model_json_schema()
                names = {item['properties']['name']['const'] for item in schema['$defs'].values()
                         if 'name' in item.get('properties', {})}
                allowed = enabled and not restricted
                self.assertEqual('online_lookup(args={})' in prompt, allowed)
                self.assertEqual('read_webpage' in prompt, allowed)
                self.assertIn('get_trending_topics', prompt)
                for name in ('web_search', 'read_webpage'):
                    self.assertEqual(name in native_names, allowed)
                    self.assertEqual(name in names, allowed)

    def test_restricted_schema_revalidates_preparsed_base_decisions(self):
        schema = main.decision_schema({'restricted_capabilities': ['web_search']})
        self.assertEqual(main.parse_decision(decision(), schema).tool_call.name, 'get_article_comments')
        with self.assertRaisesRegex(ValueError, 'union_tag_invalid'):
            main.parse_decision(decision('web_search', {'query': 'weather'}), schema)

    def test_rendered_prompt_output_fields_match_wire_schema(self):
        state = create_initial_state(7, '查看最新公开资料', [])
        prompt = main.build_main_messages(state, visual={})[0].content
        declaration = next(line for line in prompt.splitlines() if line.startswith('输出序列化顺序固定为：'))
        fields = declaration.split('：', 1)[1].split('。', 1)[0].split(' → ')
        self.assertEqual(fields, list(main.MainDecision.model_json_schema(by_alias=True)['properties']))
        self.assertEqual(fields[-1], 'user_reply')
        self.assertIn(f'前{len(fields) - 1}个控制字段', declaration)
        self.assertNotIn('retrieval.allow_web', prompt)
        self.assertNotIn('retrieval.search_query', prompt)

    def test_observed_legacy_null_field_is_still_rejected(self):
        # Correct the instructions, never silently ignore obsolete controls.
        with self.assertRaises(ValueError) as caught:
            main.MainDecision.model_validate({'action': 'answer', 'user_reply': '回答', 'retrieval': None})
        self.assertIn('extra_forbidden', str(caught.exception))

    def test_schema_has_four_actions_and_exactly_the_executable_catalog(self):
        schema = main.MainDecision.model_json_schema()
        self.assertEqual(set(schema['properties']['action']['enum']), {'call_tool', 'delegate', 'answer', 'write_draft'})
        self.assertNotIn('retrieval', schema['properties'])
        names = {item['properties']['name']['const'] for item in tool_call_adapter.json_schema()['$defs'].values()
                 if 'name' in item.get('properties', {})}
        catalog = {item['name']: item for item in tool_registry.main_catalog()}
        self.assertEqual(names, set(catalog))
        self.assertEqual(catalog['browser_keypress']['capability'], 'browser_control')
        self.assertFalse(catalog['browser_keypress']['read_only'])

    def test_conflicting_actions_unknown_tools_and_old_wire_contract_are_rejected(self):
        call = decision().tool_call
        for payload in (
            {'action': 'retrieve', 'retrieval': {'instruction': 'find'}},
            {'action': 'call_tool'},
            {'action': 'answer', 'reply': 'hello', 'tool_call': call},
            {'action': 'write_draft', 'draft_request': DraftRequest(task_id='draft', instruction='write'), 'tool_call': call},
            {'action': 'call_tool', 'tool_call': {'name': 'save_draft', 'args': {}}},
            {'action': 'call_tool', 'tool_call': {'name': 'mcp_private', 'args': {}}},
        ):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                main.MainDecision.model_validate(payload)

    def test_typed_arguments_reject_invalid_or_authority_fields(self):
        cases = [('get_article_comments', {'article_id': -1}), ('get_article_comments', {'article_id': True}),
            ('get_article_comments', {'article_id': 42, 'limit': '20'}),
            ('get_article_comments', {'article_id': 42, 'limit': 51}),
            ('get_article_comments', {'article_id': 'not-an-id'}), ('get_trending_topics', {'limit': 0}),
            ('read_memory', {'query': 'history', 'user_id': 99}), ('read_editor', {'part': 'document', 'snapshot_id': 'old'}),
            ('read_draft', {'article_id': 42, 'allow_web': True}), ('web_search', {'query': 'x' * 129}),
            ('search_knowledge', {'query': 'find', 'capabilities': ['web_search']}), ('web_search', {'query': '   '})]
        for name, args in cases:
            with self.subTest(name=name, args=args), self.assertRaises(ValueError):
                decision(name, args)

    def test_task_cannot_change_compiled_tool_arguments_or_executor(self):
        task = main.compile_action_plan(decision(), 1).tasks[0].model_dump()
        for change in ({'tool_args': {'article_id': -1}}, {'actor': 'subagent'}, {'tool_name': 'read_memory'},
                       {'kind': 'writing'}, {'allow_web': True}, {'depends_on': ['other']}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                ExecutionTask.model_validate({**task, **change})

    def test_different_rpc_arguments_are_different_strategies_and_same_call_is_bounded(self):
        state = planned(decision())
        state['task_results'] = {'read': {'status': 'succeeded'}}
        same = main.validate_action(state, decision(tid='again'), 2)
        changed = main.validate_action(state, decision(args={'article_id': 43}, tid='other'), 2)
        self.assertTrue(same['stop_reason'])
        self.assertNotIn('stop_reason', changed)


class ExecuteToolTests(unittest.IsolatedAsyncioTestCase):
    async def test_long_public_result_keeps_tail_for_index_readback_and_enforces_storage_limit(self):
        text = 'long result ' * 2400 + 'tail-marker-321'
        tool = tool_registry.get_local_tool('get_article_comments')
        with (patch.object(type(tool), 'ainvoke', AsyncMock(return_value=text)),
              patch.object(settings, 'CONTEXT_TOOL_INLINE_TOKENS', 1024),
              patch.object(settings, 'WORKER_OUTPUT_MAX_TOKENS', 2048)):
            state = planned(decision())
            state.update(await actions.execute_tool_node(state))
            self.assertEqual(text, state['task_results']['read']['result'])
            view = json.loads(main.decision_context(state))['successful_tasks']['read']
            self.assertEqual(view['content_scope'], 'index_only')
            read = planned(decision('read_task_result', {'source_task_id': 'read', 'query': 'tail-marker',
                                                         'max_chars': 500}, tid='tail'))
            reread = await actions.execute_tool_node(read | {'task_results': state['task_results']})
            self.assertIn('tail-marker-321', reread['task_results']['tail']['result'])
            with patch.object(settings, 'TASK_RESULT_MAX_CHARS', len(text) - 1):
                rejected = (await actions.execute_tool_node(planned(decision())))['task_results']['read']
            self.assertEqual('tool_error', rejected['status'])
            self.assertEqual('QUERY_RESULT_TOO_LARGE', rejected['tool_failure']['code'])

    @patch.object(settings, 'AGENT_WEB_SEARCH_ENABLED', True)
    async def test_web_query_readback_requires_permission_and_does_not_escape_run(self):
        from app.services import run_history, context_tools
        from app.tools import public_queries
        from test_context_management import tool_context
        name = 'online_lookup'
        source = {'kind': 'tool', 'actor': 'main', 'tool_name': name, 'status': 'succeeded',
                  'result': 'web content', 'citations': [], 'article_cards': []}
        sources = {'remote': source, 'local': source | {'tool_name': 'get_article_comments', 'result': 'local'}}
        args = {'source_task_id': 'remote'}
        with (patch.object(public_queries, 'WEB_QUERY_TOOLS', {name}),
              patch.object(run_history, 'PUBLIC_QUERY_TOOLS', {*PUBLIC_QUERIES, name})):
            self.assertFalse(run_history.public_result(source))
            for method, params in [('read_task_result', args), ('read_task_results', {
                    'requests': [args, {'source_task_id': 'local'}]})]:
                with self.subTest(method=method):
                    with self.assertRaises(PermissionError):
                        context_tools.validate_result_requests(tool_context(method, params), sources)
                    params = {**params, 'allow_web': True}
                    ctx = tool_context(method, params)
                    for blocked in ({'restricted_capabilities': ['web_search']},
                                    {'active_constraints': [{'id': '1', 'key': 'web_search', 'content': 'deny'}]}):
                        with self.assertRaises(PermissionError):
                            context_tools.validate_result_requests(ctx | blocked, sources)
                    with patch.object(settings, 'AGENT_WEB_SEARCH_ENABLED', False), self.assertRaises(PermissionError):
                        context_tools.validate_result_requests(ctx, sources)
                    for flags in ({'previous_run_id': 'old'}, {'private_context': True}, {'directory_key': 'old'}):
                        with self.assertRaises(ValueError):
                            context_tools.validate_result_requests(ctx, sources | {'remote': source | flags})
                    read = planned(decision(method, params))
                    result = (await actions.execute_tool_node(read | {'task_results': sources}))['task_results']['read']
                    self.assertIn('web content', result['result'])
                    self.assertTrue(result['run_only_web'])
                    self.assertFalse(run_history.public_result(result))
                    task = ExecutionTask(task_id='analysis', kind='analysis', actor='main',
                                         instruction='整理资料', depends_on=['read'])
                    derived = runtime.task_result(runtime.task_context(read | {'task_results': {'read': result}}, task),
                                                  {'worker_results': [{'result': 'analysis'}]})
                    self.assertFalse(run_history.public_result(derived))
                    self.assertTrue(run_history.readable_result(derived))
            mixed = {'allow_web': True, 'requests': [args | {'query': 'absent'}, {'source_task_id': 'local'}]}
            read = planned(decision('read_task_results', mixed))
            result = (await actions.execute_tool_node(read | {'task_results': sources}))['task_results']['read']
            self.assertEqual('succeeded', result['status'])
            self.assertEqual(['local'], [span['source_task_id'] for span in result['result_reads']])
            self.assertFalse(run_history.public_result(result))

    async def test_public_adapters_reuse_real_tools_with_bounded_rpc_parameters(self):
        from app.tools import get_article_comments, get_user_articles, get_trending_topics
        cases = [
            ('get_article_comments', {'article_id': 42, 'limit': 5}, get_article_comments,
             [{'nick_name': '读者', 'content': '有帮助', 'create_time': '2026-10-20'}],
             ('comments',), {'target_id': 42, 'limit': 5}),
            ('get_user_articles', {'user_id': 8, 'page': 2, 'page_size': 5}, get_user_articles,
             [{'article_id': 42, 'title': '文章', 'view_count': 1, 'like_count': 2, 'collect_count': 0, 'create_time': '2026-10-20'}],
             ('user_articles',), {'target_id': 8, 'page': 2, 'limit': 5}),
            ('get_trending_topics', {'limit': 5}, get_trending_topics,
             [{'tag_name': 'Agent', 'use_count': 3}], ('trending',), {'limit': 5}),
        ]
        for name, args, module, rows, positional, keyword in cases:
            with self.subTest(name=name), patch.object(module, 'public_read', AsyncMock(return_value=rows)) as rpc:
                result = await actions.execute_tool_node(planned(decision(name, args)))
            rpc.assert_awaited_once_with(*positional, **keyword)
            self.assertEqual(result['task_results']['read']['status'], 'succeeded')

    async def test_main_calls_comments_then_answers_without_another_tool_selection_model(self):
        note = '已读到评论，接下来整理其中提到的重试问题。'
        model, control = llm([decision(), main.MainDecision(action='answer', reply='评论里提到了重试。',
            answer_dependencies=['read'], progress_note=note)])
        tool = tool_registry.get_local_tool('get_article_comments')
        graph = builder._build_graph().compile(checkpointer=InMemorySaver())
        config = {'configurable': {'thread_id': 'tool-result-timeline'}}
        nodes, events = [], []
        with patch.object(main, 'get_llm', return_value=model), \
             patch.object(type(tool), 'ainvoke', AsyncMock(return_value='- 读者：请解释重试 [77]')) as invoke:
            async for event in graph.astream_events(create_initial_state(7, '读一下文章评论', []), config, version='v2'):
                if event['event'] == 'on_custom_event' and event['name'] == 'agent_event':
                    events.append(event['data'])
                if event['event'] == 'on_chain_end' and event['name'] in ('main_agent', 'execute_tool', 'final_gate'):
                    nodes.append(event['name'])
        result = (await graph.aget_state(config)).values
        self.assertEqual(nodes, ['main_agent', 'execute_tool', 'main_agent', 'final_gate'])
        self.assertEqual(control.ainvoke.await_count, 2)
        invoke.assert_awaited_once_with({'article_id': 42, 'limit': 20})
        self.assertEqual(result['task_results']['read']['status'], 'succeeded')
        self.assertEqual(result['task_results']['read']['citations'], [])
        self.assertIn('重试', execution_facts(result)['public_tool_results'][0]['result'])
        observations = [e for e in events if e['kind'] in ('result', 'commentary')]
        self.assertEqual([e['kind'] for e in observations], ['commentary', 'result', 'commentary'])
        self.assertEqual(observations[1]['taskId'], 'read')
        self.assertNotIn('读者', observations[1]['text'])
        self.assertEqual(observations[2]['text'], note)

    async def test_bad_parameters_are_repaired_once_before_any_tool_runs(self):
        bad = {'action': 'call_tool', 'tool_call': {'name': 'get_article_comments', 'args': {'article_id': 'wrong'}}}
        model, control = llm([bad, decision()])
        tool = tool_registry.get_local_tool('get_article_comments')
        with patch.object(main, 'get_llm', return_value=model), patch.object(type(tool), 'ainvoke', AsyncMock()) as invoke:
            update = await main.decide_main_action(create_initial_state(7, '读评论', []), visual={})
        invoke.assert_not_awaited()
        self.assertEqual(update['main_action'], 'call_tool')
        self.assertEqual(control.ainvoke.await_count, 2)
        self.assertEqual(update['decision_contract_audit']['last_outcome'], 'repaired')
        repair = control.ainvoke.await_args.args[0][-1].content
        self.assertIn('article_id', repair)

    async def test_unknown_tool_stops_after_one_repair_with_no_execution(self):
        bad = {'action': 'call_tool', 'tool_call': {'name': 'drop_database', 'args': {}}}
        model, control = llm([bad, bad])
        with patch.object(main, 'get_llm', return_value=model), patch.object(tool_registry, 'get_local_tool') as resolve:
            update = await main.decide_main_action(create_initial_state(7, 'read', []), visual={})
        resolve.assert_not_called()
        self.assertEqual(control.ainvoke.await_count, 2)
        self.assertTrue(update['stop_reason'])

    async def test_web_tools_check_current_policy_and_constraints_before_io(self):
        for enabled, constraints in ((False, []), (True, [{'id': 'deny', 'key': 'web_search', 'content': 'deny'}])):
            with self.subTest(enabled=enabled), patch.object(settings, 'AGENT_WEB_SEARCH_ENABLED', enabled):
                state = planned(decision('web_search', {'query': 'Agent 最新资料'}))
                state['active_constraints'] = constraints
                with patch.object(main_tools, 'retrieve_evidence', AsyncMock()) as search:
                    with self.assertRaises(PermissionError):
                        await actions.execute_tool_node(state)
                search.assert_not_awaited()

    async def test_revoked_executor_and_cancellation_never_become_repairable_tool_errors(self):
        state = planned(decision())
        tool = tool_registry.get_local_tool('get_article_comments')
        for error in (HTTPException(409, 'revoked'), asyncio.CancelledError()):
            with self.subTest(error=type(error).__name__), patch.object(runtime, 'assert_run', AsyncMock(side_effect=error)), \
                 patch.object(type(tool), 'ainvoke', AsyncMock()) as invoke:
                with self.assertRaises(type(error)):
                    await actions.execute_tool_node(state)
            invoke.assert_not_awaited()

    async def test_executor_revoked_during_io_cannot_commit_the_tool_result(self):
        tool = tool_registry.get_local_tool('get_article_comments')
        with patch.object(type(tool), 'ainvoke', AsyncMock(return_value='资料')) as invoke, \
             patch.object(runtime, 'assert_run', AsyncMock(side_effect=[None, HTTPException(409, 'revoked')])):
            with self.assertRaises(HTTPException):
                await actions.execute_tool_node(planned(decision()))
        invoke.assert_awaited_once()

    async def test_outage_is_an_observation_but_permission_error_propagates(self):
        state = planned(decision())
        tool = tool_registry.get_local_tool('get_article_comments')
        with patch.object(type(tool), 'ainvoke', AsyncMock(side_effect=ServiceError(503, 'private endpoint'))):
            update = await actions.execute_tool_node(state)
        self.assertEqual(update['task_results']['read']['status'], 'tool_error')
        self.assertEqual(update['observations'][0]['tool_failures']['read']['code'], 'TOOL_UNAVAILABLE')
        self.assertNotIn('private endpoint', json.dumps(update))
        with patch.object(type(tool), 'ainvoke', AsyncMock(side_effect=ServiceError(403))):
            with self.assertRaises(PermissionError):
                await actions.execute_tool_node(state)

    async def test_old_checkpoint_retrieval_uses_same_executor_without_old_model_action(self):
        task = ExecutionTask(task_id='old', kind='search', actor='main', instruction='find', filters={})
        state = create_initial_state(7, 'find', [])
        state.update(main_round=1, main_action='retrieve', plan={'tasks': [task.model_dump()]})
        with patch.object(main_tools, 'retrieve_evidence', AsyncMock(return_value=evidence('old'))) as search:
            result = await actions.main_retrieve_node(state)
        search.assert_awaited_once()
        self.assertEqual(result['task_results']['old']['tool_name'], 'search_knowledge')

    async def test_production_graph_resumes_at_old_node_name_after_upgrade(self):
        task = ExecutionTask(task_id='old', kind='search', actor='main', instruction='find', filters={})
        state = create_initial_state(7, 'find', [])
        state.update(main_round=1, main_action='retrieve', plan={'tasks': [task.model_dump()]})
        model, control = llm([main.MainDecision(action='answer', reply='没有找到相关公开资料。')])
        graph = builder._build_graph().compile(checkpointer=InMemorySaver())
        config = {'configurable': {'thread_id': 'old-tool-checkpoint'}}
        await graph.aupdate_state(config, state, as_node='main_agent')
        self.assertEqual((await graph.aget_state(config)).next, ('main_retrieve',))
        empty = {'status': 'insufficient_evidence', 'result': '没有匹配资料', 'citations': [], 'article_cards': []}
        with patch.object(main, 'get_llm', return_value=model), \
             patch.object(main_tools, 'retrieve_evidence', AsyncMock(return_value=empty)) as search:
            result = await graph.ainvoke(None, config)
        search.assert_awaited_once()
        self.assertEqual(control.ainvoke.await_count, 1)
        self.assertEqual(result['task_results']['old']['tool_name'], 'search_knowledge')

    async def test_mcp_name_collision_does_not_replace_trusted_public_tool(self):
        tool = tool_registry.get_local_tool('get_article_comments')
        with patch.dict(tool_registry._mcp_tools, {'get_article_comments': object()}), \
             patch.object(type(tool), 'ainvoke', AsyncMock(return_value='暂无评论')) as invoke:
            result = await actions.execute_tool_node(planned(decision()))
        invoke.assert_awaited_once()
        self.assertEqual(result['task_results']['read']['status'], 'succeeded')

    async def test_public_plan_reports_actual_tool_and_preserves_full_query(self):
        query = '核实公开出处，' * 100
        state = planned(decision('search_knowledge', {'query': query}))
        with patch.object(agent_events, 'publish_event', AsyncMock()) as publish:
            await agent_events.publish_route(state, 'call_tool', state)
        plan = publish.await_args.args[0]
        self.assertEqual(plan['tasks'][0]['label'], query)

    async def test_web_search_skips_platform_rag_and_returns_normal_citations(self):
        with patch.object(settings, 'AGENT_WEB_SEARCH_ENABLED', True):
            task = main.compile_action_plan(decision('web_search', {'query': 'Agent 官方说明'}), 1).tasks[0]
            state = runtime.task_context(create_initial_state(7, '查询', []), task)
            search = main_tools.retrieve_evidence.__wrapped__ if hasattr(main_tools.retrieve_evidence, '__wrapped__') else main_tools.retrieve_evidence
            from app.graph.nodes import search_worker
            from app.services.query_rewrite import ResolvedFilters
            with patch.object(search_worker.filter_resolver_instance, 'resolve', AsyncMock(return_value=ResolvedFilters())), \
                 patch.object(search_worker.retrieval_service_instance, 'hybrid_search', AsyncMock()) as platform, \
                 patch.object(search_worker, 'do_search', AsyncMock(return_value=[{'title': '官方', 'url': 'https://example.com/agent', 'content': '公开说明'}])) as web:
                result = await search(state)
        platform.assert_not_awaited()
        web.assert_awaited_once()
        self.assertEqual(result['retrieval_report']['platform']['status'], 'not_requested')
        self.assertEqual(result['retrieval_report']['web']['status'], 'found')
        self.assertEqual(result['citations'][0]['url'], 'https://example.com/agent')

