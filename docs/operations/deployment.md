# 容器部署与备份恢复

此配置启动独立的单机环境，不接管 Windows 一键启动的服务。MySQL、两个 Redis、ES、RabbitMQ、Nacos、Java、Python、网关和前端通过容器网络互通；只向本机发布网页端口 `8088`。Java/Python 使用共享只读/读写上传卷、相同服务密钥及 Nacos 发现，不向公网暴露 RPC 和依赖端口。

## 启动

在根目录执行（Windows 可用 `services/python-agent/.venv/Scripts/python.exe` 代替 `python`）：

```sh
python scripts/deploy.py init-env
# 编辑 deploy/.env，填写模型密钥及邮箱设置。生成的本地密钥不会打印，也不会提交。
python scripts/deploy.py validate
docker compose --env-file deploy/.env -f deploy/compose.yml up -d --build --wait --wait-timeout 600
```

首次启动在空数据库中导入 `deploy/mysql/schema.sql`，再执行现有幂等迁移。已有数据库只执行增量迁移，不重新导入基础结构。基础结构不包含用户数据、管理员密码或真实账号；注册后角色仍按原业务规则管理。迁移任务失败时业务服务不启动。ES 包含与服务器版本一致的 IK 插件、技术词典和查询同义词。

从尚未迁移私信和好友关系的旧数据库升级时，先备份并停写，再用迁移账号执行 `python scripts/migrations/migrate-social.py`。迁移 `027` 会转换存量关系，由这个独立入口执行。

`init-env` 为两个 Redis 生成不同的凭证。升级已有 Compose 部署时，在原 `deploy/.env` 中补充 `REDIS_PASSWORD` 与 `REDIS_STACK_PASSWORD`，使用两个独立的 URL 安全随机值。Compose 会将凭证传给相应客户端，备份命令使用容器内配置的 `REDISCLI_AUTH`。

升级旧部署时，补齐 `NACOS_AUTH_TOKEN`、`NACOS_AUTH_IDENTITY_KEY`、`NACOS_AUTH_IDENTITY_VALUE` 与 `EASYJOB_NACOS_PASSWORD`。已有 Nacos 卷的环境沿用原有凭证。初始化任务先验证登录，首次启动会创建管理员。旧 Consul 容器可在切换验收通过后单独停止，已有数据卷可用于回滚。

Agent 容器默认使用 DeepSeek。若要在聊天页选用 Gemini，在 `deploy/.env` 填写 `GEMINI_API_KEY` 后重建 Agent 容器。`LLM_PROVIDER=gemini` 可把 Gemini 设为默认模型。`GEMINI_MODEL` 和 `GEMINI_THINKING_LEVEL` 分别用于配置模型和默认思考程度。

迁移、数据库授权和 Agent 共用由 `migrate` 构建的镜像。完整启动仍使用上面的命令。单独构建该镜像时，使用 `docker compose --env-file deploy/.env -f deploy/compose.yml build migrate`。

启动顺序依据依赖健康状态和一次性任务成功状态，而不是固定等待秒数，参见 [Docker Compose 启动依赖文档](https://docs.docker.com/compose/how-tos/startup-order/)。镜像构建需要网络，模型、邮箱功能需要自己的有效配置；未配置精排/联网密钥时沿用现有降级行为。`--wait` 检查健康不等同于完成真实模型评测。

前端地址为 `http://127.0.0.1:8088`。同一宿主机并行启动另一套环境时，分别设置 `WEB_PORT`、`EASYJOB_EDGE_SUBNET`、`EASYJOB_EDGE_WEB_IP` 和 `EASYJOB_EDGE_DYNAMIC_RANGE`。Web 的静态 IP 和动态地址段都需位于入口网段内，静态 IP 须位于动态地址段外。基础 Compose 使用持久化的单节点 Nacos，注册中心只在容器网络内提供服务。网页绑定回环地址。本地 HTTP 入口使用非 Secure 登录 Cookie。

### Docker Desktop 整组启动失败

本地更新应用容器时保留 Compose 依赖，不要用 `up --no-deps` 重建。若整组启动时 MySQL 和 `migrate` 同时启动，随后 Auth 报不健康，先核对容器实际保存的依赖。

```sh
docker ps -a --filter label=com.docker.compose.project=easyjob-container --format '{{.Names}} {{.Status}} [{{.Label "com.docker.compose.depends_on"}}]'
```

`migrate` 应等待 MySQL 健康，`database-permissions` 应等待迁移成功，Auth 应等待权限初始化、Nacos 初始化、Redis 和 RabbitMQ。若这些依赖缺失，确认本地没有进行中的任务且镜像已构建后，在仓库根目录按完整依赖重建受影响的容器。以下操作会短暂停服，保留数据卷。

```sh
docker compose --env-file deploy/.env -f deploy/compose.yml create --no-build --pull never --force-recreate migrate database-permissions auth blog search-index excel gateway web agent
docker compose --env-file deploy/.env -f deploy/compose.yml stop
docker compose -p easyjob-container start --wait --wait-timeout 300
```

复查依赖及状态。四个一次性任务 `upload-init`、`nacos-init`、`migrate`、`database-permissions` 正常完成后应为 `Exited (0)`。

## 飞书 CLI 连接器

Agent 镜像包含固定版本的官方 `lark-cli`。插件审核通过并添加后，用户从「AI 连接器」发起连接，在飞书网页完成个人应用初始化和用户授权。EasyJob 按用户加密保存凭据，调用 CLI 时使用当前账号权限。首次连接的两个确认步骤都在飞书网页完成。之前通过站点级飞书应用或远程 MCP 绑定的用户需重新连接。 [飞书 CLI 官方说明](https://github.com/larksuite/cli#quick-start-ai-agent)

飞书连接需要现有的 `AGENT_PLUGIN_ACTIVE_KEY` 和 `AGENT_PLUGIN_KEYS_JSON`。对于限制创建个人应用或授权所需权限的组织，飞书会拒绝相应操作。

## HTTPS 单机部署

使用 `deploy/compose.prod.yml` 启用 HTTPS、ES 与 Redis 鉴权、Secure Cookie 和容器资源限额。

- `EASYJOB_PUBLIC_ORIGIN` 填写完整的 HTTPS 源，例如 `https://blog.example.com`。非标准端口应写在源里。
- `EASYJOB_TLS_DIR` 指向含 `fullchain.pem` 和 `privkey.pem` 的证书目录。容器用户 UID/GID 101 需要读取这两个文件并访问目录。
- `ES_PASSWORD`、`REDIS_PASSWORD`、`REDIS_STACK_PASSWORD` 使用独立密码。首次引导由 `init-env` 生成。已有 ES 安全索引时，应使用索引中已有的密码或执行 Elasticsearch 密码重置流程。

```sh
docker compose --env-file deploy/.env -f deploy/compose.yml -f deploy/compose.prod.yml up -d --build --wait --wait-timeout 600
```

跨宿主机部署需规划 Nacos 集群、服务权限和 TLS。扩容 Agent 时，为每个副本配置独立的 `AGENT_SNOWFLAKE_WORKER_ID`，保证其 HTTP 和 RPC 地址可区分。IP 城市库可用 `EASYJOB_IP_LOCATION_DATA_DIR` 指向持久化目录。

数据库迁移通过私有 MySQL Unix socket 执行，迁移后授予各运行账号所需权限。授权任务会锁定旧 Compose 引导账号 `easyjob@%`。如果独立客户端仍使用这个账号，应在升级前迁移到各自的账号。Excel 容器系统时区为北京时间，任务租约继续使用 UTC。

通过域名或非回环 IP 访问时，在 `deploy/.env` 中设置 `EASYJOB_WEBSOCKET_ALLOWED_ORIGINS`，填写浏览器地址的协议、主机和可选端口，例如 `https://blog.example.com`。多个地址用逗号分隔。Docker Compose 默认允许 `WEB_PORT` 对应的 `localhost` 和 `127.0.0.1` 网页地址。直接运行 Blog 时也可用同一个环境变量配置，默认允许这两个主机的 Vite `3000` 端口。

启用聊天的 IP 城市估算时，开发环境在仓库根目录执行 `python scripts/fetch-ip-location-db.py`，生产环境执行 `python scripts/fetch-ip-location-db.py --output deploy/data/ip-location`，然后启动或重启网关。脚本下载 IPv4 和 IPv6 的 [ip2region 离线库](https://github.com/lionsoul2014/ip2region/tree/v3.16.0/data) 并校验 SHA-256。Compose 只读挂载相应目录。没有库、地址是本机或内网、或者没有城市记录时，聊天会在需要时询问城市。

Nginx 向网关传递其连接来源地址，网关只从配置的 Web 代理地址接收这个字段。若 Nginx 前面还有 TLS 或 CDN 代理，需要在 Nginx 配置 `set_real_ip_from` 和 `real_ip_header`，仅信任实际代理地址及其覆盖写入的头。否则网关拿到的是代理地址。在独立部署中可用 `GATEWAY_TRUSTED_CLIENT_IP_PROXIES` 配置直接连接网关且负责覆盖写入 `X-Easyjob-Client-IP` 的代理 IP 列表。网关在登录后的聊天提交中只传递签名的城市标签，原始 IP 不传给模型。

## 网关限流

网关使用 Spring Cloud Gateway 的 `RequestRateLimiter` 和 `RedisRateLimiter`。在鉴权前后分别调用过滤器，同一个逻辑配额跨路由、跨实例共享。每分钟 N 次表示每秒补充 N 个令牌，每次消耗 60 个，默认能积累一分钟额度，普通 API 的突发量单独设定。令牌按 Redis 的秒级时间补充，任意滑动 60 秒内的请求总数可能超过 N。配置依据和测试边界见[本地压测报告](gateway-load.md)。

- 统一鉴权前，每个来源 IP 的入口速率为 `max(3 × GATEWAY_API_LIMIT, GATEWAY_AUTH_LIMIT)`，默认每分钟 900 次。
- 鉴权后按已校验的用户 ID 或匿名 IP 分配。普通请求和后台状态轮询各有独立的 `GATEWAY_API_LIMIT` 配额，默认各 300 次。认证接口默认使用 `GATEWAY_AUTH_LIMIT=20`。登录与续签规则见下节。
- AI 开始、流式对话和恢复请求先消耗普通配额，再消耗 `GATEWAY_AI_LIMIT`（默认 12 次）。取消不消耗 AI 配额。
- 普通 API 的 `GATEWAY_API_BURST` 默认 35 次，实际突发量取它和每分钟配额的较小值。设定值至少要能容纳一秒补充量，调高每分钟配额时需同步核对。后台轮询和认证不使用此突发值。
- 两种鉴权模式都在个人限流后、签名和转发前检查所属服务的共享桶。每个桶按秒补充，最多积累一秒额度，每次消耗一个令牌。网关健康检查不经过业务路由。WebSocket 和 SSE 只计建连，HLS 分片各自计一次请求。

| 网关路由和用途 | 配置项 | 跨实例合计 QPS |
|---|---|---:|
| 博客读，含列表、推荐、视频评论读取、博客 WebSocket、文章浏览上报 | `GATEWAY_BLOG_READ_QPS` | 300 |
| 博客写，含保存、发布和评论 | `GATEWAY_BLOG_WRITE_QPS` | 50 |
| 认证和账号管理 | `GATEWAY_AUTH_QPS` | 50 |
| 媒体上传、播放和视频检索 | `GATEWAY_MEDIA_QPS` | 75 |
| Agent HTTP 和浏览器 WebSocket | `GATEWAY_AGENT_QPS` | 25 |
| 站内搜索子额度，包含在博客额度内 | `GATEWAY_SEARCH_QPS` | 175 |

按匹配的网关路由归类。博客的 GET、HEAD、OPTIONS 和 POST `/api/article/{数字ID}/view` 走读桶，其他方法走写桶。`/api/search` 及子路径先检查搜索桶，再检查博客桶。后者拒绝时不退还已用的搜索额度。网关内部的会话校验和服务间直连调用不经过这些路由桶。各桶互不借用，个人和来源限制仍可能先触发。

升级时请将原 `GATEWAY_GLOBAL_QPS` 迁移为上表中各服务的正整数配置。旧变量已停用。默认独立额度合计 500 QPS，搜索不叠加。该值没有经过全部服务同时满载的验证，生产部署前应按实际负载设定。

- 超限返回 JSON 429，秒级共享桶提示 `Retry-After: 1`，原有分钟配额仍提示 `Retry-After: 60`。Redis 故障或没有有效的剩余令牌数时返回 503。保持框架的限流响应头功能开启，网关在内部读取剩余令牌数，以识别 Redis 异常时的默认放行结果。
- Redis 键为 `request_rate_limiter.{easyjob-配额名.身份摘要}.*`。集群限流使用固定身份，所有副本必须共用 Redis 且配置一致。滚动发布期间旧版总桶和新版服务桶会并存，避免长时间混跑。

## 多人协作时的登录限流

网关按客户端 IP 在 Redis 计数，所有实例共享。直连时使用连接地址。只有受信 Web 代理发送的单个合法 IP 地址才能替代连接地址，代理必须覆盖写入 `X-Easyjob-Client-IP`。如果多名用户共用一个办公出口，网关仍会把他们计入同一份配额。

- `GATEWAY_LOGIN_LIMIT=0` 保持密码登录与验证码等认证请求共用原有的每分钟 20 次配额。零表示沿用原配额。账号本身的密码登录限制仍为每个邮箱 5 分钟 20 次。
- `GATEWAY_REFRESH_LIMIT=120` 单独限制每个 IP 每分钟的续签请求。有效且未临近过期的新版会话打开页面时跳过强制续签。
- 对同一出口集中登录的内测环境，可按实测需要在 `deploy/.env` 设置 `GATEWAY_LOGIN_LIMIT=24`，重建网关容器后生效。正数会为密码登录单独分配额度，验证码、找回密码等仍用原认证配额。此设置适用于该网关所有来源，不能只对某篇文档生效。恢复默认时设回 0 并重建网关容器。

排查 HTTP 429 时先区分登录、续签、验证码及总入口的限制，核对反向代理地址和请求来源。多实例应保持配额一致，切换配置不会立即清除 Redis 已有计数。

## 登录会话 Redis 的 AOF 迁移

主服务 `redis` 使用 `redis-data` 卷，保存登录会话和限流等状态。普通和生产 Compose 共用 `REDIS_APPENDONLY`，缺省为 `no`。新建空卷时建议在首次启动前设置 `REDIS_APPENDONLY=yes`，保留 RDB 并每秒同步 AOF。此开关不影响独立的 `redis-stack`。每秒同步仍可能丢失最近约一秒的写入，恢复时必须重新核验会话。

**已有数据卷不能直接改开关重启。** 以下步骤针对 Redis 7.4，参考 [Redis 持久化与在线切换说明](https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/)。命令应沿用该部署的项目名、环境文件和 Compose 文件。示例在仓库根目录执行，使用生产配置，非生产环境去掉第二个 `-f`。先确认目标容器、数据卷、磁盘空间和可用内存，安排维护窗口暂停登录及其他写入。期间不要重建容器。

```sh
function jobcompose() {
  docker compose --env-file deploy/.env -f deploy/compose.yml -f deploy/compose.prod.yml "$@"
}
jobcompose exec -T redis redis-cli CONFIG GET appendonly appendfsync dir dbfilename
jobcompose exec -T redis redis-cli INFO persistence
jobcompose exec -T redis redis-cli BGSAVE
```

1. 等待本次备份完成，确认 `rdb_bgsave_in_progress:0`、`rdb_last_bgsave_status:ok` 且本次保存时间已更新。将主 Redis 的 RDB 单独复制到受限的卷外备份目录，校验备份。下方常规备份不包含它。若已开 AOF，先核对现有配置与文件，避免覆盖。
2. 在**运行中的**主 Redis 执行 `jobcompose exec -T redis redis-cli CONFIG SET appendfsync everysec`，再执行 `jobcompose exec -T redis redis-cli CONFIG SET appendonly yes`。两条命令都应返回 OK。
3. 反复查看 `jobcompose exec -T redis redis-cli INFO persistence`。确认 `aof_enabled:1`、`aof_rewrite_in_progress:0`、`aof_rewrite_scheduled:0`、`aof_last_bgrewrite_status:ok` 和 `aof_last_write_status:ok`，并核对卷内的 AOF 文件。遇到任何失败先保留运行实例并排查，禁止重启。
4. 在对应的环境文件中持久设置 `REDIS_APPENDONLY=yes`，检查宿主环境变量没有覆盖它，执行 `jobcompose config --quiet`。确认后在维护窗口内执行 `jobcompose up -d --no-deps --wait redis`。复查持久化状态、已有账号会话及协作连接后再恢复写入。
5. 若需要回退，暂停写入并重新生成和校验最新的 RDB，保存卷外备份。在线关闭 AOF 后再同步环境配置。避免直接使用陈旧的 RDB 或旧会话副本，防止恢复已撤销的权限。

## 一致性备份

```sh
# 默认只显示计划，不停止服务
python scripts/deploy.py backup --directory backups/2026-10-17
# 执行：短暂停止本 Compose 项目的网页、网关及业务写入，完成后恢复原先运行的服务
python scripts/deploy.py backup --directory backups/2026-10-17 --execute
python scripts/deploy.py verify --directory backups/2026-10-17
```

备份包含事务一致的 MySQL SQL、上传文件、Redis Stack Checkpoint RDB、ES 文件系统快照及 SHA-256 清单。暂停写入后再导出，保证引用的图片和内容属于同一时间边界；执行中的 Agent 可能按现有关闭逻辑记录为中断，可通过失败恢复入口处理。不会停止本机其他服务。普通 Redis 缓存和 MQ 不复制，恢复后缓存冷启动，可靠任务依靠数据库 Outbox 重新投递；登录续签凭证可能需要重新建立。

各数据源归档完成后恢复写入，随后压缩和校验归档。每个项目使用互斥文件防止同时备份，异常保留未完成目录供检查。需要备份认证密钥时，安装 `age` 并在 `backup` 后传入 `--keys-recipient <age 公钥>`，生成由清单校验的 `secrets.tar.age`。认证密钥由持有私钥的运维人员离线恢复。`.env` 仍应通过机密配置管理系统保存。启用生产覆盖配置的项目在 `backup` 或 `restore` 前传入 `--production`。

## 恢复演练

恢复必须使用**从未使用过的新项目名**，检查包括停止的容器和已存在的数据卷。程序拒绝覆盖来源项目或已有目标，不执行删除旧环境的命令。

```sh
python scripts/deploy.py --project easyjob-restore-20261017 restore --directory backups/2026-10-17
# 在 deploy/.env 中设置不同 WEB_PORT，避免来源环境的网页端口冲突，再执行
python scripts/deploy.py --project easyjob-restore-20261017 restore --directory backups/2026-10-17 --execute
```

程序先校验清单、哈希及归档路径，拒绝目录穿越、软硬链接与特殊文件；只允许上传、Checkpoint 和 ES 快照内容。随后恢复新卷、导入新数据库、恢复 ES 索引，再启动应用。旧项目和数据卷保留。演练后检查文章/图片、关键词和语义检索、草稿箱、历史对话及待审批草稿；审批和保存仍重新验证当前权限与来源版本。

备份恢复工具仅操作这份 Compose 配置创建的环境，不直接适用于既有 Windows 本机数据库。迁移本机数据时，应先做独立备份并导入新容器环境，再使用该工具。
