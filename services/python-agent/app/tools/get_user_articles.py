from typing import Annotated

from langchain_core.tools import tool
from pydantic import Field

from app.models.tool_args import BlogId
from app.rpc.blog_client import public_read


@tool
async def get_user_articles(
    user_id: BlogId,
    page: Annotated[int, Field(ge=1, le=1000)] = 1,
    page_size: Annotated[int, Field(ge=1, le=50)] = 10,
) -> str:
    """
    分页获取指定用户已发布的公开文章列表。

    Args:
        user_id: 用户 ID
        page: 页码
        page_size: 每页数量
    Returns:
        文章列表，包含标题、文章 ID、浏览量、点赞数、收藏数和发布时间
    """
    rows = await public_read('user_articles', target_id=int(user_id), page=page, limit=page_size)
    if not rows:
        return "该用户暂无已发布文章"
    articles = []
    for r in rows:
        row = r
        articles.append(
            f"- [{row['title']}] 文章ID:{row['article_id']} 浏览:{row['view_count']} 点赞:{row['like_count']} "
            f"收藏:{row['collect_count']} 发布于:{row['create_time']}"
        )
    return "\n".join(articles)
