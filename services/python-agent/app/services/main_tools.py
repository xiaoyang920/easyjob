"""Main's tool catalog and server-owned execution adapters."""
from dataclasses import dataclass
from typing import Callable

from app.graph.nodes.search_worker import retrieve_evidence
from app.graph.nodes.memory_retrieval import retrieve_memory
from app.services.private_drafts import retrieve_drafts
from app.tools.public_queries import PUBLIC_QUERIES, check_reserved_names
from app.services.editor_tools import read_editor
from app.services.context_tools import read_task_result, read_task_results, conversation_history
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


async def _public_tool(context):
    from app.services.tool_registry import tool_registry
    from app.services.tool_recovery import success_text
    task = context['current_task']
    tool = tool_registry.get_local_tool(task['tool_name'])
    policy = tool_registry.policy_for(tool)
    if policy is None or not policy.read_only or policy.capability != PUBLIC_QUERIES[task['tool_name']].capability:
        raise PermissionError('当前工具不在受控只读注册表中')
    result = await tool.ainvoke(dict(task['tool_args']))
    # Keep the original for range reads. task_result enforces the storage budget.
    return {'status': 'succeeded', 'result': success_text(result, limit=None), 'citations': [], 'article_cards': []}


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
    'search_conversation_history': MainToolSpec('conversation_read', '搜索历史对话', conversation_history),
    'read_conversation_messages': MainToolSpec('conversation_read', '读取历史原话', conversation_history),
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
    name: MainToolSpec(query.capability, query.label, _public_tool, timeout_seconds=query.timeout_seconds)
    for name, query in PUBLIC_QUERIES.items()
})
