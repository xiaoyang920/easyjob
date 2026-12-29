"""Regression for continued conversations backed by databases' MySQL row adapter."""
from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from databases.backends.common.records import Row as DatabaseRow
from sqlalchemy import create_engine, text

from app.config import settings
from app.services.public_sources import PublicSources
from app.services.run_service import RunService
from app.services.task_artifacts import TaskArtifacts
from app.tools.conversation_history import _messages
from fakes import repository
from test_public_sources import public_result, stored_directory


class HistoryDatabaseRows(IsolatedAsyncioTestCase):
    def setUp(self):
        engine = create_engine('sqlite://')
        self.addCleanup(engine.dispose)
        self.connection = self.enterContext(engine.connect())

    def row(self, **fields):
        result = self.connection.execute(text('SELECT ' + ', '.join(f':{k} AS {k}' for k in fields)), fields)
        values = tuple(result.first())
        meta = result._metadata
        row = DatabaseRow(meta, meta._processors, meta._keymap, values)
        self.assertFalse(hasattr(row, 'get'))
        return SimpleNamespace(_mapping=row)

    async def test_followup_loads_previous_sources_before_draft_workflow(self):
        _, stored = stored_directory(public_result())
        fields = dict(stored._mapping)
        record = self.row(**(fields | {'observed_at': fields['observed_at'].isoformat()}))
        sources = PublicSources(SimpleNamespace(fetch_all=AsyncMock(return_value=[record])))
        history = SimpleNamespace(previous=AsyncMock(return_value=({}, {})), public_directory=sources.directory)
        conversation = SimpleNamespace(resolve_origin=AsyncMock(return_value=None),
            get_context_for_llm=AsyncMock(return_value=[]), add_message=AsyncMock(return_value=123))
        service = RunService(conversation, SimpleNamespace(load_context=AsyncMock(return_value={})),
                             repository(), history=history)
        request = SimpleNamespace(conversation_id=11, request_id='new', user_id=7, origin_article_id=None,
                                  message='写一篇草稿', image_paths=[])
        with patch.object(settings, 'AGENT_MAIN_LOOP_MODE', 'native_stream'):
            _, _, state = await service.prepare_chat(request, None)
        self.assertIn('drafts', state['native_workflows'])
        self.assertEqual('read', next(iter(state['public_source_index'].values()))['original_task_id'])

    async def test_draft_source_reads_only_complete_reply_with_its_citations(self):
        from app.services.conversation import ConversationService
        fields = dict(message_id=17, content='# 标题\n\n正文。[a:1]\n', draft_article_id=None,
                      citations='[{"id":"a:1"}]', run_id='original', status='succeeded', delivery='{}')
        service = ConversationService()
        with patch('app.services.conversation.db.fetch_one', AsyncMock()) as fetch:
            fetch.return_value = self.row(**fields)
            source = await service.draft_source(11, 7)
            self.assertEqual({'cid': 11, 'uid': 7}, fetch.await_args.args[1])
            self.assertEqual(fields['content'], source['content'])
            self.assertEqual([{'id': 'a:1'}], source['citations'])
            for change in ({'delivery': '{"delivery_status":"incomplete"}'}, {'status': 'failed'},
                           {'content': ' '}, {'draft_article_id': 42},
                           {'delivery': '{"progress":{"decision_contract_audit":{"last_outcome":"stopped"}}}'}):
                fetch.return_value = self.row(**(fields | change))
                self.assertFalse(await service.draft_source(11, 7))

    def test_history_preview_keeps_optional_timestamp(self):
        fields = dict(message_id=12, role='user', content='写成草稿', total_chars=4)
        for stamp in (None, '2026-12-19 22:32:39'):
            row = self.row(**fields, create_time=stamp)
            item = _messages([row], 0).data['messages'][0]
            self.assertEqual(stamp, item.get('create_time'))
            self.assertEqual('写成草稿', item['content'])

    async def test_web_artifact_uses_stored_time_and_still_rejects_stale_results(self):
        task = {'task_id': 's', 'kind': 'search'}
        context = {'current_task': task, 'user_id': 7, 'run_id': 'a', 'task_id': 's'}
        result = dict(task, status='succeeded', actor='subagent', citations=[{'url': 'https://example.org'}])
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        for age in (0, 2):
            row = self.row(input_hash='hash', result_json=json.dumps(result),
                           updated_at=(now - timedelta(days=age)).isoformat())
            db = SimpleNamespace(fetch_one=AsyncMock(return_value=row))
            actual = await TaskArtifacts(db, AsyncMock()).load(context, 'hash')
            self.assertEqual(result if not age else None, actual)
