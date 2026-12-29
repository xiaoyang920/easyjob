import json
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from langchain_core.messages import AIMessageChunk, ToolMessage

from app.config import settings
from app.graph import native_main_agent as native, native_responses, staged_runtime
from app.graph.tool_router import build_tool_view, pilot_features, resolve_read
from app.graph.tool_selection import EXECUTE_TOOL, SEARCH_TOOLS, search_receipt
from app.security.delegation import current_identity
from app.services.answer_stream import DirectAnswerStream
from app.services.editor_tools import EditorPatchArgs, build_editor_edits
from test_editor_tools import snapshot
from test_native_tool_loop import StreamingModel, pending, runtime_payload, streamed_graph, tool
from test_native_workflows import response, workflow_state


class PilotTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.multiple(settings, TOOL_PILOT_USERS={'7'}, RESULT_READ_MODE='batch',
            TOOL_NAMESPACES_ENABLED=True, EDITOR_PATCH_ENABLED=True, DYNAMIC_TOOLS_ENABLED=True,
            AGENT_WEB_SEARCH_ENABLED=True, PRIVATE_TOOLS_ENABLED=True, COINS_ENABLED=True))
        self.addCleanup(current_identity.reset, current_identity.set({'user_id': 7, 'sid': 'a' * 64, 'version': 1}))
        self.state = workflow_state('改标题和摘要', native_tool_features=pilot_features(7), editor_context=snapshot())

    def test_run_pins_protocol_but_never_permissions(self):
        self.assertEqual([], pilot_features(8))
        self.assertEqual([], pilot_features(True))
        with patch.object(settings, 'TOOL_PILOT_USERS', set()):
            self.assertEqual([], pilot_features(7))
            for responses in (True, False):
                with patch.object(native_responses, 'supported', return_value=responses):
                    allowed = native.tool_schemas(self.state)
                    view = build_tool_view(self.state, allowed)
                    self.assertEqual(view.responses, responses)
                    self.assertNotIn('read_task_result', view.direct | view.deferred.keys())
                    self.assertTrue({'read_task_results', 'search_knowledge', 'read_editor'} <= view.direct)
                    self.assertIn('get_my_coins', view.deferred)
                    self.assertEqual(view.schemas, build_tool_view(self.state | {
                        'native_discovered_tools': ['get_my_coins'], 'editor_edits': [{'target': 'title'}]
                    }, allowed).schemas)
                    legacy = self.state.copy()
                    del legacy['native_tool_features']
                    self.assertIn('read_task_result', build_tool_view(legacy, native.tool_schemas(legacy)).direct)
        with patch.object(settings, 'DYNAMIC_TOOLS_ENABLED', False):
            view = build_tool_view(self.state, native.tool_schemas(self.state))
            self.assertNotIn('read_task_result', view.direct)
            self.assertIn('get_my_coins', view.direct)

    def test_namespaces_only_filter_current_grants(self):
        state = self.state | {'native_discovered_tools': ['get_my_coins']}
        allowed = native.tool_schemas(state)
        receipt = search_receipt({'query': 'account'}, allowed, namespaces=True)
        self.assertIn('get_my_coins', {s['name'] for s in receipt['tools']})
        self.assertNotIn('get_article_detail', {s['name'] for s in receipt['tools']})
        call = tool(EXECUTE_TOOL, 'x', {'name': 'get_my_coins', 'arguments_json': '{}'})
        self.assertEqual('get_my_coins', resolve_read(state, call)['name'])
        with self.assertRaises(PermissionError):
            resolve_read(self.state, call)
        with patch.object(settings, 'COINS_ENABLED', False), patch.object(native_responses, 'supported', return_value=True):
            allowed = native.tool_schemas(state)
            self.assertNotIn('get_my_coins', json.dumps(search_receipt({'query': 'account'}, allowed, namespaces=True)))
            msg = ToolMessage(content=json.dumps(receipt), name=SEARCH_TOOLS, tool_call_id='s')
            replay, visible = build_tool_view(state, allowed).bind_history(state, [msg])
            self.assertNotIn('get_my_coins', visible)
            self.assertNotIn('get_my_coins', str(replay))
            with self.assertRaises(PermissionError):
                resolve_read(state, call)

    async def test_guessed_old_reader_rejects_entire_mixed_batch(self):
        hidden = tool('read_task_result', 'x', {'source_task_id': 'old'})
        with self.assertRaises(PermissionError):
            resolve_read(self.state, hidden)
        model = StreamingModel(responses=[[AIMessageChunk(content='', tool_calls=[
            hidden, tool('read_editor', 'y', {'part': 'document'})])]])
        with patch.object(native, 'native_model', return_value=model):
            result = await native.native_main_node(self.state)
        self.assertEqual('native_retry', result['main_action'])
        self.assertNotIn('native_pending_calls', result)
        self.assertIn('read_task_results', result['native_messages'][-1]['data']['content'])

    def editor_state(self):
        source = dict(status='succeeded', retrieval_target='editor',
                      editor_snapshot_id=self.state['editor_context']['snapshot_id'])
        return self.state | {'task_results': {'sel': dict(source, editor_part='selection'),
                                              'doc': dict(source, editor_part='document')}}

    async def test_native_graph_delivers_two_independent_proposals_from_one_read(self):
        ops = [dict(source_task_id='native_1_0', target='title', operation='replace_text',
                    anchor='原来的', replacement='新的'),
               dict(source_task_id='native_1_0', target='summary', replacement='新的摘要')]
        model = StreamingModel(responses=[response('read_editor', 'r', {'part': 'document'}),
            response('propose_editor_edits', 'p', {'edits': ops}),
            [AIMessageChunk(content='请逐项确认修改建议。')]])
        with patch.object(native, 'native_model', return_value=model), \
                patch('app.services.grounding.review_text', AsyncMock(return_value=[])):
            _, result = await streamed_graph(self.state, DirectAnswerStream())
        self.assertEqual(['新的标题', '新的摘要'], [edit['after'] for edit in result['editor_edits']])
        self.assertEqual('原来的标题', result['editor_context']['title'])
        self.assertFalse(result.get('draft_article_id'))
        self.assertEqual(3, len(model.requests))

    async def test_multi_target_patch_waits_for_confirmation_and_reviews_every_target(self):
        state = self.editor_state()
        ops = [dict(target='title', source_task_id='doc', replacement='新标题'),
               dict(target='summary', source_task_id='doc', replacement='摘要'),
               dict(target='selection', source_task_id='sel', operation='replace_text', anchor='正', replacement='新正'),
               dict(target='selection', source_task_id='sel', operation='insert_after', anchor='文', replacement='。')]
        call = tool(native.PROPOSE_EDITOR_EDITS, 'p', {'edits': ops})
        with patch.object(native, 'activity', AsyncMock()):
            result = await native.native_execute_tools(pending(state, [call]))
        edits = result['editor_edits']
        self.assertEqual(['新标题', '摘要', '新正文。'], [edit['after'] for edit in edits])
        self.assertEqual('正文', state['editor_context']['selection'])
        state = self.state | {'editor_edits': edits, 'final_reply': '请确认修改。'}
        payload = runtime_payload(native.render_request(state, answering=True)([]).messages)
        self.assertEqual({'status': 'awaiting_user', 'targets': ['title', 'summary', 'selection']},
                         payload['editor_proposal'])
        reviews = [(text, {'status': 'not_required'}) for text in ('新标题', '摘要')]
        reviews.append(('新正文。', {'status': 'unverified'}))
        with patch('app.services.grounding.verify_delivery', AsyncMock(side_effect=reviews)) as verify:
            checked = await staged_runtime.final_gate(state)
        self.assertEqual(['新标题', '摘要', '新正文。'], [c.args[1] for c in verify.await_args_list])
        self.assertEqual([], checked['editor_edits'])

    def test_invalid_patches_fail_before_delivery(self):
        state = self.editor_state()
        op = dict(target='selection', source_task_id='sel', operation='insert_after', anchor='正文', replacement='!')
        body = dict(target='body', source_task_id='doc', replacement='完整正文')
        for items in ([op, dict(op, anchor='文')], [op, body], [dict(op, anchor='无')],
                      [dict(op, source_task_id='doc')], [dict(body, operation='replace_text', anchor='原来')],
                      [dict(op, operation='replace')], [op] * 9):
            with self.subTest(items=items), self.assertRaises(ValueError):
                build_editor_edits(state, EditorPatchArgs(edits=items).edits, ['doc', 'sel'])
        state['editor_context']['selection'] = '正文正文'
        with self.assertRaisesRegex(ValueError, '不唯一'):
            build_editor_edits(state, EditorPatchArgs(edits=[op]).edits, ['sel'])
        state['task_results']['sel']['editor_snapshot_id'] = 'stale'
        with self.assertRaisesRegex(ValueError, '快照'):
            build_editor_edits(state, EditorPatchArgs(edits=[op]).edits, ['sel'])

    def test_collaboration_and_legacy_keep_single_target_contract(self):
        def limit(state):
            schema = next(s for s in native.tool_schemas(state) if s['name'] == native.PROPOSE_EDITOR_EDITS)
            return schema['parameters']['properties']['edits']['maxItems']
        self.assertEqual(8, limit(self.state))
        self.assertEqual(1, limit(self.state | {'native_tool_features': []}))
        self.assertEqual(1, limit(self.state | {'editor_context': {'collaboration': {'version': 3}}}))
