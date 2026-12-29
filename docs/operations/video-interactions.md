# 视频弹幕、评论与举报接口

播放页用 `VideoWatch.vue`，播放器用 `ChannelPlayer.vue`。投稿、播放、识别和 AI 问答保留现有 `/api/media` 接口。以下互动由 blog 服务提供，走同一网关。前端如果已有 `baseURL=/api`，调用时去掉路径开头的 `/api`。

## 播放页接入顺序

1. 从公开视频详情取 32 位小写十六进制 `videoId`。以下用 `V` 表示 `/api/videos/{videoId}`。视频 ID、评论、弹幕、用户和举报 ID 均按字符串处理。时间戳和播放位置用毫秒，播放器 `currentTime` 用秒。
2. 连接同源 `/ws/video/{videoId}`，同时加载首屏评论和当前播放区间的弹幕。收到 ready 后补拉当前区间，按弹幕 ID 去重。断线时 HTTP 仍可用。
3. 播放器下方区分「发弹幕」与「问 AI」。弹幕开关、字号、透明度、轨道避让由播放器控制，关闭弹幕不影响评论和 AI。公开视频可供游客读取，写操作发送现有登录凭证。不要将问题自动发布成弹幕。
4. 播放页切换视频时关闭旧 socket、取消请求并清空时间轴。弹幕要跟随视频播放时间，暂停、调速和跳转后重新同步。为防止脚本注入，所有文本均按纯文本呈现。

成功响应为 `{"status":"success","code":200,"message":"操作成功","data":...}`，下文只写 data。检查 HTTP 状态与业务 code。参数错误 400，未登录 401，权限不足 403，视频未公开、已下架或目标不存在 404，举报已处理 409，频率超限 429，限流服务暂不可用 503。下架后停止展示缓存内容。

## 弹幕

| 请求 | 用法 |
| --- | --- |
| GET V/danmaku?fromMs=0&toMs=60000&afterId=0 | 读取左闭右开区间，最大 120000 毫秒。返回 `{items,hasMore}`。按 ID 升序，每页最多 300 条。有下一页时保留时间区间，afterId 使用最后一条的 id |
| POST V/danmaku | `{"text":"这一步很清楚","atMs":18000,"color":"#AABBCC"}`。返回单条弹幕。纯文本 1–80 字，不换行。颜色为六位十六进制，默认白色。atMs 为整数，须小于视频时长 |
| DELETE V/danmaku/{id} | 本人或管理员删除，返回 true |

弹幕对象示例

```json
{"id":"23","userId":"900123456789123456","text":"这一步很清楚","atMs":18000,"color":"#AABBCC"}
```

合并分页后按 atMs 排序，预取下一段。POST 成功后可立即显示本人弹幕，收到同 ID 推送不再重复绘制。已收到 remove 的 ID 在本次播放中保持移除，避免乱序事件或旧请求让弹幕重新出现。

## 评论

| 请求 | 参数和返回值 |
| --- | --- |
| GET V/comments?sort=latest&page=1&size=20 | 一级评论，置顶优先。latest 按最新，hot 按点赞数、再按最新。total 仅统计一级评论 |
| GET V/comments/{rootId}/replies?page=1&size=20 | 楼中楼按最新排列，rootId 必须是一级评论 ID。回复的回复也在同一楼内 |
| GET V/comments/{id} | 单条评论或回复，供通知定位。若有 rootId 可继续加载楼主和楼中楼 |
| POST V/comments | `{"text":"讲得很好"}` 或 `{"text":"谢谢","replyTo":"42"}`，1–1000 字。返回新评论 |
| PUT 或 DELETE V/comments/{id}/like | 点赞或取消，幂等，返回 `{"liked":true,"likes":1}` |
| PUT 或 DELETE V/comments/{id}/pin | 视频作者或管理员置顶或取消，返回 true。同一视频最多置顶一条一级评论 |
| DELETE V/comments/{id} | 本人或管理员删除。删除一级评论后整楼不可见，删除单条回复不影响其他回复 |

分页对象统一为 `{items,total,page,size}`，page 从 1 开始，最大 10000，size 默认 20，范围 1–50。单条评论示例

```json
{
  "id":"43","userId":"8","nickname":"读者","avatar":null,"text":"谢谢",
  "rootId":"42","replyTo":"42","replyNickname":"作者",
  "likes":0,"liked":false,"replies":0,"pinned":false,"createdAt":1798378200000
}
```

一级评论的 rootId、replyTo、replyNickname 为空。访客 liked 为 false。昵称和头像可为空。作者可用详情的 authorId 与 userId 对比显示 UP 标记。一级评论通知视频作者，回复通知被回复者，首次点赞通知评论作者。自己对自己的操作不发通知。取消后重新点赞不会重复通知。

## 消息与实时事件

复用 `GET /api/notification/list`、`GET /api/notification/unread` 和现有已读接口。视频通知带 videoId 和 targetId，articleId 为空。type 1 表示评论或回复，2 表示评论点赞。点击后打开 `/video/{videoId}`，用 targetId 调单条评论接口定位。原有聊天连接收到 `notification_update` 时可读 `video.{notificationId,videoId,targetId,content}`，并刷新通知列表。已删除的目标提示内容不可用。

公开播放连接只接收数据，使用 `ws://localhost:8088/ws/video/{videoId}` 或同源 wss。不要在 URL 放令牌，不要通过 socket 发评论或业务心跳。浏览器自动应答协议层 Ping。事件示例，每行一条消息

```jsonl
{"type":"ready","videoId":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}
{"type":"danmaku.add","videoId":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","id":"23","userId":"8","text":"这一步很清楚","atMs":18000,"color":"#AABBCC"}
{"type":"danmaku.remove","videoId":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","id":"23"}
{"type":"comments.changed","videoId":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","id":"43"}
```

comments.changed 是刷新提示，合并短时间内的事件后更新当前评论页和已展开的回复。推送不保证顺序或补发。重连后以 HTTP 为准。下架后下一次心跳检查会关闭连接，关闭码 1008 时先重新确认公开视频状态。

## 举报与管理

| 请求 | 行为 |
| --- | --- |
| POST V/comments/{id}/reports 或 V/danmaku/{id}/reports | `{"reason":"重复刷屏"}`，1–300 字。每人对同一对象只记录一次，返回 true |
| GET /api/admin/video-reports?page=1&size=20 | 仅管理员，按举报 ID 从早到晚列出待处理项。字段 id、postId、videoId、kind、reporterId、reason、userId、text、atMs、createdAt。kind 为 comments 或 danmaku |
| POST /api/admin/video-reports/{id}/remove | 使用举报 ID，删除被举报内容并结束该内容所有待处理举报 |
| POST /api/admin/video-reports/{id}/dismiss | 使用举报 ID，仅驳回当前举报，保留内容 |

按账号对每类写入独立限流。每 60 秒最多 30 次弹幕、15 次评论或回复、60 次点赞切换、20 次置顶切换、30 次删除、10 次举报。网关总限流仍生效。

## 部署与验证

使用 `090_video_interactions.sql` 增量迁移并更新 `scripts/auth_database_grants.py` 的授权。blog 对公开视图只有 SELECT，对三张互动表只有 SELECT、INSERT、UPDATE。更新 blog 与 gateway 的共享鉴权包。WebSocket 使用现有允许来源配置。Redis 只转发视频 ID、事件名和帖子 ID，有观看者的节点才查询弹幕正文。评论和通知随数据库事务提交后再推送。

`VideoDiscussionTests` 包含路由、校验和隔离集成测试。集成用例要求独立空的 easyjob_media_test 数据库和本机回环 Redis，使用 MEDIA_TEST_URL、MEDIA_TEST_USER、MEDIA_TEST_PASSWORD，仅在一次性测试环境运行。
