"""Replay browser receipts without visiting external sites or accessing a user profile."""
import json
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from langchain_core.messages import AIMessage

from app.graph import native_browser
from app.services import browser_control as control
from app.services.browser_progress import BrowserProgress


def snapshot(text, step, path='/catalog'):
    return dict(id=f's{step}', documentId=f'd{step}', tabId=1 + step % 3, path=path,
                origin='https://catalog.example', title='目录', text=f'{text} 12:00:{step:02}',
                scroll={'top': step * 100}, links=[dict(id=f'l{step}', path='/detail', label='详情')])


class BrowserProgressTests(IsolatedAsyncioTestCase):
    async def test_mixed_cycle_summarizes_earlier_evidence_without_dispatching_again(self):
        link = control.Link({}, 1, multi_tab=True)
        state = {'user_message': '概括目录', 'native_browser_task': {'step': 9, 'goal': '概括目录'},
                 'task_results': {}}
        # Same screens are revisited via new documents, new tabs, clock changes and scrolling.
        screens = [('observe', '原始目录', '/'), ('click', '详情', '/detail'), ('click', '目录', '/catalog'),
                   ('scroll', '第二屏', '/catalog'), ('scroll', '目录', '/catalog'),
                   ('click', '详情', '/detail'), ('click', '目录', '/catalog'), ('scroll', '第二屏', '/catalog')]
        send = AsyncMock(side_effect=[control.Result(type='result', actionId=str(i), status='ok',
                                                    snapshot=snapshot(text, i, path))
                                      for i, (_, text, path) in enumerate(screens)])
        model = Mock(ainvoke=AsyncMock(return_value=AIMessage(content='已看到目录和详情。')))
        with patch.object(control.browser, 'for_run', return_value=link), patch.object(control, 'send_action', send), \
                patch('app.graph.staged_runtime.assert_run', new_callable=AsyncMock), \
                patch.object(native_browser, 'get_llm', return_value=model):
            for i, (kind, text, path) in enumerate(screens):
                args = {'dy': -400 if i == 4 else 400} if kind == 'scroll' else {}
                if kind == 'click':
                    args = {'snapshotId': f's{i-1}', 'elementId': f'l{i-1}'}
                task = {'task_id': str(i), 'tool_name': 'browser_' + kind, 'tool_args': args}
                receipt = await control.browser_tool({**state, 'current_task': task})
                self.assertNotIn('原始目录', json.dumps(receipt, ensure_ascii=False))
                state['task_results'][str(i)] = dict(receipt, tool_name=task['tool_name'])
                self.assertEqual(link.progress.stalled, i == len(screens) - 1)
            self.assertNotIn('0', link.results)
            self.assertEqual('browsing_stalled', receipt['browser_outcome'])
            self.assertEqual('browsing_stalled', (await control.browser_tool({**state, 'current_task': task}))['browser_outcome'])
            result = await native_browser.native_browser_node(state)
        self.assertEqual(send.await_count, len(screens))
        self.assertEqual('native_answer', result['main_action'])
        model.bind_tools.assert_not_called()
        context = json.loads(model.ainvoke.await_args.args[0][1].content)['browser_context']
        self.assertIn('原始目录', context['prior_excerpts'][0]['text'])
        self.assertNotIn('原始目录', json.dumps(result, ensure_ascii=False))

    def test_pagination_and_streaming_progress_survive_revisits(self):
        progress = BrowserProgress()
        for i in range(20):
            page = snapshot(f'第{i}页', i)
            progress.record(page, 'scroll', 'scroll')
            self.assertEqual(0, progress.revisits)
            for _ in range(3):
                progress.record(page, 'scroll', 'scroll')
            self.assertFalse(progress.stalled)
        progress.record(snapshot('正在生成新回复', 21), 'wait', 'wait_changed')
        self.assertEqual(0, progress.revisits)
        for i in range(22, 29):
            page = snapshot('正在生成新回复', i)
            page['buttons'] = [{'label': str(i)}]
            progress.record(page, 'click', 'click')
        self.assertEqual(0, progress.revisits)

    def test_observations_are_isolated_across_origins_edits_and_runs(self):
        link = control.Link({}, 1)
        page = snapshot('早前内容', 1)
        link.progress.record(page, 'observe', 'observe')
        other = dict(snapshot('其他内容', 2), origin='https://other.example')
        self.assertEqual([], link.progress.excerpts(other, []))
        link.progress.record(snapshot('新状态', 3), 'fill', 'filled')
        self.assertNotIn('早前内容', str(link.progress.samples))
        link.clear_observations()
        self.assertFalse(link.progress.samples)
        self.assertFalse(link.progress.screens)

    def test_timetable_changes_are_not_clock_ticks(self):
        progress = BrowserProgress()
        for i in range(8):
            page = snapshot('时间表', i)
            for line in (f'下一班 10:{i:02}', f'10:00:00 - 10:30:{i:02}', f'12:00:{i:02}'):
                progress.record(dict(page, text=line), 'scroll', 'scroll')
                self.assertEqual(0, progress.revisits)

    def test_refreshing_stale_links_cannot_restart_a_cycle(self):
        progress = BrowserProgress()
        progress.record(snapshot('目录', 0), 'observe', 'observe')
        for i in range(4):
            progress.record(snapshot('目录', i + 1), 'click', 'page_refreshed')
            progress.record(snapshot('目录', i + 2), 'observe', 'page_unchanged')
        self.assertTrue(progress.stalled)

    async def test_unknown_switch_without_tab_list_not_offered_or_dispatched(self):
        link = control.Link({}, 1, multi_tab=True)
        self.assertNotIn('browser_switch', [s['name'] for s in native_browser.available_tools(link)])
        with patch.object(control.browser, 'for_run', return_value=link), patch.object(control, 'send_action', new_callable=AsyncMock) as send, \
                patch('app.graph.staged_runtime.assert_run', new_callable=AsyncMock):
            result = await control.browser_tool({'current_task': {'tool_name': 'browser_switch', 'tool_args': {'tabId': 42}}})
        send.assert_not_awaited()
        self.assertEqual('target_unavailable', result['browser_outcome'])

    async def test_exhaustion_does_not_pass_tool_markup_as_a_browser_answer(self):
        link = control.Link({}, 1, snapshot=snapshot('已有页面', 0))
        model = Mock(ainvoke=AsyncMock(return_value=AIMessage(content='<｜DSML｜tool_calls>')))
        state = {'user_message': '看页面', 'native_browser_task': {'step': native_browser.settings.BROWSER_MAX_STEPS,
                                                                 'goal': '看页面'}}
        with patch.object(control.browser, 'for_run', return_value=link), patch.object(native_browser, 'get_llm', return_value=model):
            result = await native_browser.native_browser_node(state)
        self.assertEqual('incomplete', result['native_browser_summary']['status'])
        self.assertNotIn('DSML', str(result))
        self.assertIn('已读取 https://catalog.example', result['native_browser_summary']['text'])
