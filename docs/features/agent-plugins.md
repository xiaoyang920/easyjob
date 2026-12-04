# AI 插件一期

智能助手侧栏的「插件」页提供 GitHub 仓库资料插件。用户启用后连接自己的 GitHub 账号，即可在 AI 对话中查询仓库的 Issue、PR 和分页的 PR 文件变更。GitHub 原始链接随回答中的引用展示。

## 配置

1. 注册一个 GitHub App。仓库权限设为只读 Metadata、Issues 和 Pull requests。将 App 安装到用于验收的仓库，访问范围由安装记录和用户权限共同约束。
2. 把站点的完整 `/ai-plugins/callback` 地址加入 GitHub App 的用户授权回调。站点使用 HTTPS，本机回环测试可用 HTTP。
3. 应用数据库迁移 `056_agent_plugin_connections.sql`，重新执行项目现有的数据库运行账号授权脚本。Compose 启动流程会先运行迁移和授权。
4. 按 [Agent 环境模板](../../services/python-agent/agent-runtime.env.example) 设置 GitHub App Client ID、客户端密钥和回调地址。为 `AGENT_PLUGIN_KEYS_JSON` 配置一个从密钥 ID 到 32 字节随机密钥 Base64 值的映射，设置对应 `AGENT_PLUGIN_ACTIVE_KEY`。切换活动密钥后保留旧密钥，现有记录读取时仍需要旧密钥。
5. `AGENT_GITHUB_MCP_URL` 默认指向 GitHub 官方只读 MCP。自定义地址属于部署端配置，应选能验证 GitHub App 用户访问令牌、支持相同工具契约的可信 HTTPS 服务。
6. 重启 Agent，在两个独立账号中打开插件页面。分别启用、授权，并用「整理指定仓库本周合并的 PR」验证。停用后，后续工具调用应被拒绝。解除连接会清除 EasyJob 保存的凭证和未完成的授权，保留插件启用状态，用户可以直接换号连接。GitHub 侧的 App 安装由用户在 GitHub 管理。

## 执行边界

Main 仍使用 `call_tool`。开场只展示已授权插件的名称和用途。Main 需要某个插件时先调用 `discover_plugin_tools`，后续决策才看到该插件的工具和参数定义。载入记录绑定当前运行和授权连接，换连接或新一轮任务需重新载入。服务端按工具清单校验参数，运行节点再次检查账号归属和授权，按当前连接发送 HTTP MCP 请求。工具结果中的正文、标题和 diff 片段均作为外部资料。PR 文件每页最多五项，每项只提供限长 diff 片段。结果标记为私有上下文，适用既有会话权限及结果复用限制。

不配置 GitHub 变量时，目录展示插件暂不可用，模型使用既有的无插件决策结构。测试入口为 `services/python-agent/tests/test_agent_plugins.py`。

## 后台发布通用 MCP 插件

应用数据库迁移 `057_agent_mcp_plugin_catalog.sql`，并重新执行项目的数据库运行账号授权。部署支持目录管理的 Agent 后，管理员可在「管理后台 → MCP 插件」读取工具、勾选并发布。之后发布新版或下架即时生效，无需重启。

首版通用目录支持无需凭证的公网 HTTPS Streamable HTTP 服务及受限的对象参数 Schema。目录只允许管理员选择服务标注为只读的工具。后台发起连接前会检查域名解析结果，连接固定到校验过的公网地址并验证原域名证书。OAuth 和私网服务继续走各自的专用集成。

用户在「智能助手 → 插件」启用后，Main 先看到简短目录，用到插件时才读取发布版工具定义。服务地址变化需要用户重新启用。管理员发布新版或下架后，已载入旧版本的工具调用会重新校验。

## GitHub 续签和数据库权限

迁移 `058_agent_plugin_refresh_lease.sql` 增加跨实例续签租约。数据库事务只用于取得租约和保存结果，GitHub HTTP 请求在事务外进行。解除连接会清除租约和凭证，旧续签结果无法写回；停用插件可以即时完成，已轮换的凭证保留给之后的重新启用。

部署和本机的数据库授权脚本会探测插件表的读写权限。Agent 运行账号应能访问，其他运行账号必须被拒绝。
