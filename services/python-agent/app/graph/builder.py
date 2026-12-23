"""
builder.py — 构建 LangGraph 图 + Redis Checkpointer
"""
import asyncio
from urllib.parse import quote
from langgraph.graph import StateGraph, START, END
from app.services.checkpoint_store import LatestRunRedisSaver
from langgraph.graph.state import CompiledStateGraph

from app.config import settings
from app.graph.nodes.reflector import reflector_node
from app.graph.state import AgentState
from app.graph.nodes.planner import planner_node
from app.graph.nodes.dispatcher import dispatcher_node
from app.graph.nodes.search_worker import search_worker_node
from app.graph.nodes.chat_worker import chat_worker_node
from app.graph.writing_graph import build_writing_graph
from app.graph.nodes.analysis_worker import analysis_worker_node
from app.graph.nodes.synthesizer import synthesizer_node
from app.graph.staged_runtime import final_gate, guard_node
from app.graph.main_agent import main_agent_node, main_dispatcher
from app.graph.action_runtime import (execute_tool_node, main_delegate_node,
    prepare_draft, draft_dispatcher, collect_draft)


def _build_legacy_graph() -> StateGraph:
    """历史扁平图回归入口；真实 get_graph() 不使用此图。"""
    graph = StateGraph(AgentState)

    graph.add_node("planner", planner_node)
    graph.add_node("search_worker", search_worker_node)
    graph.add_node("chat_worker", chat_worker_node)
    graph.add_node("analysis_worker", analysis_worker_node)
    graph.add_node("writing_worker", build_writing_graph())
    graph.add_node("reflector", reflector_node)
    graph.add_node("synthesizer", synthesizer_node)

    graph.add_edge(START, "planner")
    graph.add_conditional_edges("planner", dispatcher_node)

    # Worker → Reflector (代替直接到 Synthesizer)
    graph.add_edge("search_worker", "reflector")
    graph.add_edge("chat_worker", "reflector")
    graph.add_edge("analysis_worker", "reflector")
    graph.add_edge("writing_worker", "reflector")

    graph.add_conditional_edges(
        "reflector",
        lambda state: "dispatcher" if state.get("needs_retry") else "synthesizer",
        {"dispatcher": "planner", "synthesizer": "synthesizer"},
        # 注: 重试时回到 planner 让它重新分配，也可以直接回 dispatcher
    )

    graph.add_edge("synthesizer", END)
    return graph


def _build_graph(*, review_chat=False) -> StateGraph:
    from app.graph.delivery_recovery import after_retrieve, after_final_gate, main_node_for
    from app.graph.browser_resume import browser_pause, browser_paused, browser_reobserve
    from app.graph.browser_authorization import authorize_browser
    from app.services import browser_control
    from app.graph.native_browser import native_browser_node
    from app.graph.native_main_agent import (delegated_return, native_main_node, native_execute_tools,
        native_execute_write, native_answer_node)
    graph = StateGraph(AgentState)

    async def run_main(state):
        link = browser_control.browser.for_run(state) if state.get('browser_session_id') else None
        result = await browser_control.until_takeover(link, main_agent_node(state))
        return result if result is not None else {'main_action': 'answer'}

    async def run_native_browser(state):
        link = browser_control.browser.for_run(state)
        result = await browser_control.until_takeover(link, native_browser_node(state))
        return result if result is not None else {'main_action': 'native_browser'}

    async def run_delegate(state):
        return delegated_return(state, await main_delegate_node(state))

    def after_tool(state):
        if browser_paused(state):
            return 'browser_pause'
        if state.get('browser_request'):
            return 'browser_authorization'
        return after_retrieve(state)

    def after_main(state):
        return 'browser_pause' if browser_paused(state) else main_dispatcher(state)

    def after_delivery(state):
        return 'browser_pause' if not state.get('native_browser_summary') and browser_paused(state) else after_final_gate(state)

    def after_browser_pause(state):
        if (state.get('browser_resume_context') or {}).get('outcome') == 'authorization_expired':
            return 'final_gate'
        return 'browser_reobserve'

    def after_browser_observation(state):
        if (state.get('browser_resume_context') or {}).get('outcome') == 'authorization_expired':
            return 'final_gate'
        return after_tool(state)

    graph.add_node("main_agent", guard_node("main_agent", run_main))
    graph.add_node("execute_tool", guard_node("execute_tool", execute_tool_node))
    # Resume compatibility only: new Main decisions route to execute_tool.
    graph.add_node("main_retrieve", guard_node("execute_tool", execute_tool_node))
    graph.add_node("main_delegate", guard_node("main_delegate", run_delegate))
    graph.add_node("prepare_draft", guard_node("prepare_draft", prepare_draft))
    graph.add_node("writing_worker", build_writing_graph(staged=True))
    graph.add_node("collect_draft", guard_node("collect_draft", collect_draft))
    async def finish_delivery(state):
        confirmed_outcome = state.get('native_phase_two') and state.get('business_complete')
        return await final_gate(state, review_chat=(review_chat or state.get('native_semantic_review', False))
                                and not confirmed_outcome)

    def after_native_main(state):
        return {'native_execute_tools': 'native_execute_tools', 'native_answer': 'native_answer_node',
                'native_execute_write': 'native_execute_write',
                'native_browser_handoff': 'main_agent',
                'native_browser': 'native_browser_node', 'write_draft': 'prepare_draft', 'delegate': 'main_delegate',
                'native_retry': 'native_main_node',
                'call_tool': 'execute_tool', 'answer': 'final_gate'}[state['main_action']]

    def after_native_browser(state):
        if browser_paused(state):
            return 'browser_pause'
        return {'native_browser': 'native_browser_node', 'call_tool': 'execute_tool',
                'request_browser': 'browser_authorization', 'native_answer': 'native_answer_node'}[state['main_action']]

    graph.add_node('native_main_node', guard_node('native_main_node', native_main_node))
    graph.add_node('native_browser_node', guard_node('native_browser_node', run_native_browser))
    graph.add_node('native_execute_tools', guard_node('native_execute_tools', native_execute_tools))
    graph.add_node('native_execute_write', guard_node('native_execute_write', native_execute_write))
    graph.add_node('native_answer_node', guard_node('native_answer_node', native_answer_node))
    graph.add_node("final_gate", guard_node("final_gate", finish_delivery))
    graph.add_node("browser_pause", guard_node("browser_pause", browser_pause))
    graph.add_node("browser_authorization", guard_node("browser_authorization", authorize_browser))
    graph.add_conditional_edges("browser_authorization", main_node_for, ['main_agent', 'native_browser_node'])
    graph.add_node("browser_reobserve", guard_node("browser_reobserve", browser_reobserve))
    graph.add_conditional_edges(START, main_node_for, ['main_agent', 'native_main_node', 'native_browser_node'])
    graph.add_conditional_edges('native_main_node', after_native_main)
    graph.add_conditional_edges('native_browser_node', after_native_browser)
    graph.add_conditional_edges('native_execute_tools',
        lambda state: 'native_execute_write' if state.get('native_write_batch') else 'native_main_node',
        ['native_execute_write', 'native_main_node'])
    graph.add_edge('native_execute_write', 'final_gate')
    graph.add_edge('native_answer_node', 'final_gate')
    graph.add_conditional_edges("main_agent", after_main)
    graph.add_conditional_edges("execute_tool", after_tool, ['main_agent', 'native_main_node', 'native_browser_node',
                                'final_gate', 'browser_pause', 'browser_authorization'])
    graph.add_conditional_edges("main_retrieve", after_tool, ['main_agent', 'native_main_node', 'final_gate', 'browser_pause', 'browser_authorization'])
    graph.add_conditional_edges("browser_pause", after_browser_pause, ['browser_reobserve', 'final_gate'])
    graph.add_conditional_edges("browser_reobserve", after_browser_observation, ['main_agent', 'native_main_node',
                                'native_browser_node', 'final_gate', 'browser_pause', 'browser_authorization'])
    graph.add_conditional_edges("main_delegate", main_node_for, ['main_agent', 'native_main_node'])
    graph.add_conditional_edges("prepare_draft", draft_dispatcher)
    graph.add_edge("writing_worker", "collect_draft")
    graph.add_conditional_edges("collect_draft", main_node_for, ['main_agent', 'native_main_node'])
    graph.add_conditional_edges("final_gate", after_delivery, ['main_agent', 'native_main_node', 'browser_pause', END])
    return graph

# -------- 全局单例 --------

_compiled_graph: CompiledStateGraph | None = None
_checkpointer: LatestRunRedisSaver | None = None
_graph_lock = asyncio.Lock()

async def get_graph()->CompiledStateGraph:
    global _compiled_graph, _checkpointer
    async with _graph_lock:
        if _compiled_graph is None:
            password_part = f":{quote(settings.REDIS_STACK_PASSWORD, safe='')}@" if settings.REDIS_STACK_PASSWORD else ""
            redis_url = f"redis://{password_part}{settings.REDIS_STACK_HOST}:{settings.REDIS_STACK_PORT}/{settings.REDIS_STACK_DB}"
            saver = LatestRunRedisSaver(redis_url=redis_url)
            try:
                await saver.__aenter__()
                _compiled_graph = _build_graph().compile(checkpointer=saver)
                _checkpointer = saver
            except BaseException:
                await saver.__aexit__(None, None, None)
                raise
    return _compiled_graph


async def close_graph():
    global _compiled_graph, _checkpointer
    async with _graph_lock:
        if _checkpointer is not None:
            await _checkpointer.__aexit__(None, None, None)
        _checkpointer = None
        _compiled_graph = None
