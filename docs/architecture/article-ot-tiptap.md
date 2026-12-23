# EasyJob 多人实时协同编辑完整架构方案（路线 A：Tiptap / ProseMirror + Java 定序与客户端 Rebase）

> 当前主方案，2026-12-18 修订。保留 [wangEditor Delta 实验](./article-ot.md) 作为对照。P0 仅在本地验证，后续章节描述目标架构。默认编辑入口仍使用 wangEditor。

> **灰度与共存铁律**：现有 `wangEditor`（[ArticleRichEditor.vue](../../frontend/src/components/ArticleRichEditor.vue)）完整保留，默认单人写作流程不受影响；新 `Tiptap` 编辑器通过前端开关（`VITE_EDITOR_ENGINE=wang|tiptap`，默认 `wang`）灰度开启，确认单人模式与历史草稿零回归后，再逐步推进协同开放与旧内核退场。

---

## 1. 架构总览与核心设计原则

### 1.1 选择这一方案的原因
1. **减少转换层**：ProseMirror 原生以原子 `Step` + 位置映射 `StepMap` 建模，表格、图片、嵌套列表、代码块、引用、待办、行内样式全是文档树的一等节点，不再需要维护脆弱的 `HTML ↔ Delta ↔ Slate` 转换器。
2. **协同撤销与光标**：`prosemirror-history` 与 `prosemirror-collab` 原生配合，远端 `Step` 带 `addToHistory: false` 合入时，本地撤销栈通过 `StepMap` 自动映射位置，个人撤销依赖正确的事务分组和变换，需逐项验证；多人彩色光标与 AI 划词下划线均用 `Decoration` 随 `StepMap` 自动跟随。
3. **单一定序和共享 Schema**：Java `blog-service` 独占版本序号 `head_version`、权限、事务与数据库落盘；极薄无状态 TS 校验器只负责执行共享 `schema.ts` 下的 `Step` 合法性校验、权威文档快照重建与规范 HTML 导出。

### 1.2 系统拓扑

```text
Vue 3 前端（多端浏览器：Tiptap / ProseMirror + prosemirror-collab + Awareness 光标）
   │  共享 @easyjob/editor-schema
   │  WebSocket /ws/draft (SocketCredentials 子协议) & /api/collab/**
   ▼
easyjob-gateway（复用现有 /ws/** 路由）
   ▼
Java blog-service（唯一业务、鉴权、排序与持久化权威）
   ├── DraftCollabWebSocketHandler (/ws/draft)
   ├── 鉴权 / 邀请 / 撤权 / 角色校验 (OWNER / EDITOR / VIEWER)
   ├── OT 权威定序与事务提交 (head_version 串行推进 + opId 幂等)
   ├── 快照调度 / 送审冻结 / 草稿回写 (ArticleRevisionService & AgentDraftService)
   ├── Redis Pub/Sub（跨实例操作广播 & 实时撤权踢断）
   └── MySQL（会话快照 + Step 流水 + 草稿表）
         ↕ 内网 HTTP / Unix Socket (超时 500ms)
services/collab-engine（极薄无状态 TS 权威校验进程，与前端共享同一份 schema.ts）
   └── Step 校验 / Step.apply / 权威快照与 HTML 导出 / 选区映射
```

---

## 2. Monorepo 共享包与 ProseMirror Schema 设计

为统一节点结构、属性白名单和规范 JSON 序列化，新建共享包 `packages/editor-schema`（被 `frontend` 和 `services/collab-engine` 共同引用）。

### 2.1 目录规划

```text
easyjob/
├── packages/
│   └── editor-schema/              # 前后端共享唯一真源（纯 TS，无浏览器 DOM 强依赖）
│       ├── schema.ts               # ProseMirror/Tiptap 节点与 Mark 完整定义 + SCHEMA_VERSION
│       ├── htmlCodec.ts            # HTML <-> ProseMirror Doc JSON 无损互转（服务端用 linkedom/prosemirror-model）
│       ├── stepValidator.ts        # Step 结构、大小、属性安全校验 & Step.map 映射工具
│       └── test-vectors/           # 共享测试向量与历史草稿往返夹具
├── services/
│   ├── collab-engine/              # 极薄无状态 Node/TS 校验进程（无 DB、无 WS、可水平多开）
│   │   ├── server.ts               # 内网专用接口：/init, /apply-steps, /export-html, /map-range
│   │   └── health.ts               # 健康检查 + 内存/单文档体量熔断
│   └── blog-service/               # 现有 Java 服务扩展
│       └── com/easyjob/collab/     # CollabController, DraftCollabWebSocketHandler, CollabSessionService, CollabEngineClient...
└── frontend/
    └── src/
        ├── components/
        │   ├── ArticleRichEditor.vue   # 原 wangEditor 组件（完整保留，默认兜底）
        │   └── editor/                 # 新 TiptapRichEditor.vue + Toolbar / Toc / BlockHandle / SlashMenu
        └── collab/                     # collabClient.ts, presencePlugin.ts, aiTrackPlugin.ts
```

### 2.2 Schema 节点清单与 `HtmlContentSanitizer` 对齐

对照现有 [HtmlContentSanitizer.java](../../services/blog-service/src/main/java/com/easyjob/utils/HtmlContentSanitizer.java)，Schema 严格限定以下受控集合并携带整型 `schemaVersion = 1`：

| 类别 | ProseMirror Node / Mark | 对应 HTML / 属性 | 安全约束 |
|---|---|---|---|
| 基础块 | `doc`, `paragraph`, `heading(1..6)`, `blockquote`, `horizontalRule`, `hardBreak` | `p`, `h1~h6`, `blockquote`, `hr`, `br` | 缩进/对齐/行高仅允许 `ArticleTextStyle` 白名单属性 |
| 列表 | `bulletList`, `orderedList`, `listItem`, `taskList`, `taskItem` | `ul`, `ol`, `li`（`taskList` 同步放行受控 `data-type/data-checked` 至 `HtmlContentSanitizer`） | 嵌套深度上限 ≤ 8 |
| 代码块 | `codeBlock` | `<pre><code class="language-xxx">` | 语言名匹配 `^[a-zA-Z0-9_+#.-]{0,32}$`，内置 `lowlight`（复用 `highlight.js`） |
| 表格 | `table`, `tableRow`, `tableHeader`, `tableCell` | `table/thead/tbody/tr/th/td` + `colspan/rowspan` | 限制最大单元格数（防恶意超大表格打爆内存） |
| 图片 | `image` | `<img src alt title>` | `src` 仅允许站内 `/uploads/**` 或白名单 HTTPS，禁止 `data:` / `javascript:` |
| 行内样式 | `bold`, `italic`, `underline`, `strike`, `code`, `link`, `textStyle(color/fontSize)`, `highlight(bgColor)` | `strong`, `em`, `u`, `s`, `code`, `a`, `span[style]` | `link.href` 仅限 `http/https/mailto` 或相对路径，颜色/字号走白名单正则 |

每次升级 Schema（例如新增自定义块）必须递增 `schemaVersion`。加入房间时若客户端 `schemaVersion` 低于会话版本，服务端直接将连接置为只读并提示刷新页面，绝不产生脏 `Step`。

---

## 3. OT 核心算法与同步协议设计

### 3.1 客户端重映射，服务端只接受当前版本

1. 协同版本 `version` 是已确认 Step 总数。一笔非空提交含 N 步，版本从 `baseVersion` 推进至 `baseVersion + N`。数据库 `batchSeq` 每笔加一，仅用于日志顺序。业务 revisionId 和 lockVersion 独立。
2. 每端最多一笔在途。Java 先鉴权并按 opId 查重。同参重传原样返回原确认，异参拒绝。当前版本匹配时逐步校验整批，原样提交或整批拒绝。服务端不得改变将被客户端视为自身确认的 Step。
3. 基线落后返回缺失的连续提交。客户端按批逐一调用 `receiveTransaction`，每个 Step 携带一个 clientID。重映射后用新 opId 提交剩余操作。拒绝超前或落在批次中间的版本。重连必须先解决旧在途请求的提交状态。
4. 插件可能舍弃无法重映射的 Step。派发前检查未确认步数和内容，发现损失时暂停同步，保留本地文档和待发操作，提示人工对比。超出日志窗口同样保护本地内容。核对 docHash 仅使用已确认 JSON，不包含未确认编辑。
5. 服务端与客户端共享 Schema 版本，版本不匹配禁止写入。哈希基于规范化 JSON。HTML 用于导入、展示、送审和回退，单独验收语义保持。

### 3.2 WebSocket 协议（`/ws/draft`）

在 [WebSocketConfig.java](../../services/blog-service/src/main/java/com/easyjob/config/WebSocketConfig.java) 新增独立端点 `/ws/draft`（Gateway 现有 `/ws/**` 路由已覆盖，见 [application.yml](../../services/gateway/src/main/resources/application.yml)），不复用公开文章聊天的 `/ws/article`：
- 握手鉴权复用 `SocketCredentials.PROTOCOL` 子协议 + `ConnectionSessions.register(identity, ...)`（登录态失效/踢下线自动断开 WS，对齐 [ArticleWebSocketHandler.java](../../services/blog-service/src/main/java/com/easyjob/config/ArticleWebSocketHandler.java)）；
- 单帧载荷限制为 `128 KB`，单次最多 64 个 `Step`。

**客户端 → 服务端消息**：

| `type` | 核心字段 | 说明 |
|---|---|---|
| `join` | `articleId`, `sessionId`, `lastVersion`, `schemaVersion`, `tabId` | 加入房间；服务端绑定 `clientId = userId + ":" + tabId`，不信任前端作者字段 |
| `op` | `sessionId`, `opId`(UUID), `baseVersion`, `steps[]` | 提交一笔增量操作；同 `opId` 重传必须校验 `requestHash` 一致 |
| `presence` | `sessionId`, `baseVersion`, `anchor`, `head`, `composing` | 光标与选区位置（限频 80ms，不落盘，仅房间广播） |
| `ping` | `sessionId` | 15s 心跳，刷新在线成员 TTL |
| `drain_ack` | `sessionId`, `version` | 响应作者送审前的队列排空请求 |

**服务端 → 客户端消息**：

| `type` | 核心字段 | 说明 |
|---|---|---|
| `joined` | `sessionId`, `role`(`owner/editor/viewer`), `version`, `snapshotVersion`, `snapshotDoc`, `tailOps[]`, `docHash`, `members[]` | 全量或按 `lastVersion` 增量补齐基准状态 |
| `commit` | `sessionId`, `batchSeq`, `baseVersion`, `version`, `opId`, `clientId`, `userId`, `steps[]`, `docHash` | 权威提交广播；发送端据此作为 ACK 并核对 `docHash` |
| `rebase_required` | `sessionId`, `opId`, `version`, `missedOps[]` | 基线落后时，下发缺失权威操作让客户端 Rebase 重提 |
| `presence` | `sessionId`, `clientId`, `userId`, `nickname`, `color`, `baseVersion`, `anchor`, `head` | 他人光标广播（客户端按 `baseVersion -> localVersion` 的 `StepMap` 自动映射位置） |
| `session_event` | `event`(`ROLE_CHANGED` / `REVOKED` / `DRAIN_REQUEST` / `FROZEN` / `CLOSED`) | 权限降级、被踢出、送审排空、冻结或关闭通知 |
| `error` | `code`, `message`, `opId?`, `recoverable` | `409_VERSION` / `403_READ_ONLY` / `422_INVALID_STEP` / `423_FROZEN` |

### 3.3 `collab-engine` 无状态内部接口（仅供 `blog-service` 内网调用）

| 接口 | 入参 | 出参 | 职责 |
|---|---|---|---|
| `POST /internal/doc/init` | `{ html, schemaVersion }` | `{ docJson, canonicalHtml, docHash }` | 开启协同时将已清洗 HTML 转为唯一标准 ProseMirror Doc，并验证语义无损 |
| `POST /internal/doc/apply-steps` | `{ docJson, steps[], schemaVersion }` | `{ docJson, docHash, maps[] }` | 校验并执行 `Step`，拒绝非法节点、越权属性与超限体量 |
| `POST /internal/doc/export-html` | `{ docJson, schemaVersion }` | `{ html, plainText, docHash }` | 生成规范 HTML 与纯文本，交给 Java `HtmlContentSanitizer` 再清洗后回写草稿 |
| `POST /internal/doc/map-range` | `{ from, to, steps[] }` | `{ from, to, deleted, touched }` | 为 AI 修改提案与审阅锚点精准映射选区位置并判断是否被他人改写 |

`collab-engine` 保持完全无状态（监听 `127.0.0.1` 内部端口 + 共享服务密钥校验），按正文大小与批次步数测量端到端 P95，尚无生产数据。Java 侧使用 `Caffeine` 缓存热文档 `(sessionId -> { version, docJson, docHash })`，缓存未命中或版本落后时从 MySQL 快照 + 尾部日志重建，内存缓存不承担持久化真源职责。

---

## 4. 数据库表结构与并发锁序设计

新增 **3 张表**（老单人草稿流程零侵入）：

### 4.1 表结构清单

| 表名 | 核心字段 | 索引与约束 |
|---|---|---|
| `article_collab_session` | `session_id`(VARCHAR PK), `article_id`, `revision_id`, `owner_id`, `state`(`ACTIVE`/`FREEZING`/`FROZEN`/`CLOSED`/`CORRUPTED`), `schema_version`, `head_version`, `snapshot_version`, `snapshot_doc_json`(MEDIUMTEXT), `snapshot_doc_hash`(CHAR 64), `revision_lock_version`, `created_at`, `updated_at` | 虚拟生成列 `active_article_id = IF(state IN ('ACTIVE','FREEZING','FROZEN','CORRUPTED'), article_id, NULL)` + `UNIQUE KEY uk_active_article (active_article_id)`，库级保证单篇文章至多一个活跃会话 |
| `article_collab_member` | `session_id`, `user_id`, `role`(`OWNER`/`EDITOR`/`VIEWER`), `invited_by`, `revoked_at`, `created_at`, `updated_at` | `PRIMARY KEY (session_id, user_id)` |
| `article_collab_op` | `session_id`, `batch_seq`, `version`, `user_id`, `client_id`, `op_id`, `base_version`, `request_hash`(CHAR 64), `steps_json`(MEDIUMTEXT), `doc_hash`(CHAR 64), `created_at` | `PRIMARY KEY (session_id, batch_seq)`；`UNIQUE KEY uk_session_op_id (session_id, user_id, client_id, op_id)`（同 `opId` 重传比对 `request_hash`，同参返回原 ACK，异参 409 拒绝） |

### 4.2 锁序与短事务

沿用 [ArticleRevisionService.java](../../services/blog-service/src/main/java/com/easyjob/service/ArticleRevisionService.java) 已有锁序并向外延伸：

```text
全局统一加锁顺序（只许顺向，严禁逆向）：
owner (user_info) ──► article_info ──► article_revision ──► article_collab_session ──► article_collab_member
```

- **普通提交** 在锁外基于已确认版本调用 collab-engine，得到候选文档和哈希。短事务内顺序锁会话、成员，复核状态、权限、幂等记录、Schema 与基准版本。版本已变则放弃候选并通知补齐。成功才写日志与推进版本，提交后更新缓存、广播。禁止持锁等待网络。丢失广播通过连续日志补齐，定期复核成员权限。
- **快照与冻结** 锁外导出、清洗并复核语义，按现有 Java HTML 长度限制检查。按 owner → article_info → article_revision → session 加锁，确认版本、状态、revision_lock_version 和预览哈希仍一致后原子落库。未发布草稿允许没有 article_info 行。冲突放弃候选并重试或提示重新预览。
- **旧写入口并发防护**：在 `ArticleRevisionService` 的草稿保存、恢复、删除、送审以及 [AgentDraftService.java](../../services/blog-service/src/main/java/com/easyjob/agent/service/AgentDraftService.java) 的 `updateAgentDraft` 事务内，统一检查活跃 `article_collab_session`；存在时一律返回 `409 Conflict`。作者修改标题/摘要/封面/分类/标签走独立元数据更新接口，不捎带覆盖正文。

---

## 5. 前端双内核共存与 Tiptap 迁移设计

### 5.1 保留老编辑器 + 契约兼容（零回归切换）

1. **原样保留** [ArticleRichEditor.vue](../../frontend/src/components/ArticleRichEditor.vue) 及其全部 Slate 工具模块，不删不改现有单人编辑逻辑。
2. 新建 `frontend/src/components/editor/TiptapRichEditor.vue`，**100% 兼容**原组件的外部契约：
   - **Props**：`modelValue`, `layout`, `height`, `sidePanelOpen`, `sidePanelWidth`, `aiReference`, 以及协同模式可选 `collab`；
   - **Emits**：`update:modelValue`, `ready`, `fullscreenChange`, `quoteSelection`；
   - **Expose**：`resetHistory`, `focusStart`, `readDocument`, `captureSnapshot`, `releaseSnapshot`, `clearSnapshots`, `applyProposal`, `undoProposal`, `markReference`, `syncReferenceMarkers`。
3. [CreateArticle.vue](../../frontend/src/views/CreateArticle.vue) 通过开关 `VITE_EDITOR_ENGINE`（默认 `wang`）或文章级协同开关选择渲染 `ArticleRichEditor` 还是 `TiptapRichEditor`：
   - 单人模式 `VITE_EDITOR_ENGINE=wang`：行为 100% 与线上一致；
   - 单人模式 `VITE_EDITOR_ENGINE=tiptap`：用于灰度验证单人写作与历史草稿往返；
   - 进入协同会话时：自动启用 `TiptapRichEditor` 的协同模式，切断 `v-model` 正文回灌与 5 秒整篇 `PUT`，改由 `collabClient` 实时同步，断网时切只读并在 `IndexedDB` 保留未确认队列。

### 5.2 现有 6 个定制模块的 Tiptap 实现映射

| 原 WangEditor / Slate 模块 | Tiptap / ProseMirror 对应实现 | 说明 |
|---|---|---|
| 工具栏 + `editorBlockStyle` | 独立 Vue Toolbar + BubbleMenu（悬浮栏保留“问 AI 引用”） | 样式沿用现有 CSS 变量，摆脱 200ms 选区节流 |
| `referenceLines`（AI 划词下划线） | ProseMirror `Decoration.inline` + `tr.mapping` | 无需 `ResizeObserver` 算像素，多人输入时下划线自动跟随 |
| `EditorTableOfContents` | 遍历 `editor.state.doc.descendants` 提取 heading | 复用现有目录样式与吸顶布局 |
| `EditorBlockHandle` | 顶层块节点悬停手柄 + ProseMirror 原子移动 `Transaction` | 整段拖拽天然作为标准 `Step` 同步 |
| 斜杠菜单 `/` | `@tiptap/suggestion` 扩展 | 原生兼容中文 IME 组词与表格/代码块/待办插入 |
| `editorClipboard` + 图片上传 | ProseMirror `handlePaste` / `handleDrop` + `/file/upload-article-image` | 粘贴外部 HTML 经共享 Schema 清洗后生成合法 `Step` |

### 5.3 AI 写作助手协同闭环

升级 [editor_tools.py](../../services/python-agent/app/services/editor_tools.py) 与前端 `applyProposal`：
1. **权限边界**：默认仅作者可触发未发布草稿的 AI 辅助，协作者默认不可把未发布正文发给 AI。
2. **快照绑定**：协同模式下发起“问 AI”前等待本地 `Step` 拿到 ACK，记录 `{ sessionId, baseVersion, from, to, selectedSliceHash }`，片段摘要覆盖文字和格式，前端通过 `Decoration` 实时追踪。
3. **应用时映射与冲突检测**：点击应用时用 `baseVersion -> version` 的 `StepMap`（或服务端 `/map-range`）映射 `(from, to)`；未冲突则以普通 ProseMirror `Transaction` 局部替换并走 OT 通道同步（支持个人 `Cmd+Z` 撤销），冲突则展示前后差异拒绝盲覆盖。协同期间关闭整篇 `body` 替换。

---

## 6. 权限、撤权、送审冻结与异常保护

1. **会话状态机**：`ACTIVE` → `FREEZING`（排空在线端队列，最多等 5s）→ `FROZEN`（拒收新 `op`、核对作者预览过的 `head_version`、落权威快照并调用原送审）→ `CLOSED`（成功进入 `PENDING`）；失败则回滚解冻回 `ACTIVE`。
2. **实时撤权与多实例一致**：撤权事务锁 `article_collab_session` 更新 `article_collab_member`，提交后通过 Redis Pub/Sub 广播到全部 `blog-service` 实例；各实例立刻把目标连接降只读或断开 WS；即便通知前 1ms 到达的 `op` 也会被数据库行锁拦截。
3. **漂移熔断**：客户端周期核对 `docHash`，发现不一致立即暂停写入、本地保留未确认备份并全量重同步；仅当服务端独立重放验证权威记录损坏时，才置为 `CORRUPTED` 只读保护并保留完整 `article_collab_op` 现场日志。
4. **回退顺序**：停止新开房间 → 排空并冻结现有房间 → 核对并落最新快照回草稿表 → 关闭会话 → 切回单人模式，绝不粗暴关开关让旧页面覆盖协同成果。

---

## 7. 分阶段实施计划与验收门槛

### Phase 1：共享 Schema + Tiptap 编辑器共存上线
- **交付**：
  1. `packages/editor-schema`（共享 Schema + `htmlCodec` + `HtmlContentSanitizer` 白名单对齐 + 本地 10 篇含标题/列表/代码块/表格草稿 100% 无损往返测试）；
  2. `TiptapRichEditor.vue` 及工具栏、目录、块手柄、斜杠菜单、图片上传、AI 划词 Decoration；
  3. `CreateArticle.vue` 接入 `VITE_EDITOR_ENGINE` 开关（默认仍为 `wang`，零影响老功能）。
- **验收**：`VITE_EDITOR_ENGINE=wang` 原 E2E 零回归；`VITE_EDITOR_ENGINE=tiptap` 跑通全部单人写文章、AI 改稿、全屏与历史草稿往返测试；TypeScript 零错误。

### Phase 2：Java 定序与客户端 Rebase + `collab-engine` 协同闭环
- **交付**：
  1. 3 张 MySQL 协同表与唯一活跃会话约束。首次开放前完成服务端成员鉴权、撤权及旧写入口 409 保护，送审冻结未完成前禁止协同中送审；
  2. `services/collab-engine` 无状态内部校验/变换/快照服务；
  3. Java `/ws/draft`、`CollabSessionService`（权威定序、幂等去重、版本校验与客户端 Rebase、定期快照回写）；
  4. 前端 `collabClient`（单在途 + buffer、`prosemirror-collab`、断线只读与重连续传）。
- **验收**：
  - **10,000 组随机并发混沌压测**：3 端并发改正文/表格/代码块/列表 + 随机延迟、乱序、重传、断线、重启，断言 3 端与服务端文档 **100% 字节级一致（0 分叉）**；
  - 协同撤销（含表格/代码块/跨段）绝不撤销他人内容；
  - 真实浏览器中文 IME 组词期间收到远端更新不丢字、不乱光标。

### Phase 3：生产完备、多人感知与 AI 深度协同
- **交付**：
  1. 邀请协作者、编辑/只读角色切换、实时撤权（Redis Pub/Sub 双实例验证）；
  2. 多人彩色光标、选区高亮与在线头像（Awareness 通道，不落盘）；
  3. AI 选区经 `StepMap` 偏移映射与冲突提示；
  4. 作者送审排空冻结闭环、监控指标（`op` 确认 P95、Rebase 率、快照落后量、漂移数，日志不带正文）。
- **验收**：双实例跨节点同步与撤权 < 200ms；送审内容与作者预览快照 `docHash` 严格一致；零未授权写入、零静默覆盖；老 wangEditor 待全量稳定观察后再择期下线。

## 8. P0 实验记录（2026-12-18）

[本地实验页](../../frontend/tests/probes/tiptap.html)在同一浏览器页面内创建两个独立 Tiptap 实例。进入 frontend 后运行以下命令，打开 http://127.0.0.1:3186/tests/probes/tiptap.html 。分别输入后点“同步两端”，再在乙端撤销并重同步。标记选区和应用建议使用人工填写的替换文本，未调用模型。刷新会清空实验文档。

```sh
npm run dev -- --host 127.0.0.1 --port 3186 --strictPort
```

[原型](../../frontend/src/editor/tiptap/room.ts)使用内存日志模拟 Java 定序，以 JSON 在独立 Schema 实例间交换 Step。对落后提交先补齐，按客户端重映射后的结果重提。针对删除目标后可能丢失未确认步骤的情形，派发前检查剩余步数并保留本地文档。步数检查不能证明所有编辑意图都得到保留。尚无网络传输、持久化、真实鉴权或生产写入口。共享 Schema 暂放在 [frontend](../../frontend/src/editor/tiptap/schema.ts)，尚未提取独立包。

在 frontend 目录复测。历史脚本使用 Node 22、Python 3、JDK 21 与本地 Jsoup 1.18.3，可通过 JSOUP_JAR 指定路径。只读解析指定的 20 列备份，正文通过管道传递，不保存样本。

```sh
python3 tests/probes/draft-samples.py ../temp/backups/before-053-054-20261128-160853/easyjob.sql | node --experimental-strip-types tests/probes/tiptap-history.mjs
node node_modules/playwright/cli.js test tiptap-p0.spec.js editor-ot-p0.spec.js editor-tools.spec.ts -g "P0|tiptap-p0|read selection|tracked selection|mobile fullscreen|whole-body replacement" --reporter=list
npm run build
```

- 10 篇当前草稿均通过 HTML → PM JSON → HTML → Java 清洗 → PM JSON 稳定性与源 HTML 结构对比。修复默认行内代码排斥粗体的问题。比较时规范化普通空白、默认跨度、默认宽度 auto、段落包装及表格行组。保留代码空白、单元格类型和文字。4 篇含表格，仅检查迁移。未证明其他文档、图片和复杂样式兼容。
- Chromium 7 条新测试通过，包括同位置插入、撤销重做、批次版本、选区跟随、格式冲突、组词模拟、删除冲突与列表代码编辑。15 条旧测试中一条 AI 引用卡片首次超时，原样复跑 22 条全部通过。仍需观察偶发超时。构建通过，存在大分块警告。
- 下阶段优先验证完整页面契约、真实输入法、图片和历史样式兼容。保持默认单人路径，直到独立验收通过。

## 9. 单人写作页接入记录（2026-12-18）

[CreateArticle](../../frontend/src/views/CreateArticle.vue) 与复用它的 EditArticle 已可按构建开关加载 [TiptapRichEditor](../../frontend/src/components/editor/TiptapRichEditor.vue)。默认仍使用 wangEditor。开发模式可用 `/create-article?engine=tiptap` 或 `/edit-article?id=文章ID&engine=tiptap` 单独测试。生产构建忽略这个查询参数。设置 `VITE_EDITOR_ENGINE=tiptap` 后重新启动或构建才会改变默认值。原有写作页使用真实登录、上传、保存与 AI 接口，试写时请使用测试账号。

- [免登录试写页](../../frontend/tests/probes/tiptap-writing.html) 只挂载单人编辑组件，未提供上传和 AI 操作，不保存内容。启动第 8 节的开发服务器后访问 http://127.0.0.1:3186/tests/probes/tiptap-writing.html 。
- 工具栏支持标题、常用行内样式、链接、列表、引用、代码块和撤销重做。共享现有目录。桌面端手柄可拖动顶层块或通过菜单上下移动。移动独立成组，可以一次撤销。支持斜杠菜单和全屏。
- 试验 Schema 升至 2。新增行内图片，接受站内 /uploads/ 下的受限图片路径。选择文件、粘贴或拖入图片走现有上传接口。等待时用事务映射插入点，换文档或位置被删除时丢弃迟到的响应。
- [导入检查](../../frontend/src/editor/tiptap/importGuard.ts) 比较源 HTML 与清洗及重新序列化后的内容。检测到不兼容则转回 wangEditor，保留原有保存逻辑。旧的 10 篇备份在浏览器检查与 Java 往返中均通过。样本未包含图片，不能据此判断其他旧稿全部兼容。
- [AI 适配](../../frontend/src/editor/tiptap/assistant.ts) 复用现有写作面板和快照协议。支持单个文本块内选区引用、格式与原文核对、确认应用和单步撤销。单人模式允许整篇建议，尚未向真实协同会话开放。
- 在 frontend 下运行以下命令。33 项相关 Chromium 测试通过，包含新增的 8 项写作页用例。前端 184 项单测、类型检查和构建通过。浏览器测试使用模拟网络响应，尚未验证生产账号、真实 AI 或文件服务。表格、任务列表、复杂样式和外部剪贴板功能仍需逐项验证。多人定序和持久化仍沿用第 8 节的独立原型边界。

```sh
node node_modules/playwright/cli.js test tiptap-article.spec.ts tiptap-p0.spec.js editor-tools.spec.ts editor-ot-p0.spec.js draft-recovery.spec.ts -g "tiptap|P0|read selection|tracked selection|mobile fullscreen|whole-body replacement|draft-recovery" --reporter=list
npm test
npm run build
```

## 10. 表格操作与双人试写（2026-12-18）

- 在[单人试写页](../../frontend/tests/probes/tiptap-writing.html)的空白段落输入 `/table` 后回车，或在段落菜单选择「在下方添加 → 表格」，插入含首行表头的 3 × 3 表格。通过「更多操作 → 显示格式工具栏 → 插入表格」可以选择 1 至 6 行和列。已选中的正文会保留。点击单元格可增删行列、切换表头、合并或拆分单元格、在表格后继续输入。显示层的单元格高亮与工具栏不进入保存内容。
- [双人试写页](../../frontend/tests/probes/tiptap.html)复用同一套表格工具。默认手动同步，勾选自动同步后每次有待提交修改时安排一次 300 ms 后的同步，组词期间延后。每端可导出 HTML。页面重载会丢弃本地试写状态。
- 在甲端建表并同步，乙端在单元格内打字，甲端删除该行，再同步。交换甲乙角色重试。两种顺序都要暂停，保留两个编辑器供导出。选择一版重新开始会重建内存房间并清空双方撤销记录，未导出的另一版将丢失。
- [重映射检查](../../frontend/src/editor/tiptap/rebaseGuard.ts)在派发前比较原操作与映射后操作将移除的片段，包括属性和标记。批次结束时检查表格几何结构，拒绝需要隐式修复的合并。对已同步的修改，跟踪对方添加的范围，拦截会移除这些范围的撤销和重做。保护范围不包括所有属性级写入冲突，也不保证任意并发编辑都能自动合并。
- [协同测试](../../frontend/tests-e2e/tiptap-p0.spec.js)覆盖插行或插列期间编辑原单元格、双向删除冲突、个人撤销、自动同步和冲突后重开。[单人测试](../../frontend/tests-e2e/tiptap-article.spec.ts)通过模拟接口验证合并单元格后保存、重开和拆分。另用第 8 节脚本验证 10 篇本地历史草稿和 2 份合并单元格样本通过 Java 清洗往返。当前为同一页的两份编辑器，尚无跨设备传输、服务端持久化或成员权限。

## 11. 独立文档网络联调

第一轮网络联调使用未绑定文章和修订的独立测试会话。后续增加了第 12 节的草稿绑定试点，复测脚本已覆盖绑定和结束协作。默认关闭 `easyjob.collab.enabled`。

### 本地复测

在项目根目录使用 Node 22、已安装的 frontend 依赖及 Playwright Chromium、JDK 21、MySQL 8 和已缓存项目依赖的 Maven。脚本默认查找本机 MySQL 和 IDEA 内的 Maven，也可以通过 MYSQL_HOME 和 MVN 指定。

```sh
python3 services/collab-engine/check.py
```

[测试脚本](../../services/collab-engine/check.py)在临时目录启动独立 MySQL 实例和本地文档校验进程，使用随机口令及测试库，结束时关闭进程并清理临时目录。前端测试使用 127.0.0.1:3196。测试不依赖开发库、线上账号或生产密钥。[Java 测试](../../services/blog-service/src/test/java/com/easyjob/collab/DraftCollabIntegrationTest.java)为四个隔离的浏览器上下文提供一次性测试身份，并通过站内握手拦截器传递身份。网关签名和令牌移除由 DirectAgentTests 单独测试。浏览器联调没有经过实际登录服务和线上网关。

### 独立文档协议和边界

- [前端网络客户端](../../frontend/src/collab/client.ts)通过 WebSocket 子协议连接 /ws/draft。试验入口为 tests/probes/tiptap.html?session=会话UUID，需预置会话和成员。不带 session 时仍为同页模拟。当前支持 schema 3、单个在途批次，按 Step 数推进版本。每批最多 128 步，完整请求最多 128 KiB。
- 初始 pull 的 base 为 -1，返回快照。常规 pull 从已确认版本开始，每次最多返回一笔连续提交或 ready。changed 只通知重新拉取，5 秒轮询补漏。每次读取均核对成员和角色。重新连接先拉取已确认版本之后的提交，先前请求未落库才按原 opId 重发。其他人抢先提交时重映射未确认操作，再以新 opId 提交。
- [Java 端](../../services/blog-service/src/main/java/com/easyjob/collab/DraftCollabStore.java)先在事务外调用[校验进程](../../services/collab-engine/server.mjs)，用前端同一份 Schema 重放整批，再依次锁会话和成员，复核权限、版本和摘要。快照和操作日志在同一事务落库。校验进程只监听回环地址，使用独立 COLLAB_ENGINE_SECRET，提供 apply-steps 和 codec。为便于验证，每笔写入完整快照，暂未做增量快照和日志裁剪。

## 12. 未发布草稿协作试点（2026-12-18）

### 如何使用

1. 数据库按顺序应用 [072](../../services/python-agent/migrations/072_article_collaboration.sql)、[073](../../services/python-agent/migrations/073_bind_collab_draft.sql) 和 [074](../../services/python-agent/migrations/074_collab_link_access.sql)。即使开关关闭，更新后的修订服务也会读取绑定字段。试点需要本机文档校验进程、后端开关 `easyjob.collab.enabled=true` 和前端构建参数 `VITE_COLLAB_ENABLED=true`。默认仍用 wangEditor。
2. 作者打开从未发布的富文本草稿，点击「多人协作」。先保存未提交的编辑，再检查正文能否无损导入和回写。[会话服务](../../services/blog-service/src/main/java/com/easyjob/collab/DraftRooms.java)在事务中复核作者、当前修订及锁版本，绑定成功后进入 `/collab/:session`。只有正文参与协作。
3. 作者在「分享」里选择访问范围或单独授权，详见第 13 节。同实例的远端光标和选区只在版本一致时显示。改为只读后，待提交内容留在原页面供导出，服务端拒写并返回 readonly。移除成员或身份失效会关闭连接。
4. 绑定期间，旧编辑器保存、送审、删除、丢弃及经修订服务写入的 AI 修改受到冲突保护。作者应先确认成员均已同步，再结束协作。服务端在锁外导出、清洗并复核内容，在事务内核对版本、摘要与绑定再回写正文、递增锁版本并关闭会话。标题、分类和标签保留原值。结束协作不会提交审核或发布。

### 并发处理

- [校验器](../../frontend/src/collab/validate.ts)对 attr 按节点、属性名及属性值逐步校验，仅支持段落和标题样式、代码语言、单元格跨度。整批结束时检查表格几何结构。
- [重映射检查](../../frontend/src/editor/tiptap/rebaseGuard.ts)用映射镜像定位重放的步骤，允许同一文字重复删除和标记与删除重叠。删除对方新增文字、删行与单元格输入冲突等场景仍暂停并保留本地副本。
- [分批发送](../../frontend/src/collab/batch.ts)按原事务边界截取前缀，确认后接着发送。单个事务超过 128 步或请求体大小限制时暂停并提示导出，避免拆开表格操作。

### 验证与限制

第 11 节脚本覆盖真实 WebSocket、临时 MySQL、丢失确认后重连、表格合并拆分、代码语言、远端光标、提交在途时降权、关闭会话和正文回写。作者页面的浏览器用例使用模拟接口。以下命令在 frontend 目录执行。

```sh
npm test
node --experimental-strip-types tests/probes/collab-random.mjs
VITE_COLLAB_ENABLED=true E2E_PORT=3194 node node_modules/playwright/cli.js test collab-draft.spec.ts tiptap-article.spec.ts tiptap-p0.spec.js editor-tools.spec.ts editor-ot-p0.spec.js draft-recovery.spec.ts --workers=2
```

随机测试用固定种子模拟 1 万组三端编辑和乱序、重复、漏收后的补拉，检查最终版本与文档一致。未覆盖数据库故障和跨实例网络分区。当前待确认内容仅留在原标签页，刷新前应导出。尚未实现跨实例即时广播、自动排空与冻结送审、协作中的 AI 选区映射或离线持久化。

## 13. 分享与成员权限（2026-12-21）

| 作者在「分享」中的操作 | 访问结果 |
| --- | --- |
| 保持默认的「仅指定成员」 | 先按用户 ID 添加，再复制成员链接。转发到未授权账号时，该账号看不到正文。 |
| 选择「获得链接的人可阅读」 | 复制分享链接。任何拿到链接的有效账号登录后均可加入，包含收到转发的人。新读者显示为「链接阅读」。 |
| 将某人设为「可阅读」或「可编辑」 | 该账号获得单独授权。关闭链接后仍可访问，再次打开分享链接也不会覆盖已授予的权限。 |
| 移除某人 | 禁止该账号通过当前或后续分享链接加入，直至作者按用户 ID 重新添加。 |
| 切回「仅指定成员」 | 立即废弃分享链接，取消仅通过链接加入的成员资格。再次开启时生成新链接。已下载或复制的内容无法追回。 |

[邀请页](../../frontend/src/views/CollabInvite.vue)从 URL 片段读取独立的随机邀请码，在当前页完成登录后以 POST 请求兑换。成功后替换为普通文档地址。普通地址和 WebSocket 消息都不携带邀请码。[成员服务](../../services/blog-service/src/main/java/com/easyjob/collab/DraftRooms.java)从登录身份取得加入者 ID，在同一会话锁下校验分享状态与撤权记录并建立只读成员关系。结束协作会清除邀请码。当前无匿名访问、修订或评论角色。

[浏览器用例](../../frontend/tests-e2e/collab-draft.spec.ts)使用模拟接口覆盖复制、登录后回到文档、权限切换、移除和失效链接。第 11 节脚本使用临时 MySQL、Spring MVC 测试请求和 WebSocket 验证服务端授权、重复加入、关闭与重开、撤权、写入拦截和结束协作。
