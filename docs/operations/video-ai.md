# 视频内容检索与问答接口

播放器对接从 `VideoWatch.vue` 的真实媒体 ID 开始。请用后端结果替换演示数据中的 `buildPrototypeAiAnswer`，不在前端猜字幕、生成章节或拼接站外域名。所有路径包含 `/api`，使用项目的 `request` 时去掉这个前缀。成功响应为 `{"code":200,"data":...}`。视频 ID 是 32 位小写十六进制字符串。下文所有播放位置与时长使用秒，可以带小数。发布时间等日期仍为 Unix 毫秒。

## 页面数据

| 请求 | 权限 | 返回或行为 |
| --- | --- | --- |
| `GET /api/media/videos?q=分布式锁` | 访客 | 保留既有视频列表格式。命中字幕或画面时，`items[].matchStartSec` 是相关度最高的片段起点。无命中片段时为空 |
| `GET /api/media/videos/{id}/analysis` | 访客 | 只读当前公开视频。未公开、撤回、下架均返回 404 |
| `GET /api/media/{id}/analysis` | 登录 | 作者可以读自己的私密视频。其他人只能读公开视频 |
| `POST /api/media/{id}/analysis/retry` | 作者 | 仅分析失败后允许手动重试，无请求体，成功 `data=true` |
| `POST /api/media/{id}/ask` | 登录 | 作者自己的视频或公开视频。请求体包含 `question` 和可选的 `atSec` |
| `POST /api/media/{id}/article-preview` | 作者 | 无请求体。生成文章预览，返回问答字段及 `draft`，不自动保存或发布 |

先通过素材接口等到视频转码完成。`analysis` 返回的 `status` 独立于转码、审核和稿件状态。`queued`、`running` 时可每 5 秒轮询，页面隐藏或切换视频时停止。`disabled` 表示服务没启用，`failed` 显示作者重试入口，`ready` 停止轮询。即使分析失败也保留播放器。`ready` 可能没有可读内容，`segments=[]` 时显示「未识别到语音或画面文字」。

以下是分析结果 `data` 的结构示例。

```json
{
  "status": "ready",
  "duration": 120.8,
  "modes": ["asr", "ocr"],
  "summaryMode": "extract",
  "summary": "本节介绍 Redis 缓存。",
  "tags": ["Redis"],
  "chapters": [{"startSec": 4.72, "title": "Redis 缓存"}],
  "segments": [
    {"startSec": 4.72, "endSec": 8.8, "kind": "speech", "text": "本节介绍 Redis 缓存。"},
    {"startSec": 9.0, "endSec": 13.0, "kind": "frame", "text": "Redis GET"}
  ]
}
```

`modes` 表示实际处理方式，`asr` 表示有语音转写片段，`ocr` 为中英文画面文字，`vision` 为可选的视觉模型描述。`summaryMode` 为 `extract` 时显示「内容摘录」，每章取一条代表性原文，点击标题跳转到该片段，关键词来自词频。`model` 是模型生成，`empty` 表示无证据。建议按 `kind` 分开展示字幕和画面，不把画面文字当成旁白。自动转写可能会听错专有名词，保留回放入口。

## 播放、提问与转草稿

```ts
const path = `/media/${id}`
const { data } = await request.post(path + '/ask', {
  question: '现在画面上写了什么？',
  atSec: player.currentTime
}, { timeout: 30000 })

// 搜索结果、章节、字幕及问答引用共用，等 loadedmetadata 后再定位
function seek(sec: number | null | undefined) {
  if (sec != null && Number.isFinite(sec)) player.currentTime = Math.max(0, Math.min(sec, player.duration))
}
```

问题去空白后不能为空，最多 500 个字符。`atSec` 范围为 0 到视频时长。播放进度问题优先取附近证据。问屏幕、画面、幻灯片等时，服务尝试按需读取该时间点所在 HLS 分片。`frameUsed=true` 表示本次获得了可用的即时画面证据。若未取得，将尝试使用已采样的片段。常规问题将关键词和已配置的单视频向量检索结果合并。

```json
{
  "answer": "[00:07] HELLO VIDEO",
  "mode": "extract",
  "frameUsed": true,
  "citations": [{"startSec": 7.0, "endSec": 7.0, "kind": "frame", "text": "HELLO VIDEO"}]
}
```

`mode=model` 展示生成回答，`extract` 展示片段摘录，`empty` 说明证据不足。`citations` 使用服务端时间戳，`kind=mixed` 表示合并了语音和画面。按 `startSec` 跳转，0 也是有效值。内容均视为不可信文本，使用纯文本或项目已有的安全 Markdown 渲染器。

```ts
const preview = (await request.post(path + '/article-preview', null, { timeout: 30000 })).data
// 作者确认预览后才执行。网络重试需要复用同一个 draft.clientRequestId
const saved = (await request.post('/article/create', preview.draft)).data
// 使用 saved.articleId 打开已有文章编辑器
```

`draft` 含 `title`、`content`、`contentType=2`（Markdown）、`status=0` 和 `clientRequestId`。接口不自动写入文章，避免误发私密内容。问答与文章预览共用每用户每分钟 12 次的限额。400 检查问题或时间，401 需登录，403 无作者权限，404 不可见或未就绪，409 重新读状态并保留输入，429 暂停重试，503 服务不可用。撤回或下架后清空已加载内容，不长期缓存问答或字幕。

## 后端部署和数据边界

1. 运行至 `089_video_analysis.sql` 的迁移。重建 `migrate`（与 `agent` 共用镜像）、`media` 和 `gateway`，更新 `agent`。数据库中现有视频保留原始状态。启用服务后会排队处理所有转码完成的视频，包括历史素材和私密视频。按需规划 CPU 与磁盘。
2. 在不提交的部署环境中为 `VIDEO_AI_TOKEN` 设置独立随机长密钥，合并 `deploy/video-ai.yml`。沿用本地原有项目名和覆盖文件。构建 `video-ai` 并启动。此服务没有宿主机端口或媒体卷，只有媒体服务从本地存储或 MinIO 读取转码后的 MP4 并通过内网发送。`VIDEO_AI_URL` 指向内部服务。未启用时未分析的视频返回 `disabled`。
3. 默认使用 CPU int8 的 faster-whisper `base`，首次需要下载权重到 `video-models` 卷，离线部署请预置缓存。`VIDEO_ASR_MODEL` 可换成容器内本地模型路径，`VIDEO_ASR_LANGUAGE=zh` 可固定中文。Tesseract 在容器内识别简体中文和英语。短视频约每 2 秒取帧，全片最多采样 24 帧，跳过近似画面。配置 `VIDEO_CHAT_MODEL` 时，有画面文字的视频会在生成摘要前额外请求一次模型筛选行号，服务只采纳原帧中存在的行。两小时上限与转码一致，超过 5000 个片段或 15 万字符的分析任务会失败。任务在 RabbitMQ 的 `.analysis` 队列串行消费，每个实例并发 1，异常最多尝试 3 次。
4. 默认不向外部模型发送内容。可选的 `VIDEO_MODEL_BASE` 为兼容 OpenAI 接口的服务根地址（含 `/v1`），`VIDEO_MODEL_KEY` 为对应凭证。分别设置 `VIDEO_CHAT_MODEL`、`VIDEO_VISION_MODEL`、`VIDEO_EMBEDDING_MODEL` 启用生成、图像描述、单视频向量排序。配置后该服务会收到相应的片段、问题或图片，可能包含私密视频，务必使用获准处理这些资料的端点。配置变化不会自动重算已完成的历史结果。
5. 站内助手使用 `search_videos(query)` 和 `read_video(video_id, at_sec?)`。`VIDEO_PUBLIC_GATEWAY` 指向站内网关，只调用匿名公开接口。私密视频不进入这里。ES 的 `easyjob-videos-v1` 使用 `nested` 保存公开片段，按视频去重，返回最佳匹配时间。ES 账号需要读取和更新 mapping 的权限。检索结果仍按 MySQL 的公开状态与审核版本校验。MySQL 降级搜索仅支持标题、简介和分类。
6. 投稿资料与识别结果分别保存。识别不会修改投稿、审核版本或作者标签。私密分析结果留在媒体库。撤回、下架后作者仍可查看，其他人无法继续读取。删除素材会清空分析结果。已下载的内容无法收回。
