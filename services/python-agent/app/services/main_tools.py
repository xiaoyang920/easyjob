"""Main's tool catalog and server-owned execution adapters."""
from dataclasses import dataclass
from typing import Callable

from app.graph.nodes.search_worker import retrieve_evidence
from app.graph.nodes.memory_retrieval import retrieve_memory
from app.services.private_drafts import retrieve_drafts
from app.tools.public_queries import BUSINESS_TOOLS, PublicQuery, check_reserved_names
from app.tools.agent_tool import ToolContext, ToolResult
from app.security.capabilities import require_capability
from app.security.tool_policies import READ_POLICIES
from app.services.tool_cache import refresh_requested, tool_cache
from app.services.editor_tools import read_editor
from app.services.context_tools import read_task_result, read_task_results
from app.services.browser_control import browser_tool
from app.services.plugins import DISCOVER_PLUGIN_TOOLS, PLUGIN_TOOL
from app.services.mcp_plugins import discover_plugin, execute_plugin


@dataclass(frozen=True)
class MainToolSpec:
    capability: str
    label: str
    handler: Callable
    raw_evidence: bool = False
    timeout_seconds: int = 120


async def _business_tool(context):
    from app.graph.staged_runtime import within_result_budget
    from app.services.tool_registry import tool_registry
    from app.services.tool_recovery import ToolTaskError, success_text
    task = context['current_task']
    spec = BUSINESS_TOOLS[task['tool_name']]
    require_capability(context, spec.capability)
    args = spec.args.model_validate(task['tool_args'])
    kwargs = {name: getattr(args, name) for name in spec.args.model_fields}
    if isinstance(spec, PublicQuery):
        policy = tool_registry.policy_for(spec.tool)
        if policy is None or not policy.read_only or policy.capability != spec.capability:
            raise PermissionError('当前工具不在受控只读注册表中')
    if spec.visibility == 'private':
        principal = ToolContext(context['user_id'], context.get('conversation_id'), context.get('run_id', ''),
                                refresh=refresh_requested(context),
                                cache_allowed=not context.get('browser_session_id') and not context.get('run_only_web'))
        authorize = READ_POLICIES[spec.capability].authorize
        if authorize:
            await authorize(principal)
        kwargs['context'] = principal

    async def load():
        if isinstance(spec, PublicQuery):
            return success_text(await spec.tool.ainvoke(kwargs), limit=None)
        value = await spec.handler(**kwargs)
        if isinstance(value, str) and value.strip():
            return value
        if isinstance(value, ToolResult):
            try:
                return value.render()
            except (ValueError, TypeError):
                pass
        raise ToolTaskError('INVALID_TOOL_RESULT', '工具没有返回有效的文本或结构化资料。', tool=spec.name)

    def valid(value):
        return isinstance(value, str) and bool(value.strip()) and within_result_budget(value, raw=True)

    guard = getattr(spec, 'cache_guard', None)
    # A concurrent refresh can itself be coalesced. Check its version too.
    for refresh in (False, True):
        source = {**context, 'refresh_requested': True} if refresh else context
        text, cache = await tool_cache.read(source, spec.name, task['tool_args'], spec.cache, load, valid)
        if not guard:
            break
        cached = bool(cache and cache['status'] in ('hit', 'coalesced'))
        text = await guard(text, cached, **kwargs)
        if text is not None:
            break
        if not cached or refresh:
            raise ToolTaskError('INVALID_TOOL_RESULT', '资料已变化或暂时无法核对，请重新查询。', tool=spec.name)
    return {'status': 'succeeded', 'result': text, 'citations': [], 'article_cards': [],
            **({'tool_cache': cache} if cache else {})}


async def _knowledge(context):
    return await retrieve_evidence(context)


async def _memory(context):
    return await retrieve_memory(context)


async def _draft(context):
    return await retrieve_drafts(context)


async def _editor(context):
    return await read_editor(context)


MAIN_TOOLS = {
    DISCOVER_PLUGIN_TOOLS: MainToolSpec('plugin_read', '载入插件工具说明', discover_plugin),
    PLUGIN_TOOL: MainToolSpec('plugin_read', '读取已授权插件资料', execute_plugin),
    'browser_observe': MainToolSpec('browser_control', '读取已授权页面', browser_tool),
    'browser_wait': MainToolSpec('browser_control', '等待网页更新', browser_tool),
    'browser_scroll': MainToolSpec('browser_control', '滚动已授权页面', browser_tool),
    'browser_click': MainToolSpec('browser_control', '打开页面链接', browser_tool),
    'browser_press': MainToolSpec('browser_control', '点击网页控件', browser_tool),
    'browser_keypress': MainToolSpec('browser_control', '在网页控件按键', browser_tool),
    'browser_tabs': MainToolSpec('browser_control', '查看浏览器标签页', browser_tool),
    'browser_open': MainToolSpec('browser_control', '打开网页', browser_tool),
    'browser_switch': MainToolSpec('browser_control', '切换浏览器标签页', browser_tool),
    'browser_fill': MainToolSpec('browser_control', '填写网页表单', browser_tool),
    'browser_visual_click': MainToolSpec('browser_control', '视觉定位并点击网页目标', browser_tool),
    'browser_handover': MainToolSpec('browser_control', '暂停并请用户处理网页', browser_tool),
    'read_task_result': MainToolSpec('platform_read', '回读任务结果', read_task_result),
    'read_task_results': MainToolSpec('platform_read', '批量回读任务结果', read_task_results),
    'search_knowledge': MainToolSpec('platform_read', '检索资料', _knowledge, True),
    'read_memory': MainToolSpec('memory_read', '召回相关记忆', _memory),
    'read_draft': MainToolSpec('own_draft_read', '读取本人草稿', _draft),
    # This reads the snapshot uploaded with the request, not a live browser RPC.
    'read_editor': MainToolSpec('editor_read', '读取编辑器快照', _editor),
    'web_search': MainToolSpec('web_search', '搜索公开网页', _knowledge, True),
    'read_webpage': MainToolSpec('web_search', '读取公开网页', _knowledge, True),
}
check_reserved_names(MAIN_TOOLS)
MAIN_TOOLS.update({
    name: MainToolSpec(query.capability, query.label, _business_tool, timeout_seconds=query.timeout_seconds)
    for name, query in BUSINESS_TOOLS.items()
})
