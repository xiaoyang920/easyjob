# 文章与视频统一推荐接口

## 首页接入

综合首页的「推荐」只请求一次 `GET /api/recommendation/feed?type=all&page=1&size=12`。后端已经排序，直接按返回顺序渲染。移除该分支原来的两次列表请求和按固定位置插入视频的逻辑。纯文章和视频推荐分别使用 `type=article` 和 `type=video`。

使用项目已有的请求封装，它会加上 `/api` 前缀并处理登录凭证。

```ts
const { data } = await request.get<FeedPage>('/recommendation/feed', {
  params: { type: 'all', page: 1, size: 12 },
})
const entries = data.items.map(({ kind, id, reason, item }) =>
  kind === 'article'
    ? { kind, key: 'a:' + id, article: { ...item, recommendationReason: reason } }
    : { kind, key: 'v:' + id, video: item, recommendationReason: reason }
)
```

| 参数 | 支持值 | 默认 |
| --- | --- | --- |
| `type` | `all`、`article`、`video` | `all` |
| `page` | 1 到 1000 | 1 |
| `size` | 1 到 50 | 12 |

游客可读。登录后传 Bearer 凭证，用户身份由网关确认。不要传用户 ID。切换账号、退出、修改偏好、切换频道后清空已加载内容，从第一页重新请求。响应为 `private, no-store`。不要跨用户复用页面缓存。

只接管无搜索词、无分类和标签过滤的推荐。文章只返回当前可读的已发布内容。分类、标签筛选、需展示锁定文章的页面、最新和热门排序、搜索、作者空间与播放页相关推荐继续使用原接口。旧的 `/api/article/recommend` 和 `/api/media/videos` 保持各自的排序规则。

## 返回格式

成功时业务码为 200。以下为精简示例，文章和视频 ID 一律保留字符串。两种卡片的 `publishedAt` 都是 Unix 毫秒，文章日期从这个字段格式化。

```json
{
  "code": 200,
  "data": {
    "page": 1,
    "size": 12,
    "more": false,
    "sources": { "article": "elasticsearch", "video": "mysql" },
    "items": [
      {
        "kind": "video",
        "id": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        "reason": "与你近期阅读、观看或互动相关",
        "item": {
          "id": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
          "authorId": "42",
          "title": "Redis 缓存",
          "topic": "后端",
          "tags": ["Redis"],
          "duration": 36,
          "views": 10,
          "publishedAt": 1767225600000,
          "playbackUrl": "/api/media/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/content/stream"
        }
      },
      {
        "kind": "article",
        "id": "101",
        "reason": "近期发布",
        "item": {
          "articleId": "101",
          "userId": "82",
          "title": "缓存设计",
          "tags": [{ "tagId": "1", "tagName": "Redis" }],
          "viewCount": 13,
          "publishedAt": 1767225600000,
          "readableNow": true
        }
      }
    ]
  }
}
```

- 公共字段包括 `title`、`summary`、`authorName`、`authorAvatar`、`publishedAt`、`commentCount`。头像、昵称、封面和简介可能为空。推荐原因取外层 `reason`。
- 文章另有 `articleId`、`userId`、`categoryId`、`coverImage`、`viewCount`、`likeCount`、`collectCount`、`coinCount`、`requiredLevel`、`readableNow`、`tags` 对象数组。
- 视频另有 `id`、`authorId`、`topic`、`views`、`duration`（秒）、`hls`、`coverUrl`、`streamUrl`、`playbackUrl`、`tags` 字符串数组。视频评论数不含弹幕。
- `more` 只表示当前候选集还有下一页，无 `total`。每类最多取 160 个候选。保持翻页时的 `size` 一致，追加加载按 `kind + id` 去重。候选随播放、内容变更和反馈动态变化，分页没有快照。
- `sources` 只含请求的类型，每类独立报告 `elasticsearch` 或 `mysql`。ES 不可用、超时、分片失败、空结果时回查 MySQL。若权限、反馈或版本过滤后候选减少且少于 50 条，也会用该类型最新的合规候选重新排序。两类都需经 MySQL 验证。
- 参数范围或类型错误按业务码 400 处理，未登录访问个人反馈可能由网关直接返回 HTTP 401。

## 反馈与播放

| 操作 | 接口 |
| --- | --- |
| 视频不感兴趣或屏蔽作者 | `PUT /api/recommendation/feedback/videos/{videoId}` |
| 按时间倒序列出本人的视频反馈 | `GET /api/recommendation/feedback/videos` |
| 撤销这条视频反馈 | `DELETE /api/recommendation/feedback/videos/{videoId}` |
| 文章反馈及撤销 | 沿用 `PUT /api/recommendation/feedback/{articleId}` 和 `DELETE /api/recommendation/feedback/{articleId}` |

反馈需要登录。PUT 请求体为 `{"kind":"not_interested"}` 或 `{"kind":"hide_author"}`，同一视频再次设置会覆盖原记录。视频反馈每人最多 200 条。列表的 `data` 是数组，包含 `id`、`kind`、`title`、`authorId`、`createdAt`（毫秒），已下架时标题可能为空。保存或撤销后重新请求统一推荐。屏蔽作者同时过滤该作者的文章和视频，同一作者有其他屏蔽记录时仍然生效。不感兴趣只影响单条内容。反馈不改变内容的公开访问权限。

播放器继续调用 `POST /api/media/videos/{id}/view`，实际开始播放时上报一次，卡片曝光不调用。访客只计播放，登录后记录该账号最近观看的公开视频 ID 和时间。旧播放总数无法补回个人历史。

## 排序与部署

- 兴趣来自显式关注领域、近 30 天文章互动的前 8 个标签，以及近期观看、评论、弹幕关联的前 8 个视频标签或分类。视频信号只读取当前公开视频。Redis 每账号保留最近 200 个去重视频 ID，最多 30 天，取最近 60 个学习兴趣。相同视频反复播放不会累计兴趣票数。
- ES 通过一次 `_msearch` 分别检索 `article` 和 `easyjob-videos-v1`。跨类型排序统一计算兴趣、热度和新鲜度。显式兴趣命中加 3 分，学习兴趣每项加 3 分、最多 6 分。热度取浏览、点赞、收藏、评论各项的 ln(1+数量)，权重依次为 0.7、2、3、1.5，合计最多 6 分。视频暂无对应的作品点赞和收藏计数，两项按零计。新鲜度最高 3 分，按高斯曲线在第 7 天减半。近 7 天已看内容总分乘 0.35。最后在前 5 个候选内尽量避免同作者相邻及同类型连续 3 条。
- 在 090 之后应用 `091_unified_feed.sql` 并更新权限。Blog 只读 `feed_public_video`，可读写 `video_recommendation_feedback`。无需开放原始媒体表。Blog 和 Media 要使用相同 Redis 实例和库号，Docker 默认均为 0。部署 Blog、Media、Gateway 后生效。
- 隔离集成测试 `FeedIntegrationTests` 要求空的 `easyjob_feed_test`（基础 schema 加 074、075、085 至 091）、独立 Redis 和空 ES，均在测试进程回环地址。使用 `MEDIA_TEST_USER`、`MEDIA_TEST_PASSWORD`、`FEED_INTEGRATION_TEST=true`，只在一次性环境运行。
