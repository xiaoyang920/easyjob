# 工具与技能

## 新增普通只读工具

在 `services/python-agent/app/tools/` 用 LangChain `@tool` 声明只读查询。参数类型、默认值和 `Annotated` 约束会生成 Main 的调用契约。需要跨字段校验时，给 `@tool(args_schema=...)` 传入继承 `ToolArgs` 的模型。

将工具导入 [public_queries.py](../../../services/python-agent/app/tools/public_queries.py)，在 `PUBLIC_QUERIES` 中登记一次，重启 Agent 生效。例如已有的热门话题查询使用 `PublicQuery(get_trending_topics, '读取热门话题')`。

- 工具名不能与已有工具或工作流动作重名。给前端的 `label` 保持简短，在函数文档首行写清适用场景，后面补充参数和返回内容。原生工具调用使用完整说明，结构化主循环的目录使用首行。无参工具传 `args={}`。
- 自定义字段或模型校验器必须放在 `ToolArgs` 子类里，否则启动时报错。普通参数可直接使用函数签名和 `Annotated`。
- 站内公开查询默认使用 `platform_read`。访问公网的工具要显式声明 `capability='web_search'`，受联网开关和会话来源限制。普通联网查询的纯文本结果仅用于当前轮。单条和批量回读均需在顶层设置 `allow_web=true`，回读片段和依赖这些结果的分析也不能作为历史任务结果复用。
- 公共查询在任务字符上限和输入 token 预算内保留全文，模型可通过 `read_task_result` 定位被折叠的片段。超限返回 `QUERY_RESULT_TOO_LARGE`，可能返回大量数据的工具应提供分页或筛选参数。
- `timeout_seconds` 默认 120 秒。工具返回文本，由执行器生成回执。名称和标签会用于任务校验，已发布工具应保持兼容。
- 只登记可信、无副作用、结果可公开的查询。账号私有数据、浏览器操作、审批写入和带原文引用的检索使用各自的执行流程。

## 设计资料

- [Skill 按需加载系统设计](18-skill-system-design.md)
- [Multi-Agent Worker 扩展与规范指南](agent-skill-pattern.md)
- [python-agent/app/tools/article_tool.py 新增](new-tools-design.md)
- [Skill 自发现 + 两阶段选择模式](skill-autodiscovery.md)
- [Skill 文件夹模式（Semantic Kernel 风格）](skill-folder-pattern.md)
- [Skill 按需加载系统设计](skill-system-design.md)
- [Tool 重构指南：从确定性调用到 LangChain @tool 模式](tool-refactor-guide.md)
