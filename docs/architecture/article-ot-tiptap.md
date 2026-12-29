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

第 14 节记录了内测范围和复现方式。

1. **权限边界**　只有作者可以在协作页使用未发布草稿的 AI 辅助。
2. **快照绑定**　等待本地步骤确认后，用会话 ID、版本和服务端文档哈希核对当前版本。前端保留选区的原始 `Slice` 和容器格式，直接比较内容。使用 `Decoration` 高亮引用。
3. **建议应用**　每次文档变化都通过 `StepMap` 更新选区位置并检查冲突。作者确认后，未冲突的建议以普通 ProseMirror 事务局部替换并通过 OT 通道同步，支持个人撤销。冲突时展示原文和当前片段，禁止覆盖。协作期间关闭整篇替换。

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
- [AI 适配](../../frontend/src/editor/tiptap/assistant.ts) 复用现有写作面板和快照协议。支持单个文本块内选区引用、格式与原文核对、确认应用和单步撤销。单人模式允许整篇建议。协作内测仅支持第 14 节的选区建议。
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
- 初始 pull 的 base 为 -1，返回快照。常规 pull 从已确认版本开始，旧客户端每次最多接收一笔提交，新客户端可按第 20 节一次拉取多批连续提交。已追平时返回 ready。changed 只通知重新拉取，5 秒轮询补漏。每次读取均核对成员和角色。重新连接先拉取已确认版本之后的提交，先前请求未落库才按原 opId 重发。其他人抢先提交时重映射未确认操作，再以新 opId 提交。
- [Java 端](../../services/blog-service/src/main/java/com/easyjob/collab/DraftCollabStore.java)先在事务外调用[校验进程](../../services/collab-engine/server.mjs)，用前端同一份 Schema 重放整批，再依次锁会话和成员，复核权限、版本和摘要。操作日志和最新版本在同一事务落库。校验进程只监听回环地址，使用独立 COLLAB_ENGINE_SECRET，提供 apply-steps、codec、replay 和 restore。定期快照及恢复见第 19 节。

## 12. 未发布草稿协作试点（2026-12-18）

### 内部灰测范围

使用独立测试库和测试账号。普通构建不注册协作路由，也不请求名单接口。单人写作默认继续使用 wangEditor，无需切换全站编辑器。

| 内测环境 | 配置与行为 |
| --- | --- |
| blog-service | 打开 `easyjob.collab.enabled=true`，在 `easyjob.collab.pilot-users` 中填写逗号分隔的测试用户 ID。例子 `1,2,3` 仅对应本地联调数据。留空无人可用，不支持通配符。 |
| 校验进程 | 与 blog-service 共用独立的临时 `COLLAB_ENGINE_SECRET`，长度至少 32 个字符。校验进程默认只监听本机 3197 端口。 |
| 前端 | 仅在内测构建设置 `VITE_COLLAB_ENABLED=true`。登录后 `GET /api/collab/access` 只返回当前账号是否入选，不返回名单。请求失败时隐藏入口。 |

名单和文档权限分别检查。名单内账号仍需获得文档授权。创建、邀请、加入、读写和在线成员信息均受名单限制。名单随服务启动读取，调整后需重启测试实例。移出名单不会删除已有文档授权，如需永久撤权，作者还应在「分享」中移除成员。

收回作者资格或关闭内测前，先让所有人确认同步，再由作者结束协作并核对草稿。若作者已被移出，恢复其内测资格后再结束。已绑定的草稿不会自动切回单人覆盖保存。

### 如何使用

1. 测试库按顺序应用 [076](../../services/python-agent/migrations/076_article_collaboration.sql)、[077](../../services/python-agent/migrations/077_bind_collab_draft.sql) 和 [078](../../services/python-agent/migrations/078_collab_link_access.sql)。即使开关关闭，更新后的修订服务也会读取绑定字段。
2. 作者打开从未发布的富文本草稿，点击「多人协作」。先保存未提交的编辑，再检查正文能否无损导入和回写。[会话服务](../../services/blog-service/src/main/java/com/easyjob/collab/DraftRooms.java)在事务中复核作者、当前修订及锁版本，绑定成功后进入 `/collab/:session`。只有正文参与协作。
3. 作者在「分享」里选择访问范围或单独授权，详见第 13 节。远端光标和选区使用相同基准的坐标，基准暂不一致时沿用经过本地变更映射的位置。改为只读后，待提交内容留在原页面供导出，服务端拒写并返回 readonly。移除成员或身份失效会关闭连接。
4. 绑定期间，旧编辑器保存、送审、删除、丢弃及经修订服务写入的 AI 修改受到冲突保护。作者在协作页选择「结束协作」写回草稿，或选择「提交审核」并确认送审。两条路径均不会直接发布。

### 结束协作与送审

默认使用单个 blog-service 实例。双实例内测按第 18 节启用。作者确认时提交当前已同步的版本号和正文摘要。服务端核验作者与预览，在事务外导出并清洗 HTML，确认往返无损。

1. [同步协调器](../../services/blog-service/src/main/java/com/easyjob/collab/DraftDrain.java)要求未撤销的作者和编辑成员都在线，按每个 WebSocket 连接发送独立轮次的 `drain` 通知。同一账号打开多个编辑标签页时需全部确认，只读账号无需确认。等待期间暂停新连接加入该会话。
2. [客户端](../../frontend/src/collab/client.ts)等待输入法结束，暂停新编辑，继续提交已有修改，并在没有待提交步骤时回传 `drain_ack`。服务端核验轮次、连接、版本与摘要。已确认的连接不能再写。存在未处理的副本、等待时掉线或 5 秒内未确认，终止本次操作。若排空期间写入了最后一笔修改，先保留该修改，再提示作者核对新版本后重试。
3. 全员确认后，冻结该会话写入。服务端在事务里按原有锁序复核草稿绑定、锁版本、协作快照及编辑成员集合。两条路径都将权威正文写回当前草稿并解除绑定。送审路径还在同一事务调用 `ArticleRevisionService.submit`，复用分类、正文与版本校验及审核日志，复核待审核正文与预览一致。
4. 成功后关闭会话、废弃邀请链接并通知各端只读。送审失败时回滚整个事务，发送 `resume`，各端重新拉取权限与版本后再开放编辑。若分类等元数据缺失，可先「结束协作」写回草稿，在单人编辑页补齐后送审。

单实例模式下等待和冻结保存在本机内存中，不在等待期间持有数据库行锁。服务重启后由数据库事务结果决定协作是否仍有效。无法检测已关闭标签页中从未送达服务端的私有内容。固定节点模式下的协调与限制见第 18 节。

### 并发处理

- 协作页支持标题、加粗、斜体、下划线、列表、引用和段落菜单。格式修改、撤销和重做通过同一条协作连接同步。远端改动会关闭旧段落菜单，避免把操作应用到其他段落。
- [校验器](../../frontend/src/collab/validate.ts)对 attr 按节点、属性名及属性值逐步校验，仅支持段落和标题样式、代码语言、单元格跨度。整批结束时检查表格几何结构。
- [重映射检查](../../frontend/src/editor/tiptap/rebaseGuard.ts)用映射镜像定位重放的步骤，允许同一文字重复删除和标记与删除重叠。删除对方新增文字、删行与单元格输入冲突等场景仍暂停并保留本地副本。
- [分批发送](../../frontend/src/collab/batch.ts)按原事务边界截取前缀，确认后接着发送。单个事务超过 128 步或请求体大小限制时暂停并提示导出，避免拆开表格操作。

### 刷新后找回未同步修改

内测协作页在当前标签页的 `sessionStorage` 中[暂存修改](../../frontend/src/collab/recovery.ts)，按文档格式版本、服务端确认的用户 ID 和会话 ID 隔离。记录包含本地正文、基准版本和摘要、待提交步骤以及在途操作的标识。准备发送、收到提交、转入后台和离开页面时检查暂存状态；连续输入时每 150 毫秒合并一次暂存。全部确认后删除副本。浏览器禁用存储或额度不足时提示手动导出，同步连接仍可使用。

刷新后，客户端先通过 WebSocket 鉴权并核对服务器快照，再展示恢复选项。等待选择时正文只读，仍接收其他成员的更新。

| 当前状态 | 处理方式 |
| --- | --- |
| 服务器版本已推进，正文与本地副本完全相同 | 清除已同步的副本，不重复提交。 |
| 仍可编辑，基准版本和正文摘要都匹配 | 允许预览和导出。点击「恢复并同步」后重新拉取并复核权限与版本，预先验证各批步骤及最终正文，再走正常的协作提交流程。在途批次沿用原 client 和 op，后续输入单独发送。 |
| 正文已更新、已降为只读或步骤无法安全重放 | 保留服务器正文，可导出本地 HTML 或确认放弃。即使只有部分批次已提交，也不自动将剩余修改覆盖到新版本上。 |
| 已被移除或会话关闭 | 无法取得授权快照，不显示恢复入口。 |

断网期间仍为只读。恢复需要重新联网并在原标签页打开同一文档。临时副本不保证在关闭标签页、清除浏览器数据或进程异常退出后保留。不要把它当成长期备份。

### 验证与限制

第 11 节脚本覆盖真实 WebSocket、临时 MySQL、丢失确认后重连、表格合并拆分、代码语言、远端光标、提交在途时降权、关闭会话和正文回写。作者页面的浏览器用例使用模拟接口。以下命令在 frontend 目录执行。

```sh
npm test
node --experimental-strip-types tests/probes/collab-random.mjs
E2E_PORT=3195 node node_modules/playwright/cli.js test collab-draft.spec.ts writing-continuity.spec.ts writing-references.spec.ts draft-recovery.spec.ts --workers=2
VITE_COLLAB_ENABLED=true E2E_PORT=3194 node node_modules/playwright/cli.js test collab-draft.spec.ts tiptap-article.spec.ts tiptap-p0.spec.js editor-tools.spec.ts editor-ot-p0.spec.js draft-recovery.spec.ts --workers=2
```

随机测试用固定种子模拟 1 万组三端编辑和乱序、重复、漏收后的补拉，检查最终版本与文档一致。[四端联调](../../frontend/tests/probes/network-check.mjs)还覆盖刷新恢复、已提交但确认丢失、恢复前其他人修改、只读降权和存储空间不足。未覆盖数据库故障和跨实例网络分区。内测已覆盖排空时版本变化、超时、断开、重复确认、分类错误回滚和送审成功后仅产生一条审核日志。该组测试不覆盖跨实例广播与冻结或跨标签页持久化。

## 13. 分享与成员权限（2026-12-21）

| 作者在「分享」中的操作 | 访问结果 |
| --- | --- |
| 保持默认的「仅指定成员」 | 先按用户 ID 添加，再复制成员链接。转发到未授权账号时，该账号看不到正文。 |
| 选择「获得链接的内测成员可阅读」 | 复制分享链接。仅名单内且未被移除的有效账号登录后可加入，包含收到转发的内测成员。新读者显示为「链接阅读」。 |
| 将某人设为「可阅读」或「可编辑」 | 该账号获得单独授权。关闭链接后仍可访问，再次打开分享链接也不会覆盖已授予的权限。 |
| 移除某人 | 禁止该账号通过当前或后续分享链接加入，直至作者按用户 ID 重新添加。 |
| 切回「仅指定成员」 | 立即废弃分享链接，取消仅通过链接加入的成员资格。再次开启时生成新链接。已下载或复制的内容无法追回。 |

[邀请页](../../frontend/src/views/CollabInvite.vue)从 URL 片段读取独立的随机邀请码，在当前页完成登录后以 POST 请求兑换。成功后替换为普通文档地址。普通地址和 WebSocket 消息都不携带邀请码。[成员服务](../../services/blog-service/src/main/java/com/easyjob/collab/DraftRooms.java)从登录身份取得加入者 ID，在同一会话锁下校验分享状态与撤权记录并建立只读成员关系。结束协作会清除邀请码。当前无匿名访问、修订或评论角色。

[浏览器用例](../../frontend/tests-e2e/collab-draft.spec.ts)使用模拟接口覆盖复制、登录后回到文档、权限切换、移除和失效链接。第 11 节脚本使用临时 MySQL、Spring MVC 测试请求和 WebSocket 验证服务端授权、重复加入、关闭与重开、撤权、写入拦截和结束协作。

## 14. 协作中的 AI 选区改写（本地内测）

沿用第 12 节的开关与名单。作者在已同步的协作页中选中一段文字，点击「引用给 AI」，也可在段落菜单点「问 AI」。侧栏显示本轮引用范围，点击「应用修改」后才把改动同步给协作者。编辑成员和阅读成员均无该入口。试验页不加载写作面板。

- **请求范围**　[协作适配器](../../frontend/src/collab/assistant.ts)只接受同段、格式一致且不超过 12000 个 UTF-16 单元的连续文字。引用不含标题、摘要或其余正文。账号和协作会话分别隔离写作面板的会话记录。建议只能替换选区，不能替换整个文档或改变标题。
- **发送时**　编辑端需已同步、可编辑且未在组词。每个快照关联当前会话、已确认版本和文档哈希。[Agent](../../services/python-agent/app/services/editor_tools.py)在建立本轮对话记录前用登录身份向 Blog 核对作者、内测资格、活跃会话和版本。Blog 仅返回是否允许，不把全文交给 Agent。此检查用于协作选区请求，无法限制用户自行复制文字到其他对话。复用已有写作会话和模型配置，提问及建议可能保存在作者的写作历史中。
- **换行规则**　编辑器根据选区所在的块设置 `collaboration.code_block`。普通段落和行内代码只接受一行，代码块允许多行。旧客户端未提供该字段时按单行处理。`read_editor` 将规则放进本次工具结果。普通选区的替换文本包含 CR 或 LF 时，Agent 在生成卡片前拦截并提示模型沿用原任务编号重试。应用时前端仍按当前节点复核。单人编辑沿用原规则。
- **等待时**　当前页面保留原始 ProseMirror Slice 和父节点格式，逐步映射位置，选区两端插入的新字留在外面。每个中间版本都检查原文、行内标记和容器格式，即使整段删掉又按原样重输，旧建议仍然失效。冲突时侧栏并列显示原文和当前片段。选中别处、刷新或打开另一个会话后，旧建议不能再套用。最多保留当前选区最近八次请求的快照编号。
- **确认时**　再次校验账号、权限、同步状态、快照与原文。检查替换后的文档和批次大小，再提交带原始标记的局部文字替换。沿用现有协作队列、服务器校验和撤销保护。断线、送审排空或本地修改尚未确认时禁止应用，恢复同步后可重试。若已继续编辑，请用工具栏逐步撤销。
- **验证**　[浏览器用例](../../frontend/tests-e2e/collab-ai.spec.ts)覆盖同文异位、边界插入、删除、格式变化、重选、权限和送审。第 11 节的[网络联调](../../frontend/tests/probes/network-check.mjs)由另一个编辑端在生成中插字，检查作者应用及撤销后编辑端和阅读端的正文。默认模拟模型响应，协作传输、校验及落库使用本地服务。Agent 合约由 [test_editor_tools.py](../../services/python-agent/tests/test_editor_tools.py) 单独验证。

### 真实 DeepSeek 联调

默认关闭。启用后会向 DeepSeek 官方接口发送测试选区和指令，消耗模型额度。使用合成文档和一次性测试身份，勿替换为用户资料。先准备第 11 节的本地环境，激活已安装 Agent 依赖的 Python 3.12 虚拟环境，按 Agent 本地配置提供 `DEEPSEEK_API_KEY`。在仓库根目录执行以下命令。

```sh
export COLLAB_PYTHON="$(command -v python3)"
(cd frontend && VITE_COLLAB_ENABLED=true EASYJOB_COLLAB_LIVE=1 E2E_PORT=3194 \
  node node_modules/playwright/cli.js test collab-ai.spec.ts --grep 'DeepSeek live' --max-failures=1)
EASYJOB_COLLAB_LIVE=1 python3 services/collab-engine/check.py
```

1. 浏览器测试模拟协作消息，验证普通段落精简后保持单行、代码块保留多行、选区内发生并发修改后旧建议无法提交。选区外插入的文字在应用和撤销后都应保留。
2. 网络联调使用本地 Spring WebSocket、文档校验服务和临时 MySQL。编辑成员在模型生成期间插入前缀，作者应用再撤销加粗选区的修改，编辑端和只读端都应看到同步结果。

两组测试都将浏览器提交的选区和问题交给 [Python 测试入口](../../services/python-agent/evaluation/collab_editor_live.py)，运行 Agent 决策与编辑器工具，再将真实建议封装成模拟 SSE 事件。仅允许读取编辑器和生成建议。日志中的 `elapsed_ms` 计量 Agent 图执行时间。登录、网关、Agent HTTP 流及提交前的跨服务授权未在这两组测试中串联验证。

## 15. 多账号登录、网关与 AI 流式联调（本地内测）

[启动脚本](../../services/collab-engine/check_stack.py)创建一次性 MySQL、Redis、登录密钥、测试账号和富文本草稿。按第 11 节准备工具链，另需 Redis 7.4 和安装 Agent 依赖的 Python 3.12。可通过 `REDIS_SERVER` 指定 redis-server 可执行文件。先在根目录构建当前分支，更新 Java 代码后重新打包。

```sh
mvn -B -pl services/gateway,services/auth-service,services/blog-service -am -DskipTests -Deasyjob.build.directory=target/collab-check package
python3 services/collab-engine/check_stack.py
# 可选，使用真实 DeepSeek 并消耗额度
EASYJOB_COLLAB_LIVE=1 python3 services/collab-engine/check_stack.py
```

- **数据库**　从 CI 空库结构执行两遍标准迁移。收藏缓存保留编号 072，账号操作和媒体迁移占用 073–075，协作表、草稿绑定和链接权限依次为 076、077、078。此前用旧编号手工建过表的试点库应先核对列定义，避免再次手工执行 ALTER。迁移器根据文件名记录校验和，并检查已有列。
- **登录和权限**　[浏览器测试](../../frontend/tests/probes/collab-stack.mjs)在独立 Chromium 上下文中调用密码登录接口。作者开启协作，两个成员通过分享令牌加入，作者给其中一人单独授予编辑权限，另一人保持只读。第四个账号不在内测名单中。测试经 Vite 代理和真实网关，不拦截 HTTP、SSE 或协作 WebSocket。
- **生成和确认**　Agent 通过 Triple RPC 向 Blog 核验作者和版本。只有作者的有效快照能创建运行。匿名请求应返回 401，非作者和过期快照返回 409。检查流中的运行编号、编辑建议和完成事件。作者收到建议后三端仍在版本 0，编辑成员插入前缀、作者应用、作者撤销分别到版本 1、2、3。最后核对 MySQL 中的运行归属和三笔操作顺序。
- **续签和重新登录**　同一账号、会话 ID 和授权版本下，访问令牌轮换不影响协作和待应用的建议。另一标签页重新登录同一账号时，旧编辑页应断开并进入只读。前端仅用这些信息判断会话连续性，授权仍由网关和服务端执行。
- **测试范围**　[Agent 入口](../../services/python-agent/evaluation/collab_http.py)使用真实 FastAPI 路由和执行图。默认模拟模型与语义审查，开启真实模型后仅允许合成测试指令及两个编辑工具。使用本地静态服务地址和内存检查点，跳过 ES 记忆索引初始化。本用例不验证 Nacos 多实例、消息队列、搜索或跨进程检查点恢复。

## 16. 五人持续编辑与故障恢复（本地内测）

沿用第 15 节的 Java 构建产物和本机依赖，在仓库根目录执行。每次执行都新建独立数据库、五个测试账号和一篇未发布草稿。只在这些测试进程中开启协作。两个模式均跳过 Agent，不请求付费模型。Redis 不在 PATH 中时通过 `REDIS_SERVER` 指定可执行文件。

```sh
COLLAB_STRESS=soak COLLAB_STRESS_SECONDS=1800 python3 services/collab-engine/check_stack.py
COLLAB_STRESS=faults python3 services/collab-engine/check_stack.py
```

- [持续编辑](../../frontend/tests/probes/collab-stress.mjs)使用五个隔离的 Chromium 上下文。作者邀请另外四个账号，逐人授予编辑权限。默认持续 1800 秒。每轮五人从同一版本向首段同一位置提交各自的唯一标记，等待五端版本和文档哈希一致，再开始下一轮。目标间隔两秒，较慢时等待本轮完成。统计从触发编辑到五端核对完成的整轮用时，含浏览器和测试脚本开销。最后逐个检查标记，防止五端一致地丢字或重复插入。
- [富文本并发](../../frontend/tests/probes/collab-faults.mjs)在同一张表中并发加列、改已有单元格，另三人分别改代码语言和内容、图片说明、嵌套列表。校验节点结构、属性、内容和五端图片解码。图片由本地测试服务提供，不覆盖附件上传。编辑通过 Tiptap 事务触发，不模拟键盘或中文输入法。
- [故障注入](../../services/collab-engine/stress_stack.py)依次暂停本次测试创建的 Blog、MySQL 子进程。监听到浏览器发出提交帧后终止该子进程，等待两秒再用原配置和数据目录启动。要求重传沿用原操作编号，前一笔已确认内容保持完整，待确认修改恰好出现一次。另一位成员必须还能编辑。最后五端刷新并重新获取快照。该测试使用 POSIX 信号，仅适用于支持暂停子进程的环境。
- 两种模式均检查 MySQL 快照哈希、操作编号去重、批次与版本连续性、五个写入账号和原草稿锁版本。协作中原草稿保留开启时的正文，只有结束协作才写回。测试不执行送审或发布。
- 权限接口短时不可用时，已登录用户打开协作页会在 1、2、4、8、16 秒后重试只读权限查询，仍失败可手动重试。明确拒绝或退出页面时停止，核验成功前不建立文档连接。邀请页由用户手动重试，加入、写回和送审不随权限查询自动重发。

### 2026-12-23 本机验收结果

| 场景 | 结果 |
| --- | --- |
| 五人同位插入 30 分钟 | 900 轮、4500 个标记、4500 批提交。每轮五端一致，最终 MySQL 版本 4500，未发现标记缺失或重复。整轮耗时中位数 210 ms，P95 241 ms，最大 900 ms。 |
| 富文本与故障恢复 | 富文本合并到版本 8。Blog 与 MySQL 各中断一次，从请求暂停到五端重新一致分别为 24.188 秒、5.670 秒。两次均以同一操作编号发送两次、各写入一次。后续编辑和刷新成功，最终版本 12、10 批提交，数据库快照与五端一致。 |
| 权限与回归 | 首次故障测试中，刷新遇到 503 被误报为无内测权限。修复后五端刷新通过。独立测试覆盖 503 后允许只读、503 后拒绝、邀请页不自动加入。后端 22 项、浏览器 22 项通过，另有 3 项付费模型用例未运行。 |

本次为单机单实例测试。持续编辑期间开发服务器热更新过协作页权限处理，未改变编辑协议。压力环境未启动 Agent，运行概览请求返回 503。另行运行的第 15 节模拟模型全链路测试通过。上述耗时包含本机进程启动或浏览器等待，不能用于推算生产网络延迟或多实例容量。

## 17. 用本地 Docker 构建产物验收双人协作

在仓库根目录执行以下命令。沿用第 15 节的本机依赖，Java 服务直接使用本地容器内的 JAR。需要 Docker 当前上下文指向本机，且 `easyjob-container-{auth,blog,gateway,web}-1` 容器已创建，Web 构建已启用 Tiptap 与协作入口。

```sh
COLLAB_DOCKER_ACCEPTANCE=1 python3 services/collab-engine/check_stack.py
```

[启动脚本](../../services/collab-engine/check_stack.py)用 `docker cp` 读取 Web 静态文件和三个服务的 JAR，在回环地址启动独立进程。Vite Preview 代理请求到测试网关。使用临时 MySQL、Redis、密钥和两个独立登录的 Chromium 上下文，结束后清理。Agent 与协作引擎使用工作区代码。该模式不读取容器数据库、不触发发布，不能与压力测试或付费模型开关同时启用。

[双人验收脚本](../../frontend/tests/probes/collab-acceptance.mjs)在同一篇富文本草稿上依次验证以下行为。

1. 作者通过接口创建草稿，从编辑器开启协作。浏览器禁用剪贴板后，从分享面板的手动复制框取得链接。第二个账号打开链接只读，作者单独授权后可写。
2. 两端在同一位置通过 Chromium 输入法协议同时组合并提交中文，检查两份文字恰好各出现一次。并发修改表格结构与内容、代码语言与图片说明，再插入嵌套列表项。每轮比较两端版本和完整文档。
3. 使用真实 Agent 流式接口与可控的模型回复。模型读取选区后暂停，等另一端修改选区并同步后才返回建议。作者尝试应用时应看到冲突提示，原有修改保留。
4. 单独降级和恢复编辑权限，移除后重放原链接应被拒绝。重新邀请后断开编辑者的 WebSocket，确认离线只读、恢复后补齐作者的修改，双方刷新后文档仍一致。
5. 作者打开送审确认框后，另一人再次修改正文。旧确认应提示重新核对，且不发起提交请求。再次确认后，作者返回草稿箱，另一端只读。核对仅一条送审记录、协作已关闭、分享令牌已清空、待审版本已解除协作绑定。将待审 HTML 重新解析后与双方最终文档和数据库快照逐一比较。

本机双人验收通过。此用例覆盖单实例，使用本地图片样本和模拟模型。实际操作系统输入法、附件上传、真实模型输出、容器网络和跨实例通知需分别验证。

## 18. 固定双实例协作内测

集群模式默认关闭。两个 Blog 进程共用 MySQL、Redis 和同一份内测名单，每个进程有独立的实例名。下面给出节点 a 的配置，节点 b 只需将 `node` 改为 `b`，并沿用各自的端口、密钥和内测名单配置。

```yaml
easyjob:
  collab:
    enabled: true
    cluster-enabled: true
    node: a
    nodes: a,b
    topic: easyjob:collab:local-pilot:v1
```

- **编辑和权限**　[DraftCluster](../../services/blog-service/src/main/java/com/easyjob/collab/DraftCluster.java)通过 Redis Pub/Sub 转发房间变更通知。通知不带正文、编辑步骤或链接令牌。浏览器收到通知后重新拉取，服务端按数据库中的当前身份和成员权限判断能否读写。通知漏收时，现有客户端每五秒主动拉取。
- **在线与光标**　只转发会话、实例、连接、用户标识及光标位置和版本。每端按本地接收时间淘汰超过六秒的记录，展示前按当前成员列表过滤。只有文档版本一致时才显示光标。
- **结束协作或送审**　发起端用带二十秒过期时间的 Redis 键标识本轮操作。每个节点都暂停新连接，按标签页等待本地编辑者确认版本和正文摘要，包括同一用户的多个标签页。没有编辑者的节点也须确认。发起端检查订阅数、逐节点回执和全体可写成员的覆盖情况。等待期间不持有 SQL 行锁。各节点最多等五秒，发起端确认窗口为六秒。缺少回执、成员离线、轮次失效或超时均中止，草稿保留。
- **提交与恢复**　MySQL 事务内复核绑定、版本、摘要和成员，结束前检查十秒时限。成功后通知关闭，失败后通知恢复。Redis 脚本只释放同轮次的键。已经确认的节点漏收结束通知时，十二秒后解除本地冻结并让浏览器重新拉取。Redis 不可用时新连接和送审可能失败，不会自动切换到单实例送审。

同一集群内的节点名必须唯一，名单、频道和协作开关必须一致。Redis Pub/Sub 频道按环境隔离，避免不同环境共享同名频道。该方案仅用于固定名单和单 Redis 服务的内测，扩缩容期间应暂停送审。未验证 Redis 集群、自动故障转移或长时间网络分区。

### 复测

沿用第 17 节工具链和容器，先构建工作区 Blog 服务。在仓库根目录执行以下命令。

```sh
mvn -B -pl services/blog-service -am -DskipTests -Deasyjob.build.directory=target/collab-check package
COLLAB_CLUSTER_ACCEPTANCE=1 python3 services/collab-engine/check_stack.py
python3 services/collab-engine/check.py
```

[测试进程](../../services/collab-engine/check_stack.py)从本地容器复制 Auth、Gateway 和 Web 构建产物，启动两组网关与 Blog。作者通过第一组，编辑者的协作 WebSocket 固定到第二组。两端共用一次性数据库、独立 Redis 和本地文档引擎。测试检查真实变更帧、跨实例光标与成员权限，并模拟编辑者离线、在线但丢失确认消息，最后核对待审文档和唯一送审日志。AI 使用模拟模型。测试不修改日常运行的 Compose 配置。

### 本机验收结果

双实例浏览器联调与默认单实例四账号回归均通过，Java 测试 25 项通过。编辑者离线及在线但丢失确认消息时，送审均返回业务码 409。确认超时后两端恢复编辑且内容不变。重新确认后仅写入一条送审日志，待审 HTML 重新解析后与最终快照一致。

在本机回环网络，按操作 ID 配对作者发出的 `submit` 帧和编辑者收到的 `commit` 帧，20 次顺序插入的 P95 为 19 ms，最大 27 ms。一次移除成员的 HTTP 请求发出至对方 WebSocket 关闭用时 63 ms。以上为 Playwright 观测值，不含编辑器本地输入合批和对端绘制时间，不能推断生产负载下的延迟。

## 19. 协作自动保存与手动版本

### 自动保存

每次成功提交仍然先在 MySQL 事务里追加操作，更新最新版本、批次和摘要，再向浏览器确认。客户端显示“已同步”后，重启不依赖原来的 JVM 进程。浏览器中尚未收到确认的内容仍走原有的本地副本和幂等重传机制。

- [文档缓存与恢复](../../services/blog-service/src/main/java/com/easyjob/collab/DraftDocuments.java)使用 Caffeine 缓存每个房间最近的完整文档，单 JVM 按估算重量上限 32 MiB 管理，闲置十分钟后过期。成员和角色每次读写都重新查库。增量拉取直接读操作日志，只有需要完整正文时才读取缓存或重放。
- 每累计 **100 批**，在当前提交事务内更新完整快照。第一次未写快照的提交将到期时间设为 **30 秒后**。每秒轮询最多 32 个到期会话，在行锁外还原正文，只在版本、批次和摘要仍一致时更新。积压或写入竞争可能推迟时间触发的快照。结束协作、送审、恢复历史版本均强制写入当前快照。
- 批次号和版本号独立。恢复按批次顺序检查起止版本、步数及请求摘要，校验引擎逐批执行并核对每批正文摘要。日志断档或摘要错误时拒绝使用还原结果。AI 授权、送审和保存版本依据最新版本和摘要，不依赖定期快照是否已追平。
- 自动快照只保留最近一份，操作日志尚未裁剪。普通提交不再向数据库发送完整快照字段，MySQL 实际日志写入量还取决于行镜像等配置。

### 版本历史

作者在协作页点击「版本历史」，为已同步的内容输入名称并保存。每个会话版本最多记录一次，重复请求保留原有名称。可分页查看和预览文字。首版限作者在当前活跃会话中使用，结束协作后暂不提供跨会话回看。

恢复前所有可编辑端必须在线并完成确认。服务端把恢复前的内容保留到版本历史，将目标正文写成一个新的整篇替换操作，版本号继续递增。备份、操作日志、快照在同一事务中提交。恢复后重新开放编辑，其他端走正常增量拉取。恢复时若正文或编辑成员已变化，取消操作并提示重新核对。手动版本仅覆盖正文，不修改文章标题、分类和审核状态。

### 内测与升级

先依次执行 [079 快照迁移](../../services/python-agent/migrations/079_collab_checkpoints.sql)和 [080 版本保留迁移](../../services/python-agent/migrations/080_collab_version_retention.sql)，再使用配套的文档引擎、Blog 和 Web 构建。旧会话的快照位置为空时，以原有最新版本及批次作为起点。新旧 Blog 写入端不能混跑。回退前先停止新增协作和写入，使用新版本排空并结束活跃会话，核对所有最新正文均已写回。旧版本会将滞后的快照当成最新正文。

沿用第 18 节的 Blog 构建和本机依赖，以下联调在临时目录构建工作区前端，使用本地容器中的 Auth 和 Gateway。故障测试只中断测试脚本新建的进程。

```sh
python3 services/collab-engine/check.py
COLLAB_CLUSTER_ACCEPTANCE=1 COLLAB_WORKTREE_UI=1 python3 services/collab-engine/check_stack.py
COLLAB_STRESS=faults python3 services/collab-engine/check_stack.py
```

本地验证覆盖旧快照起步、每批两步连续 99 批后重建缓存、第 100 批落快照、到期刷写和损坏日志拒绝恢复。双实例浏览器测试验证作者保存、恢复、通过自动备份再次恢复、撤权和送审。五端故障测试分别中断 Blog 和 MySQL，未确认的提交各重传一次，最终五端与 MySQL 一致，版本 12，共 10 批。

## 20. 内测的批量追赶、版本保留和编辑工具

- **版本冲突**　保存版本、恢复、结束和送审读取到领先于目标的快照时，按现有契约返回 HTTP 200 和业务码 409。校验失败时阻止写入并记录房间和版本号。引擎连接异常返回 503。
- **增量追赶**　新版浏览器拉取时声明 `catchUp: true`。首批仍使用原有 `commit` 帧，后续批次放入可选的 `following` 数组。每次至多 8 批，追加前检查累计 256 步及 256 KiB 的批次数据预算。单个大版本恢复操作可以独占一帧，不能拆分。客户端逐批检查基准版本、步数、操作确认及文档摘要。校验期间若发生本地输入，从最后确认边界继续拉取。旧客户端和提交响应沿用单批协议。
- **光标与控制消息**　浏览器每秒采样，位置与版本不变时约每三秒上报一次。服务器按连接限制间隔为 750 毫秒，处理时实时查询成员。静止时看到他人光标的延迟可能增加。光标使用独立的 Redis 频道（原频道加 `:cursor` 后缀），单工作线程、最多 256 个排队任务，过载时淘汰最旧的待处理光标。控制消息由虚拟线程处理，节点名单和送审回执校验保持不变。所有节点应同步更新。集群默认沿用第 18 节的固定名单，动态成员内测见第 21 节。
- **版本历史**　每个会话的命名版本上限为 100 个。旧数据全部按命名版本保留，已超过上限的会话仍可查看、恢复和自动同步。新建的恢复前备份独立保留最近 20 份，按数据库标识区分，不按标题清理。若当前版本已保存，沿用原记录。恢复后尚未发生新编辑时，发起页可在版本历史中查看并撤销上次恢复，需再次预览、确认和全端同步。普通撤销依然只作用于本地编辑。
- **编辑器**　协作和单人 Tiptap 共用链接、斜杠菜单、上传及目录。图片上传使用已有的文章图片接口。远端操作移动插入点时同步映射位置，原位置被删除后取消插入。链接弹窗打开期间正文或选区发生变化时要重新选择。

### 双实例复测

按第 19 节准备构建。故障和持续写入模式使用工作区构建的 Auth、Gateway、Blog 及前端，使用独立数据库、Redis 和五个测试账户。两个编辑者经第二个网关连接，其余三个经第一个网关连接。测试脚本检查跨端正文、批次连续性、操作编号及 MySQL 最终摘要。

```sh
COLLAB_STRESS_CLUSTER=1 COLLAB_STRESS=faults python3 services/collab-engine/check_stack.py
COLLAB_STRESS_CLUSTER=1 COLLAB_STRESS=soak COLLAB_STRESS_SECONDS=60 python3 services/collab-engine/check_stack.py
```

### 本机测试记录

双实例验收中，两个 Chromium 用户经不同网关完成中文输入、目录与标题、链接、模拟图片上传、恢复与撤销恢复、成员降权与撤销、断线追赶及送审。离线端错过 11 批，单次收到最多 8 批，重新加载后两端与送审正文一致。缺失远端确认时送审返回业务码 409。AI 建议使用模拟模型。

五账号双实例连续写入 60 秒，共 30 轮，每轮五端同时插入，浏览器全部显示同步且正文一致后计时结束。整轮耗时中位数 217 ms，P95 为 362 ms，最大 365 ms。最终 150 批、版本 150，MySQL 快照与五端摘要一致。独立故障测试在提交未确认时分别中断临时 Blog 和 MySQL，恢复耗时约 16.0 秒和 5.7 秒。两笔提交分别重传一次，五端刷新后与数据库一致，共 10 批、版本 12。以上为本机小规模结果，不能推算生产容量。


## 21. 动态协作节点内测

适用于 Blog 实例数量会变化的部署。先完成第 20 节的迁移，再执行 [081 节点租约迁移](../../services/python-agent/migrations/081_collab_node_lease.sql)。所有参与协作的进程共用一个文档数据库、同一 Redis 及频道，并使用相同的内测用户名单、文档引擎和协议版本。以下配置叠加在原有内测配置上，须移除固定名单 `nodes`。

```yaml
easyjob:
  collab:
    enabled: true
    cluster-enabled: true
    dynamic-membership: true
    node: blog
    topic: easyjob:collab:local-pilot:v1
```

**首次切换与回退**　动态模式默认关闭。固定模式、动态模式和单实例模式之间不可混跑。切换前暂停协作入口，让编辑者同步并关闭标签页，等待在途操作结束，停掉全部原协作进程后统一切换。确认新实例都已注册并可互通再开放入口。后续在同一动态模式内可以逐台替换，各实例允许共用部署名。

**实例身份与写入**　[DraftMembership](../../services/blog-service/src/main/java/com/easyjob/collab/DraftMembership.java)每次注册生成独立 UUID，部署名只用于排查。MySQL 以 UTC 时间判定 15 秒租约，每个进程约每 3 秒续约。进程按本地单调时钟计算 12 秒安全时限，超时拒绝处理协作帧。正常退出时注销，异常退出后由租约到期剔除。失效后重新注册会更换 UUID 并断开旧连接。提交编辑批次时，在会话事务内额外锁读本实例的有效租约，防止旧连接借用新身份写入。

**送审、结束协作和恢复版本**　发起方先用 Redis 锁暂停新连接，再从 MySQL 读取有效实例名单。每个 UUID 都要确认，包括没有编辑者的实例。所有可写成员仍须在线且其编辑标签页都已同步。动态模式忽略 Redis 订阅人数，额外订阅者无投票权。收到确认后，在同一个写事务结束前再次锁读有效名单，核对发起方身份和时限。缺少确认、前后名单不一致或超时会返回业务码 409。等待实例稳定、编辑者重连并核对正文后再重试。进程异常退出后，即使替换实例已经就绪，也可能需要等旧租约到期。

### 本机复测

按第 19、20 节准备本机构建和测试依赖。第一条命令使用两个网关、两个编辑账号与一个额外的 Redis 订阅者，临时扩容到三个同名 Blog 实例。测试在最后一个编辑端确认前注入临时租约，检查草稿绑定、分享和审核记录，再验证空闲实例崩溃、同名替换及正常缩容。第二条命令使用五个账号，在编辑尚未确认时分别中断临时 Blog 和 MySQL。

```sh
COLLAB_DYNAMIC_MEMBERSHIP=1 COLLAB_CLUSTER_ACCEPTANCE=1 COLLAB_WORKTREE_UI=1 python3 services/collab-engine/check_stack.py
COLLAB_DYNAMIC_MEMBERSHIP=1 COLLAB_STRESS_CLUSTER=1 COLLAB_STRESS=faults python3 services/collab-engine/check_stack.py
```

本机验收通过。送审确认途中加入临时租约后返回业务码 409，草稿仍绑定原会话且无新增送审记录。三实例中一个空闲实例失联时，额外 Redis 订阅者未能替代其确认。同名替换并缩容后最终只送审一次。五账号故障测试中，Blog 和 MySQL 中断后的恢复时间分别约为 24.2 秒和 5.7 秒，两笔未确认的编辑各重传一次。最终共 10 批、版本 12，操作编号无重复，MySQL 快照摘要与五端一致。

以上测试使用本机单 Redis 和单 MySQL，未覆盖 Redis 集群、主从切换或长时间网络分区。


## 22. Redis 故障隔离和多账号验证

[DraftBroadcast](../../services/blog-service/src/main/java/com/easyjob/collab/DraftBroadcast.java) 为正文变更通知和光标分别使用一个后台线程，每个队列最多保留 256 项。正文通知按会话合并，光标按连接合并，过载时淘汰最久没有更新的项。排队超过五秒的消息不再发送。MySQL 中的编辑批次、版本和原文不进入队列。漏收通知由客户端五秒一次的拉取补齐，下一次采样会重新上报光标。Blog 的 Redis 连接和命令超时均设为两秒，此配置适用于该服务的共享 Redis 客户端。

新连接准入、排空、节点投票、释放仍使用原有校验。Redis 故障期间已有连接可能继续编辑，重新连接、登录检查与送审仍可能失败。主 Redis 的持久化切换见[部署指南](../operations/deployment.md#登录会话-redis-的-aof-迁移)。测试前按第 15 节重新构建 Blog、Gateway、Auth，使用安装了 redis-py 的测试环境。

```sh
COLLAB_DYNAMIC_MEMBERSHIP=1 COLLAB_STRESS_CLUSTER=1 COLLAB_STRESS=redis python3 services/collab-engine/check_stack.py
COLLAB_DYNAMIC_MEMBERSHIP=1 COLLAB_STRESS_CLUSTER=1 COLLAB_STRESS=soak COLLAB_STRESS_USERS=10 COLLAB_STRESS_SECONDS=90 python3 services/collab-engine/check_stack.py
COLLAB_DYNAMIC_MEMBERSHIP=1 COLLAB_STRESS_CLUSTER=1 COLLAB_STRESS=soak COLLAB_STRESS_USERS=20 COLLAB_STRESS_SECONDS=120 python3 services/collab-engine/check_stack.py
```

### 本机实测

- [故障测试](../../frontend/tests/probes/collab-redis.mjs)先登录，再在临时 Redis 在线开启 AOF 并确认重写完成。[回环代理](../../services/collab-engine/redis_proxy.py)仅暂停 Blog B 和 Redis 之间的双向转发，保留 TCP 连接。相隔约 600 毫秒连续编辑两次，第二次从输入到本机显示已同步耗时 89 毫秒，两端约 4 秒收敛。分区期间送审和恢复均返回业务码 409。解除分区后可恢复版本。随后强制终止测试 Redis，已有连接仍同步了一笔编辑，网关拒绝送审并返回 HTTP 503。重启后原登录可用，恢复和撤销恢复均成功，故障阶段文档连接未关闭，最终两端与 MySQL 一致。
- 10 人持续约 90 秒，46 轮、460 批。20 人持续约 120 秒，60 轮、1200 批。每轮都核对全部浏览器正文，最终核对数据库、操作编号和批次连续性。两轮分别观测到第 100 到 400 批和第 100 到 1200 批之间的每个整百快照。独立集成测试还检查了第 99 批不写全量快照、第 100 批写入，以及首次写入后设定 30 秒期限，后续编辑不延后该期限。
- 整轮耗时从同时提交到所有页面一致。10 人中位数 343 毫秒，P95 为 935 毫秒，最大 1292 毫秒。20 人中位数 977 毫秒，P95 为 1775 毫秒，最大 2139 毫秒。单机共享资源，测试有部分重叠，不能据此推断生产容量。
- 20 人共用回环地址启动时，登录刷新请求触发 HTTP 429，部分文档连接首次尝试失败，全部进入编辑状态后才开始计时。测试使用本地 Vite，依赖预构建期间发生过页面重载。压测不启动 Agent，概览接口的 503 不计入协作结果。未覆盖长时间断网、Redis 主从切换和生产流量。

## 23. 同一段落的多人并发和登录配额

### 从提交到显示

- [协作存储](../../services/blog-service/src/main/java/com/easyjob/collab/DraftCollabStore.java)每次普通读取通过一次关联查询校验会话状态、版本和当前成员角色。写入事务仍依次锁会话和成员，复核版本、权限、幂等键和节点资格。相同实例收到同一文档同一基准版本的提交时，后到的请求最多等 100 毫秒，再查版本和权限。等待和文档校验都在事务外。
- 每个 Blog 实例按会话和起始版本短暂缓存已提交的不可变操作。权重预算约 8 MiB，两分钟未访问过期。命中缓存也要查当前权限，不缓存登录结果、角色或待提交操作。未命中时按版本索引取连续批次。
- [文档连接](../../services/blog-service/src/main/java/com/easyjob/collab/DraftSocket.java)按文档在 25 毫秒内合并变更通知。失去提交先机的客户端可通过 `catchUp` 直接获取最多八批连续操作，保留原有字节和步数预算。旧客户端仍收到首批。提交遇到并发时，新客户端在 100 毫秒内随机错开重试，排空时跳过错峰。
- [浏览器](../../frontend/src/collab/client.ts)只合并其他账号的连续无格式纯文本插入，且本地待同步内容也必须为空或全是这类插入。每个提交边界仍独立验证版本、文档和哈希，整组验证后才更新视图。本人回执、删除、格式和结构操作逐批处理。校验期间出现本地输入或输入法合成时，仍从最后确认的位置重新拉取。

### 复测方法

按第 15 节重新构建服务，使用具备 redis-py 的测试环境。每次测试在临时目录构建前端，使用回环地址、独立浏览器上下文和临时数据库，不读取正在运行的业务库。两个网关分别承载一半文档连接。第一条命令保留默认登录限流，超过 20 个账号时先登录超出部分，等 61 秒再登录其余账号。第二条命令仅在临时网关给密码登录设置等于账号数的独立配额，所有账号并发登录并分别续签。部署参数见[登录限流](../operations/deployment.md#多人协作时的登录限流)。

```sh
COLLAB_DYNAMIC_MEMBERSHIP=1 COLLAB_STRESS_CLUSTER=1 COLLAB_STRESS=soak COLLAB_STRESS_USERS=24 COLLAB_STRESS_SECONDS=60 python3 services/collab-engine/check_stack.py
COLLAB_DYNAMIC_MEMBERSHIP=1 COLLAB_STRESS_CLUSTER=1 COLLAB_STRESS=soak COLLAB_STRESS_USERS=32 COLLAB_STRESS_BURST=1 COLLAB_STRESS_SECONDS=60 python3 services/collab-engine/check_stack.py
```

每轮所有账号向同一位置插入不同标记，目标每两秒一轮，上一轮全员一致后再开始下一轮。耗时包含浏览器调度、版本显示等待和全员正文比对。MySQL 通过临时库的 performance_schema 摘要在写入前后做差，统计涉及协作表的 SELECT，包括权限、在线成员、租约和快照查询，扣除测试自身采样。不含登录、写语句或其他业务查询。结束后另查数据库，核对操作连续性、参与人、幂等键、最终快照哈希和原单人草稿。

### 24 人对照

同机双实例，每次 60 秒，使用默认登录配额，登录分两个窗口。原始基线使用 Vite 开发服务器，复测改为临时静态构建，避免开发服务器依赖优化触发重载。两次均在所有人进入文档后计时，前端构建方式和机器负载仍可能影响结果。

| 指标 | 优化前 | 优化后 |
| --- | ---: | ---: |
| 轮次 / 落库批次 | 30 / 720 | 30 / 720 |
| 整轮中位耗时 | 1510 ms | 961 ms |
| 整轮 P95 | 2027 ms | 1585 ms |
| 整轮最大耗时 | 2028 ms | 1687 ms |
| submit / pull 请求 | 6664 / 15043 | 3488 / 8407 |
| 协作 SELECT 总计 | 97726 | 23177 |
| 每批成功写入对应的协作 SELECT | 135.7 | 32.2 |
| 打开页面时续签 HTTP 429 | 24 | 0 |
| 启动 / 写入时文档连接关闭次数 | 7 / 1 | 0 / 0 |

两次最终快照均与各自所有浏览器一致。优化后仍有 3488 次提交竞争 720 次落库，写入按文档串行确认。仅合并读取和通知的中间版本，29 轮 P95 曾达到 3051 毫秒，因此保留了客户端重试错峰和纯文本合并渲染。另用独立登录配额验证过 24 人集中登录和续签，均成功。

### 32 人集中登录与同步

临时网关设置 `GATEWAY_LOGIN_LIMIT=32`。同一回环地址的 32 个独立账号全部登录成功，并发创建浏览器上下文到登录完成共 1872 毫秒。随后 32 次续签都返回正确账号。启动和写入期间没有观察到认证限流或文档连接关闭。

60.45 秒完成 29 轮，928 批落库。整轮中位耗时 1634 毫秒，P95 为 2466 毫秒，最大 2823 毫秒。共 6737 次 submit、16792 次 pull、42974 次协作 SELECT，平均每批 46.3 次 SELECT。所有客户端与 MySQL 最终一致，未发现缺失标记或重复批次。

本轮压测不启动 Agent，概览接口的 503 与文档同步分开统计。结果仅覆盖单机双实例和短文同位置并发输入。32 人时 P95 已超过两秒的目标写入间隔，压测在上一轮完成后才会发起下一轮，未测持续积压、跨地域网络和长文负载。32 是脚本上限，不能据此确定生产容量。

## 24. 按文档分配写入节点的内部试点

### 配置和回退

默认关闭。先对隔离库执行 [082 迁移](../../services/python-agent/migrations/082_collab_inbox.sql)，同步更新文档引擎、浏览器和所有 Blog 实例。在已有动态成员内测配置上给每个实例增加 `--easyjob.collab.document-queue=true`。所有实例共享文档库、相同的内测名单和队列配置。避免在同一租约名单中混跑两种写入路径。切换或回退前暂停新编辑，确认客户端全部同步且队列表为空。回退时统一关闭开关，保留新表和操作记录的附加字段。单机模式和固定成员模式继续使用原提交路径。

### 数据路径

1. 两个客户端可连接不同网关及 Blog。收到提交的实例先查成员权限、文档基准和操作编号。基准已过期则直接返回缺失的提交。通过校验的操作写入 MySQL 短期队列表，Redis 保持只传通知和控制消息。每个接入实例最多同时等待 256 笔，单笔有效期 7 秒，每 5 秒清理过期项。队列表包含未确认的编辑内容，应与正文库使用相同的访问和备份保护。删除队列行不会清除日志或备份中的历史数据。
2. [DraftQueue](../../services/blog-service/src/main/java/com/easyjob/collab/DraftQueue.java) 使用文档会话 ID 和进程租约 ID 做最高随机权重哈希。每篇文档只有得分最高的有效实例负责校验和提交。普通输入按最早票据等候 30 毫秒，同一基准聚集 8 笔及以上时等候 120 毫秒，后续输入不会无限延长等待。处理节点每次取最多 64 笔，输入步骤合计最多 256 KiB。每个实例最多同时处理 16 篇文档。有本地等待者时大约每 20 毫秒检查一次，否则大约每 150 毫秒发现跨实例任务。以上是调度间隔，未包含查库与校验耗时。
3. [文档引擎](../../services/collab-engine/order.mjs)在事务外按票据号顺序校验。只有客户端明确支持的单步无格式文本插入可以在同一基准上连续映射，按 UTF-16 长度计算插入位置。同点插入按顺序追加。遇到删除、格式、结构操作或旧客户端时，先提交可以确认的前缀，剩余客户端拉取新版本后按原协议重算。没有把不同作者合为一笔操作。
4. 在文档行锁下复核版本、成员、源节点与处理节点租约、排空状态和票据。通过后批量插入操作日志，更新一次文档头，必要时在整组末尾写全量快照。快照可以越过第 100 批，不会把整组拆开。保存原请求摘要供幂等重试，重放使用映射后的步骤与摘要。接入端只有在已提交版本推进后才回读响应，再次检查当前权限。浏览器逐批验证，支持一次回读最多 64 笔，旧客户端仍为 1 或 8 笔。
5. 票据过期、节点终止或等待超时都可能触发客户端重连。新主节点依据数据库中已提交的版本继续处理，浏览器拉取已确认边界后的操作，再决定是否重发。同一笔在途提交保留操作编号。主节点只处理正文提交，送审、版本恢复和结束协作仍使用原有的集群排空协议。

### 隔离测试

```sh
export COLLAB_DYNAMIC_MEMBERSHIP=1 COLLAB_STRESS_CLUSTER=1
COLLAB_DOCUMENT_QUEUE=0 COLLAB_STRESS=soak COLLAB_STRESS_BURST=1 COLLAB_STRESS_USERS=40 COLLAB_STRESS_SECONDS=60 python3 services/collab-engine/check_stack.py
COLLAB_DOCUMENT_QUEUE=1 COLLAB_STRESS=soak COLLAB_STRESS_BURST=1 COLLAB_STRESS_USERS=40 COLLAB_STRESS_SECONDS=60 python3 services/collab-engine/check_stack.py
COLLAB_DOCUMENT_QUEUE=1 COLLAB_STRESS=soak COLLAB_STRESS_BURST=1 COLLAB_STRESS_USERS=32 COLLAB_STRESS_SECONDS=60 python3 services/collab-engine/check_stack.py
COLLAB_DOCUMENT_QUEUE=1 COLLAB_STRESS=leader python3 services/collab-engine/check_stack.py
COLLAB_DOCUMENT_QUEUE=1 COLLAB_STRESS=faults python3 services/collab-engine/check_stack.py
```

复用第 23 节的双实例环境和计时方法。浏览器探针上限提高到 48，实际测了 32 和 40。集中登录时只调整临时网关的独立登录配额。每轮耗时从发起同位置插入开始，直到所有浏览器显示目标版本且正文一致，包含自动化等待和页面渲染。每次测试结束都核对 MySQL 日志与快照。队列压测还要求同一文档全程只有一个处理实例，队列最终为空。

| 40 人同段并发 | 有效写入 | 中位耗时 | P95 | 最慢一轮 | 提交次数 | 协作 SELECT / 有效写入 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 队列关闭 | 400 | 3984 ms | 20041 ms | 20041 ms | 3550 | 67.8 |
| 队列开启，统一等候 30 ms | 1080 | 1481 ms | 4131 ms | 5089 ms | 1535 | 13.8 |
| 队列开启，密集输入等候 120 ms | 1200 | 930 ms | 2389 ms | 4681 ms | 1335 | 9.6 |

关闭时出现两次文档连接关闭，只完成 10 轮，P95 等于最大值。单机进程共享资源，机器负载不同，不宜用该异常值计算加速倍数。最终 40 人测试完成 30 轮，1,161 笔插入由主节点重新定位。40 人集中登录、续签成功，文档连接未关闭。最慢一轮发出 106 次提交，另一轮只发出 40 次也耗时 2389 毫秒，仍有长尾。

最终 40 人测试统计到 11,475 次协作 SELECT，包含 1,586 次队列相关查询。操作日志插入 1,200 行，文档会话行更新 39 次。代价是写入阶段还观察到队列表插入 1,327 行、删除 1,325 行。这里的数字是写入时间窗口内的 MySQL 摘要差值，结束后单独断言了队列为空。读请求减少不能直接推导出总磁盘写入量降低。

32 人最终复测约 60.7 秒，31 轮共 992 批。中位耗时 569 毫秒，P95 为 1216 毫秒，最大 1246 毫秒。提交 1064 次、拉取 1491 次、协作 SELECT 9602 次，平均每批 9.7 次。操作日志新增 992 行，文档会话更新 36 次，956 笔由服务端重新定位。32 个账号集中登录和续签成功，启动及写入期间文档连接均未关闭。与第 23 节 32 人记录对照，基准写入 928 批时平均每批查询 46.3 次，整轮中位和 P95 分别为 1634 和 2466 毫秒。

两组都使用短文、同位置纯文字输入、独立 Chromium 上下文和同机双实例。每一轮都等最慢页面完成再进入下一轮。没有模拟大量长文同时热写、跨地域网络、长时间积压或生产流量。没有启动 Agent，概览请求的 503 不计入协作测试结果。

### 故障复核

单独用 5 个浏览器测试确认丢失和主节点退出。丢弃一次成功回执后，正文中对应编辑仅出现一次。随后挂起主节点，等另一实例收到新编辑并入队后终止主节点。客户端两次提交使用同一个操作编号，数据库确认由不同租约的处理节点写入一次。重启后所有页面与 MySQL 一致，还能继续编辑。从请求注入故障到进程重启且全部页面同步共 24.24 秒，包含租约等待、服务启动和浏览器重连，不能据此单独估算选主耗时。

另一次 5 人测试覆盖表格列与单元格、代码语言与文本、图片和嵌套列表。分别在提交未确认时终止并重启 Blog 和 MySQL，实测各用 16.40 秒和 5.96 秒恢复。中断期间部分接口返回 503，恢复后五端重新加载的快照与数据库一致。以上均为单次故障演练，未测 40 人持续输入期间的切换。

## 25. 队列回读和主节点切换优化

沿用第 24 节试点开关、082 迁移和测试命令。本节更新排队、完成检查与租约调度参数。所有队列实例应同时升级。

- **队列调度**　首次少于 8 笔时从首笔算起等候 30 毫秒。达到 8 笔后，首笔等满 100 毫秒且最近 45 毫秒未再增加票据即可处理。每当主节点成功合并至少 8 笔，会将该批数量在内存中保留 5 秒，最多记 1,024 个房间。在这 5 秒内，后续批次要等到票据数量达到上次记录且首笔等满 30 毫秒，或首笔等满 100 毫秒且 90 毫秒未增加票据。短时从多人输入回到单人时可能因此多等约 70 毫秒。任何情况下，满 64 笔或首笔等满 220 毫秒即具备处理条件，优先调度最早到达的文档。查库、调度和处理耗时另计。缓存丢失只会影响等候时间。
- **回读与清理**　提交事务成功后，处理节点把不可变操作写入本地缓存。其他实例按房间和起始版本合并并发缓存缺失的查询。每个请求都独立核验权限和文档版本。提交通知会触发接入实例检查 MySQL，漏收时有等待者的实例每 200 毫秒检查一次。只批量清理本机已登记且查到完成条件的票据，超时和过期仍有单独清理路径。
- **通知去重**　队列提交的 Redis 通知携带目标版本。已经发过该版本回执的连接跳过重复唤醒。权限变化使用独立的通知键，合并时优先保留强制刷新。浏览器收到的唤醒信息仍只有 `changed`，断线恢复与五秒补拉继续保留。
- **主节点切换**　队列模式每秒续租一次。数据库中距上次成功续租已满 5 秒的实例暂时退出处理节点候选集。文档锁内再次核对候选集和写入者，避免旧节点按过期的选择结果提交。原 15 秒节点租约仍用于判断连接归属和排空投票，不能因短暂停顿跳过某个在线编辑端。代价是每个队列实例的正常续租写入由每分钟约 20 次增至约 60 次。

### 如何读延迟

压测从同一台机器发起一轮输入。分别记录最后一个浏览器开始插入、首次发出提交、该轮最后一条操作日志的 MySQL 语句时间、最后一个页面收到目标版本、最后一个页面的状态栏显示该版本，以及脚本核对所有文档完成的时间。各列都从同一个起点计算。日志语句时间早于事务提交，状态栏用 MutationObserver 采样，不能直接表示屏幕绘制时间。保留原 `Soak` 全员核验指标，另输出 `Stage ms` 的分位数。

### 5 人切换演练

将处理节点候选窗口缩短到 5 秒后，重复第 24 节的丢失回执和主节点退出测试。掉线前已提交的内容仅出现一次。存活端发出的待处理编辑只提交一次，5,315 毫秒后该端确认。脚本从请求故障注入到所有页面同步耗时 15,859 毫秒，包含故障实例重启和掉线页面重连。数据库核实处理节点租约已变化，7 笔日志与五端正文一致。此演练在引入 5 秒批量大小缓存和调整节点查询索引前执行，5 人场景不会触发该缓存。切换时间来自单次演练。

### 复测过程

使用第 24 节的 40 人命令，增加分段计时后先测原队列。48 人只改 `COLLAB_STRESS_USERS=48`。登录配额仅在临时网关中调整。下表每行是一次独立运行，P95 采用向上取整的顺序统计量。全员核验包括 Playwright 等待、取回正文、检查哈希和本轮文字。各轮需等待所有人同步，最慢的几轮会减少总轮数。

| 版本 | 人数 | 轮数 | 写入批次 | 页面 P95 | 全员核验 P95 | 协作 SELECT / 批 | 写入期间连接关闭次数 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 本次原队列基线 | 40 | 30 | 1,200 | 1,380 ms | 1,693 ms | 10.0 | 0 |
| 通知去重和回读合并，与 Java 测试同时运行 | 40 | 30 | 1,200 | 1,400 ms | 1,887 ms | 6.9 | 0 |
| 再批量清理票据 | 40 | 31 | 1,240 | 1,544 ms | 2,092 ms | 6.8 | 0 |
| 再按最近批量大小调整等候 | 40 | 27 | 1,080 | 1,475 ms | 5,352 ms | 6.9 | 40 |
| 同上 | 48 | 30 | 1,440 | 1,285 ms | 1,756 ms | 6.3 | 0 |
| 再统一节点锁顺序 | 40 | 31 | 1,240 | 716 ms | 1,038 ms | 6.2 | 0 |
| 同上 | 48 | 30 | 1,440 | 1,284 ms | 1,736 ms | 6.4 | 0 |

批量清理时，第 27 轮 40 人发出 114 次提交，文档头从第 1,040 版先推进到 1,061 版，随后才到达 1,080 版。短时间记住上一轮批量大小是为了减少先提交少量票据导致的客户端重算。后续 40 人测试中，1,080 次有效写入对应 1,115 次提交，但代理记录了连接重置，写入期间共有 40 次关闭事件。浏览器最终与 MySQL 一致。关闭事件数不能推断受影响的独立人数。后续探针增加关闭码、连接序号和时间记录。

48 人测试中一次节点续租出现 `CannotAcquireLockException`。续租根据主键定位实例后更新过期时间索引。调整后节点名单加锁查询也强制走主键，避免先锁过期时间索引再访问主键。此后压测记录临时 MySQL 的行锁等待次数、耗时差值。此环境的全局状态未返回单独的死锁计数，后续探针还记录协作 SQL 语句的错误总数，无法按错误号单独统计死锁。没有证据证明上一组的断连与此次锁异常有关。

### 最终两次运行

| 人数 | 输入 P95 | 提交 P95 | 日志插入 P95 | 收到目标版本 P95 | 页面中位 / P95 | 全员核验中位 / P95 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 40 | 232 ms | 275 ms | 362 ms | 688 ms | 525 / 716 ms | 718 / 1,038 ms |
| 48 | 242 ms | 302 ms | 804 ms | 1,264 ms | 746 / 1,284 ms | 1,055 / 1,736 ms |

40 人发出 1,240 次提交，文档头更新 31 次，1,209 笔插入由主节点重新定位。协作 SELECT 共 7,734 次，其中读取操作日志 175 次。本轮基线的相应数字为 11,974 次和 2,227 次，基线有效写入为 1,200 笔。临时 MySQL 共记录 9 次行锁等待，合计 16 毫秒。40 人页面 P95 在一秒内，全员核验 P95 仍超过一秒。

48 人发出 1,483 次提交，文档头更新 31 次，1,409 笔插入由主节点重新定位。协作 SELECT 共 9,159 次，其中读取操作日志 192 次。临时 MySQL 共记录 12 次行锁等待，合计 136 毫秒，协作 SQL 错误计数增量为零。最慢核验轮次从发起到日志插入用时 471 毫秒，最后一端收到目标版本用时 1,194 毫秒，页面状态更新用时 1,223 毫秒。后续可细分提交事务完成、接入实例回读和 WebSocket 发送耗时。各列分位数可能来自不同轮次，不能直接相减计算阶段耗时。

两次均确认全程只有一个提交处理节点，操作日志版本连续、队列已清空、所有页面与 MySQL 快照哈希一致。两次各观测到 86 条队列删除语句，含过期清理。汇总清理减少了事务数量，仍需写入和删除每一行。每组只有约一分钟且同机负载波动明显，不能据此承诺生产环境延迟或消除断连。

## 26. 从草稿箱重新进入协作（内部灰测）

内测账号打开「草稿」→「多人协作」，可以看全部协作、我发起的或分享给我的文档，按标题搜索，按最近编辑时间倒序翻页。受邀者首次通过链接加入后，可以从这里继续编辑或阅读。作者直接授权的成员也能看到文档。协作页有返回「协作文档」的入口，离开时仍检查未同步的修改。

- 前端沿用 `VITE_COLLAB_ENABLED` 和账号资格检查。关闭开关时沿用原草稿箱。退出账号后清除目录，重新登录后重新鉴权。
- `GET /api/collab/documents` 按当前登录身份查询。筛选参数 `scope` 取 `all`、`owned` 或 `shared`，`search` 按标题子串匹配，最长 100 字符。`page` 从 1 开始，每页最多 12 条，多查一条确定 `hasMore`。响应禁止缓存，记录仅含会话 ID、标题、作者昵称、当前角色和更新时间。迁移 `083_collab_member_directory.sql` 为按用户查找有效成员关系增加索引。
- 查询时检查双方内测资格、有效成员关系、进行中的会话和当前草稿绑定。作者关闭分享链接后，仅凭链接加入的成员失去入口，单独授权仍然有效。结束协作后文档退出目录，作者可以回到「草稿与审核」查看文章。
- 进入目录、切回浏览器标签页或点击刷新时重新查询。一直停留在前台的列表尚无实时撤权推送，打开文档时 WebSocket 仍独立验证最新权限。

### 验证范围

`services/collab-engine/check.py` 验证真实 MySQL 上的访问边界。`frontend/tests-e2e/collab-draft.spec.ts` 覆盖筛选、搜索、窄屏、只读进入、撤权、接口失败重试和灰测关闭。双实例 `check_stack.py` 的 `COLLAB_STRESS=leader` 场景让一名受邀编辑者经草稿箱进入，另外四名用户从文档地址进入。模拟确认回执丢失及主节点退出后，五端和 MySQL 的版本与内容哈希一致，排队中的编辑只提交一次。这组测试用于验证功能与故障恢复，延迟数据仍见第 25 节。

## 27. 选区批注与讨论（内部灰测）

### 使用方式与权限

在协作文档的同一段选中连续文字，点击浮动的「批注」或顶部「添加批注」。输入内容时可以在「@ 提及成员」中选择一人，点击「发表批注」或按 Ctrl / ⌘ + Enter。顶部「批注」打开讨论侧栏，支持待处理、@ 我的、已解决三种筛选。点击引用可定位原文，点击高亮可找到讨论。窄屏下侧栏靠底部显示。

| 角色 | 查看 | 发起与回复 | 解决与重新打开 |
| --- | --- | --- | --- |
| 所有者 | 可以 | 可以 | 所有讨论 |
| 编辑者 | 可以 | 可以 | 自己发起的讨论 |
| 只读成员 | 可以 | 不可以 | 不可以 |

- 讨论对当前会话的所有有效成员可见，@ 只用于标记和筛选，不授予文档权限。新动态在文档内提示，未接入站外或全站消息。撤权后无法继续读取，结束协作后接口关闭。记录保留在独立表中，不写入文章正文、历史版本、导出 HTML 或送审内容。
- 选区最长 1000 个 UTF-16 单元，不能跨段或包含图片、硬换行。每条发言最多 2000 个 UTF-16 单元，可提及一名成员。每个会话最多 100 个讨论，含回复共 500 条。只有未解决的讨论可以回复。未发表的输入仅在当前侧栏中暂存，断线或离开页面可能丢失。

### 接口与位置跟随

1. 保留现有内测开关和用户白名单。测试库应用 [084 迁移](../../services/python-agent/migrations/084_collab_comments.sql)，同步更新文档引擎、Blog 和前端。使用现有的 `/api/collab/{id}`，`GET /comments` 读取讨论和成员，`POST /comments` 新建讨论或回复，`PUT /comments/{thread}` 更新解决状态。每次按登录身份检查会话与权限，读取禁止缓存。
2. 新批注绑定已确认版本、正文哈希、ProseMirror 起止位置及原文。服务端先在锁外用文档引擎核对原文，写入事务锁定会话并复查成员、版本与哈希。回复只接受同一会话下未解决的根批注。客户端绘制 Decoration，不产生正文 Step。
3. [浏览器和引擎共享位置映射](../../frontend/src/collab/commentRange.ts)。前后边界插入的文字排除在引用外，区间内插入会延长高亮，局部删除保留剩余范围。整段替换、完整删除或整篇恢复后保留原始引用并显示「原文已删除」，即使再输入相同文字也不重新绑定。客户端分别处理已提交和本地待确认的 Step，确认和重排只更新一次已提交坐标。
4. [服务端](../../services/blog-service/src/main/java/com/easyjob/collab/DraftComments.java)读取讨论时才按已提交日志推进锚点，用旧版本条件更新坐标，避免旧请求回写覆盖新位置。每次最多处理 16 组、每组最多 32 批，积压更多时返回更新中，客户端继续加载。不会为每次正文按键重写批注表。
5. 支持批注的客户端在首次 pull 声明 `comments: true`。Redis 与 WebSocket 仅通知讨论有变更，打开侧栏时重新鉴权读取完整讨论，关闭时通过 `GET /comments?anchorsOnly=true` 只读取未解决批注的位置，显示下划线和更新提示点。遗漏通知可以通过切回页面、重开侧栏或手动刷新补齐。

### 回归验证

- `frontend/tests/collab-comments.test.mjs` 覆盖 emoji、相邻插入、格式变更、删除重打、并发重排和迟到的响应。`frontend/tests-e2e/collab-draft.spec.ts` 用键盘选中文字，验证快捷入口、提及、手机布局和只读限制。
- `services/collab-engine/check.py` 使用临时 MySQL 检查权限、原文核验、跨检查点定位、恢复旧版本、撤权和结束协作后的行为。
- 双实例 `check_stack.py` 的 `leader` 场景验证两端的发起、@ 筛选和回复。五人并发插入、丢失回执和主节点退出后，从第三个浏览器打开讨论，核对原文位置，再解决并重新打开。

## 28. 在文章页分享并共同编辑（内部灰测）

- 入口沿用内测开关和账号名单。作者在未发布的草稿页点「分享」，先持久化当前输入，再创建或复用绑定。新文档需要标题，分类可在送审前补齐。成功后保留文章地址、目录、标题、摘要与设置侧栏，直接打开分享弹窗。初始访问范围仍为「仅指定成员」。
- 单篇内测可在各 Blog 实例设置 `EASYJOB_COLLAB_ROOM_GUESTS`，格式为逗号分隔的 `用户ID:会话UUID`，默认留空。文档直达页与邀请页都通过 `GET /api/collab/access?session=…` 检查单篇资格，协作连接还会核验成员记录。已获授权的访客从邀请页进入时，`POST /join` 在事务内核验邀请密钥和现有成员记录，保留原角色和授权来源。撤权后无法凭链接重新加入。作者可在分享面板降级或撤权。该配置不开放创建、协作目录或链接自助加入，新会话需要重新授权。
- 共享链接继续使用 `/collab/:session`，邀请密钥仅用于加入。原链接通过准入检查后渲染同一个 `CreateArticle`。成员看到只读标题和授权范围内的正文。标题在进入及重新聚焦页面时读取，不参与正文 OT。作者可以打开版本历史、对选区使用 AI、管理成员和提交审核。
- 同一时刻只挂载一个正文编辑器。绑定期间停用单人整篇保存和本地草稿恢复写入，正文由协作 WebSocket 同步。断线恢复、待确认操作、批注与版本仍按会话隔离。结束协作时先确认未保存的设置并等待各端排空，写回成功后重新读取草稿。提交审核仍需作者确认。
- `GET /api/collab/{id}/settings` 在查询中校验会话、名单、成员、撤权状态及草稿绑定。普通成员只返回标题。作者的 `PUT` 仅更新标题、摘要、封面、分类、原创标记和标签，复用文章设置校验。服务端保留原正文和内容类型，在一个事务内推进草稿锁版本及协作绑定的锁版本，不改变 OT 正文版本。旧标签页写入返回冲突。新界面在结束及送审时额外提交 `settingsVersion`，防止确认期间其他标签页修改设置。
- 自动化覆盖见 `collab-draft.spec.ts`、`DraftCollabIntegrationTest` 和 `collab-acceptance.mjs`。后端与前端需一起更新，无新增数据库迁移。


## 29. 协作正文的行格式、光标和同步状态

- `Shift+Enter` 和粘贴的 `<br>` 会在同一段落内产生 `hardBreak`。[行格式命令](../../frontend/src/editor/tiptap/lineFormat.ts)仅将选区两端相邻的换行提升为段落边界，再应用标题等样式。光标没有选区时处理所在行。浏览器随窗口宽度自动折行不产生文档边界。拆分和格式变更属于一次撤销，保留正文文字、行内标记和批注位置。
- 作者在正文选中文字可从浮层「引用给 AI」。可编辑成员可以在有效选区添加批注。点击下划线可打开对应讨论，解决后移除提示。下划线和光标只在视图中渲染。
- 光标坐标按已确认文档发送，接收端将坐标映射到本地待确认内容。正文失焦后仍发送上次编辑位置，后续变更会调整该位置。收到新名单后移除离线成员。长时间挂起的浏览器可能停止心跳，服务端按 6 秒过期处理。
- 顶栏显示同步状态。`head_version` 按 ProseMirror Step 累加，`batch_seq` 按已提交操作批次累加。这两个计数都独立于「版本历史」。当前正文快照通常每 100 批或有变更约 30 秒后覆盖更新，历史操作日志仍会占用存储。浏览器复用已确认文档树，每批仍需校验正文并计算哈希。
- 在本地 Docker 验收命令中加 `COLLAB_TEST_LONG=1`，用两个隔离账号追加 250 段共 5 万个汉字，再逐次输入 30 个字。测量本地事务派发耗时和从派发到另一端确认同步步数的延迟，后者包含批处理等待、传输和校验。继续验证第四行批注、第六行标题、双端内容一致与撤销。此测试不代表公网或多人同时打字的性能。
