"""Pause before assigning a task tab. Replaying the node never repeats a browser action."""
import time

from langgraph.config import get_config
from langgraph.types import interrupt

from app.graph.staged_runtime import assert_run
from app.security.delegation import current_identity
from app.services import browser_control


AUTHORIZATION_SECONDS = 300


async def authorize_browser(state):
    request = state['browser_request']
    origin = request['origin']
    config = get_config()['configurable']
    run_id = str(state['run_id'])
    pause_id = request['pause_id']
    identity = current_identity.get()
    link = browser_control.browser.reusable(state)
    conversation_id = state['conversation_id']
    usable = bool(link and not link.busy and link.run in (None, run_id))
    resumed = config.get('browser_authorization_pause_id') == pause_id
    if resumed or not (usable and origin in link.allowed_origins):
        payload = {'kind': 'browser_authorization', 'runId': run_id, 'pauseId': pause_id,
                   'expiresAt': int((time.time() + AUTHORIZATION_SECONDS) * 1000),
                   'target': {'origin': origin}, 'message': request['purpose']}
        decision = interrupt(payload)
        if not resumed or decision.get('pauseId') != pause_id:
            raise RuntimeError('Invalid browser authorization resume')
        if config['browser_authorization_decision'] == 'deny':
            return authorization_result(state, origin, 'declined')
        if not usable or link.id != config.get('browser_session_id'):
            return authorization_result(state, origin, 'unavailable')

    await assert_run(state)
    if link.run != run_id:
        browser_control.browser.bind(identity, link.id, conversation_id, run_id)
    link.busy = True
    try:
        result = await browser_control.send_action(link, {'kind': 'grant_target', 'url': request['url'], 'origin': origin})
        await assert_run(state)
    except ConnectionError:
        return authorization_result(state, origin, 'unavailable')
    finally:
        link.busy = False
    if result.status != 'ok':
        return authorization_result(state, origin, 'unavailable')
    link.allowed_origins.add(origin)
    link.active_origin = origin
    labels = [item['label'] for item in (link.snapshot or {}).get('externalLinks', [])
              if isinstance(item, dict) and item.get('url') == request['url'] and isinstance(item.get('label'), str)]
    link.clear_observations()
    link.pending_entry = {'url': request['url'], 'labels': labels[:4]}
    return {'browser_request': None, 'browser_session_id': link.id,
            'browser_authorization': {'origin': origin, 'outcome': 'allowed'}}


def authorization_result(state, origin, outcome):
    return {'browser_request': None, 'browser_session_id': '',
            'browser_denied_origins': list(dict.fromkeys([*state.get('browser_denied_origins', []), origin])),
            'browser_authorization': {'origin': origin, 'outcome': outcome}}
