"""Trusted public read tools. The catalog is compiled once at process startup."""
from dataclasses import dataclass
from functools import cached_property
import re
from types import MappingProxyType
from typing import Literal

from langchain_core.tools import BaseTool
from pydantic import create_model

from app.models.tool_args import ToolArgs
from app.tools.get_article_comments import get_article_comments
from app.tools.get_trending_topics import get_trending_topics
from app.tools.get_user_articles import get_user_articles


@dataclass(frozen=True)
class PublicQuery:
    tool: BaseTool
    label: str
    capability: Literal['platform_read', 'web_search'] = 'platform_read'
    timeout_seconds: int = 120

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


def public_catalog(*queries: PublicQuery):
    catalog = {}
    for query in queries:
        name = query.tool.name
        if not re.fullmatch(r'[a-z][a-z0-9_]{0,63}', name) or name in catalog:
            raise ValueError(f'Invalid or duplicate public query: {name}')
        if query.capability not in ('platform_read', 'web_search') or not 0 < query.timeout_seconds <= 120:
            raise ValueError(f'Invalid public query policy: {name}')
        if not query.label.strip() or query.args.model_config.get('extra') != 'forbid' or not query.args.model_config.get('strict'):
            raise ValueError(f'Invalid public query contract: {name}')
        catalog[name] = query
    return MappingProxyType(catalog)


PUBLIC_QUERIES = public_catalog(
    PublicQuery(get_article_comments, '读取文章评论'),
    PublicQuery(get_user_articles, '读取用户公开文章'),
    PublicQuery(get_trending_topics, '读取热门话题'),
)
PUBLIC_QUERY_TOOLS = frozenset(PUBLIC_QUERIES)
WEB_QUERY_TOOLS = frozenset(name for name, query in PUBLIC_QUERIES.items() if query.capability == 'web_search')


def check_reserved_names(reserved):
    if conflicts := PUBLIC_QUERY_TOOLS.intersection(reserved):
        raise ValueError(f'Public queries conflict with reserved tools: {sorted(conflicts)}')


def run_only_web_result(result):
    """Plain web responses and their derivatives have no verifiable source URL."""
    return result.get('run_only_web', False) or result.get('tool_name') in WEB_QUERY_TOOLS


def public_query_prompt(blocked):
    entries = []
    for name, query in PUBLIC_QUERIES.items():
        if query.capability in blocked:
            continue
        fields = query.args.model_fields
        args = 'args.' + ','.join(fields) if fields else 'args={}'
        entries.append(f'{name}({args}){query.description.splitlines()[0]}')
    return '；'.join(entries)
