"""Server policy grants capabilities; model requests and skills cannot grant them."""
from app.config import settings
from app.models.memory_overlay import turn_memory_context
from app.security.tool_policies import READ_POLICIES
from app.services.capability_switches import capability_switches
from app.tools.public_queries import BUSINESS_TOOLS
from app.services.browser_control import BROWSER_TOOLS


def _web_denied(constraints, overrides):
    return any(c.get("key") == "web_search" and c.get("content") == "deny"
               for c in constraints if c.get("id") not in overrides)


def blocked_query_capabilities(state) -> frozenset[str]:
    """Both model interfaces advertise the same subset. Execution still checks the task."""
    blocked = set(state.get('restricted_capabilities') or ())
    blocked.update(name for name, policy in READ_POLICIES.items() if not policy.allowed(state))
    constraints = (turn_memory_context(state)['active_constraints'] if state.get('pending_memory_changes')
                   else state.get('active_constraints', ()))
    if _web_denied(constraints, state.get('constraint_overrides', ())):
        blocked.add('web_search')
    return frozenset(blocked)


def task_capabilities(task, state=None) -> frozenset[str]:
    if task.actor == 'main' and task.kind == 'tool':
        if spec := BUSINESS_TOOLS.get(task.tool_name):
            policy = READ_POLICIES.get(spec.capability)
            if not policy or policy.visibility != spec.visibility or not policy.allowed(state or {}):
                return frozenset()
            return frozenset({spec.capability})
        if task.tool_name in ('discover_plugin_tools', 'call_plugin_tool'):
            return frozenset({'plugin_read'})
        if task.tool_name in BROWSER_TOOLS:
            return frozenset({'browser_control'})
        if task.tool_name in ('read_task_result', 'read_task_results'):
            allowed = {'platform_read'}
            if (task.tool_args or {}).get('allow_web') and capability_switches.is_enabled('web_search', settings.AGENT_WEB_SEARCH_ENABLED):
                allowed.add('web_search')
            return frozenset(allowed)
    if task.kind == 'search' and task.retrieval_target == 'editor':
        return frozenset({'editor_read'})
    # Role names choose an executor, not a permission. Both Main and delegated
    # retrieval use the same policy; analysis has no tool capabilities.
    if task.kind == "search" and task.retrieval_target == "memory":
        return frozenset({"memory_read"})
    if task.kind == "search" and task.retrieval_target == "drafts":
        return frozenset({"own_draft_read"})
    allowed = {"search": {"platform_read"}, "tool": set(), "analysis": set(), "writing": {"draft_generate"}}[task.kind]
    if task.allow_web and task.kind != "search":
        raise PermissionError("当前任务不能请求联网能力")
    if task.kind == "search" and task.allow_web and capability_switches.is_enabled('web_search', settings.AGENT_WEB_SEARCH_ENABLED):
        allowed.add("web_search")
    return frozenset(allowed)


def effective_capabilities(state) -> frozenset[str]:
    from app.graph.staged_plan import load_execution_task
    if not state.get("current_task"):
        raise PermissionError("缺少服务端执行上下文")
    expected_actor = "subagent" if state.get("execution_mode") == "delegate" else "main"
    task = load_execution_task(state["current_task"], expected_actor)
    allowed = task_capabilities(task, state)
    if 'browser_control' in allowed:
        from app.services.browser_control import browser
        if not browser.for_run(state):
            return frozenset()
    # A structured user rule can narrow access, never grant a server-disabled tool.
    if _web_denied(state.get('active_constraints', ()), state.get('constraint_overrides', ())):
        allowed = allowed - {"web_search"}
    # Old checkpoints may predate grants. Current policy still applies;
    # persisted grants can narrow, never expand it after a policy change.
    granted = state.get("capabilities")
    allowed = allowed.difference(state.get('restricted_capabilities') or ())
    return allowed if granted is None else allowed.intersection(granted)


def require_capability(state, capability: str):
    if capability not in effective_capabilities(state):
        raise PermissionError(f"执行上下文未获授 {capability} 能力")


def require_draft_approval(state):
    require_capability(state, "draft_generate")
    if state.get("decision") != "approve":
        raise PermissionError("用户批准当前版本后才能保存草稿")
    # Local workflow gate only. The gateway still checks the authenticated
    # owner, live execution token and approved content hash.
