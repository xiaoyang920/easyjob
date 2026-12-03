import os
os.environ['DEEPSEEK_API_KEY']='offline-test'
os.environ['AGENT_SERVICE_KEY']='offline-service-key-32-bytes-long!!'
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from app import main
from app.services.run_repository import RunRepository

class OverviewTests(unittest.IsolatedAsyncioTestCase):
    async def test_query_is_owner_scoped_latest_only_and_excludes_draft_payload(self):
        db=SimpleNamespace(fetch_all=AsyncMock(return_value=[]))
        await RunRepository(db).overview(7)
        query,params=db.fetch_all.call_args.args
        self.assertEqual(params,{'uid':7})
        for part in ['r.user_id=:uid','c.user_id=:uid','c.status=1','NOT EXISTS','LIMIT 100']:self.assertIn(part,query)
        self.assertNotIn('result_json',query)
        self.assertIn('AS expiry_due', query)
        self.assertIn('r.deadline<=UTC_TIMESTAMP(6)', query)
        self.assertIn("r.status='running' AND r.executor_lease_until<=UTC_TIMESTAMP(6)", query)
        self.assertIn('c.is_writing,c.origin_article_id', query)

    async def test_overview_reconciles_leases_but_only_returns_navigation_metadata(self):
        row={'run_id':'one','conversation_id':12,'user_id':7,'title':'缓存一致性','status':'running',
             'updated_at':datetime(2026,10,5),'execution_token':'secret','result_json':'private body',
             'draft_article_id':None,'expiry_due':True}
        repo=SimpleNamespace(overview=AsyncMock(return_value=[row]),expire_existing=AsyncMock(),get=AsyncMock(return_value={**row,'status':'expired'}))
        service=SimpleNamespace(reconcile_saved=AsyncMock(return_value=row))
        with patch.object(main,'run_repository',repo),patch.object(main,'run_service',service):
            result=await main.run_overview(SimpleNamespace(user_id=7))
        self.assertEqual(result['items'][0]['status'],'expired')
        self.assertEqual(set(result['items'][0]),{'runId','conversationId','title','status','scope','generation','updatedAt'})
        self.assertEqual(result['items'][0]['scope'], 'general')
        repo.expire_existing.assert_awaited_once_with(12,7,'one')

    async def test_overview_uses_one_read_for_healthy_runs_and_pauses(self):
        rows = [
            dict(run_id=str(index), conversation_id=index, user_id=7, title='对话', status=status,
                 updated_at=datetime(2026, 10, 5), draft_article_id=None, expiry_due=due)
            for index, (status, due) in enumerate([
                ('running', False), ('running', None), ('awaiting_approval', False),
                ('awaiting_browser_resume', False), ('succeeded', True),
            ], 1)
        ]
        repo = SimpleNamespace(overview=AsyncMock(return_value=rows), expire_existing=AsyncMock(), get=AsyncMock())
        service = SimpleNamespace(reconcile_saved=AsyncMock())
        with patch.object(main, 'run_repository', repo), patch.object(main, 'run_service', service):
            result = await main.run_overview(SimpleNamespace(user_id=7))
        self.assertEqual([item['status'] for item in result['items']], [row['status'] for row in rows])
        repo.overview.assert_awaited_once_with(7)
        repo.expire_existing.assert_not_awaited()
        repo.get.assert_not_awaited()
        service.reconcile_saved.assert_not_awaited()

    async def test_overview_repairs_committed_draft_even_when_lease_looks_expired(self):
        row = dict(run_id='save', conversation_id=12, user_id=7, title='写作', status='running',
                   updated_at=datetime(2026, 10, 5), draft_article_id=42, expiry_due=True)
        repo = SimpleNamespace(overview=AsyncMock(return_value=[row]), expire_existing=AsyncMock(), get=AsyncMock())
        service = SimpleNamespace(reconcile_saved=AsyncMock(return_value={**row, 'status': 'succeeded'}))
        with patch.object(main, 'run_repository', repo), patch.object(main, 'run_service', service):
            result = await main.run_overview(SimpleNamespace(user_id=7))
        self.assertEqual(result['items'][0]['status'], 'succeeded')
        service.reconcile_saved.assert_awaited_once_with(row)
        repo.expire_existing.assert_not_awaited()
        repo.get.assert_not_awaited()

    async def test_overview_exposes_conversation_scope_without_private_article_content(self):
        rows = [dict(run_id=str(i), conversation_id=i, user_id=7, title='对话', status='succeeded', recovery_count=i,
                     updated_at=datetime(2026,10,5), **source) for i, source in enumerate([
                     {}, {'origin_article_id': 42}, {'is_writing': 1, 'origin_article_id': None}], 1)]
        with patch.object(main, 'run_repository', SimpleNamespace(overview=AsyncMock(return_value=rows))):
            result = await main.run_overview(SimpleNamespace(user_id=7))
        self.assertEqual([item['scope'] for item in result['items']], ['general', 'article', 'writing'])
        self.assertEqual([item['generation'] for item in result['items']], [1, 2, 3])
