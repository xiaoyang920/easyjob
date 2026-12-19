"""Choose what Main sees, never what it is authorized to execute."""
import re

from app.config import settings
from app.services.run_history import readable_result
from app.tools.public_queries import BUSINESS_TOOLS

DISCOVER_TOOLS = 'discover_tools'
_MEMORY = re.compile(r'记忆|记住|记下|记得|牢记|忘[了掉记]|偏好|以后|长期|remember|forget|memory|preference', re.I)
_CONSTRAINT = re.compile(r'要求|限制|接下来|以后|改成|沿用|取消|不要|只用|仅限|必须|禁止|不再|requirement|instead', re.I)
_FOLLOWUP = re.compile(r'继续|刚才|上[次面一]|接着|那[个些么]|再查|翻页|下一页|上一页|之前|同样|continue|next page', re.I)
_CONTEXT_LABELS = {
    'read_memory': '读取记忆', 'save_memory': '更新记忆', 'update_task_context': '调整任务要求',
}
_RESULT_TOOLS = {'read_task_result', 'read_task_results'}


def _routing_text(state):
    # Look at user turns only. Untrusted tool bodies and assistant text cannot steer selection.
    message = state['user_message']
    if len(message) > 32 and not _FOLLOWUP.search(message):
        return message.casefold()
    recent = []
    for item in reversed(state.get('history_messages') or []):
        text = item.get('content')
        if item.get('role') == 'user' and isinstance(text, str):
            recent.append(text[-512:])
            if len(recent) == 2:
                break
    return '\n'.join([message, *recent]).casefold()


def _matches(tool, text):
    # Labels give new registrations a default Chinese index. Aliases are optional, literal, not regexes.
    label = re.sub(r'^(?:查询|读取|搜索)(?:我的|当前)?', '', tool.label)
    return (tool.name in text or any(word.casefold() in text for word in tool.keywords)
            or any(word in text for word in re.findall(r'(?=([\u4e00-\u9fff]{2}))', label)))


def select_schemas(state, allowed):
    """Take only already filtered provider schemas. Expansion is one-way within this run."""
    if (not settings.DYNAMIC_TOOLS_ENABLED or not state.get('native_full') or state.get('native_tools_expanded')
            or state.get('native_invalid_call') or state.get('correction_count')):
        return allowed
    text = _routing_text(state)
    results = state.get('task_results') or {}
    keep = {entry.get('tool_name') for entry in results.values()}
    if (any(map(readable_result, results.values())) or state.get('public_source_index')
            or (state.get('previous_run') or {}).get('reusable_results')):
        keep.update(_RESULT_TOOLS)
    if _MEMORY.search(text) or state.get('pending_memory_changes'):
        keep.update(('read_memory', 'save_memory'))
    if _CONSTRAINT.search(text) or (state.get('task_context') or {}).get('active_requirements'):
        keep.add('update_task_context')

    selected, deferred = [], []
    for schema in allowed:
        name = schema['name']
        tool = BUSINESS_TOOLS.get(name)
        if name in _RESULT_TOOLS and name not in keep:
            # Bring both readers back as soon as a readable source exists.
            continue
        if name not in keep and (name in _CONTEXT_LABELS or (tool and not _matches(tool, text))):
            deferred.append(tool.label if tool else _CONTEXT_LABELS[name])
        else:
            selected.append(schema)
    if deferred:
        summary = '、'.join(deferred)
        if len(summary) > 240:
            summary = summary[:240] + '等'
        selected.append({
            'name': DISCOVER_TOOLS,
            'description': '缺少所需工具时，先单独调用一次载入其余可用工具，无需询问用户。包括' + summary + '。仅加载，不执行。',
            'parameters': {'type': 'object', 'properties': {}},
        })
    return selected
