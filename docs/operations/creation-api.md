# 创作中心接口对接指南

「创作」入口可以选择写文章或投稿视频。「草稿与审核」和管理员审核页各用一个列表接口，按返回的 `type` 选择编辑器和操作。保留「我的媒体」作为素材库。现有文章编辑器、文章协作和视频播放器可以继续使用。

本文列出网关完整路径。本地网关为 `http://localhost:8088`。项目的 `frontend/src/utils/request.ts` 已设置 `baseURL: '/api'`，调用它时去掉路径开头的 `/api`。登录沿用现有请求拦截器。普通 JSON 成功响应读取 `res.data`，失败同时处理 HTTP 状态、业务 `code` 与 `message`。所有稿件、作者和文章版本 ID 均按字符串传递，不能转成 JS Number。

## 前端升级清单（迁移 088）

本版需要前后端同步切换。以下路径都相对 `frontend/src/`。

- `utils/videoChannel.ts`、`views/MyMedia.vue` 和视频审核页直接用 `new Date(timestamp)`。统一列表、公开视频列表与详情、素材列表与详情、转码任务、投稿详情和审核接口中，`created`、`retryAt`、`updatedAt`、`submittedAt`、`reviewedAt`、`publishedAt` 均为 Unix **毫秒**，不要再乘 1000。空值不展示，`retryAt=0` 表示没有安排重试。视频时长 `duration` 和播放凭证有效期仍为秒。
- `components/VideoPublication.vue` 和素材库的换封面请求必须传 `editVersion`，包括首次的 `0`。响应直接返回新稿件和版本号。保存、换封面、送审、撤回、丢弃修改共用一个串行写入队列。管理端只用 `reviewVersion`，请求参数名是 `version`。
- 作者列表和编辑页分别显示稿件状态 `state` 与发布状态 `publicationStatus`。管理员下架时，未提交的修改仍可续编，必须显示下架原因。转码状态独立显示。
- 删除视频稿件或丢弃修改只调用 `DELETE /api/media/submissions/{id}?editVersion=N`。`DELETE /api/media/{id}` 是删除底层素材的独立操作，不能用作回退。

识别字幕、播放位置提问、全文搜索跳转和转文章预览见[视频内容检索与问答接口](video-ai.md)。

## 1. 作者与管理员列表

| 页面 | 请求 | 默认行为 |
| --- | --- | --- |
| 草稿与审核 | `GET /api/creations?type=all&page=1&size=20` | 仅当前用户，每件作品显示当前工作状态，按最后修改时间倒序 |
| 视频草稿 | `GET /api/creations?type=video&state=0` | 只显示已保存的视频草稿，含上传中的稿件 |
| 已发布 | `GET /api/creations?state=2` | 取仍在公开的版本。有未提交的修改时，编辑入口仍会打开修改草稿 |
| 管理员审核 | `GET /api/admin/creations?type=all&state=1` | 角色 2，默认待审，按送审时间升序。文章按审核版本列出，视频展示最近一次送审记录 |

- `type` 允许 `all`、`article`、`video`。页码范围 1–10000，`size` 范围 1–100。切换类型或状态时重置为第 1 页。服务端合并后统一分页，无须客户端再拼接。
- 作者省略 `state` 表示全部，包含已发布。管理员可选 1–4，无法查看未提交的草稿。保留原来的文章专用审核队列给只有文章审核权限的角色。
- 列表状态为数字，编辑详情状态为字符串。状态按钮只用于引导，操作前仍以最新详情为准。

| 列表 state | 视频详情 state | 可用操作 |
| --- | --- | --- |
| 不进入列表 | new | 从素材库选用，或新上传后首次保存 |
| 0 | draft | 续编、保存、送审、丢弃草稿 |
| 1 | pending | 作者可撤回，管理员可预览、通过或驳回 |
| 2 | approved | 查看、创建修改草稿、撤回公开，管理员可下架 |
| 3 | rejected | 显示审核意见，可修改、保存后重投或删除稿件 |
| 4 | withdrawn | 已撤回，可修改、保存后重投或删除稿件 |

混合列表响应示例，省略了值为 null 的字段。

```json
{
  "code": 200,
  "data": {
    "records": [
      {
        "type": "video", "id": "0123456789abcdef0123456789abcdef",
        "authorId": "4017042934638028549", "authorName": "xy",
        "title": "第一节", "summary": "剪辑中", "state": 0,
        "editVersion": 1, "reviewVersion": 0, "mediaStatus": "ready",
        "publicationStatus": "private", "hasPublishedVersion": 0, "updatedAt": 1798300000000
      },
      {
        "type": "article", "id": "987654321012345678", "revisionId": "42",
        "authorId": "4017042934638028549", "authorName": "xy",
        "title": "文章标题", "state": 1, "editVersion": 3,
        "hasPublishedVersion": 0, "submittedAt": 1798200000000, "updatedAt": 1798200000000
      }
    ],
    "total": 2, "current": 1, "size": 20, "pages": 1, "hasNext": false, "hasPrevious": false
  }
}
```

卡片键建议用 `type + ':' + id + ':' + (revisionId ?? '')`。列表 `updatedAt`、`submittedAt` 为毫秒。可选字段有 `reviewReason`、`coverImage`（文章）、`authorName`。视频封面见第 3 节。已撤回视频的送审时间可能为空。`hasPublishedVersion` 用数字 0 / 1 表示是否有公开版。

### 视频的两种状态如何展示

`publicationStatus` 用于统一列表的视频条目、作者投稿详情、素材列表与详情、视频审核列表与详情。文章条目忽略此字段。`state` 说明编辑进度，`publicationStatus` 说明送审或公开情况，二者应独立渲染。

| publicationStatus | 页面含义 | 可能的作者详情 state |
| --- | --- | --- |
| `private` | 尚未送审或作者已撤回 | `new`、`draft`、`withdrawn` |
| `pending` | 正在审核 | `pending` |
| `published` | 旧版或当前版可公开播放 | `approved`、`draft` |
| `rejected` | 审核未通过，显示 `reviewReason` | `rejected`、`draft` |
| `removed` | 管理员已下架，显示 `reviewReason` | `rejected`、`draft` |

例如，作者在已发布视频上保存修改，详情为 `draft + published`。管理员下架后变为 `draft + removed`，`publishedAt=null`，`fields` 保留修改内容。页面应同时显示「修改草稿」和「已下架」及原因。管理员操作也会更新 `editVersion`，收到 409 必须保留本地输入并重新读取详情。

素材及审核接口保留原 `reviewStatus`。`approved` 对应 `published`，`rejected` 同时包含驳回和下架。审核队列仍用 `status=rejected` 查这两类记录，再按 `publicationStatus` 展示。迁移前未记录驳回与下架的区别，历史数据统一返回 `rejected`，可用「审核未通过或已下架」并展示原因，不能从 `publishedAt=null` 猜测。

文章卡片把 `id` 映射到 `articleId`、`state` 映射到 `revisionState`、`editVersion` 映射到 `lockVersion`，继续使用现有文章接口。提交审核沿用 `POST /api/article/{id}/publish`，请求体为 `{"expectedRevisionId":"42","expectedLockVersion":3}`。撤回用 `POST /api/article/{id}/revisions/{revisionId}/withdraw`。审核详情用 `GET /api/admin/reviews/{revisionId}`，决定用 `POST /api/admin/reviews/{revisionId}` 和 `{"decision":"approve","reason":""}`。**视频用媒体 ID 和 action 字段**，见第 4 节。

## 2. 投稿视频与保存草稿

一个媒体 ID 对应一个视频稿件。先取得媒体 ID，再首次保存。可以一边上传一边填资料，不必等转码结束。单纯上传素材不会自动创建稿件。

1. 新文件用 `POST /api/media`，JSON 为 `{"name":"demo.mp4","size":1234567}`，大小单位字节。返回的 `data.id` 即下文的 `{id}`。已有素材用 `GET /api/media` 选取本人的视频。选中后先取投稿详情，避免把现有稿件清空。
2. 分片用 `PUT /api/media/{id}/chunk?offset=0`，头部 `X-Chunk-SHA256` 使用当前分片 SHA-256 小写十六进制，正文为原始字节。每片 4 MiB，最后一片可短。单文件上限 512 MiB，每人 100 个文件且总计不超过 2 GiB。
3. 用 `GET /api/media/{id}` 查 `received`、`size`、`hashes`、`status`、`progress`、`error`、`hls`。投稿页首次上传只选一次文件，创建稿件后沿用同一个媒体 ID。同页暂停或中断可复用已选文件，刷新或离开页面后需重新选取原文件。校验已接收分片的哈希后，仅发送缺失部分。等待 `status=ready` 且 `kind=video` 才能送审。上传、排队、转码和失败状态分别为 uploading、queued、processing、failed。
4. 保存、送审、撤回、丢弃都返回完整投稿详情。上传分片的响应不能替代投稿详情。写入请求串行发送，使用上一次响应的新 `editVersion`。送审前等待最后一次保存成功，避免自动保存覆盖提交。

| 操作 | 方法和路径 | 请求体 |
| --- | --- | --- |
| 初始化或继续编辑 | `GET /api/media/submissions/{id}` | 无 |
| 首次保存和更新 | `PUT /api/media/submissions/{id}?editVersion=0` | 直接传下面的 fields 对象，完整替换，缺省字段清空 |
| 送审 | `POST /api/media/submissions/{id}/submit?editVersion=1` | 无，只提交已保存草稿 |
| 撤回待审或取消公开 | `POST /api/media/submissions/{id}/withdraw?editVersion=2` | 无，存在修改草稿时保留修改内容 |
| 丢弃修改或删除稿件 | `DELETE /api/media/submissions/{id}?editVersion=3` | 无，保留素材。有公开版时只丢弃修改，返回 approved，否则返回 new |

保存后的示例响应。

```json
{
  "code": 200,
  "data": {
    "id": "0123456789abcdef0123456789abcdef",
    "editVersion": 1,
    "state": "draft",
    "publicationStatus": "private",
    "mediaStatus": "ready",
    "kind": "video",
    "progress": 100,
    "publishedAt": null,
    "reviewReason": null,
    "updatedAt": 1798300000000,
    "fields": {
      "title": "第一节", "topic": "教程", "summary": "演示上传流程", "tags": ["Java", "入门"]
    }
  }
}
```

- 草稿可为空。送审时标题、分类必填。标题最多 100 字符，简介最多 600 字符，最多 5 个非空且不重复的标签，每个不超过 20 字符。分类为后端、AI、前端、运维、开发、设计、教程、生活、其他。
- `updatedAt` 为毫秒，首次未保存时可为空。待审时禁止保存、重复提交和删除，必须先撤回。驳回或撤回后需要重新保存一次再送审。
- 修改已发布视频的标题、分类、简介或标签，保存草稿后旧版仍可播放。重新送审会撤下旧版，审核通过后再公开。下架和驳回的展示规则见第 1 节。
- **不要用 `DELETE /api/media/{id}` 删除稿件**，它会删除实际媒体。旧接口 `PUT /api/media/{id}/publication` 会直接送审，已有修改草稿时会返回 409。新投稿页使用上述分步流程。

基于项目 request 封装的最小示例，实际使用时在用户点击送审并确认转码完成后才调用最后一步。

```ts
// id 为素材 ID，confirmedByUser 为本次提交的用户确认结果
const path = `/media/submissions/${id}`
let draft = (await request.get(path)).data
const fields = { ...draft.fields, title: '第一节', topic: '教程' }
draft = (await request.put(path, fields, { params: { editVersion: draft.editVersion } })).data
// 仅在用户确认送审后执行
if (draft.mediaStatus === 'ready' && draft.kind === 'video' && confirmedByUser) {
  draft = (await request.post(path + '/submit', null, { params: { editVersion: draft.editVersion } })).data
}
```

## 3. 封面和播放

- 自定义封面用 `PUT /api/media/{id}/cover?editVersion=N`，原始 JPG 或 PNG 图片，最大 5 MiB。视频须已就绪。待审或已公开时须先撤回，封面与素材绑定。查询参数 `editVersion` 必填，缺失返回 400，过期返回 409。成功的 `data` 与第 2 节保存后的投稿详情同结构，直接使用返回的 `editVersion`，无须再 GET。若表单仍有未保存输入，保留本地输入。封面绑定素材，单独换封面不会自动创建草稿。

```ts
// file 为用户选择的 File，直接发送二进制，不包 FormData
const result = await request.put(`/media/${id}/cover`, file, {
  params: { editVersion: draft.editVersion },
  headers: { 'Content-Type': file.type }
})
draft = result.data
```

更换封面后可在封面地址后加 `?v=新editVersion` 刷新图片缓存。

- 作者预览用 `POST /api/media/{id}/play`。管理员待审预览用下节的授权接口。成功后浏览器自动接收限定视频路径的 HttpOnly Cookie，有效期 1800 秒，随后再加载封面和播放器。不要把凭证拼进 URL。私密视频列表建议只为可见卡片申请封面授权。
- 同源路径为 `/api/media/{id}/content/cover`、`/api/media/{id}/content/master.m3u8`（hls 为 true）和 `/api/media/{id}/content/stream`（MP4，可 Range）。公开版可直接使用 `GET /api/media/videos/{id}` 返回的 `coverUrl`、`playbackUrl`、`streamUrl` 和 `tags`。

## 4. 视频审核

需要角色 2。管理员可以审核自己上传的视频，审核记录保留实际操作人。视频审批只读取送审快照，作者保存的未送审修改不会出现在审核详情里。

| 功能 | 请求 | 说明 |
| --- | --- | --- |
| 视频专用队列 | `GET /api/media/admin/reviews?status=pending&page=1` | 可选 pending、approved、rejected。每页 20 条，返回 items 和 more |
| 审核详情 | `GET /api/media/admin/reviews/{id}` | 返回当前待审、已通过或已驳回的视频资料 |
| 预览待审视频 | `POST /api/media/admin/reviews/{id}/play?version=N` | 使用详情中的 reviewVersion，撤回、重提后凭证失效 |
| 通过、驳回、下架 | `POST /api/media/admin/reviews/{id}` | 使用下面的 JSON，成功返回 true，刷新队列 |

详情和专用队列条目含 `id, authorId, title, topic, summary, tags, duration, hls, reviewStatus, publicationStatus, reviewVersion, submittedAt, reviewedAt, reviewerId, reviewReason`。送审和审核时间为毫秒，`duration` 为秒。已撤回记录在统一列表仅供查看摘要，不能继续审核。

```json
{"version":1,"action":"reject","reason":"请补充素材来源"}
```

待审可 approve 或 reject，已公开可 remove。驳回和下架均需填写原因，最长 300 字符。**使用审核员实际预览时的 reviewVersion**，与作者的 editVersion 分开。若版本变化，重新打开详情和预览，不能用新版本号自动重放旧审批。

## 5. 异常与联调

| 状态 | 建议 |
| --- | --- |
| 400 | 检查必填的版本参数、状态筛选、分页和 JSON 格式 |
| 401 / 403 | 需要登录、无审核权限或预览凭证失效。后者重新申请播放授权 |
| 404 | 稿件不存在、已删除、无权访问，或当前没有可审核的版本 |
| 409 | 保留本地输入，重新读取版本和状态，提示用户确认后再提交。不要自动覆盖 |
| 413 / 422 | 检查文件大小、分片校验、封面格式、标题、分类、标签或审核原因 |

联调至少用两个不同账号。作者保存草稿后刷新检查续编，另一账号检查无法读取。作者送审后由管理员预览并驳回，作者修改重投，管理员通过后访客验证播放。最后验证保存修改不影响公开版、丢弃修改保留原视频、撤回后访客无法继续请求。

## 6. 服务部署

按顺序执行到 `089_video_analysis.sql`（含 087、088），再刷新数据库授权，同步更新 blog、media 与前端。088 增加下架标志、生成列并更新 `video_workspace` 视图。部署前确保迁移镜像包含 089，即使未启用视频分析，媒体查询也依赖新增字段。博客运行账号对 `video_workspace` 仅需 SELECT，无需访问 `media_item`。Docker 完整启动时由 migrate 与 database-permissions 处理，已有本地独立账号可在迁移后用 `scripts/provision-auth-database.py --refresh-video-grants`。原有已发布视频保持公开。此文档不要求修改数据库中的已有稿件。
