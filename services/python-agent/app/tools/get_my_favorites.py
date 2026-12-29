"""Private favorites. Only page selectors, never article data, may enter Redis."""
import asyncio
from typing import Annotated

from pydantic import Field
from redis.exceptions import RedisError

from app.config import settings
from app.rpc import blog_client
from app.services.favorite_events import advance, revision_key
from app.services.tool_cache import CachePolicy, tool_cache
from app.services.tracing import traced
from app.tools.agent_tool import ToolContext, ToolResult, agent_tool

_PAGE = CachePolicy('user', 300)
_NAME = 'get_my_favorites'


def _valid(selector, limit):
    return (isinstance(selector, dict) and set(selector) == {'revision', 'ids'}
            and type(selector['revision']) is int and 0 <= selector['revision'] < 2**63
            and isinstance(selector['ids'], list) and len(selector['ids']) <= limit + 1
            and all(type(i) is int and 0 < i < 2**63 for i in selector['ids']))


@agent_tool(namespace='account', label='查询我的收藏', capability='favorites_read', visibility='private',
            keywords=('书签', '收藏夹', '存过', 'favorite', 'favourite', 'bookmark'))
async def get_my_favorites(
    context: ToolContext,
    page: Annotated[int, Field(ge=1, le=10000)] = 1,
    limit: Annotated[int, Field(ge=1, le=20)] = 10,
) -> ToolResult:
    """按收藏时间倒序读取本人收藏的公开、无阅读等级限制的文章，含标题、标签和摘要。
    page 从 1 开始，limit 每页最多 20 条。不可访问的条目会被过滤，是否继续翻页以 has_more 为准。
    """
    uid = context.user_id
    redis = tool_cache.redis if settings.TOOL_CACHE_ENABLED and context.cache_allowed else None
    response = None

    async def fetch(hint=None):
        with traced('agent.favorites.read', attributes={'cache.has_hint': hint is not None}) as span:
            reply = await blog_client.list_favorites(uid, page, limit, hint)
            span.set_attribute('cache.status', ('miss' if hint is None else
                               'hit' if reply['accepted'] else 'revision_mismatch'))
            return reply

    async def load():
        nonlocal response
        response = await fetch()
        return {'revision': response['revision'], 'ids': response['ids']}

    if redis is not None:
        try:
            async with asyncio.timeout(0.3):
                generation = int(await redis.get(revision_key(uid)) or 0)
        except (RedisError, OSError, ValueError):
            redis = None
    if redis is not None:
        # Generation changes isolate all pages and fence fills still in flight.
        args = {'page': page, 'limit': limit, 'generation': generation}
        selector, _ = await tool_cache.read(
            {'user_id': uid, 'refresh_requested': context.refresh}, _NAME, args, _PAGE, load,
            lambda value: _valid(value, limit))
        if response is None:
            response = await fetch(selector)
            if not response['accepted']:
                try:
                    await advance(redis, uid, response['revision'], 'revision_mismatch')
                except (RedisError, OSError):
                    pass  # The RPC has already returned the current page.
    if response is None:
        response = await fetch()
    return ToolResult(data={'page': page, 'limit': limit, 'items': response['items'],
                            'has_more': len(response['ids']) > limit and page < 10000})
