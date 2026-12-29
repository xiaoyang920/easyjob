"""Opt-in DeepSeek probe for the synthetic Playwright collaboration fixtures only."""
import asyncio
import json
import os
import sys
from time import perf_counter
from unittest.mock import patch

from app.config import settings, use_llm_provider
from app.graph import native_main_agent as native
from app.graph.builder import _build_graph
from app.graph.state_factory import create_initial_state
from app.services.editor_tools import EditorSnapshot


async def run(data):
    if (os.getenv('EASYJOB_COLLAB_LIVE') != '1' or not settings.DEEPSEEK_API_KEY
            or settings.DEEPSEEK_BASE_URL.rstrip('/') not in ('https://api.deepseek.com', 'https://api.deepseek.com/v1')):
        raise ValueError('Live probe disabled or not using official DeepSeek')
    snapshot = EditorSnapshot.model_validate(data['editorContext'])
    # The socket fixture creates a fresh room UUID on each run.
    if not snapshot.collaboration or (str(snapshot.document_id) != '5ad68162-8958-432b-97e0-e0a56303ed37'
                                      and snapshot.selection != '协作加粗'):
        raise ValueError('Not a test session')
    message = data['message']
    state = create_initial_state(7, message, [])
    state.update(native.native_run_options(message, 'stream', phase_two=True, has_editor=True, full=True))
    state['editor_context'] = snapshot.model_dump(mode='json')
    calls = []
    original = native.native_main_node

    async def decide(current):
        update = await original(current)
        requested = [call['name'] for call in update.get('native_pending_calls', [])]
        calls.extend(requested)
        # Keep the normal tool catalog visible but never execute anything outside this fixture.
        if (set(requested) - {native.READ_EDITOR, native.PROPOSE_EDITOR_EDITS}
                or update.get('main_action') not in {'native_execute_tools', 'native_answer', 'native_retry', 'answer'}):
            raise RuntimeError('Unexpected tool or workflow')
        return update

    start = perf_counter()
    with use_llm_provider('deepseek'), patch.object(native, 'native_main_node', decide):
        async with asyncio.timeout(75):
            result = await _build_graph().compile().ainvoke(state, config={'recursion_limit': 16})
    if result.get('draft_article_id') or result.get('pending_approval'):
        raise RuntimeError('Unexpected draft action')
    return dict(model=settings.DEEPSEEK_MODEL, calls=calls, elapsed_ms=round((perf_counter()-start)*1000),
                reply=result.get('final_reply'), edits=result.get('editor_edits', []))


if __name__ == '__main__':
    try:
        print(json.dumps(asyncio.run(run(json.load(sys.stdin))), ensure_ascii=False))
    except Exception as error:
        # Avoid printing SDK exceptions that may contain authorization headers.
        print(type(error).__name__, getattr(error, 'status_code', ''), file=sys.stderr)
        sys.exit(1)
