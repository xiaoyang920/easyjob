"""Translate stateless DeepSeek Responses tool search at the LangChain boundary."""
import json

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.config import active_llm_provider, settings
from app.graph.tool_selection import EXECUTE_TOOL, SEARCH_TOOLS


def supported():
    return (settings.DEEPSEEK_RESPONSES_ENABLED and active_llm_provider() == 'deepseek'
            and settings.DEEPSEEK_MODEL == 'deepseek-flash'
            and settings.DEEPSEEK_BASE_URL.rstrip('/') in ('https://api.deepseek.com', 'https://api.deepseek.com/v1'))


def tools(schemas):
    # A tool_search is a built-in item, not a function named search_tools.
    search = next(s for s in schemas if s['name'] == SEARCH_TOOLS)
    return [*(s for s in schemas if s['name'] not in (SEARCH_TOOLS, EXECUTE_TOOL)),
            {'type': 'tool_search', 'execution': 'client', 'parameters': search['parameters'],
             'description': search['description'] + '加载后直接按工具名调用。'}]


def search_call(response):
    """LangChain exposes tool_search_call as a content block, not a function call."""
    blocks = response.content if isinstance(response.content, list) else []
    calls = [b for b in blocks if isinstance(b, dict) and b.get('type') == 'tool_search_call']
    if not calls:
        return None
    block = calls[0]
    if (len(calls) != 1 or any(c['name'] == SEARCH_TOOLS for c in response.tool_calls)
            or block.get('execution') != 'client'
            or block.get('status', 'completed') != 'completed' or not isinstance(block.get('arguments'), dict)
            or not isinstance(block.get('call_id'), str) or not block['call_id']):
        raise ValueError('Invalid tool_search_call')
    return AIMessage(content='', tool_calls=[{'name': SEARCH_TOOLS, 'args': block['arguments'], 'id': block['call_id']},
                                             *response.tool_calls])


def inputs(messages, allowed, discovered):
    """Replay search records, pairing by call_id. Only reload live server definitions."""
    catalog = {s['name']: s for s in allowed if s['name'] in discovered}
    loaded = set()
    result = []
    notices = []
    for msg in messages:
        # A user message ends the batch in Responses. Keep all peer outputs contiguous,
        # even if discovery matched nothing or every definition was already loaded.
        if notices and not isinstance(msg, ToolMessage):
            result.extend(notices)
            notices.clear()
        if isinstance(msg, AIMessage) and any(c['name'] == SEARCH_TOOLS for c in msg.tool_calls):
            call = next(c for c in msg.tool_calls if c['name'] == SEARCH_TOOLS)
            result.append(AIMessage(content=[{'type': 'tool_search_call', 'execution': 'client',
                                             'call_id': call['id'], 'arguments': call['args']}]))
            if siblings := [c for c in msg.tool_calls if c['name'] != SEARCH_TOOLS]:
                result.append(AIMessage(content='', tool_calls=siblings))
        elif isinstance(msg, ToolMessage) and msg.name == SEARCH_TOOLS:
            receipt = json.loads(msg.content)
            definitions = []
            for schema in receipt.get('tools', ()):
                name = schema['name']
                if name in catalog and name not in loaded:
                    definitions.append({'type': 'function', **catalog[name]})
                    loaded.add(name)
            result.append(HumanMessage(content=[{'type': 'tool_search_output', 'execution': 'client',
                                                 'call_id': msg.tool_call_id, 'tools': definitions}]))
            if not definitions:
                notices.append(HumanMessage(content=json.dumps({
                    'tool_search_status': receipt.get('status'), 'catalog': receipt.get('catalog', {}),
                    'loaded': sorted(loaded), 'notice': '请直接调用已加载工具，或按可用业务名称重新搜索。',
                }, ensure_ascii=False)))
        elif isinstance(msg, HumanMessage) and msg.name in ('easyjob_history', 'easyjob_runtime'):
            # Responses drops message.name. Keep the two data envelopes distinguishable.
            result.append(HumanMessage(content=msg.name + '\n' + msg.content))
        else:
            result.append(msg)
    result.extend(notices)
    return result, loaded
