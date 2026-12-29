"""Keep native tools stable. Only read-only business definitions travel in tool receipts."""
import json
import re

from pydantic import Field, TypeAdapter

from app.config import GEMINI_PROVIDERS, active_llm_provider, settings
from app.models.tool_args import ToolArgs
from app.security.capabilities import blocked_query_capabilities
from app.services.gemini_decision import gemini_tool_parameters
from app.tools.public_queries import BUSINESS_TOOLS

SEARCH_TOOLS = 'search_tools'
EXECUTE_TOOL = 'execute_tool'
_OBJECT = TypeAdapter(dict[str, object])


class SearchArgs(ToolArgs):
    query: str = Field(min_length=1, max_length=256, description='所需业务功能关键词，可列多项，或填写准确工具名。')


class ExecuteArgs(ToolArgs):
    name: str = Field(pattern=r'^[a-z][a-z0-9_]{0,63}$', description='本轮 search_tools 已返回的业务工具名。')
    arguments_json: str = Field(min_length=2, max_length=16384,
        description='按该工具 parameters 编码的 JSON 对象字符串，无参数填 "{}"。')


def _matches(tool, text):
    label = re.sub(r'^(?:查询|读取|搜索)(?:我的|当前)?', '', tool.label)
    return (tool.name in text or any(word.casefold() in text for word in tool.keywords)
            or any(word in text for word in re.findall(r'(?=([\u4e00-\u9fff]{2}))', label)))


def _schema(name, description, args):
    parameters = args.model_json_schema()
    if active_llm_provider() in GEMINI_PROVIDERS:
        parameters = gemini_tool_parameters(parameters)
    return dict(name=name, description=description, parameters=parameters)


def batch_reads(state):
    return bool(state.get('native_full') and 'batch_read' in state.get('native_tool_features', ()))


def select_schemas(state, allowed):
    """Input is already permission-filtered. No message, retry or progress based routing."""
    if batch_reads(state):
        schemas = []
        for schema in allowed:
            if schema['name'] == 'read_task_result':
                continue
            if schema['name'] == 'read_task_results':
                schema = dict(schema, description='回读公共资料。requests 放 1 至 4 个定位对象，单项也放入数组。取得足够片段后结束回读。')
            schemas.append(schema)
        allowed = schemas
    if not settings.DYNAMIC_TOOLS_ENABLED or not state.get('native_full'):
        return allowed
    queries = [BUSINESS_TOOLS[s['name']] for s in allowed if s['name'] in BUSINESS_TOOLS]
    labels = [query.label for query in queries]
    if 'namespaces' in state.get('native_tool_features', ()):
        groups = {}
        for query in queries:
            groups.setdefault(query.namespace, []).append(query.label)
        labels = [f'{group}（{"、".join(items)}）' if group else '、'.join(items)
                  for group, items in groups.items()]
    if not labels:
        return allowed
    return [
        *(s for s in allowed if s['name'] not in BUSINESS_TOOLS),
        _schema(SEARCH_TOOLS, '获取业务查询的参数定义，可与独立查询并行。新发现的工具下一步才能使用。可查：' + '、'.join(labels)
                + '。本轮只需查找一次，可复用已发现的定义。', SearchArgs),
        _schema(EXECUTE_TOOL, '按 search_tools 回执执行一个已发现的只读查询。可与其他独立只读工具并行。', ExecuteArgs),
    ]


def search_receipt(args, allowed, *, namespaces=False):
    text = SearchArgs.model_validate(args).query.strip().casefold()
    catalog = {s['name']: s for s in allowed if s['name'] in BUSINESS_TOOLS}
    if text in catalog:
        matches = [catalog[text]]
    elif namespaces and any(BUSINESS_TOOLS[name].namespace == text for name in catalog):
        # A namespace is a discovery filter, never an executable alias or a grant.
        matches = [s for name, s in catalog.items() if BUSINESS_TOOLS[name].namespace == text]
    else:
        matches = [s for name, s in catalog.items() if _matches(BUSINESS_TOOLS[name], text)]
    if not matches:
        return {'status': 'no_match', 'catalog': {n: BUSINESS_TOOLS[n].label for n in catalog},
                'message': '请用目录中的准确工具名重新调用 search_tools。'}
    return {'status': 'succeeded', 'tools': matches,
            'message': '已载入定义。按 parameters 调用 execute_tool，独立查询可并行。'}


def filter_search_receipt(content, blocked):
    """Don't keep advertising revoked definitions in an earlier tool response."""
    receipt = json.loads(content)
    def permitted(name):
        return name in BUSINESS_TOOLS and BUSINESS_TOOLS[name].capability not in blocked

    if 'tools' in receipt:
        receipt['tools'] = [s for s in receipt['tools'] if permitted(s['name'])]
        if not receipt['tools']:
            receipt = {'status': 'blocked', 'message': '此前发现的业务查询已不可用。'}
    if 'catalog' in receipt:
        receipt['catalog'] = {n: label for n, label in receipt['catalog'].items() if permitted(n)}
    return json.dumps(receipt, ensure_ascii=False)


def business_call(state, call):
    """Resolve only server-discovered reads. prepare_task validates real args and grants again."""
    args = ExecuteArgs.model_validate(call['args'])
    spec = BUSINESS_TOOLS.get(args.name)
    if (not settings.DYNAMIC_TOOLS_ENABLED or not state.get('native_full') or not spec
            or args.name not in state.get('native_discovered_tools', ())
            or spec.capability in blocked_query_capabilities(state)):
        raise PermissionError('该业务工具未开放或尚未通过 search_tools 发现。')
    # Pydantic parses a bounded JSON object, rejecting scalars, lists and excessive nesting.
    params = _OBJECT.validate_json(args.arguments_json)
    return {**call, 'name': args.name, 'args': params}
