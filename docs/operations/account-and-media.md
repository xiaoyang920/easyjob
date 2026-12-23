# Agent 账号操作与私有媒体库

## 账号操作

使用默认的 `native_stream` 模式和已登录账号。可以从 AI 对话里提出「收藏文章 42」「取消关注用户 17」「将这条通知标为已读」「把我的简介改成……」「列出我的装扮，戴上其中的……」等请求。查询装扮不需要审批。变更一次只执行一个动作，目标不明确时应先查询。聊天里的确认卡片会列出目标编号和修改内容，点击确认后提交。资料支持昵称、简介、学校和空间公告。标为已读只支持单条通知。佩戴操作只使用账号已有的装扮，不代购。

- 启用账号写操作需要 `AGENT_PRIVATE_TOOLS_ENABLED=true` 和 `AGENT_ACCOUNT_WRITES_ENABLED=true`。后者设为 `false` 可单独关闭写操作。收藏和通知仍受各自功能开关限制。
- Agent 复用检查点审批，预览和审批标识绑定本轮用户、运行和完整参数。批准后先写入防重记录，再用当前执行令牌和 30 秒有效的签名调用 Blog。Blog 校验委托身份、运行与签名，在同一事务中写入 `blog_account_action` 并调用原业务服务。运行编号和审批编号均唯一。远程结果不确定时先检查实际业务状态，系统不会自动重发。
- 数据库迁移 `073_blog_account_action.sql` 由现有迁移器加载。Windows 已有项目首次升级运行 `./scripts/start-local.ps1 -Migrate`，脚本同时刷新已登记的本地 Blog 账号权限。单独刷新用 `services/python-agent/.venv/Scripts/python.exe scripts/provision-auth-database.py --refresh-action-grants`。其他部署需为 Blog 账号提供该表的 SELECT、INSERT 权限，并同时更新 Agent 与 Blog 的 RPC 契约。
- 新增写操作时在 `app/tools/account_actions.py` 登记独立的类型、权限和确认文案，并在 Blog 的 `AgentAccountService` 实现对应分支。私有查询继续使用 `@agent_tool`，不能用只读工具绕过审批。

## 我的媒体

登录后从自己的个人空间进入「我的媒体」，或访问 `/my-media`。支持上传、暂停、刷新后选择原文件续传、查看处理进度、私有播放及删除。上传校验依赖浏览器 Web Crypto，需 HTTPS 或本机回环地址。每片 4 MiB，每个文件上限 512 MiB 和两小时，每账号最多 100 个文件、累计原文件大小 2 GiB。待续传和失败记录也计入配额，可以手动删除。

### Java 媒体服务

- JDK 21、Spring Boot、MyBatis XML。网关从 Nacos 发现 `easyjob-media`，也可以用 `EASYJOB_MEDIA_URL` 显式指定目标。服务监听 8085，`GET /health` 返回运行时和健康状态。接口保留 `/api/media`，校验网关签名、受众、方法和路径。
- MySQL 迁移 `074_media.sql` 创建 `media_owner` 与 `media_item`。上传按账号限制配额，分片按媒体行锁和 SHA-256 校验顺序与重试。Redis 只保留播放票据的摘要与文件编号，HttpOnly 票据有效期 30 分钟。播放前再次确认记录可读，删除后原票据立即失效。HTTPS 部署使用 `MEDIA_SECURE_COOKIE=true`。
- RabbitMQ 分发任务编号。MySQL 保存任务状态，每次领取使用独立产物路径，每 30 秒续租。租约过期、存储读写失败或转码超时后，任务保留分片，按 5 秒、30 秒退避，共尝试三次。无法解析的文件和明确超限的素材会直接失败并清理分片。每个实例默认并行处理两件，通过 `MEDIA_WORKERS` 调整。
- 最终失败时向 `MEDIA_QUEUE` 对应的 `.dead` 队列发布通知，最多保留 7 天、1 万条。收到 RabbitMQ 确认后更新数据库，消费者可用消息 ID 去重。管理员打开 `/admin?section=media` 按状态查看任务、逻辑存储用量、进度和失败原因，可将已通知且分片保留的失败任务重新排队。列表不公开文件名或播放链接。
- FFprobe 检测流，FFmpeg 生成 H.264 MP4（限制在 1920 × 1080 内）、JPEG 封面，以及按画面短边选择的 360p、720p 和转码最高档，去重且不放大。HLS 每档一个 TS 对象，通过字节范围播放。支持 hls.js 的浏览器可以切换清晰度，原生 HLS 由浏览器自动选择，播放失败时回退 MP4。已有未生成 HLS 的视频继续播放 MP4。音频转为 AAC/M4A。播放支持单段 Range 和 HEAD。转码成功后清理上传分片，请另外备份原件。

### 启动与存储

Windows 本地启动脚本会运行 `scripts/prepare-media.py`，执行迁移 074、075，生成专用媒体账号和忽略提交的 `temp/media-runtime.yml`。需要 FFmpeg 和 ffprobe 在 PATH 中。可用 `-SkipMedia` 跳过。日志在 `logs/media.*.log`。旧 SQLite 库如有内容，先保留原目录并迁移，脚本会拒绝直接切换。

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
