"""Local-only HTTP fixture. Use the real FastAPI routes, identity, SQL and streaming."""
import asyncio
import os
from pathlib import Path
import sys
from unittest.mock import AsyncMock, patch

import uvicorn
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessageChunk
from langchain_core.outputs import ChatGenerationChunk
from langgraph.checkpoint.memory import InMemorySaver


class ProposalModel(FakeListChatModel):
    def bind_tools(self, tools, **kwargs):
        return self.bind(tools=tools, **kwargs)

    async def _astream(self, messages, **kwargs):
        # Hold the proposal after read_editor until the second browser has edited the selection.
        if self.i == 1 and (gate := os.getenv('COLLAB_TEST_GATE')):
            (Path(gate)/'pending').touch()
            async with asyncio.timeout(15):
                while not (Path(gate)/'continue').exists():
                    await asyncio.sleep(0.025)
        calls = [
            dict(name='read_editor', id='read', args={'part': 'selection'}),
            dict(name='propose_editor_edits', id='edit', args={'edits': [
                dict(source_task_id='native_1_0', target='selection', replacement='作者采纳')]}),
        ]
        chunk = (AIMessageChunk(content='', tool_calls=[calls[self.i]]) if self.i < len(calls)
                 else AIMessageChunk(content='请确认后应用修改。'))
        self.i += 1
        yield ChatGenerationChunk(message=chunk)


if __name__ == '__main__':
    if os.getenv('EASYJOB_CI') != '1' or os.getenv('MYSQL_DB') != 'collab_ci' or os.getenv('MYSQL_HOST') != '127.0.0.1':
        raise SystemExit('Requires a disposable collaboration database')
    with patch('dotenv.load_dotenv', return_value=False):
        from app.main import app
        from app.clients.es_client import BaseEsClient
        from app.graph import builder, native_main_agent as native

    decide = native.native_main_node

    async def selection_only(state):
        # Keep the real schemas and decisions. Never execute unrelated actions in this test server.
        editor = state.get('editor_context') or {}
        if (editor.get('selection') != '协作加粗' or not editor.get('collaboration')
                or state.get('user_message') != '请把选中文字改成“作者采纳”，给我一条可应用的修改建议。'):
            raise RuntimeError('Unexpected test input')
        update = await decide(state)
        requested = [call['name'] for call in update.get('native_pending_calls', [])]
        if (set(requested) - {native.READ_EDITOR, native.PROPOSE_EDITOR_EDITS}
                or update.get('main_action') not in {'native_execute_tools', 'native_answer', 'native_retry', 'answer'}):
            raise RuntimeError('Unexpected tool or workflow')
        for tool in requested:
            print('probe: tool', tool, flush=True)
        return update

    native.native_main_node = selection_only
    # Neither Elasticsearch nor Redis Stack is required for this selection-only test.
    BaseEsClient.ensure_user_memories_index = AsyncMock()
    if os.getenv('EASYJOB_COLLAB_LIVE') != '1':
        from app.services import grounding
        grounding.review_text = AsyncMock(return_value=[])
        model = ProposalModel(responses=['fixture'])
        native.get_llm = lambda **kwargs: model
    builder._compiled_graph = builder._build_graph().compile(checkpointer=InMemorySaver())
    uvicorn.run(app, host='127.0.0.1', port=int(sys.argv[1]), access_log=False)
