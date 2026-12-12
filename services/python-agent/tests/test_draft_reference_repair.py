import json
import unittest
from unittest.mock import AsyncMock, patch

from app.graph import staged_runtime
from app.graph.nodes import writing_worker
from app.graph.staged_plan import ExecutionTask
from app.graph.state_factory import create_initial_state
from app.graph.writing_graph import build_writing_graph
from app.models.draft import DraftOutput
from app.services.grounding import DraftVerificationError


def writing_context(read_round):
    state = create_initial_state(7, '写成草稿', [])
    results = {}
    for i, text in enumerate(['纸船在河边。', '女孩写了一封信。', '她把信交给妈妈。']):
        cid = f'native_1_0:{i+1}'
        results[f'native_{read_round}_{i}'] = {
            'status': 'succeeded', 'actor': 'main', 'kind': 'tool', 'result': text,
            'citations': [{'id': cid, 'articleId': str(42+i), 'excerpt': text}]}
    state['task_results'] = results
    task = ExecutionTask(task_id='draft_4', actor='main', kind='writing',
                         instruction='根据三段原文写一篇简短草稿，逐句标注出处。',
                         depends_on=list(results), requires_evidence=True)
    return staged_runtime.task_context(state, task)


class DraftReferenceRepairTests(unittest.IsolatedAsyncioTestCase):
    async def test_readback_uses_original_markers_through_confirmation(self):
        for number in (2, 3):
            context = writing_context(number)
            deps = json.loads(context['dependency_context'])
            for i, dep in enumerate(deps.values()):
                self.assertEqual([f'[native_1_0:{i+1}]'], dep['citation_markers'])
            bad = DraftOutput(title='纸船', summary='书信', content=f'女孩写了一封信。[native_{number}_1:1]')
            good = bad.model_copy(update={'content': '女孩写了一封信。[native_1_0:2]'})
            with patch.object(writing_worker, 'generate_draft', AsyncMock(side_effect=[bad, good])) as writer, \
                    patch('app.services.evidence_verifier.verify_public_evidence', AsyncMock()), \
                    patch('app.services.grounding.verify_delivery', AsyncMock(return_value=(good.model_dump_json(), {}))) as audit, \
                    patch.object(writing_worker, 'save_approved_draft', AsyncMock()) as save:
                result = await build_writing_graph(staged=True).ainvoke(context)
                self.assertEqual('confirm_save_draft', result['__interrupt__'][0].value['action'])
                self.assertIn(f'[native_{number}_1:1]', writer.await_args.args[0])
                self.assertIn('[native_1_0:2]', writer.await_args.args[0])
                self.assertEqual(good.model_dump_json(), audit.await_args.args[1])
                save.assert_not_awaited()

    async def test_unknown_citation_stays_blocked_after_one_retry(self):
        bad = DraftOutput(title='纸船', summary='书信', content='不应泄露的正文[native_9_0:7]')
        with patch.object(writing_worker, 'generate_draft', AsyncMock(return_value=bad)) as writer, \
                patch.object(writing_worker, 'save_approved_draft', AsyncMock()) as save:
            with self.assertRaises(DraftVerificationError) as caught:
                await build_writing_graph(staged=True).ainvoke(writing_context(2))
            self.assertIn('[native_9_0:7]', str(caught.exception))
            self.assertNotIn('不应泄露', str(caught.exception))
            self.assertEqual(2, writer.await_count)
            save.assert_not_awaited()
