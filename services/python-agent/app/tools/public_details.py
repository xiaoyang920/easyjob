"""Bounded public metadata, rechecked against Blog before every cache hit."""
import json

from app.models.tool_args import BlogId
from app.rpc import blog_client
from app.services.tool_cache import CachePolicy
from app.tools.agent_tool import ToolResult, agent_tool


async def _project(text, cached, kind, target, field):
    """Return a safe result, or signal a reload if the cached version is unusable."""
    try:
        payload = json.loads(text)
        if payload.get('available') is False:
            return None if cached else ToolResult(data={'available': False}).render()
        item = payload['item']
        version = item.pop('cacheVersion')
        if not payload['available'] or item[field] != str(target) or not version:
            return None
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    if cached and version != await blog_client.public_read(kind + '_version', target_id=target):
        return None
    return ToolResult(data={'available': True, 'item': item}).render()


async def _article_current(text, cached, article_id):
    return await _project(text, cached, 'article_detail', article_id, 'articleId')


async def _profile_current(text, cached, author_id):
    return await _project(text, cached, 'public_profile', author_id, 'authorId')


@agent_tool(namespace='article', label='查询文章详情', capability='platform_read', visibility='public',
            keywords=('标题', '摘要', '发布时间', 'article', '博文'),
            cache=CachePolicy('global', 30), cache_guard=_article_current)
async def get_article_detail(article_id: BlogId) -> ToolResult:
    """按文章 ID 查公开文章的标题、摘要、标签、作者、发布时间和互动数据。需要正文或引用时用 search_knowledge 指定 article_ids。
    仅返回已公开且没有阅读等级限制的文章。统计数据可能延迟 30 秒。
    """
    return ToolResult(data=await blog_client.public_read('article_detail', target_id=article_id))


@agent_tool(namespace='profile', label='查询公开资料', capability='platform_read', visibility='public',
            keywords=('昵称', '简介', '个人空间', '粉丝', '关注数', '用户', 'profile'),
            cache=CachePolicy('global', 30), cache_guard=_profile_current)
async def get_user_profile(author_id: BlogId) -> ToolResult:
    """按站内用户 ID 查公开昵称、简介、粉丝数、关注数和公开文章数。统计数据可能延迟 30 秒。"""
    return ToolResult(data=await blog_client.public_read('public_profile', target_id=author_id))
