import json
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from app.graph import native_main_agent as native
from app.services.public_sources import PublicSources, backfill_public_sources, source_entry
from app.services.run_service import RunService
from fakes import RUN_ID, repository
from test_native_tool_loop import experiment, pending, tool


OLD_RUN = '00000000-0000-4000-8000-000000000001'
LATER_RUN = '00000000-0000-4000-8000-000000000002'
STAMP = datetime(2026, 12, 1, 12, 0)


def row(**data):
    return SimpleNamespace(_mapping=data)


def public_result(**extra):
    return {'task_id': 'read', 'status': 'succeeded', 'kind': 'search', 'actor': 'main',
            'retrieval_target': 'knowledge', 'result': '# 第三节\n原文里的参数为 42。', 'citations': [], **extra}


def stored_directory(source):
    entry = source_entry('read', source, STAMP)
    return entry, row(source_key=entry['key'], run_id=OLD_RUN, task_id='read', observed_at=STAMP, directory_json=entry['directory'])


class PublicSourceTests(IsolatedAsyncioTestCase):
    def test_public_index_deduplicates_source_coverage_and_keeps_original_time(self):
        citation = {'id': 'native_1:1', 'articleId': '13', 'sourceHash': 'hash', 'chunkIndex': 2}
        original = public_result(citations=[citation])
        same_source = public_result(result='刷新后的公开摘要', citations=[citation | {'id': 'native_2:1'}])
        original_entry = source_entry('read', original, STAMP)
        refreshed = source_entry('refresh', same_source, STAMP + timedelta(minutes=10))
        self.assertEqual(original_entry['key'], refreshed['key'])
        self.assertNotEqual(original_entry['version'], refreshed['version'])
        different_chunk = public_result(citations=[citation | {'chunkIndex': 3}])
        self.assertNotEqual(original_entry['key'], source_entry('other', different_chunk, STAMP)['key'])
        web = public_result(tool_name='read_webpage', citations=[{'id': 'web:1', 'url': 'https://example.org/'}])
        self.assertEqual(STAMP + timedelta(days=1), source_entry('web', web, STAMP)['expires_at'])
        imported = web | {'previous_run_id': OLD_RUN, 'source_run_updated_at': STAMP.isoformat() + 'Z'}
        self.assertIsNone(source_entry('web', imported, STAMP + timedelta(days=2)))
        legacy = source_entry('web', imported, STAMP + timedelta(days=2), backfill=True)
        self.assertEqual(STAMP, legacy['observed_at'])
        self.assertEqual(STAMP + timedelta(days=1), legacy['expires_at'])
        for excluded in (original | {'private_context': True}, original | {'retrieval_target': 'editor'},
                         original | {'tool_name': 'read_task_result'}, original | {'source_context': True}):
            self.assertIsNone(source_entry('excluded', excluded, STAMP))

    async def test_directory_uses_index_time_with_owner_scope_and_without_bodies(self):
        entry, stored = stored_directory(public_result())
        db = SimpleNamespace(fetch_all=AsyncMock(return_value=[stored]))
        service = PublicSources(db)
        directory = await service.directory(11, 7, RUN_ID)
        sql, params = db.fetch_all.await_args.args
        self.assertNotIn('result_json', sql)
        self.assertNotIn('JOIN agent_run', sql)
        self.assertIn('c.user_id=:uid AND c.status=1', sql)
        self.assertIn('ORDER BY s.observed_at DESC,s.source_key ASC LIMIT :limit', sql)
        self.assertEqual({'cid': 11, 'uid': 7, 'rid': RUN_ID, 'limit': 8}, params)
        ref = next(iter(directory.values()))
        self.assertEqual('read', ref['original_task_id'])
        self.assertEqual('', ref['result'])
        self.assertEqual('第三节', ref['sections'][0]['title'])
        self.assertEqual(entry['version'], ref['source_version'])
        self.assertNotIn('参数为 42', json.dumps(directory, ensure_ascii=False))

    async def test_old_index_is_read_lazily_with_original_source_and_checked_slice(self):
        source = public_result()
        entry, stored = stored_directory(source)
        body = row(source_key=entry['key'], run_id=OLD_RUN, source_version=entry['version'], result_json=entry['result'])
        db = SimpleNamespace(fetch_all=AsyncMock(side_effect=[[stored], [body]]))
        old_run_sources = PublicSources(db)
        llm_history = SimpleNamespace(previous=AsyncMock(return_value=({'run_id': LATER_RUN}, {})),
                                      public_directory=old_run_sources.directory)
        conv = SimpleNamespace(resolve_origin=AsyncMock(return_value=None),
                               get_context_for_llm=AsyncMock(return_value=[]), add_message=AsyncMock())
        request = SimpleNamespace(conversation_id=11, request_id='request', user_id=7,
                                  origin_article_id=None, message='最早那篇第三节的原文是什么？', image_paths=[])
        service = RunService(conv, SimpleNamespace(load_context=AsyncMock(return_value={})), repository(), history=llm_history)
        with patch.object(native.settings, 'AGENT_MAIN_LOOP_MODE', 'native_stream'):
            _, _, state = await service.prepare_chat(request, None)
        llm_history.previous.assert_awaited_once_with(11, 7, RUN_ID, summary_only=True)
        self.assertEqual(LATER_RUN, state['previous_run']['run_id'])
        tid = next(iter(state['public_source_index']))
        messages = native.render_request(state, answering=False)([]).messages
        context = next(message.content for message in messages if message.name == 'easyjob_runtime')
        self.assertNotIn('参数为 42', context)
        self.assertIn('第三节', context)
        self.assertEqual(1, db.fetch_all.await_count)
        tool_state = pending(experiment() | {
            'conversation_id': 11, 'user_id': 7, 'public_source_index': state['public_source_index']},
            [tool('read_task_result', 'older', {'source_task_id': tid, 'section_id': 'h_0'})])
        with patch.object(native, 'public_sources', old_run_sources):
            update = await native.native_execute_tools(tool_state)
        loaded, selected = update['task_results'][tid], update['task_results']['native_1_0']
        self.assertEqual(OLD_RUN, loaded['previous_run_id'])
        self.assertEqual(tid, selected['result_reads'][0]['source_task_id'])
        self.assertIn('参数为 42', selected['result'])
        sql, params = db.fetch_all.await_args.args
        self.assertIn('s.source_key IN (:key0)', sql)
        self.assertEqual({'cid': 11, 'uid': 7, 'key0': entry['key']}, params)

    async def test_version_mismatch_cannot_load_a_replaced_source(self):
        entry, stored = stored_directory(public_result())
        body = row(source_key=entry['key'], run_id=LATER_RUN, source_version='different', result_json='{}')
        db = SimpleNamespace(fetch_all=AsyncMock(side_effect=[[stored], [body]]))
        service = PublicSources(db)
        refs = await service.directory(11, 7, RUN_ID)
        tid = next(iter(refs))
        state = pending(experiment() | {'conversation_id': 11, 'user_id': 7, 'public_source_index': refs},
                        [tool('read_task_result', 'stale', {'source_task_id': tid})])
        with patch.object(native, 'public_sources', service), patch.object(native, 'execute_tool_node') as execute:
            output = await native.native_execute_tools(state)
        execute.assert_not_called()
        self.assertIn('已更新或过期', output['task_results']['native_1_0']['result'])

    async def test_backfill_keeps_original_run_time_and_excludes_private_artifacts(self):
        run = row(run_id=OLD_RUN, conversation_id=11, user_id=7, observed_at=STAMP,
                  results=json.dumps({'read': public_result()}))
        secret = row(run_id=OLD_RUN, task_id='private', result_json=json.dumps(public_result(private_context=True)))
        db = SimpleNamespace(fetch_all=AsyncMock(side_effect=[[run], [secret], []]), execute_many=AsyncMock())
        await backfill_public_sources(db)
        statement, entries = db.execute_many.await_args.args
        self.assertEqual(1, len(entries))
        self.assertEqual((OLD_RUN, STAMP), (entries[0]['rid'], entries[0]['observed_at']))
        self.assertIn('run_id=VALUES(run_id) AND task_id=VALUES(task_id)', statement)
        self.assertEqual({'after': OLD_RUN}, db.fetch_all.await_args.args[1])

    async def test_new_captures_only_write_under_the_live_executor(self):
        @asynccontextmanager
        async def transaction():
            yield

        db = SimpleNamespace(transaction=transaction,
            fetch_one=AsyncMock(side_effect=[None, row(conversation_id=11, user_id=7)]),
            execute_many=AsyncMock())
        service = PublicSources(db)
        fresh = public_result()
        results = {'fresh': fresh, 'alias': fresh | {'tool_name': 'read_task_result'}}
        await service.record(RUN_ID, 'expired', results)
        db.execute_many.assert_not_awaited()
        await service.record(RUN_ID, 'current', results)
        sql, params = db.fetch_one.await_args.args
        self.assertIn('executor_lease_until>UTC_TIMESTAMP(6) FOR UPDATE', sql)
        self.assertEqual({'rid': RUN_ID, 'token': 'current'}, params)
        _, entries = db.execute_many.await_args.args
        self.assertEqual([(11, 7, 'fresh')], [(entry['cid'], entry['uid'], entry['tid']) for entry in entries])
