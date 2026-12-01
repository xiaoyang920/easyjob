# 服务边界与运行方式

```mermaid
flowchart LR
  Browser[浏览器 / Vite :3000] --> Gateway[Gateway :8090]
  Gateway -->|登录 / 续签| Auth[Auth :8081]
  Gateway -->|签名内部身份 / HTTP / SSE / WebSocket| Blog[Java 博客 :8080]
  Blog <-->|Triple / gRPC Protobuf| Agent[Python Agent :50051]
  Gateway -.-> Nacos[Nacos :8848 / :9848]
  Blog -.-> Nacos
  Agent -.-> Nacos
  Auth -.-> Nacos
  SearchIndex[Search-Index] -.-> Nacos
  Blog --> BlogTables[博客业务表]
  Agent --> AgentTables[会话 / 运行 / 记忆表]
```

当前是独立进程、统一入口、注册发现与服务数据边界，MySQL 仍使用同一实例和库。线上应进一步按表授予独立数据库账户；迁移与评测脚本可用专门的维护账户。没有配置跨机 TLS、高可用 Nacos 集群或自动扩缩容。

## 数据与调用

| 所属服务 | 数据 / 能力 | 对方访问方式 |
| --- | --- | --- |
| Java | 用户、公开文章、草稿与版本、文章索引任务、阅读进度 | BlogRpc：有界公开查询、草稿读写、保存回执及维护命令 |
| Python | 会话、消息、运行事件、Checkpoint、画像、记忆、Agent 后台任务 | AgentRpc：聊天、历史、记忆管理、指标查询及管理命令 |

前端传入的用户 ID 不作为服务身份。Java 验证登录态并保留最终业务权限校验，两端 RPC 校验同一个至少 32 字节的 `AGENT_SERVICE_KEY`。查询类型使用固定白名单，无任意 SQL 参数。公开文章查询只返回已发布、未删除且阅读等级为 0 的文章；私有草稿按所有者读取。Java 手写 SQL 统一放 Mapper XML。

## 网关行为

- Gateway 的固定路由从 Nacos 选择健康的 Auth、Blog 或 Agent 实例。文章和上传路径发往 Blog，Agent API 与浏览器连接发往 Agent，认证公开接口发往 Auth。
- 新统一认证模式检查 Auth 的 RS256 JWT 与在线会话状态，再签发目标服务内部身份。刷新与退出使用 Auth 的 Cookie 流程；显式旧模式仍保留 HS512 兼容。身份认证不会替代业务资源授权，详见 [统一认证](unified-auth-service.md)。
- 清理客户端伪造的内部身份与转发头，生成 `X-Request-Id`。
- Redis 原子计数按用户（匿名按直连 IP）限流：普通 API 300 次/分钟、认证接口 20 次/分钟、AI 启动/恢复 12 次/分钟。停止、历史和事件订阅使用普通配额。上传文件读取跳过计数；Redis 不可用返回 503。
- 博客 API 与 AI 执行请求分别熔断，停止及历史查询不受 AI 熔断影响，WebSocket 不计入慢请求。熔断窗口 20 次，至少 10 次请求后统计；失败率达到 50% 打开 15 秒，半开允许 3 次探测。未提交的故障响应返回 503，已开始的流不改写正文。HTTP 超时 330 秒，正常长流不会按普通短请求计为慢调用。
- 写操作没有网关或 RPC 自动重试。SSE 按原始帧转发，WebSocket 原样代理。

## 注册发现与部署

默认启动使用 Nacos 3.3，Java 与 Python 使用官方 SDK。实例变化推送立即更新内存快照，后台每 5 秒直查 Nacos 对账。服务端确认空名单时立即摘除实例。断连期间最多沿用最后一次有效快照 30 秒，超时停止新调用。Gateway 和 Search-Index 同样受该期限约束。RPC 按用户稳定选点，已有调用持有连接租约，写操作不自动重试。

公开认证路由经过 Nacos。Gateway 的在线会话检查和 JWKS、Blog 与 Agent 的 Auth 内部客户端仍使用各自配置的直连地址。

| 配置 | 含义 |
| --- | --- |
| `SERVICE_DISCOVERY_ENABLED` | 启用 Nacos。关闭后仅用于显式直连测试 |
| `EASYJOB_NACOS_SERVER_ADDR` / `EASYJOB_NACOS_NAMESPACE` / `EASYJOB_NACOS_GROUP` | 注册中心地址、命名空间和分组 |
| `EASYJOB_NACOS_USERNAME` / `EASYJOB_NACOS_PASSWORD` | 客户端登录凭证 |
| `EASYJOB_NACOS_ADVERTISE_IP` | 实际可访问的注册地址。Windows 进程使用本机回环地址，容器使用内部地址 |
| `BLOG_RPC_BIND` / `BLOG_RPC_PORT` | Java 内部监听，默认 127.0.0.1:20881 |
| `AGENT_RPC_BIND` | Python 内部监听，默认 127.0.0.1:50051 |
| `AGENT_HTTP_PORT` | Python 注册的 HTTP 端口，应与 uvicorn 一致 |
| `GATEWAY_BIND` / `GATEWAY_PORT` | 网关监听，默认 127.0.0.1:8090 |
| `JWT_SECRET_KEY` | 仅旧模式使用的共享 JWT 密钥；新模式使用 Auth/Gateway 分离的 RSA 密钥 |
| `GATEWAY_API_LIMIT` / `GATEWAY_AUTH_LIMIT` / `GATEWAY_AI_LIMIT` | 每分钟配额 |
| `VITE_API_PROXY` | Vite 后端入口，默认 http://127.0.0.1:8090 |

本地 Nacos 使用持久化卷和回环端口。主 Compose 的注册中心只在容器网络内提供服务。跨机器部署需配置受控网络、TLS、权限和可靠的 Nacos 集群。WebSocket 使用 Redis Pub/Sub 分发到各 Java 节点；消息和未读状态以 MySQL 为准，断线后按消息游标补取。Pub/Sub 本身不提供持久消息重放。

## 草稿保存的跨服务边界

1. Agent 在会话/运行锁内检查当前执行代次、取消状态及审批哈希，持久化保存意图，签发 120 秒有效的许可，绑定用户、run、文章、正文哈希、草稿版本和乐观锁。
2. Java 校验许可，在一个 20 秒本地事务中预留 `article_agent_save_receipt`、写草稿、完成回执。同 run 的相同保存返回原结果，不重复创建；修改内容或越权调用被拒绝。
3. Agent 写回保存结果。网络超时保留“结果待核对”的意图，不换实例重试写入；维护任务查询 Java 回执，确认成功后回填。无回执且许可过期超过 30 秒才结束未完成保存。
4. 取消发生在意图预留前会阻止保存；预留后返回“正在保存”，不能声称已取消已经开始提交的写操作。签名许可不返回浏览器。

## 验证

- `mvn -pl services/blog-service -am -Dsurefire.failIfNoSpecifiedTests=false "-Dtest=!EasyjobApplicationTests" test`：Java 业务、Mapper、签名许可和发现测试。
- `mvn -pl services/gateway -am test`：身份头、JWT、限流、Redis 故障、熔断及无重试。
- `python scripts/run-agent-offline-tests.py`：禁止网络访问的 Python 回归及边界校验。
- `python scripts/checks/service-split-smoke.py`：本机真实网关、Nacos、前端代理、双向 RPC、事件 SSE 与 WebSocket 握手，不调用模型。
- `python scripts/checks/draft-commit-smoke.py`：临时草稿夹具验证许可、取消、幂等保存及回执，自动清理本次夹具。
- GitHub integration 工作流用真实 Agent SQL 查询 peer，禁用模型与后台 worker；Java、网关、Nacos 和浏览器真实运行。

新统一认证模式不能通过将 Vite 直接指向 Blog 绕开网关；Blog 会拒绝没有可信内部身份的外部请求。认证模式回滚需同步切换配置、清理旧会话并重新登录，不回滚已经生效的密码或封禁等安全变更。服务发现回退只影响 RPC 地址选择，不取消认证要求。

本地修改网关后可运行 `powershell -NoProfile -ExecutionPolicy Bypass -File scripts/restart-gateway.ps1 -Build`。脚本先在独立输出目录完成构建，成功后只替换并重启核对过的网关进程，构建失败保留正在运行的服务。
