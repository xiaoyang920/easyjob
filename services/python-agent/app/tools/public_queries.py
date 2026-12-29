"""Explicit read-only business catalog. Legacy LangChain tools use PublicQuery."""
from dataclasses import dataclass
from functools import cached_property
import re
from types import MappingProxyType
from typing import Literal

from langchain_core.tools import BaseTool
from pydantic import create_model

from app.models.tool_args import ToolArgs
from app.security.tool_policies import READ_POLICIES
from app.services.tool_cache import CachePolicy
from app.tools.agent_tool import AgentTool
from app.tools.account_queries import get_my_orders, get_my_coins, get_my_notifications, get_my_decorations
from app.tools.public_videos import read_video, search_videos
from app.tools.public_details import get_article_detail, get_user_profile
from app.tools.conversation_history import read_conversation_messages, search_conversation_history
from app.tools.get_article_comments import get_article_comments
from app.tools.get_my_favorites import get_my_favorites
from app.tools.get_trending_topics import get_trending_topics
from app.tools.get_user_articles import get_user_articles


@dataclass(frozen=True)
class PublicQuery:
    tool: BaseTool
    label: str
    capability: Literal['platform_read', 'web_search'] = 'platform_read'
    timeout_seconds: int = 120
    cache: CachePolicy | None = None
    keywords: tuple[str, ...] = ()
    namespace: str = ''

    @property
    def name(self):
        return self.tool.name

    @property
    def visibility(self):
        return 'run_only' if self.capability == 'web_search' else 'public'

    @property
    def description(self) -> str:
        return (self.tool.description or '').strip() or self.label

    @cached_property
    def args(self) -> type[ToolArgs]:
        schema = self.tool.get_input_schema()
        if issubclass(schema, ToolArgs):
            return schema
        decorators = schema.__pydantic_decorators__
        if (decorators.field_validators or decorators.model_validators
                or decorators.validators or decorators.root_validators):
            raise ValueError(f'{self.tool.name}: args_schema with custom validators must inherit ToolArgs')
        # Preserve Annotated constraints and defaults while enforcing strict wire types.
        fields = {name: (field.annotation, field) for name, field in schema.model_fields.items()}
        return create_model(self.tool.name + '_args', __base__=ToolArgs, **fields)


def business_catalog(*queries: PublicQuery | AgentTool):
    catalog = {}
    for query in queries:
        name = query.name
        if not isinstance(name, str) or not re.fullmatch(r'[a-z][a-z0-9_]{0,63}', name) or name in catalog:
            raise ValueError(f'Invalid or duplicate business tool: {name}')
        policy = READ_POLICIES.get(query.capability)
        if (not policy or policy.visibility != query.visibility or type(query.timeout_seconds) is not int
                or not 0 < query.timeout_seconds <= 120):
            raise ValueError(f'Invalid read policy: {name}')
        if query.cache is not None and (not isinstance(query.cache, CachePolicy) or
                query.visibility == 'private' or (query.visibility == 'run_only' and query.cache.scope != 'run')):
            raise ValueError(f'Invalid cache policy for business tool: {name}')
        if not query.label.strip() or query.args.model_config.get('extra') != 'forbid' or not query.args.model_config.get('strict'):
            raise ValueError(f'Invalid business tool contract: {name}')
        if not isinstance(query.namespace, str) or (query.namespace and not re.fullmatch(r'[a-z][a-z0-9_]{0,31}', query.namespace)):
            raise ValueError(f'Invalid business namespace: {name}')
        if not isinstance(query.keywords, tuple) or any(not isinstance(k, str) or not k.strip() for k in query.keywords):
            raise ValueError(f'Invalid tool keywords: {name}')
        catalog[name] = query
    return MappingProxyType(catalog)


def public_catalog(*queries: PublicQuery):
    if any(not isinstance(query, PublicQuery) for query in queries):
        raise ValueError('Only public LangChain tools can be registered here')
    return business_catalog(*queries)


BUSINESS_TOOLS = business_catalog(
    search_videos,
    read_video,
    PublicQuery(get_article_comments, '读取文章评论', namespace='article', keywords=('留言', '回复', 'comment')),
    PublicQuery(get_user_articles, '读取用户公开文章', namespace='article', keywords=('作品', '发过', '发布', '投稿', '博文', 'posts')),
    PublicQuery(get_trending_topics, '读取热门话题', namespace='topic', cache=CachePolicy('global', 60),
                keywords=('热榜', '热搜', '趋势', '标签', 'trending')),
    search_conversation_history,
    read_conversation_messages,
    get_my_favorites,
    get_my_orders,
    get_my_coins,
    get_my_notifications,
    get_my_decorations,
    get_article_detail,
    get_user_profile,
)
PRIVATE_QUERY_TOOLS = frozenset(name for name, spec in BUSINESS_TOOLS.items() if spec.visibility == 'private')
PUBLIC_QUERIES = MappingProxyType({name: spec for name, spec in BUSINESS_TOOLS.items() if name not in PRIVATE_QUERY_TOOLS})
PUBLIC_QUERY_TOOLS = frozenset(PUBLIC_QUERIES)
GUARDED_QUERIES = frozenset(name for name, spec in PUBLIC_QUERIES.items()
                            if isinstance(spec, AgentTool) and spec.cache_guard is not None)
WEB_QUERY_TOOLS = frozenset(name for name, query in PUBLIC_QUERIES.items() if query.visibility == 'run_only')


def check_reserved_names(reserved):
    if conflicts := (PUBLIC_QUERY_TOOLS | PRIVATE_QUERY_TOOLS).intersection(reserved):
        raise ValueError(f'Business tools conflict with reserved tools: {sorted(conflicts)}')


def run_only_web_result(result):
    """Plain web responses and their derivatives have no verifiable source URL."""
    return result.get('run_only_web', False) or result.get('tool_name') in WEB_QUERY_TOOLS


def business_tool_prompt(blocked):
    entries = []
    for name, query in BUSINESS_TOOLS.items():
        if query.capability in blocked:
            continue
        fields = query.args.model_fields
        args = 'args.' + ','.join(fields) if fields else 'args={}'
        scope = '仅限本人私有资料，' if query.visibility == 'private' else ''
        entries.append(f'{name}({args}){scope}{query.description.splitlines()[0]}')
    return '；'.join(entries)
