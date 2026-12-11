import os
os.environ['DEEPSEEK_API_KEY'] = 'offline-test'
os.environ['AGENT_SERVICE_KEY'] = 'offline-service-key-32-bytes-long!!'
os.environ['LANGFUSE_TRACING_ENABLED'] = 'false'

import json
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from app.services.run_history import RunHistory, project_history, progress_snapshot
from app.graph import main_agent as main
from app.graph.state_factory import create_initial_state
from app.services.run_service import RunService, public_run_result
from fakes import repository

RID = '11111111-1111-4111-8111-111111111111'


def row(**data):
    return SimpleNamespace(_mapping=data)


def result(**extra):
    return {'task_id': 'search_1', 'kind': 'search', 'actor': 'main', 'status': 'succeeded',
            'retrieval_target': 'knowledge', 'result': '完整结果', 'instruction': '检索资料',
            'citations': [], 'article_cards': [], **extra}


def run(**extra):
    return {'run_id': RID, 'conversation_id': 11, 'user_id': 7, 'status': 'failed',
            'draft_article_id': None, 'created_at': datetime(2026, 10, 11, 1),
            'updated_at': datetime(2026, 10, 11, 1, 1),
            'result_json': json.dumps({'user_message_id': '1', 'progress': {
                'node': 'main_agent', 'tasks': {'search_1': 'succeeded'}, 'results': {'search_1': result()}}}), **extra}


class HistoryProjectionTests(unittest.TestCase):
    def test_successful_reply_restores_activity_plan_and_original_timing(self):
        messages = [{'messageId': '1', 'role': 'user'},
                    {'messageId': '2', 'role': 'assistant', 'runId': RID, 'content': '原始回答'}]
        payloads = [
            {'version': 1, 'kind': 'commentary', 'text': '我会直接回答这个问题。'},
            {'version': 1, 'kind': 'plan', 'tasks': [{'id': 'a', 'label': '理解请求', 'role': 'analysis', 'stage': 1}]},
            {'version': 1, 'kind': 'activity', 'id': 'a/task', 'label': '理解请求', 'status': 'active'},
            {'version': 1, 'kind': 'activity', 'id': 'a/task', 'label': '理解请求', 'status': 'done'},
            {'version': 1, 'kind': 'status', 'status': 'complete'}]
        frames = {RID: [{'data': 'data:__AGENT_EVENT__:' + json.dumps(payload),
                        'created_at': datetime(2026, 10, 11, 1, 0, i)} for i, payload in enumerate(payloads)]}
        projected = project_history(messages, [run(status='succeeded')], frames, {})
        self.assertEqual(len(projected), 2)
        reply = projected[1]
        self.assertEqual(reply['runStatus'], 'succeeded')
        self.assertEqual(reply['runStartedAt'], '2026-10-11T01:00:00Z')
        self.assertEqual(reply['runFinishedAt'], '2026-10-11T01:01:00Z')
        self.assertEqual([event['kind'] for event in reply['agentEvents']], [p['kind'] for p in payloads])
        self.assertEqual(reply['agentEvents'][3]['timestamp'], '2026-10-11T01:00:03Z')
        self.assertEqual(reply['content'], '原始回答')
        self.assertNotIn('deliveryStatus', reply)
        self.assertNotIn('progress', reply)

    def test_successful_old_cache_matches_committed_message_id_and_falls_back_to_nodes(self):
        messages = [{'messageId': '1', 'role': 'user'}, {'messageId': '2', 'role': 'assistant'}]
        nodes = {RID: [{'node': 'round_1.main_agent', 'status': status,
                       'created_at': datetime(2026, 10, 11, 1, 0, second)}
                      for status, second in [('started', 1), ('succeeded', 4)]]}
        projected = project_history(messages, [run(status='succeeded', draft_article_id=42,
            result_json=json.dumps({'assistant_message_id': '2', 'editor_edits': [{'proposalId': 'p1'}]}))], {}, nodes)
        self.assertEqual(len(projected), 2)
        self.assertEqual(projected[1]['runId'], RID)
        self.assertEqual([event['status'] for event in projected[1]['agentEvents']], ['active', 'done'])
        self.assertEqual(projected[1]['editorEdits'], [{'proposalId': 'p1'}])

    def test_browser_history_pairs_repeated_steps_and_preserves_authorization_wait(self):
        steps = [
            ('browser_authorization', 'started', 1), ('browser_authorization', 'interrupted', 2),
            ('browser_authorization', 'started', 9), ('browser_authorization', 'succeeded', 10),
            ('native_browser_node', 'started', 11), ('native_browser_node', 'succeeded', 14),
            ('native_browser_node', 'started', 15), ('native_browser_node', 'succeeded', 16),
        ]
        nodes = {RID: [{'node': f'round_1.{node}', 'status': status,
                       'created_at': datetime(2026, 10, 11, 1, 0, second)} for node, status, second in steps]}
        history = [{'role': 'assistant', 'runId': RID, 'content': '已读取任务页。'}]
        activity = project_history(history, [run(status='succeeded')], {}, nodes)[0]['agentEvents']
        starts = [event for event in activity if event['status'] == 'active']
        stops = [event for event in activity if event['status'] != 'active']
        self.assertEqual(len(starts), len({event['id'] for event in starts}))
        self.assertEqual([event['id'] for event in starts], [event['id'] for event in stops])
        self.assertEqual(['确认浏览器访问', '等待浏览器授权', '确认浏览器访问', '规划浏览器操作', '规划浏览器操作'],
                         [event['label'] for event in starts])
        self.assertEqual('2026-10-11T01:00:02Z', starts[1]['timestamp'])
        self.assertEqual('2026-10-11T01:00:09Z', stops[1]['timestamp'])

    def test_success_never_attaches_activity_to_an_unrelated_reply_or_creates_a_duplicate(self):
        for messages in ([], [{'messageId': '1', 'role': 'user'},
                              {'role': 'assistant', 'runId': 'different-run', 'content': '另一轮回答'}]):
            original = json.loads(json.dumps(messages))
            projected = project_history(messages, [run(status='succeeded',
                result_json=json.dumps({'editor_edits': [{'proposalId': 'private'}]}))], {}, {})
            self.assertEqual(projected, original)

    def test_incomplete_delivery_annotates_committed_message_without_duplicate(self):
        for meta in ({'delivery_status': 'incomplete'}, {'progress': {'decision_contract_audit': {'last_outcome': 'stopped'}}}):
            messages = [{'messageId': '1', 'role': 'user'}, {'messageId': '2', 'role': 'assistant', 'content': '已检索，但未完成'}]
            item = run(status='succeeded', result_json=json.dumps({**meta, 'user_message_id': '1', 'assistant_message_id': '2'}))
            projected = project_history(messages, [item], {}, {})
            self.assertEqual(len(projected), 2)
            self.assertEqual(projected[1]['deliveryStatus'], 'incomplete')
            self.assertEqual(projected[1]['content'], '已检索，但未完成')

    def test_legacy_incomplete_result_does_not_expose_progress_in_public_response(self):
        public = public_run_result({'reply': '未完成', 'progress': {'decision_contract_audit': {'last_outcome': 'stopped'}}})
        self.assertEqual(public, {'reply': '未完成', 'delivery_status': 'incomplete'})

    def test_draft_failure_notice_survives_reload_without_rejected_text(self):
        notice = '草稿部分信息仍缺少资料支持，未进入审批或保存。'
        projected = project_history([{'messageId': '1', 'role': 'user'}], [run(result_json=json.dumps({
            'user_message_id': '1', 'failure_notice': notice, 'grounding_audit': {
                'status': 'unverified', 'remaining_findings': [{'block_index': 3, 'verdict': 'unsupported'}]}}))], {}, {})
        self.assertEqual(projected[1]['content'], notice)
        self.assertNotIn('grounding_audit', projected[1])

    def test_internal_projection_is_not_returned_in_run_payload(self):
        public = public_run_result(json.dumps({'reply': 'ok', 'progress': {'results': 'private'}, 'user_message_id': '1'}))
        self.assertEqual(public, {'reply': 'ok'})

    def test_old_failures_remain_between_their_input_and_later_turns(self):
        messages = [{'messageId': '1', 'role': 'user', 'content': '第一问'},
                    {'messageId': '2', 'role': 'user', 'content': '下一问'},
                    {'role': 'assistant', 'content': '下一轮成功'}]
        second = run(run_id='second', result_json=json.dumps({'user_message_id': '2'}))
        projected = project_history(messages, [run(), second], {}, {})
        self.assertEqual([m.get('runId') for m in projected], [None, RID, None, 'second', None])
        self.assertNotIn('execution_token', projected[1])
        self.assertFalse(projected[1]['recoverable'])

    def test_frame_activities_keep_original_timestamps_and_distinct_status(self):
        activity = {'version': 1, 'kind': 'activity', 'id': 'search', 'label': '检索', 'status': 'done'}
        frames = {RID: [{'data': 'data:__AGENT_EVENT__:' + json.dumps(activity) + '\n\n',
                         'created_at': datetime(2026, 10, 11, 1, 0, 5)}]}
        history = project_history([{'messageId': '1', 'role': 'user'}], [run()], frames, {})
        self.assertEqual(history[1]['agentEvents'][0]['status'], 'done')
        self.assertEqual(history[1]['agentEvents'][0]['timestamp'], '2026-10-11T01:00:05Z')

    def test_old_cache_without_ids_uses_local_message_time_and_event_fallback(self):
        events = {RID: [{'node': 'round_2.main_agent', 'status': 'failed', 'created_at': datetime(2026, 10, 11, 1, 1)}]}
        messages = [{'role': 'user', 'content': '旧提问', 'createTime': '2026-10-11 09:00:02'},
                    {'role': 'user', 'content': '后续问题', 'createTime': '2026-10-11 09:02:00'}]
        projected = project_history(messages, [run(result_json='{}')], {}, events)
        self.assertEqual(projected[1]['runId'], RID)
        self.assertEqual(projected[1]['agentEvents'][0]['status'], 'error')

    def test_committed_draft_never_becomes_a_false_failure_message(self):
        self.assertEqual(project_history([], [run(draft_article_id=42)], {}, {}), [])

    def test_snapshot_excludes_private_failed_outputs_but_keeps_selected_readonly_work(self):
        state = {'task_results': {'ok': result(), 'draft': result(retrieval_target='drafts', draft_document={'secret': 'x'}),
                 'memory': result(retrieval_target='memory'), 'failed': result(status='tool_error'),
                 'previous': result(previous_run_id='older')}}
        snapshot = progress_snapshot(state, 'main_agent', 'failed')
        self.assertEqual(list(snapshot['results']), ['ok', 'previous'])
        self.assertEqual(snapshot['tasks']['failed'], 'tool_error')


class HistoryQueryTests(unittest.IsolatedAsyncioTestCase):
    async def test_new_run_restores_activity_targets_without_stream_frames(self):
        event = {'version': 1, 'kind': 'activity', 'id': 'read/task', 'status': 'done',
                 'label': '读取已授权页面', 'target': 'chat.deepseek.com', 'timestamp': '2026-10-11T01:00:03Z'}
        database = SimpleNamespace(fetch_all=AsyncMock(return_value=[
            row(**run(status='succeeded', result_json=json.dumps({'activity_events': [event]})))]))
        messages = [{'role': 'assistant', 'runId': RID, 'content': '已读取。'}]
        projected = await RunHistory(database).history(11, 7, messages)
        self.assertEqual([event], projected[0]['agentEvents'])
        database.fetch_all.assert_awaited_once()

    async def test_normal_success_is_included_in_bounded_activity_queries(self):
        activity = {'version': 1, 'kind': 'activity', 'id': 'main', 'label': '理解请求', 'status': 'done'}
        database = SimpleNamespace(fetch_all=AsyncMock(side_effect=[
            [row(**run(status='succeeded'))],
            [row(run_id=RID, data='data:__AGENT_EVENT__:' + json.dumps(activity), created_at=datetime(2026, 10, 11, 1, 0, 3))], []]))
        projected = await RunHistory(database).history(11, 7,
            [{'messageId': '1', 'role': 'user'}, {'messageId': '2', 'role': 'assistant', 'runId': RID}], turn_ids=[1])
        self.assertEqual(projected[1]['agentEvents'][0]['label'], '理解请求')
        calls = database.fetch_all.await_args_list
        self.assertEqual(len(calls), 3)
        sql, params = calls[0].args
        self.assertIn("r.status IN ('succeeded','failed','expired','cancelled')", sql)
        self.assertIn('UNIX_TIMESTAMP(r.created_at) * 1000000', sql)
        self.assertIn("AS DATETIME(6))) AS created_at", sql)
        self.assertNotIn('CONVERT_TZ', sql)
        self.assertIn('IN (:t0)', sql)
        self.assertEqual(params, {'cid': 11, 'uid': 7, 't0': '1'})
        for call in calls[1:]:
            self.assertIn('r.user_id=:uid', call.args[0])
            self.assertIn('e.run_id IN (:r0)', call.args[0])
            self.assertIn('UNIX_TIMESTAMP(e.created_at) * 1000000', call.args[0])
            self.assertNotIn('CONVERT_TZ', call.args[0])
            self.assertEqual(call.args[1], {'cid': 11, 'uid': 7, 'r0': RID})

    async def test_history_query_keeps_safe_failure_notice_and_completion_metadata(self):
        db = SimpleNamespace(fetch_all=AsyncMock(return_value=[]))
        await RunHistory(db).history(11, 7, [])
        sql = db.fetch_all.await_args.args[0]
        for field in ('failure_notice', 'delivery_status', 'assistant_message_id', 'last_outcome'):
            self.assertIn(field, sql)

    async def test_mixed_history_queries_fallback_only_for_legacy_runs(self):
        from sqlalchemy import text

        legacy = run(status='succeeded')
        event = {'version': 1, 'kind': 'activity', 'id': 'new', 'status': 'done', 'label': '生成回答'}
        recent = run(run_id='recent', status='succeeded', result_json=json.dumps({'activity_events': [event]}))
        queries = []

        async def fetch_all(sql, params):
            text(sql).bindparams(**params).compile().construct_params()
            queries.append(params)
            if len(queries) == 1:
                return [row(**legacy), row(**recent)]
            if len(queries) == 3:
                return [row(run_id=RID, node='native_main_node', status='succeeded',
                            created_at=datetime(2026, 10, 11, 1, 0, 3))]
            return []

        messages = [{'role': 'assistant', 'runId': rid, 'content': '回答'} for rid in (RID, 'recent')]
        projected = await RunHistory(SimpleNamespace(fetch_all=fetch_all)).history(11, 7, messages)
        self.assertEqual(queries[1:], [{'cid': 11, 'uid': 7, 'r0': RID}] * 2)
        self.assertEqual(projected[0]['agentEvents'][0]['label'], '决定下一步')
        self.assertEqual(projected[1]['agentEvents'], [event])

    async def test_settled_boundary_reply_marks_delivery_incomplete(self):
        service = RunService(SimpleNamespace(add_message=AsyncMock()), SimpleNamespace())
        values = create_initial_state(7, '写文章', [])
        values.update(final_reply='检索已返回，但后续处理未能继续。', stop_reason='后端中断')
        result = await service.finish(11, 7, SimpleNamespace(values=values, next=(), tasks=()))
        self.assertEqual(result['delivery_status'], 'incomplete')
        self.assertEqual(result['reply'], values['final_reply'])


class PreviousRunTests(unittest.IsolatedAsyncioTestCase):
    async def test_recovery_updated_at_does_not_refresh_original_web_result(self):
        from datetime import timezone
        old = result(citations=[{'url': 'https://example.com', 'id': 'web:1'}])
        previous = run(created_at=datetime(2000, 1, 1), updated_at=datetime.now(timezone.utc),
            result_json=json.dumps({'progress': {'results': {'search_1': old}}}))
        service, _ = self.service(previous=previous)
        summary, reusable = await service.previous(11, 7, 'current')
        self.assertEqual(reusable, {})
        self.assertIn('search_1', summary['unavailable_tasks'])

    async def test_incomplete_normally_settled_run_keeps_verified_retrieval_for_continuation(self):
        previous = run(status='succeeded')
        meta = json.loads(previous['result_json'])
        meta['delivery_status'] = 'incomplete'
        previous['result_json'] = json.dumps(meta)
        service, _ = self.service(previous=previous)
        _, reusable = await service.previous(11, 7, 'current')
        self.assertEqual(list(reusable), ['previous_11111111_search_1'])
    def service(self, previous=None, artifacts=None, verifier=None):
        database = SimpleNamespace(fetch_one=AsyncMock(return_value=row(**(previous or run()))),
            fetch_all=AsyncMock(side_effect=[[], artifacts or []]), fetch_val=AsyncMock(return_value='对比两篇文章'))
        return RunHistory(database, verifier or AsyncMock()), database

    async def test_verified_results_are_available_but_not_automatically_executed(self):
        service, database = self.service()
        summary, reusable = await service.previous(11, 7, 'current')
        self.assertEqual(summary['node'], 'main_agent')
        self.assertEqual(summary['original_request'], '对比两篇文章')
        self.assertEqual(list(reusable), ['previous_11111111_search_1'])
        self.assertEqual(next(iter(reusable.values()))['result'], '完整结果')
        self.assertEqual(database.fetch_one.await_args.args[1]['uid'], 7)

    async def test_partial_delegate_completion_loads_durable_artifact(self):
        service, _ = self.service(previous=run(result_json='{}'), artifacts=[row(task_id='a', result_json=json.dumps(result(task_id='a')))])
        summary, reusable = await service.previous(11, 7, 'current')
        self.assertIn('previous_11111111_a', reusable)
        self.assertEqual(summary['tasks']['a'], 'succeeded')

    async def test_abrupt_exit_uses_last_started_node_even_without_failure_snapshot(self):
        service, database = self.service(previous=run(status='expired'))
        database.fetch_all.side_effect = [[row(node='round_2.main_delegate', status='started')], []]
        summary, _ = await service.previous(11, 7, 'current')
        self.assertEqual(summary['node'], 'main_delegate')

    async def test_stale_sources_are_excluded_and_must_be_retrieved_again(self):
        verifier = AsyncMock(side_effect=ValueError('source changed'))
        service, _ = self.service(verifier=verifier)
        summary, reusable = await service.previous(11, 7, 'current')
        self.assertEqual(reusable, {})
        self.assertEqual(summary['unavailable_tasks'], ['search_1'])

    async def test_repeated_continuation_preserves_identity_and_original_web_age(self):
        tid = 'previous_11111111_search_1'
        old = result(task_id=tid, previous_run_id=RID, source_run_updated_at='2000-01-01T00:00:00Z')
        snapshot = progress_snapshot({'task_results': {tid: old}}, 'main_agent', 'failed')
        service, _ = self.service(previous=run(result_json=json.dumps({'progress': snapshot})))
        _, reusable = await service.previous(11, 7, 'current')
        self.assertEqual(list(reusable), [tid])
        self.assertEqual(reusable[tid]['source_run_updated_at'], '2000-01-01T00:00:00Z')
        old['citations'] = [{'url': 'https://example.com', 'id': 'web:1'}]
        snapshot = progress_snapshot({'task_results': {tid: old}}, 'main_agent', 'failed')
        service, _ = self.service(previous=run(result_json=json.dumps({'progress': snapshot})))
        summary, reusable = await service.previous(11, 7, 'current')
        self.assertEqual(reusable, {})
        self.assertEqual(summary['unavailable_tasks'], [tid])

    async def test_saved_side_effect_returns_identifier_without_reusable_work(self):
        service, database = self.service(previous=run(status='succeeded', draft_article_id=42))
        summary, reusable = await service.previous(11, 7, 'current')
        self.assertEqual(summary['saved_draft_id'], '42')
        self.assertEqual(reusable, {})
        self.assertEqual(database.fetch_all.await_count, 1)

    async def test_successful_ordinary_turn_does_not_resurrect_an_older_failure(self):
        service, database = self.service(previous=run(status='succeeded'))
        self.assertEqual(await service.previous(11, 7, 'current'), ({}, {}))
        database.fetch_all.assert_not_awaited()


class MainContinuationTests(unittest.IsolatedAsyncioTestCase):
    def test_inherited_artifacts_do_not_consume_new_action_budget(self):
        self.assertEqual(main.execution_task_count({'old': result(previous_run_id=RID),
            'page': result(source_context=True), 'new': result()}), 1)

    async def decide(self, selected):
        state = create_initial_state(7, '继续', [])
        tid = 'previous_11111111_search_1'
        state['previous_run'] = {'status': 'failed', 'reusable_results': {tid: result(task_id=tid, previous_run_id=RID)}}
        controller = SimpleNamespace(ainvoke=AsyncMock(return_value=main.MainDecision(action='answer', reply='整理完成',
            reuse_previous_results=selected, answer_dependencies=selected)))
        model = SimpleNamespace(with_structured_output=Mock(return_value=controller))
        with patch.object(main, 'get_llm', return_value=model), patch.object(main, 'assert_run', AsyncMock()), \
             patch.object(main, 'publish_route', AsyncMock()):
            return await main.decide_main_action(state)

    async def test_continue_explicitly_selects_a_verified_artifact_in_one_main_call(self):
        output = await self.decide(['previous_11111111_search_1'])
        self.assertEqual(output['final_reply'], '整理完成')
        self.assertIn('previous_11111111_search_1', output['task_results'])

    async def test_unrelated_question_does_not_import_old_results(self):
        output = await self.decide([])
        self.assertNotIn('task_results', output)

    async def test_invented_reuse_identifier_is_rejected(self):
        output = await self.decide(['invented'])
        self.assertIn('未通过校验', output['final_reply'])


class PreparationTests(unittest.IsolatedAsyncioTestCase):
    def service(self):
        conv = SimpleNamespace(resolve_origin=AsyncMock(return_value=None),
            get_context_for_llm=AsyncMock(return_value=[]), add_message=AsyncMock(return_value=123))
        repo = repository()
        repo.record_input = AsyncMock()
        history = SimpleNamespace(previous=AsyncMock(return_value=({'status': 'failed'}, {'old': result()})))
        service = RunService(conv, SimpleNamespace(load_context=AsyncMock(return_value={})), repo, history=history)
        request = SimpleNamespace(conversation_id=11, request_id='request', user_id=7,
            origin_article_id=None, message='继续', image_paths=[])
        return service, request

    async def test_preparation_supplies_candidates_without_auto_importing_them(self):
        service, request = self.service()
        with patch.object(main.settings, 'AGENT_MAIN_LOOP_MODE', 'structured'):
            _, _, state = await service.prepare_chat(request, None)
        service.repository.record_input.assert_awaited_once_with(RID, 'executor', 123)
        self.assertIn('old', state['previous_run']['reusable_results'])
        self.assertFalse(state['task_results'])

    async def test_image_validation_failure_still_records_question_anchor(self):
        service, request = self.service()
        def fail(*args):
            service.repository.record_input.assert_awaited_once_with(RID, 'executor', 123)
            raise TimeoutError('image unavailable')
        with patch('app.services.run_service.validate_current_images', fail), self.assertRaises(TimeoutError):
            await service.prepare_chat(request, None)
        service.repository.fail.assert_awaited_once_with(RID, 'executor')
        service.history.previous.assert_not_awaited()


if __name__ == '__main__':
    unittest.main()
