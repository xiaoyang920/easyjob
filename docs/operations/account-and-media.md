# Agent 账号操作与私有媒体库

## 账号操作

使用默认的 `native_stream` 模式和已登录账号。可以从 AI 对话里提出「收藏文章 42」「取消关注用户 17」「将这条通知标为已读」「把我的简介改成……」「列出我的装扮，戴上其中的……」等请求。查询装扮不需要审批。变更一次只执行一个动作，目标不明确时应先查询。聊天里的确认卡片会列出目标编号和修改内容，点击确认后提交。资料支持昵称、简介、学校和空间公告。标为已读只支持单条通知。佩戴操作只使用账号已有的装扮，不代购。

- 启用账号写操作需要 `AGENT_PRIVATE_TOOLS_ENABLED=true` 和 `AGENT_ACCOUNT_WRITES_ENABLED=true`。后者设为 `false` 可单独关闭写操作。收藏和通知仍受各自功能开关限制。
- Agent 复用检查点审批，预览和审批标识绑定本轮用户、运行和完整参数。批准后先写入防重记录，再用当前执行令牌和 30 秒有效的签名调用 Blog。Blog 校验委托身份、运行与签名，在同一事务中写入 `blog_account_action` 并调用原业务服务。运行编号和审批编号均唯一。远程结果不确定时先检查实际业务状态，系统不会自动重发。
- 数据库迁移 `073_blog_account_action.sql` 由现有迁移器加载。Windows 已有项目首次升级运行 `./scripts/start-local.ps1 -Migrate`，脚本同时刷新已登记的本地 Blog 账号权限。单独刷新用 `services/python-agent/.venv/Scripts/python.exe scripts/provision-auth-database.py --refresh-action-grants`。其他部署需为 Blog 账号提供该表的 SELECT、INSERT 权限，并同时更新 Agent 与 Blog 的 RPC 契约。
- 新增写操作时在 `app/tools/account_actions.py` 登记独立的类型、权限和确认文案，并在 Blog 的 `AgentAccountService` 实现对应分支。私有查询继续使用 `@agent_tool`，不能用只读工具绕过审批。

## 我的媒体

登录后从自己的个人空间进入「我的媒体」，或访问 `/my-media`。支持上传、暂停、刷新后选择原文件续传、查看处理进度、私有播放及删除。上传校验依赖浏览器 Web Crypto，需 HTTPS 或本机回环地址。每片 4 MiB，每个文件上限 512 MiB 和两小时，每账号最多 100 个文件、累计原文件大小 2 GiB。待续传和失败记录也计入配额，可以手动删除。

### 视频首页接口

综合首页、文章推荐和视频推荐统一排序见[统一推荐接口](unified-feed.md)，含个性化、反馈和分页约定。

新投稿页和混合草稿箱请使用 [创作中心接口对接指南](creation-api.md)，其中包含草稿、正式送审、版本冲突、统一列表与管理员审核接口。

通过网关访问，成功响应为 `{"code":200,"data":...}`。视频 ID 为 32 位小写十六进制字符串。**作者和审核人 ID 必须按字符串传递**，避免 JavaScript 精度损失。时间戳为 Unix 秒。

#### 访客列表、搜索和播放

| 请求 | 用途 |
| --- | --- |
| `GET /api/media/videos?sort=recommend&page=1` | 首页推荐。也支持 `sort=latest` 和 `sort=popular` |
| `GET /api/media/videos?q=媒体&topic=教程` | 中文搜索，默认按相关度排序。可叠加作者、分类、最新或热门排序 |
| `GET /api/media/videos?authorId=4017042934638028549` | 个人空间的视频列表，默认最新，`total` 用于显示公开视频数 |
| `GET /api/media/videos?relatedTo={id}` | 播放页相关推荐，排除当前视频，按内容相似度、分类、热度和新鲜度综合排序。可叠加分类，不与关键词、作者、其他排序混用。目标不可见时返回 404 |
| `GET /api/media/videos/{id}` | 公开详情，未通过审核或已撤回返回 404 |
| `GET /api/user/space/names?ids=7,8` | 批量获取昵称，最多 50 个逗号分隔的正整数 ID，返回以作者 ID 为键的昵称映射 |
| `POST /api/media/videos/{id}/view` | 播放器实际开始播放时调用，无请求体。客户端按标签页会话去重，服务端每次成功请求加一 |

列表返回 `data.items`、`data.more`、`data.total` 和 `data.source`。每页 20 条，`page` 从 1 开始，最大 10000，用 `more` 判断能否继续加载。ES 搜索和作者筛选返回总数，其他列表的 `total` 可为空。只展示转码完成且已公开的已审核视频。没有内容时返回空数组。

- `topic` 支持后端、AI、前端、运维、开发、设计、教程、生活、其他。省略时查询全部。`q` 去除首尾空白后最多 100 个字符。
- 首页和视频频道默认使用 `sort=recommend`。不带关键词和作者时，ES 按播放量对数与发布时间衰减综合排序，新鲜度采用 7 天尺度的高斯衰减。支持按 `topic` 筛选，不使用个人浏览历史。
- `relatedTo` 在上述基础上增加标题、标签、简介、字幕和画面文字的相似度打分，并给同分类加分。当前视频的 AI 摘要和前 8 个片段合计最多取 1024 个字符作为补充线索。缺少识别结果时仍可用视频元数据。相似内容不足时用其他公开视频补位。
- 两种 ES 推荐每页最多取 21 条，第 21 条只判断 `more`，仅对前 20 条做同作者打散，`total` 为空。个人空间默认最新，独立的最新、热门和作者列表沿用 MySQL。带关键词默认 `sort=relevance`，标题权重高于简介。
- 视频对象含 `id`、`authorId`、`title`、`topic`、`summary`、`tags`、`publishedAt`（Unix 毫秒）、`duration`（秒）、`views`、`hls`、`coverUrl`、`playbackUrl`、`streamUrl`。地址为同源相对路径。`playbackUrl` 优先 HLS 主清单，`streamUrl` 为 MP4，支持 Range。

#### 素材库兼容接口

以下流程适用于素材库中没有编辑草稿的视频。有草稿时直接 PUT publication 将返回 409，请改用创作中心分步保存与送审。

1. 登录后 `POST /api/media`，提交 `{"name":"demo.mp4","size":12345}`，取得 `data.id`。单文件最大 512 MiB。
2. `PUT /api/media/{id}/chunk?offset=0`，请求体为原始字节，头 `X-Chunk-SHA256` 为该分片的 SHA-256 小写十六进制。按 4 MiB 顺序上传，末片可短。用 `GET /api/media/{id}` 的 `received` 续传，完成后等待 `status=ready` 且 `kind=video`。
3. 可选 `PUT /api/media/{id}/cover?editVersion=N`，使用 `GET /api/media/submissions/{id}` 的 `editVersion`（必填，允许 0），请求体为 JPG / PNG 原始字节，最大 5 MiB。成功返回完整投稿详情，保存响应里的新 `editVersion`。待审或公开时更换封面须先撤回。
4. `PUT /api/media/{id}/publication`，提交 `{"title":"我的视频","topic":"教程","summary":"简介"}`。标题必填，最长 100 个字符。分类必填，简介可选，最长 600 个字符。**成功返回 true 表示已提交审核**。再次提交会更换待审版本，原公开内容立即撤下。
5. `GET /api/media` 和 `GET /api/media/{id}` 返回 `videoTitle`、`videoTopic`、`videoSummary`、`editVersion`、`publicationStatus`、`reviewStatus`、`reviewVersion`、`reviewReason`、`submittedAt`、`reviewedAt`、`publishedAt`。审核状态依次可为 `private`（私密）、`pending`（待审）、`approved`（已公开）、`rejected`（驳回或下架）。转码状态 `status` 单独展示。素材及任务的 `created`、`retryAt` 和视频各项时间戳均为毫秒，`retryAt=0` 表示无重试计划。
6. `DELETE /api/media/{id}/publication` 撤回到私密，保留媒体。上传者可用 `POST /api/media/{id}/play` 预览。

#### 管理员审核

需要角色 2。管理员可审核本人或他人上传的视频。审核队列与转码任务 `/admin/tasks` 分开。

| 请求 | 参数及行为 |
| --- | --- |
| `GET /api/media/admin/reviews?status=pending&page=1` | 支持 pending、approved、rejected。返回 `data.items` 和 `data.more`，每页 20 条。条目含 `id, authorId, title, topic, summary, duration, hls, reviewStatus, publicationStatus, reviewVersion, submittedAt, reviewedAt, reviewerId, reviewReason` |
| `POST /api/media/admin/reviews/{id}/play?version=1` | 待审预览。成功后浏览器收到仅限此视频的 HttpOnly Cookie，最长 1800 秒，版本变化失效。通过同源路径 `/api/media/{id}/content/cover`、`stream` 或 `master.m3u8` 取封面和媒体 |
| `POST /api/media/admin/reviews/{id}` | 请求体示例 `{"version":1,"action":"approve"}`。待审可选 approve、reject，已公开可选 remove。reject 和 remove 必须提交 `reason`，最多 300 字符 |

`submittedAt`、`reviewedAt` 为 Unix 毫秒。`publicationStatus` 区分新驳回（`rejected`）与下架（`removed`），详见[创作中心对接指南](creation-api.md)。`version` 使用本次实际审核的 `reviewVersion`，有冲突必须刷新后重新核对，不得自动重放审批。成功后刷新列表。401 表示需要登录，403 表示权限不足，409 表示版本或状态已变更，422 表示投稿或审核内容不合法。撤回和下架会阻止后续访客读取，已下载或已缓冲的数据无法收回。

#### 视频搜索与推荐运行配置

字幕、画面定位、助手问答及转文章流程见[视频内容检索与问答接口](video-ai.md)。

应用迁移 085、086、`087_video_submissions.sql`、`088_video_publication_status.sql` 和 `089_video_analysis.sql` 后刷新视图授权，再更新媒体与博客服务。升级时已公开且转码完成的视频保持公开，其他媒体保持私密。配置 `MEDIA_ES_URL`，需要认证时另配 `MEDIA_ES_USERNAME` 和 `MEDIA_ES_PASSWORD`，使用仅可创建、读写、更新映射和查看 `easyjob-videos-v1` 索引的专用账号。ES 节点需安装 IK 中文分词插件。

媒体服务以 MySQL 为准，每轮最多同步 12 条含片段的待更新记录，默认间隔 3 秒。首次建索引时回填公开视频，搜索和推荐可能短暂滞后。ES 命中后按 ID 和审核版本回查 MySQL，只返回仍公开的视频。撤回和删除会保留待同步标记直到索引删除成功。

响应 `data.source` 标识实际来源（`elasticsearch` 或 `mysql`）。索引未就绪、ES 超时或分片失败、命中版本失效、请求超出 ES 的 10000 条窗口时，整页切回 MySQL。推荐空结果也会回查 MySQL，按原有热度、时间和作者权重排序，相关推荐优先同分类。关键词搜索降级后使用子串匹配，相关度排序退化为最新优先。翻页时若数据或来源发生变化，顺序也可能变化。

在一次性集成测试环境中，可设置 `VIDEO_RECOMMENDATION_TEST=true` 运行 `MediaIntegrationTests` 的推荐用例。除专用测试库外，还需在测试进程的 `127.0.0.1:9200` 提供带 IK 的独立空 ES 实例。用例会写入 `easyjob-videos-v1`，请勿指向业务索引。

### Java 媒体服务

- JDK 21、Spring Boot、MyBatis XML。网关从 Nacos 发现 `easyjob-media`，也可以用 `EASYJOB_MEDIA_URL` 显式指定目标。服务监听 8085，`GET /health` 返回运行时和健康状态。接口保留 `/api/media`，校验网关签名、受众、方法和路径。
- 视频频道位于 `/?tab=videos`。上传者提交后由管理员审核，公开范围和接口见上文。
- 播放量在播放器首次开始播放时上报，同一标签页的同一视频在会话内只上报一次。列表预览不计入播放量。此数值不代表独立访客数。
- MySQL 迁移 `074_media.sql` 创建 `media_owner` 与 `media_item`。上传按账号限制配额，分片按媒体行锁和 SHA-256 校验顺序与重试。Redis 只保留播放票据的摘要与文件编号，HttpOnly 票据有效期 30 分钟。播放前再次确认记录可读，删除后原票据立即失效。HTTPS 部署使用 `MEDIA_SECURE_COOKIE=true`。
- RabbitMQ 分发任务编号。MySQL 保存任务状态，每次领取使用独立产物路径，每 30 秒续租。租约过期、存储读写失败或转码超时后，任务保留分片，按 5 秒、30 秒退避，共尝试三次。无法解析的文件和明确超限的素材会直接失败并清理分片。每个实例默认并行处理两件，通过 `MEDIA_WORKERS` 调整。
- 最终失败时向 `MEDIA_QUEUE` 对应的 `.dead` 队列发布通知，最多保留 7 天、1 万条。收到 RabbitMQ 确认后更新数据库，消费者可用消息 ID 去重。管理员打开 `/admin?section=media` 按状态查看任务、逻辑存储用量、进度和失败原因，可将已通知且分片保留的失败任务重新排队。列表不公开文件名或播放链接。
- FFprobe 检测流，FFmpeg 生成 H.264 MP4（限制在 1920 × 1080 内）、JPEG 封面，以及按画面短边选择的 360p、720p 和转码最高档，去重且不放大。HLS 每档一个 TS 对象，通过字节范围播放。支持 hls.js 的浏览器可以切换清晰度，原生 HLS 由浏览器自动选择，播放失败时回退 MP4。已有未生成 HLS 的视频继续播放 MP4。音频转为 AAC/M4A。播放支持单段 Range 和 HEAD。转码成功后清理上传分片，请另外备份原件。

### 启动与存储

Windows 本地启动脚本会运行 `scripts/prepare-media.py`，执行迁移 074、075、085、086、087、088、089，生成专用媒体账号和忽略提交的 `temp/media-runtime.yml`。需要 FFmpeg 和 ffprobe 在 PATH 中。可用 `-SkipMedia` 跳过。日志在 `logs/media.*.log`。旧 SQLite 库如有内容，先保留原目录并迁移，脚本会拒绝直接切换。

本机从默认磁盘存储切换到托管 MinIO 时，先备份数据库、媒体文件和运行配置，确认没有转码中的任务并停止媒体服务。将 MinIO 和 mc 放在 `temp/media-bin` 下，在项目根目录执行以下命令。若已有两个可执行文件，跳过 Go 编译步骤。

```powershell
$env:GOBIN = Join-Path (Get-Location).Path 'temp/media-bin'
go install -trimpath github.com/minio/minio@v0.0.0-20260212201848-7aac2a2c5b7c
go install -trimpath github.com/minio/mc@v0.0.0-20251106162529-77f82e18b540
$python = 'services/python-agent/.venv/Scripts/python.exe'
& $python scripts/prepare-media.py
. ./scripts/local-minio.ps1
Start-EasyJobMinio (Get-Location).Path
& $python scripts/provision-media-storage.py --setup
& $python scripts/provision-media-storage.py --migrate
./scripts/start-local.ps1
```

首次迁移为私有桶创建受限账号，逐个复制并回读对象校验 SHA-256，全部通过后切换配置，保留本地原文件。后续正常启动即可。MinIO API 和控制台分别监听回环地址的 19000、19001。请妥善保管 `var/media/minio-local.json`、`temp/media-runtime.yml` 和 `var/media/minio`。不要将密钥提交到仓库，也不要在迁移后直接清空 temp。

Compose 复用 `deploy/Dockerfile.java` 的 media 构建阶段。已有环境在 `deploy/.env` 增加独立的 `MEDIA_DB_PASSWORD`，至少 32 个字符。默认 `MEDIA_STORAGE=local`，对象存于 `MEDIA_DATA/objects`，本机默认 `var/media/objects`，容器使用 `media-data` 卷。仅在单实例使用此模式。

多实例部署请提前准备私有 MinIO 桶，配置 `MEDIA_STORAGE=minio`、`MEDIA_MINIO_ENDPOINT`、`MEDIA_MINIO_BUCKET`、`MEDIA_MINIO_ACCESS_KEY`、`MEDIA_MINIO_SECRET_KEY`。使用专用桶和受限账号，允许查询桶、列举、读写及删除桶内对象。所有副本必须共用同一数据库、队列、Redis 和存储。切换存储前先迁移对象，备份需同时覆盖 MySQL 与存储。

### 测试

在根目录运行 `mvn -pl services/media-service -am verify`。集成测试使用本机独立的 `easyjob_media_test` 数据库，需提供 `MEDIA_TEST_URL`（例如 `jdbc:mysql://127.0.0.1:3306/easyjob_media_test?useSSL=false`）、`MEDIA_TEST_USER` 和 `MEDIA_TEST_PASSWORD`，并启动 Redis 与 RabbitMQ。未设置测试 URL 时跳过集成测试。CI 使用临时服务、临时签名密钥、纯色视频和静音音轨。前端续传测试在 frontend 下执行 `npx playwright test my-media.spec.ts`。

设置 `MEDIA_LOAD_TEST=true` 可额外运行短视频并发测试，输出 `MEDIA_LOAD` 统计。默认测试本地磁盘。测试 MinIO 时设置上文的 5 个存储变量，使用独立的临时桶，避免与业务存储混用。浏览器测试在 frontend 下执行 `npx playwright test my-media.spec.ts media-management.spec.ts`，使用模拟接口验证续传、清晰度菜单与管理操作。
