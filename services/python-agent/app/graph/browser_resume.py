from langgraph.types import interrupt
from langgraph.config import get_config

from app.graph.staged_plan import ExecutionTask
from app.graph.staged_runtime import task_result
from app.models.main_tool import BrowserObserve, task_fields
from app.services import browser_control


def browser_paused(state):
    return bool(state.get('browser_session_id') and browser_control.browser.pause_payload(state))


async def browser_pause(state):
    # This node can replay. Browser actions run only after the interrupt boundary.
    payload = browser_control.browser.pause_payload(state)
    resume_id = get_config()['configurable'].get('browser_resume_pause_id')
    replaying = resume_id is not None and state.get('browser_resumed_pause_id') != resume_id
    if not payload and not replaying:
        from app.graph.main_agent import stopped_reply
        return {**stopped_reply(browser_control.BROWSER_RESUME_EXPIRED, state),
                'browser_resume_context': {'outcome': 'authorization_expired'}}
    decision = interrupt(payload or {'kind': 'browser_takeover'})
    if not replaying or decision.get('pauseId') != resume_id:
        raise RuntimeError('Invalid browser pause resume')
    return {'browser_resumed_pause_id': resume_id}


async def browser_reobserve(state):
    link = browser_control.browser.for_run(state)
    if not link:
        from app.graph.main_agent import stopped_reply
        return {**stopped_reply(browser_control.BROWSER_RESUME_EXPIRED, state),
                'browser_resume_context': {'outcome': 'authorization_expired'}}
    task_id = 'resume_' + state['browser_resumed_pause_id'].replace('-', '')
    call = BrowserObserve(name='browser_observe', args={}, task_id=task_id)
    task = ExecutionTask(task_id=task_id, actor='main', **task_fields(call))
    context = {**state, 'current_task': task.model_dump(), 'execution_mode': 'direct', 'private_context': True}
    observation = await browser_control.browser_tool(context)
    result = task_result(context, {'worker_results': [observation], 'citations': [], 'article_cards': []})
    result.update(tool_name=task.tool_name, browser_outcome=observation['browser_outcome'], source_context=True)
    update = {'browser_resume_context': {'outcome': result['browser_outcome'], 'lastAction': link.last_action},
              'task_results': {task.task_id: result}, 'action_task_ids': [task.task_id], 'final_reply': ''}
    if target := observation.get('browser_target_origin'):
        update['browser_request'] = browser_control.browser_request(target + '/', '任务页已切到新的站点，继续前需要确认。')
    return update
