# 工具与技能

## Main 动态加载工具

[工具抽象与重构方案](tool-abstraction-plan.md)记录当前基线、候选改动与灰度验收。下文说明现有实现。

完整原生循环先由 [native_main_agent.py](../../../services/python-agent/app/graph/native_main_agent.py) 根据当前身份、功能开关和来源限制生成候选，再由 [tool_selection.py](../../../services/python-agent/app/graph/tool_selection.py) 决定模型看到的入口。设置 `AGENT_DYNAMIC_TOOLS_ENABLED=false` 并重启 Python Agent 可恢复经过权限过滤的完整清单。旧结构化决策模式和独立浏览器循环沿用原有清单。

- 当前仅 `BUSINESS_TOOLS` 中的只读业务查询按需发现。其余已开放的检索、回读、编辑器、记忆、插件和工作流入口在相同能力边界下保持稳定。工具执行状态由回执和服务端检查处理。
- 兼容模式提供 `search_tools(query)` 和 `execute_tool(name, arguments_json)`。按模型给出的查询匹配工具名、标签和关键词。回执只包含符合权限的候选定义。后续调用先检查本轮是否已发现，再验证真实参数和权限。
- 满足 [native_responses.py](../../../services/python-agent/app/graph/native_responses.py) 的启用条件时，使用原生 `tool_search`，通过 `tool_search_output` 加载定义，模型后续直接调用具体工具。回放时从当前可用目录重新构造定义。
- 发现可与已有的独立查询并行，同批其他调用不能直接使用刚发现的定义。元数据 `schema_count` 记录请求携带的定义数，`deferred_schema_count` 记录延迟的原始定义数，不含因权限被移除的工具。

## 内测工具路由

[tool_router.py](../../../services/python-agent/app/graph/tool_router.py) 在权限过滤之后构建工具视图，负责兼容调用、Responses 回放和隐藏入口校验。以下开关只适用于完整原生循环。默认名单为空，三项试验均关闭。仅在内测 Python Agent 进程设置，修改后重启。以下示例中的 7 是测试账号 ID。

```dotenv
AGENT_TOOL_PILOT_USERS=7
AGENT_RESULT_READ_MODE=batch
AGENT_TOOL_NAMESPACES_ENABLED=true
AGENT_EDITOR_PATCH_ENABLED=true
```

- `AGENT_RESULT_READ_MODE` 默认为 `dual`。选择 `batch` 后只展示 `read_task_results`。传一至四项 `requests`，联网许可仍放在工具参数最外层。旧单项调用会收到纠正回执。目录、引用 ID 和原始任务保持不变。草稿仍依赖本轮已读正文，并由用户确认保存。
- `AGENT_TOOL_NAMESPACES_ENABLED` 仅对动态发现生效。可按 `article`、`account`、`profile`、`topic`、`conversation` 查找已授权查询。分组只用于过滤，执行仍要求具体工具名与匹配的参数。新增业务查询可以在声明上填写 `namespace`。
- `AGENT_EDITOR_PATCH_ENABLED` 允许普通编辑器的一次 `propose_editor_edits` 提交 1 至 8 个操作。每个目标合并成一张建议卡，最多三张。同一目标必须用同一个成功读取的 `source_task_id`。协作模式仍限定一次单选区替换。

每次新运行把开关选择保存到 `native_tool_features`，从检查点恢复时沿用原选择，旧检查点默认兼容模式。权限和来源限制每次重查。移除名单或关闭对应开关即可让新运行退出试验。`token_calibration` 记录实际协议 `tool_protocol`、`batch_read_only`、`tool_namespaces`、`editor_patch` 和定义计数。评估某一项时单独开启该项。

### 编辑提案示例

以下示例假设本轮 `read_editor` 返回的任务 ID 为 `native_1_0`，标题为「项目进展」。

```json
{
  "edits": [
    {"source_task_id":"native_1_0","target":"title","operation":"insert_after","anchor":"项目进展","replacement":"周报"},
    {"source_task_id":"native_1_0","target":"summary","operation":"replace","replacement":"整理本周已完成的工作和下周计划。"}
  ]
}
```

`replace` 完整替换目标，省略操作时默认采用此方式。`replace_text` 替换唯一原文锚点，`insert_after` 在锚点后插入。局部操作仅限标题、摘要和已读取的纯文本选区。所有锚点均按原始快照定位，重叠、不唯一或过期时整批拒绝。正文只支持完整可替换快照上的 Markdown 全文替换，不能与选区同批。服务端逐目标核验，任一未通过就不交付这批建议。用户逐卡应用和撤销，每次仍校验对应的原文。

## 新增普通只读工具

在 `services/python-agent/app/tools/` 编写异步函数，用 `@agent_tool` 描述只读业务查询。将函数导入 [public_queries.py](../../../services/python-agent/app/tools/public_queries.py)，在 `BUSINESS_TOOLS = business_catalog(...)` 中显式登记一次，重启 Agent 生效。装饰器不会自动注册。两个 Main 循环共用同一份参数定义和权限策略。

以下示例假设业务层已提供按账号过滤且限制条数的 `list_favorites`，完整实现可参考 [当前会话查询](../../../services/python-agent/app/tools/conversation_history.py)。

```python
from typing import Annotated
from pydantic import Field
from app.tools.agent_tool import ToolContext, ToolResult, agent_tool

@agent_tool(label='我的收藏', capability='own_private_read', visibility='private', keywords=('书签', 'bookmark'))
async def my_favorites(context: ToolContext, limit: Annotated[int, Field(ge=1, le=20)] = 5) -> ToolResult:
    """查看当前账号最近的收藏，按收藏时间倒序。"""
    items = await list_favorites(user_id=context.user_id, limit=limit)
    return ToolResult(data=items)
```

| 可见性 | 服务端能力 | 调用约束 |
| --- | --- | --- |
| `private`（默认） | `own_private_read` | 必须声明 `context: ToolContext`，业务查询按注入的用户 ID 限定数据范围 |
| `private` | `conversation_read` | 还需要当前会话 ID，执行前重新核验会话归属，查询本身也按会话过滤 |
| `private` | `favorites_read` | 必须有登录会话和版本，Blog 通过委托身份复核收藏关系及文章可见性 |
| `private` | `order_read`、`coin_read`、`notification_read` | 按模块独立授权，Blog 实时查询当前登录账号，结果不进入 Redis 工具缓存 |
| `public` | `platform_read` | 不接收登录身份，允许本轮回读。带版本核验的查询仅保留在当前轮，后续轮次须重新调用 |
| `run_only` | `web_search` | 不接收身份，受联网开关和本轮限制约束，仅本轮可回读 |

权限由 [tool_policies.py](../../../services/python-agent/app/security/tool_policies.py) 授予。新增能力需单独定义授权条件，未知能力和可见性不匹配在启动时拒绝。设置 `AGENT_PRIVATE_TOOLS_ENABLED=false` 可关闭注册表中的私有查询。查询必须有与当前用户匹配的网关或委托身份，只有服务密钥或状态中的用户 ID 时不开放私有查询。

私有工具由服务端注入用户、会话、运行 ID 及刷新和缓存策略。模型只能填业务参数。私有结果及依赖它的任务不会进入公共回读或跨轮复用，也不进入通用结果缓存。注册表查询缺少可重新校验的资源版本凭证，执行中或已成功返回结果时禁止自动断点重放。审批和人工恢复沿用各自流程。

工具返回非空 `str` 或 `ToolResult(data=...)`。结构化数据只允许 JSON 值，日期先转字符串，序列化后统一检查字符和 token 预算。超限时返回 `QUERY_RESULT_TOO_LARGE`，查询应支持分页。工具不能通过返回对象指定执行状态、权限或引用。

- 工具名不能与已有工具或工作流动作重名。给前端的 `label` 保持简短，在函数文档首行写清适用场景，后面补充参数和返回内容。原生工具调用使用完整说明，结构化主循环的目录使用首行。无参工具传 `args={}`。
- 兼容已有的公开 LangChain `@tool`，用 `PublicQuery` 包装后在同一张表登记。`PUBLIC_QUERIES` 是派生视图。自定义字段或模型校验器必须放在 `ToolArgs` 子类里，否则启动时报错。普通参数可直接使用函数签名和 `Annotated`。
- 站内公开查询默认使用 `platform_read`。访问公网的工具要显式声明 `capability='web_search'`，受联网开关和会话来源限制。普通联网查询的纯文本结果仅用于当前轮。单条和批量回读均需在顶层设置 `allow_web=true`，回读片段和依赖这些结果的分析也不能作为历史任务结果复用。
- 公共查询在任务字符上限和输入 token 预算内保留全文，模型可通过 `read_task_result` 定位被折叠的片段。超限返回 `QUERY_RESULT_TOO_LARGE`，可能返回大量数据的工具应提供分页或筛选参数。
- `timeout_seconds` 默认 120 秒。名称和标签会用于任务校验，已发布工具应保持兼容。
- 只登记可信、无副作用的查询。浏览器操作、审批写入和带原文引用的检索使用各自的执行流程。

## 工具结果缓存

Agent 启动时复用普通 Redis。设置 `AGENT_TOOL_CACHE_ENABLED=false` 并重启即可关闭工具缓存。缓存不影响会话历史、资料目录、任务重复检测和 Checkpoint 的权限规则。目录里的历史快照可能比缓存保留得更久，命中缓存不会更新原资料的采集时间。

新工具默认不缓存。仅对允许短期复用的只读结果，在注册时指定一个范围、有效秒数和版本号。参数或返回语义变化时递增版本号。

```python
PublicQuery(get_trending_topics, '读取热门话题', cache=CachePolicy('global', 60))
```

| 范围 | 隔离方式 | 当前用途 |
| --- | --- | --- |
| `run` | 用户和运行 ID | 无来源凭证的公网纯文本查询仅允许显式开启此范围 |
| `session` | 用户和会话 ID | 网页搜索、读取指定网页，60 秒 |
| `user` | 用户 ID | 本人收藏分页索引，300 秒，仅保存文章 ID 列表和版本 |
| `global` | 所有用户共享 | 热门话题 60 秒，公开文章详情和作者资料 30 秒 |

写操作、私有上下文、浏览器会话、缺少必要身份标识的请求均不使用此缓存。评论与个人文章列表暂不缓存。网页缓存只保存查询服务的返回值，命中后仍检查本轮权限、网址来源并重新生成引用 ID。站内 RAG 仍执行原有的可见性校验与重排。

- 键使用工具名、版本、有效期、作用域、隔离标识和规范化参数的 SHA-256 摘要。只做精确匹配。“最新”允许使用有效缓存。“刷新”“重新查询”“实时”等明确要求跳过旧值，成功后才覆盖。刷新失败时普通读仍可使用未过期的旧值，刷新请求不会将旧值当作新结果。
- 过期由 Redis 的 TTL 控制。允许采集时间比读取节点快最多 5 秒，此时展示年龄为 0，原有效期不延长。
- 缓存项最多 256 KiB，TTL 为 1 至 86400 秒。工具报错、结果不合格或超过缓存上限时不写入。Redis 故障时绕过缓存。并发相同查询通过 Redis 租约合并，等待约 5 秒仍未取得结果时独立回源。租约 30 秒过期，旧请求不能覆盖新结果。
- 已知完整参数时可调用 `await tool_cache.invalidate(context, name, args, policy)`，同时使该键的在途写入失效。不要把业务上的写后失效完全交给 TTL。
- OpenTelemetry 的 `agent.tool_cache` span 记录工具名、范围、TTL、状态和数据年龄。缓存命中为 `hit`，等待其他请求生成结果为 `coalesced`。Trace 不记录原始参数和结果。
- 执行 `python -m unittest discover -s tests -p test_tool_cache.py` 可跑离线检查。设置 `EASYJOB_TOOL_CACHE_REDIS_TEST=1` 后额外测试隔离的本机 Redis（127.0.0.1 端口 6379），CI 使用临时服务和随机测试键。

## 已接入的业务查询

下列查询在结构化和原生工具调用两种模式下使用相同的参数。订单、通知、收藏的 `page` 从 1 开始，`limit` 默认 10，最多 20。是否继续翻页看 `has_more`。

| 示例调用 | 返回范围 | 开关或校验 |
| --- | --- | --- |
| `get_my_favorites(page=1)` | 本人收藏的公开文章，按收藏时间倒序 | `AGENT_FAVORITES_ENABLED` |
| `get_my_orders(category="decoration", state="PAID")` | 本人付费装扮的实付硬币数，排除赠品 | `AGENT_ORDERS_ENABLED` |
| `get_my_coins()` | 当前可用余额，0 是有效值 | `AGENT_COINS_ENABLED` |
| `get_my_notifications(unread_only=true)` | 站内通知及全部类别未读总数，不含私信，查询不改变已读状态 | `AGENT_NOTIFICATIONS_ENABLED` |
| `get_article_detail(article_id=42)` | 标题、摘要、标签、作者、发布时间与互动统计。正文和引用仍通过 `search_knowledge` 的 `article_ids` 获取 | 已发布、未删除且无阅读等级限制 |
| `get_user_profile(author_id=7)` | 公开昵称、简介、关注数、粉丝数和公开文章数 | 账号启用，不返回邮箱、登录 IP、余额等私有字段 |

订单默认合并成长套餐和付费装扮，按创建时间倒序分页。可传 `category`（`all`、`growth`、`decoration`）、`state`（`ALL`、`PENDING`、`PAID`、`CLOSED`、`REJECTED`）或 `order_id`。仅已支付订单的 `coinCost` 计入支出。通知的 `notification_type` 沿用站内分类，0 代表全部，6 覆盖审核通过和驳回，7 只看驳回。筛选不改变 `total_unread` 的统计范围。

私有查询开关默认开启，受 `AGENT_PRIVATE_TOOLS_ENABLED` 总开关和当前登录身份约束。上线时先部署包含新 RPC 的 Blog，再部署对应的 Agent。新查询复用现有表，除收藏的 072 迁移外无需新增表。

两个公开详情工具通过 `cache_guard` 在缓存命中时向 Blog 核对当前公开状态和内容版本。版本变化时重新加载，核对失败时不返回旧内容。互动和关注统计最多可能延迟 30 秒。缓存版本标识在返回模型前移除，详情及其派生任务不进入跨轮资料目录。

## 我的收藏

两个 Main 循环都可以调用 `get_my_favorites(page=1, limit=10)`。页码 1 至 10000，每页 1 至 20 条。先按收藏时间和文章 ID 倒序分页，再过滤已删除、下架或有阅读等级要求的文章。某一页可能没有可见文章，翻页应看 `has_more`。标题、标签、摘要用于查找，正文事实仍需独立检索。

**每次查询都会调用一次 Blog RPC**。Redis 命中时省去收藏关系的排序和分页，Blog 在同一读事务中核对版本、本人收藏关系及当前可见性，返回实时元数据。未命中或版本过期直接返回新一页。Redis 不存标题、摘要、登录凭证和最终答复。关闭缓存或 Redis 不可用时，工具直接查 Blog。挂接浏览器时跳过分页缓存。

1. 收藏状态实际变化时，Blog 在同一个事务里更新关系、计数及 `favorite_cache_outbox`。每个账号只保留最新版本和下次投递时间，无需保留完整操作流水。
2. Blog 领取待发送记录，向持久队列 `easyjob.agent.favorites.changed.v1` 投递用户 ID 与版本号。收到确认并检查路由后，仅清除同版本的投递时间。失败在 30 秒租约后重试。
3. Agent 消费者用 Redis Lua 原子推进版本后确认消息。重复或乱序版本不会回退。旧版本所有分页和在途回填自动隔离，数据按原 TTL 回收。若消息延迟，Blog 会拒绝过时索引，Agent 也会按 RPC 返回的版本推进。

部署时先执行迁移 `072_favorite_cache_outbox.sql` 并授予 Blog 对该表的 SELECT、INSERT、UPDATE 权限，再更新 Blog 和 Agent。已有 Windows 本机运行账号可用 `scripts/start-local.ps1 -Migrate` 迁移并刷新权限。Agent 安装更新后的 `requirements.txt`，与 Blog 共用同一 RabbitMQ 虚拟主机，配置 `RABBITMQ_HOST/PORT/USERNAME/PASSWORD/VHOST`。设置 `AGENT_FAVORITES_ENABLED=false` 可隐藏该工具并停止消费，不影响站内收藏。

Trace 中，`agent.tool.execute` 记录工具名、授权结果、执行状态和结果 token 数。`agent.tool_cache` 记录分页索引是否命中、范围和年龄。`agent.favorites.read` 耗时包含 Blog RPC，状态区分未带索引、命中及版本不符。`agent.favorites.invalidate` 标明失效来自消息还是版本复核。业务 span 不写入用户 ID、收藏列表或令牌。

## 设计资料

- [Skill 按需加载系统设计](18-skill-system-design.md)
- [Multi-Agent Worker 扩展与规范指南](agent-skill-pattern.md)
- [services/python-agent/app/tools/article_tool.py 新增](new-tools-design.md)
- [Skill 自发现 + 两阶段选择模式](skill-autodiscovery.md)
- [Skill 文件夹模式（Semantic Kernel 风格）](skill-folder-pattern.md)
- [Skill 按需加载系统设计](skill-system-design.md)
- [Tool 重构指南：从确定性调用到 LangChain @tool 模式](tool-refactor-guide.md)
