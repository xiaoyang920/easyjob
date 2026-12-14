"""Typed tool requests. Identity, capability grants and execution are server-owned."""
from typing import Annotated, Literal, Union, get_args

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, create_model, model_validator
from app.services.query_rewrite import QueryFilters

from app.models.tool_args import BlogId, ToolArgs
from app.tools.public_queries import PUBLIC_QUERIES, check_reserved_names


class KnowledgeArgs(ToolArgs):
    query: str = Field(min_length=1, max_length=4000)
    allow_web: bool = False
    article_ids: list[BlogId] = Field(default_factory=list, max_length=8)
    filters: QueryFilters | None = None
    search_query: str | None = Field(default=None, min_length=1, max_length=200)


class MemoryArgs(ToolArgs):
    query: str = Field(min_length=1, max_length=4000, description='需要召回的内容，或修改和忘记前需要定位的既有记忆。')


class DraftArgs(ToolArgs):
    article_id: BlogId | None = Field(default=None, description='已知本人草稿 ID 时读取当前工作版本全文。')
    keyword: str | None = Field(default=None, min_length=1, max_length=200, description='草稿 ID 未知时用标题关键词查找。')


class EditorArgs(ToolArgs):
    part: Literal['document', 'selection'] = Field(default='document',
        description='涉及当前文章时先读取快照。修改选中文字时读取 selection，替换全文时读取 document。')


class WebSearchArgs(ToolArgs):
    query: str = Field(min_length=1, max_length=128)


class WebpageArgs(ToolArgs):
    urls: list[str] = Field(min_length=1, max_length=3)


class ResultSelection(ToolArgs):
    source_task_id: str = Field(min_length=1, max_length=80,
        description='公共资料目录中的原始任务 ID。未命中时改用原始 ID 按章节或范围读取。')
    start_char: int = Field(default=0, ge=0, le=1048576)
    max_chars: int = Field(default=12000, ge=500, le=24000)
    query: str | None = Field(default=None, min_length=1, max_length=200,
        description='回读大结果时优先用 query 或 queries 定位所需片段。')
    citation_id: str | None = Field(default=None, min_length=1, max_length=160)
    queries: list[Annotated[str, Field(min_length=1, max_length=200)]] | None = Field(default=None, min_length=1, max_length=5)
    section_id: str | None = Field(default=None, min_length=1, max_length=80)
    cursor: str | None = Field(default=None, min_length=1, max_length=2048)

    @model_validator(mode='after')
    def locator(self):
        if sum(value is not None for value in (self.query, self.queries, self.citation_id, self.section_id)) > 1:
            raise ValueError('关键词、多个关键词、章节和引用定位只能选择一种')
        if self.queries is not None:
            self.queries = list(dict.fromkeys(word.strip() for word in self.queries))
            if not all(self.queries):
                raise ValueError('关键词不能为空白')
        if (self.query is not None or self.queries is not None or self.citation_id is not None or self.section_id is not None or self.cursor) and self.start_char:
            raise ValueError('定位读取不能混入字符起点')
        return self


class ResultArgs(ResultSelection):
    allow_web: bool = Field(default=False, description='本轮允许联网且所选结果来自网页时，设置 allow_web=true。')


class ResultsArgs(ToolArgs):
    requests: list[ResultSelection] = Field(min_length=1, max_length=4)
    allow_web: bool = Field(default=False, description='本轮允许联网且批次包含网页结果时，设置 allow_web=true。')


class HistorySearchArgs(ToolArgs):
    keyword: str = Field(min_length=1, max_length=100)
    before_message_id: BlogId | None = None
    limit: int = Field(default=8, ge=1, le=12)


class HistoryReadArgs(ToolArgs):
    message_ids: list[BlogId] = Field(min_length=1, max_length=6)
    start_char: int = Field(default=0, ge=0, le=1048576)
    max_chars: int = Field(default=4000, ge=200, le=4000)


class ToolRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    task_id: str = Field(default='', pattern=r'^(?:[a-z][a-z0-9_]{0,39})?$')
    required_skills: list[str] = Field(default_factory=list, max_length=4)


class SearchKnowledge(ToolRequest):
    name: Literal['search_knowledge']
    args: KnowledgeArgs


class ReadMemory(ToolRequest):
    name: Literal['read_memory']
    args: MemoryArgs


class ReadDraft(ToolRequest):
    name: Literal['read_draft']
    args: DraftArgs


class ReadEditor(ToolRequest):
    name: Literal['read_editor']
    args: EditorArgs


class WebSearch(ToolRequest):
    name: Literal['web_search']
    args: WebSearchArgs


class ReadWebpage(ToolRequest):
    name: Literal['read_webpage']
    args: WebpageArgs


class ReadTaskResult(ToolRequest):
    name: Literal['read_task_result']
    args: ResultArgs


class ReadTaskResults(ToolRequest):
    name: Literal['read_task_results']
    args: ResultsArgs


class SearchHistory(ToolRequest):
    name: Literal['search_conversation_history']
    args: HistorySearchArgs


class ReadHistory(ToolRequest):
    name: Literal['read_conversation_messages']
    args: HistoryReadArgs


class BrowserObserve(ToolRequest):
    name: Literal['browser_observe']
    args: ToolArgs


class WaitArgs(ToolArgs):
    durationMs: int = Field(ge=200, le=10000)


class BrowserWait(ToolRequest):
    name: Literal['browser_wait']
    args: WaitArgs


class ScrollArgs(ToolArgs):
    dy: int = Field(ge=-1600, le=1600)


class BrowserScroll(ToolRequest):
    name: Literal['browser_scroll']
    args: ScrollArgs


class SnapshotArgs(ToolArgs):
    snapshotId: str = Field(min_length=1, max_length=64)


class ClickArgs(SnapshotArgs):
    elementId: str = Field(min_length=1, max_length=64)


class BrowserClick(ToolRequest):
    name: Literal['browser_click']
    args: ClickArgs


class BrowserPress(ToolRequest):
    name: Literal['browser_press']
    args: ClickArgs


class KeypressArgs(ClickArgs):
    key: Literal['Enter', 'Escape', 'ArrowUp', 'ArrowDown']


class BrowserKeypress(ToolRequest):
    name: Literal['browser_keypress']
    args: KeypressArgs


class BrowserTabs(ToolRequest):
    name: Literal['browser_tabs']
    args: ToolArgs


class OpenTabArgs(ToolArgs):
    url: str = Field(min_length=1, max_length=2048, pattern=r'^https?://')


class BrowserOpen(ToolRequest):
    name: Literal['browser_open']
    args: OpenTabArgs


class SwitchTabArgs(ToolArgs):
    tabId: int = Field(ge=0, le=2**31 - 1)


class BrowserSwitch(ToolRequest):
    name: Literal['browser_switch']
    args: SwitchTabArgs


class BrowserField(ToolArgs):
    elementId: str = Field(min_length=1, max_length=64)
    text: str = Field(max_length=500)


class FillArgs(SnapshotArgs):
    fields: list[BrowserField] = Field(min_length=1, max_length=6)


class BrowserFill(ToolRequest):
    name: Literal['browser_fill']
    args: FillArgs


class VisualArgs(ToolArgs):
    target: str = Field(min_length=1, max_length=160)


class BrowserVisualClick(ToolRequest):
    name: Literal['browser_visual_click']
    args: VisualArgs


class HandoverArgs(ToolArgs):
    reason: str = Field(min_length=1, max_length=240)


class BrowserHandover(ToolRequest):
    name: Literal['browser_handover']
    args: HandoverArgs


BROWSER_REQUESTS = (
    BrowserObserve, BrowserWait, BrowserScroll, BrowserClick, BrowserPress, BrowserKeypress,
    BrowserFill, BrowserVisualClick, BrowserTabs, BrowserOpen, BrowserSwitch, BrowserHandover,
)
BrowserToolCall = Annotated[Union[BROWSER_REQUESTS], Field(discriminator='name')]


class PluginDiscoveryArgs(ToolArgs):
    plugin_id: str = Field(pattern=r'^[a-z][a-z0-9_]{0,39}$')


class DiscoverPluginTools(ToolRequest):
    name: Literal['discover_plugin_tools']
    args: PluginDiscoveryArgs


class PluginArgs(PluginDiscoveryArgs):
    tool_name: str = Field(pattern=r'^[A-Za-z0-9_.-]{1,128}$')
    arguments_json: str = Field(min_length=2, max_length=4096,
        description='按连接器返回的 argument_schema 填写 JSON 对象字符串，并包含 common_required 中的字段。')


class CallPluginTool(ToolRequest):
    name: Literal['call_plugin_tool']
    args: PluginArgs


# Both structured decisions and persisted execution plans use the same tagged requests.
CORE_REQUESTS = (
    SearchKnowledge, ReadMemory, ReadDraft, ReadEditor, WebSearch, ReadWebpage,
    ReadTaskResult, ReadTaskResults, SearchHistory, ReadHistory,
)


def request_name(request):
    return get_args(request.model_fields['name'].annotation)[0]


check_reserved_names(request_name(request) for request in (
    *CORE_REQUESTS, *BROWSER_REQUESTS, DiscoverPluginTools, CallPluginTool))
PUBLIC_REQUESTS = tuple(
    create_model(
        ''.join(part.title() for part in name.split('_')),
        __base__=ToolRequest,
        name=(Literal[name], ...),
        args=(query.args, ...),
    )
    for name, query in PUBLIC_QUERIES.items()
)
BUILTIN_REQUESTS = (*CORE_REQUESTS, *PUBLIC_REQUESTS)
TOOL_ARGUMENTS = {
    request_name(request): request.model_fields['args'].annotation
    for request in (*BUILTIN_REQUESTS, *BROWSER_REQUESTS, DiscoverPluginTools, CallPluginTool)
}
BuiltinMainToolCall = Annotated[Union[(*BUILTIN_REQUESTS, BrowserToolCall)], Field(discriminator='name')]
DiscoveryMainToolCall = Annotated[BuiltinMainToolCall | DiscoverPluginTools, Field(discriminator='name')]
MainToolCall = Annotated[DiscoveryMainToolCall | CallPluginTool, Field(discriminator='name')]
tool_call_adapter = TypeAdapter(MainToolCall)


def task_fields(call):
    """Compile validated arguments once; the persisted task carries the exact call."""
    args = call.args
    common = dict(tool_name=call.name, tool_args=args.model_dump(), required_skills=call.required_skills)
    if call.name == 'search_knowledge':
        return common | dict(kind='search', retrieval_target='knowledge', requires_evidence=True,
            instruction=args.query, **args.model_dump(exclude={'query'}))
    if call.name == 'read_memory':
        return common | dict(kind='search', retrieval_target='memory', instruction=args.query)
    if call.name == 'read_draft':
        return common | dict(kind='search', retrieval_target='drafts', instruction='读取本人草稿' if args.article_id else '查找本人草稿',
            article_ids=[args.article_id] if args.article_id else [], search_query=args.keyword)
    if call.name == 'read_editor':
        return common | dict(kind='search', retrieval_target='editor', instruction='读取本轮编辑器快照', editor_part=args.part)
    if call.name == 'read_webpage':
        return common | dict(kind='search', retrieval_target='knowledge', requires_evidence=True,
            instruction='读取指定公开网页', allow_web=True, urls=args.urls)
    if call.name == 'web_search':
        return common | dict(kind='search', retrieval_target='knowledge', requires_evidence=True,
            instruction=args.query, search_query=args.query, filters=QueryFilters(), allow_web=True)
    if call.name in PUBLIC_QUERIES:
        return common | dict(kind='tool', instruction=PUBLIC_QUERIES[call.name].label)
    label = {'read_task_result': '回读已完成的公共任务结果',
             'read_task_results': '批量回读已完成的公共任务结果',
             'search_conversation_history': '搜索当前会话历史', 'read_conversation_messages': '读取当前会话原文',
             'browser_observe': '读取已授权页面', 'browser_wait': '等待网页更新', 'browser_scroll': '滚动已授权页面',
             'browser_click': '打开页面链接', 'browser_press': '点击网页控件',
             'browser_keypress': '在网页控件按键',
             'browser_tabs': '查看浏览器标签页', 'browser_open': '打开网页',
             'browser_switch': '切换浏览器标签页',
             'browser_fill': '填写网页表单',
             'browser_visual_click': '视觉定位并点击网页目标',
             'browser_handover': '暂停并请用户处理网页',
             'call_plugin_tool': '读取已授权插件资料',
             'discover_plugin_tools': '载入插件工具说明'}[call.name]
    return common | dict(kind='tool', instruction=label)


def call_from_retrieval(request):
    """Only internal recovery/checkpoint migration uses the old retrieval contract."""
    common = dict(task_id=request.task_id, required_skills=request.required_skills)
    if request.target == 'knowledge':
        if request.urls:
            return ReadWebpage(name='read_webpage', args={'urls': request.urls}, **common)
        return SearchKnowledge(name='search_knowledge', args=KnowledgeArgs(query=request.instruction,
            allow_web=request.allow_web, article_ids=request.article_ids, filters=request.filters,
            search_query=request.search_query), **common)
    if request.target == 'memory':
        return ReadMemory(name='read_memory', args={'query': request.instruction}, **common)
    if request.target == 'drafts':
        return ReadDraft(name='read_draft', args={'article_id': next(iter(request.article_ids), None),
            'keyword': request.search_query}, **common)
    return ReadEditor(name='read_editor', args={'part': request.editor_part}, **common)
