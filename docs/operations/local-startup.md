# 本机开发服务

前端：http://127.0.0.1:3000；Java：http://127.0.0.1:8080；Python Agent：http://127.0.0.1:8000/health。

依赖：现有 MySQL 3306、Docker Redis Stack 缓存 6379/DB3、专用 Checkpointer Redis 6380/DB0、Elasticsearch 9.2.4（IK）9200、RabbitMQ 5672。

Checkpoint 容器为 `easyjob-checkpoint-redis`，数据卷为 `easyjob-checkpoint-data`，启用 AOF，端口仅映射到本机。镜像固定到已安装镜像的摘要。旧版 Windows Redis 缺少 Checkpointer 所需的 RedisJSON / RediSearch，当前使用 Docker 中的服务。若 6379 已监听，启动脚本会复用并校验该服务。否则由 `easyjob-cache-redis` 提供普通缓存，只映射本机 6379，数据保存在 `easyjob-cache-data`。

## 启动

在仓库根目录执行：

```powershell
.\services\python-agent\.venv\Scripts\python.exe scripts\prepare-local.py
.\scripts\start-local.ps1
```

启动器默认启动 Excel 导出服务。已有数据库缺少导出任务表时使用 `启动项目.cmd -Migrate`，只调试其他功能时可用 `启动项目.cmd -SkipExcel`。详见 [Excel 导出启动和验收](excel-service.md)。

Blog 的 Tomcat 请求默认使用 JDK 21 虚拟线程。需要临时切回平台线程时，在 PowerShell 中运行 `.\scripts\restart-java.ps1 -BlogVirtualThreads:$false`。Compose 环境可在 `deploy/.env` 中设置 `EASYJOB_BLOG_HTTP_VIRTUAL_ENABLED=false`，再重建 Blog 容器。

已有环境升级空间装扮时，先停止 Blog、Python Agent 和 Excel，再运行 `启动项目.cmd -Migrate` 应用迁移 034 至 040。启动器会刷新本机 Blog 账号所需的空间装扮权限。登录后可在「硬币商城 → 空间皮肤」购买套装或单件，也可直接从「个人空间 → 空间装扮」试穿在售单件和保存已拥有的搭配。已购套装自动解锁其中的单件。日间、夜间、跟随系统由页头按钮切换并在当前浏览器保存。

空间头图免费上传。默认按 16:9 取景，可改为 21:9、3:2 或 4:3，并调整横向和纵向位置。上传保留源图比例，最长边限制为 2560 像素。待审图片仅本人和有审核权限的人员可以预览，访客继续看到之前的头图。在「管理后台 → 空间头图审核」通过后，访客可看到新头图和保存的取景。旧头图可通过重新上传原图提升清晰度。

管理员可在「管理后台 → 装扮商品管理」制作和预览组件，将其单独上架或加入套装，并在商品列表修改名称、价格、顺序和上下架状态。排序值越小越靠前。下架后已有用户可继续使用。组件保存在 `space_dress_part`，套装和单件商品共同保存在 `space_skin`，购买记录继续使用 `user_space_skin`。新的组件使用后台提供的基础样式，可以配置颜色、描边或上传图片，图片由服务端转为 PNG。

「组件列表」支持修改已保存的基础样式、颜色、描边和图片。修改会应用到引用该组件的商品和用户空间。未被商品与用户搭配引用的组件可以删除。

`dress_json` 保存头像框、卡片、图标和横幅纹样的组件编号。空值使用经典样式，迁移 039 为已有套装补齐组件目录，并为这 12 个部件提供可在后台调整的初始单件商品。

| 字段 | 支持的值 |
| --- | --- |
| `cardStyle` | `classic`、`binding`（书脊）、`floating`（柔影）、`postcard`（明信片） |
| `avatarFrame` | `classic`、`wreath`（双环）、`orbit`（光环）、`stamp`（邮票） |
| `iconPack` | `classic`、`library`（书房）、`celestial`（星月）、`postal`（邮局） |
| `bannerPattern` | `classic`、`arches`（弧纹）、`stars`（星点）、`postmark`（邮戳） |

启动器默认在 Blog 就绪后启动索引服务，健康检查地址为 `http://127.0.0.1:8084/actuator/health`。升级已有本地进程时，先停止旧版 Blog，再重新运行启动器，以免旧版和新版同时消费索引队列。启动器将服务密钥和连接配置写入 Git 忽略的 `temp/search-index-blog.yml` 与 `temp/search-index-runtime.yml`，本地日志在 `logs/search-index.*.log`。

部署已有 Compose 环境时，在原 `deploy/.env` 中加入两个独立的随机值 `INDEX_DB_PASSWORD` 和 `SEARCH_INDEX_SERVICE_KEY`，每个至少 32 字节，再用原 Compose 项目重新构建并启动。新环境执行 `python scripts/deploy.py init-env` 时会生成这两项。索引服务的 MySQL 账号只用于取得逐篇索引锁，文章、标签和 Outbox 由 Blog 的内部接口提供。

在本机启动后，可发布一篇测试文章，再修改标题并下架。发布和修改后通过站内搜索检查最新标题，下架后应搜不到。索引服务成功消费时会记录文章 ID，Blog 的 `article_index_outbox` 对应任务会变为 `completed`。GitHub Actions 使用独立数据库和本地 Embedding 模拟服务验收这条链路。

脚本沿用本机已安装的 Java、ES、RabbitMQ、Node；路径可以通过脚本参数覆盖。所有新进程在后台启动，日志保存到 `logs/`。ES 新启动时使用 1GB 堆。RabbitMQ 使用用户进程，无须修改 Windows 服务权限。Java 绑定回环地址，以避开系统网卡对 8080 的占用。

运行前需要已有 `services/python-agent/.env` 中的 MySQL/API 配置；新增密钥与 Redis 覆盖配置写入被 Git 忽略的 `services/python-agent/.env.runtime.local` 和 `temp/application-runtime.yml`。旧 `.env` 已被仓库跟踪，脚本不修改它。脚本不会自动执行数据库迁移或全文索引重建。

若修改 Java 代码，先停止对应的项目 Java 进程再执行 `scripts/start-local.ps1 -Build`。重建旧文章的 HTML 文本块时，停止 Blog 后用 `scripts/start-local.ps1 -Reindex`。Blog 日志中的“HTML块重建排队完成”表示已经写入 Outbox。索引服务随后调用 Embedding API，写入成功后将对应任务标为 `completed`。

Blog 需要重建时，启动器会在 `services/blog-service/` 执行 `clean package`，使用专用构建目录 `services/blog-service/target/local-launcher`，再复制生成的 JAR。删除 RPC 协议消息或 Java 源文件后，普通增量 `package` 可能保留旧的生成代码和类文件，导致编译错误或把已删除的类打入 JAR；清理专用构建目录可避免这类残留。

## Nacos 服务发现

Windows 启动器会启动 Nacos 3.3 并验证登录。首次启动生成的凭证保存在 Git 忽略的 `temp/.env.nacos-local`。已有 Nacos 数据卷时，沿用原来的服务密钥和管理员密码。登录失败时检查该文件与现有数据卷，业务服务会在验证成功后启动。

Nacos 控制台、HTTP API 和客户端 gRPC 分别绑定本机回环端口 18848、8848 和 9848。只启动注册中心时可在根目录运行以下命令。

```powershell
.\services\python-agent\.venv\Scripts\python.exe scripts/prepare-local.py --nacos
docker compose --env-file temp/.env.nacos-local -p easyjob-local-nacos -f deploy/nacos.yml -f deploy/nacos-local.yml up -d --wait nacos
docker compose --env-file temp/.env.nacos-local -p easyjob-local-nacos -f deploy/nacos.yml -f deploy/nacos-local.yml run --rm nacos-init
```

启动器将 `SERVICE_DISCOVERY_ENABLED` 设置为 `true`，并将本机服务注册地址设置为 `127.0.0.1`。手动运行服务时，使用同一个 Nacos 地址、命名空间和分组。默认是 `127.0.0.1:8848`、`public` 和 `EASYJOB`。 [部署与验收](../architecture/service-boundaries.md#注册发现与部署)

Windows 更新 Python Agent 后，先在项目虚拟环境用 `python -m pip install -r requirements.txt` 同步依赖。容器部署由主 Compose 启动 Nacos，凭证设置见容器部署文档。 [容器部署](deployment.md)

## 更新 Agent 依赖

基础版和 Gemini 版各有一份 Python 3.12 锁文件，Windows、Linux 和容器沿用相同的安装入口。修改 `requirements.in`、`requirements-gemini.in` 或 `requirements-tracing.txt` 后，在 `services/python-agent/` 下用 uv 0.11.7 重新生成两份锁文件，并与依赖声明一起提交。

```powershell
uv pip compile --python-version 3.12 --universal requirements.in -o requirements.txt
uv pip compile --python-version 3.12 --universal requirements-gemini.in -o requirements-gemini.txt
```

锁文件会保留仍兼容的版本。要升级特定包，在生成命令中加 `--upgrade-package 包名`。切换依赖配置时建议使用新的虚拟环境，避免保留另一配置独有的包。

## 可选的 Gemini 主模型

Python Agent 默认使用 DeepSeek。本地启用 Gemini 4 Hydrogen 时，在仓库根目录为启动脚本使用的虚拟环境安装可选依赖。

```powershell
.\services\python-agent\.venv\Scripts\python.exe -m pip install -r .\services\python-agent\requirements-gemini.txt
```

在已被 Git 忽略的 `services/python-agent/.env.runtime.local` 中设置 `GEMINI_API_KEY`，再运行 `scripts/restart-agent.ps1`。聊天输入框会列出当前服务已配置的模型，选择对下一轮新消息生效。`LLM_PROVIDER` 决定页面的初始默认项。此接入使用 Gemini Developer API。可用 `GEMINI_MODEL` 和 `GEMINI_THINKING_LEVEL` 覆盖模型和推理档位，Hydrogen 默认使用 `LOW`。

切回时设置 `LLM_PROVIDER=deepseek` 并重启。网页搜索与抓取仍用 DeepSeek Tools 的配置。Embedding、重排和浏览器截图定位保留各自的配置。

在同一个文件中设置 `GEMINI_NEON_ENABLED=true` 可额外启用 Gemini 4 Neon。它使用同一个 `GEMINI_API_KEY`，默认采用低思考档，聊天输入框可切换档位。可用 `LLM_PROVIDER=gemini-neon` 将 Neon 设为初始默认模型。容器部署时在 `deploy/.env` 设置相同的变量。

## 本次数据库升级

全库备份：`temp/backups/20261001-173447/easyjob.sql`。

执行了 `001_message_metadata.sql`、`002_agent_runs.sql`、`003_structured_memory.sql`。迁移保留原有业务数据，版本及校验和记录于 `agent_schema_migration`。以后升级前先备份，再在 `services/python-agent/` 执行：

```powershell
.\.venv\Scripts\python.exe -m app.migrate
```

从 053 起，普通功能迁移放在 `services/python-agent/migrations/` 中，文件名使用 `053_example.sql` 格式。迁移按数字编号执行，编号必须唯一。应用记录和校验和仍由原有迁移器管理。普通迁移应能在部分执行后安全重跑，并使用可按分号拆分的 SQL。需要额外处理的迁移应使用显式入口。

## 已验证

- 前端页面与 `/api/article/list` 代理、Java 文章接口、Python `/health`。
- Checkpointer 真实写入暂停状态，重启 Redis 后由新进程读取并批准恢复，随后清理测试断点。
- DeepSeek 连接及 MainDecision 结构化决策、ES BM25 与 KNN 召回。
- 18 篇公开文章完成 HTML 分块重建，16 个有效文本块；2 篇无可索引正文。
- Python 163 项回归、Java Agent 相关 27 项回归通过。这些是功能测试，不代表模型回答准确率。

当前业务 Skill 定义目录 `services/python-agent/app/skills/definitions` 不存在，Skill 目录为空；本地工具与已配置的 GitHub MCP 工具已加载。

## 2026-10-03 更新

本地已执行到 `007_delivery_and_admission.sql`，包括文章关联会话、运行准入/SSE 补放和私信幂等字段。代码部署前必须在目标数据库执行同一迁移命令；启动脚本仍不替你执行迁移。

运行就绪检查使用 `http://127.0.0.1:8000/health/ready`，它会检查 MySQL、Redis、Checkpoint 所需的 JSON/Search 索引和 ES；`/health` 仅表示服务存活。此次改动及专项测试范围见 [可靠性与性能改进](runtime-reliability-20261003.md)。
