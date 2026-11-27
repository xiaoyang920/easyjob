# EasyJob 异步报表导出设计

## 范围和职责

第一步把现有「社区每日统计」迁入通用执行流程。第二步接入「社区运营月报」，在同一个 Sheet 里写汇总、每日明细、热门文章、合计和签字栏。两张表共用 MySQL 任务队列、`jobNo`、WebSocket 完成通知、状态查询和鉴权下载。

Blog 负责管理员权限、业务参数、数据口径和快照。Excel 服务负责接单、幂等、租约、分页取数、生成文件和任务状态。内置的 `.xlsx` 模板随代码发布。管理员可以从后台上传通用模板、绑定数据集、下载样例预览并发布版本。Excel 服务保存模板和绑定，新任务在提交时锁定版本，历史版本保留供旧任务执行。通用模板支持多 Sheet，单 Sheet 多个动态明细区采用注册的专用渲染器。[模板管理步骤](../operations/excel-service.md#发布报表模板)

`myc-cloud-platform` 为每个任务定义配置一个数据处理地址，以同一分页请求按 `sheetCode` 返回多个 Sheet，另外支持 `globalData` 和 `singleData`。EasyJob 的各个命名数据集独立翻页，共用内部接口。异步提交、查状态、取文件的外部接口可参考 [Power BI 导出 API](https://learn.microsoft.com/en-us/power-bi/developer/embedded/export-paginated-report)。

## 任务表与幂等

在 `excel_export_job` 上追加迁移，保留 `(owner_id, request_id)` 唯一键与现有抢占条件。

| 字段 | 记录内容 |
| --- | --- |
| `report_code`、`report_version` | 首次接受时选定的报表和版本，例如 `community-daily`、`1` |
| `request_params_json` | 规范化后的用户参数，供审计和查询 |
| `params_hash` | 规范化用户参数 UTF-8 字节的 SHA-256，存为 `BINARY(32)` |
| `params_json` | 执行参数，包括解析后的日期区间和数据来源 |
| `row_count` | `INT UNSIGNED`，统计写入的明细数据行 |
| `expires_at` | 启用结果保留期后写入的过期时间，旧任务为空 |

1. Blog 按报表校验参数、补齐默认值、统一枚举大小写，再按固定字段顺序序列化为紧凑 JSON。每日统计的格式为 `{"days":30,"source":"business"}`。Excel 服务直接对收到的规范化字符串算 SHA-256。数据库的 JSON 字段用于查询，计算哈希以序列化后的原始 UTF-8 字节为准。
2. Excel 服务利用数据库唯一键接受第一次提交。重复提交只比较 `report_code` 和 `params_hash`。相同时返回已存任务及其日期和版本，有差异时返回 `409`。零点跨日和默认版本发布都属于常规重试场景。新的报表版本、绝对日期和快照只影响首次接受任务后的执行。
3. 新迁移先加列，按旧行 `days` 和 `source` 生成同样的规范化参数和哈希，把原 `from_day`、`to_day` 写进执行参数，报表回填 `community-daily/v1`。旧行的 `job_no`、`status`、`file_name`、`row_count` 和文件归属保持原值。迁移接入 `services/python-agent/app/migrate.py`。发布时暂停旧提交和 Worker，回填后切换 Blog 与 Excel，再开放新任务。旧业务列随新代码切换解除非空约束，待兼容期结束后清理。用干净库和已有任务的库分别验收。

跨零点重试是现有行为。Blog 会按当前日期计算范围，Excel 服务使用旧任务的 `days`、`source` 检查冲突并返回原任务。参见 [Blog 提交入口](../../services/blog-service/src/main/java/com/easyjob/controller/AdminStatisticsController.java#L34) 和 [Excel 幂等检查](../../services/excel-service/src/main/java/com/easyjob/excel/ExcelJobController.java#L50)。

## 数据集协议与权限

内部取数使用 `POST /internal/excel/datasets/query`。请求包含 `jobNo`、`ownerId`、`reportCode`、`reportVersion`、`datasetVersion`、固定的执行参数、`datasetCode`、`offset` 和 `limit`。`reportVersion` 锁定任务的模板与绑定，`datasetVersion` 指定取数接口的字段合同，同一合同可以服务多个模板版本。Blog 校验报表的数据集、筛选参数和页长。列表返回 `rows` 和 `nextOffset`，末页的 `nextOffset` 为空。每日统计使用 `community-daily`，月报使用 `summary`、`daily` 和 `topArticles`，各数据集独立分页。

- Blog 在接受提交、内部取数和下载时检查 `statistics.read`，查询与下载按申请人匹配任务。内部取数入口验证 `X-Excel-Key`，再以任务申请人的权限执行。快照按照 `(job_no, owner_id)` 匹配，当归属或报表版本不匹配时拒绝读取。取数返回 `403` 时任务以 `permission_denied` 直接失败。
- 第一步同步调整 `WebMvcConfig` 和 `TrustedGatewayFilter` 对统一内部路径的例外，保持公网网关的内部路径隔离。服务发现、HTTP 客户端和控制器使用受控的 Blog 地址与数据集注册项。旧的 `/internal/excel/community-daily` 可以用于发布切换，待旧 Worker 退出后移除。
- `ReportRenderer.render(context, output)` 根据注册的报表版本使用模板，通过 `context.dataset(code).page(offset, limit)` 取数。通用执行层负责拉取超时、续租、失租中断和文件发布。分页前检查租约，较长的本地渲染由执行层定期续租。写入完成后通过租约令牌条件更新发布任务状态，前端以任务表状态为准。

## 数据一致性与快照

**每日统计采用逐页快照。** 先固定北京时间的日期区间。每页由 Blog 在 `REPEATABLE_READ` 只读事务中计算，默认每页 10 天，90 天分 9 页。整个文件可能跨多个数据库版本，当天的阅读数据会继续累加，历史日期也可能因文章删除等操作变化。每日发文查询纳入 `status IN (1,2)`，包括下架文章。导出说明采用「日期范围固定，数据按页查询，各页以各自查询时点为准」。[分页事务](../../services/blog-service/src/main/java/com/easyjob/service/AdminStatisticsService.java#L84) · [统计 SQL](../../services/blog-service/src/main/resources/mapper/AdminStatisticsMapper.xml#L46)

**运营月报采用每任务一份快照。** 提交时按已结束的自然月固定日期区间，Blog 在首次取数时用同一个 `REPEATABLE_READ` 事务固化 `summary`、按日期排序的 `daily` 和 `topArticles`。`captured_at` 表示固化时点，用于报表展示。三个数据集都从固化结果读取，失败重试也用同一份结果。月报汇总的区间阅读用户数按区间去重计算。

第一版的 Top N 用现有 `article_info.view_count` 做排序，展示名称为「累计阅读量 Top N（快照时）」。仅统计快照时已发布、未删除且符合来源条件的文章，同阅读量按文章 ID 排序。现有文章阅读回执只保留短期去重记录。若后续要做「当月阅读量 Top N」，应先提供长期按文章和日期聚合的数据。 [阅读回执清理](../../services/blog-service/src/main/resources/mapper/AgentBlogQueryMapper.xml#L37)

### 快照表和并发

Blog 管理 `blog_excel_report_snapshot`。以 `job_no` 为主键，保存 `owner_id`、报表及版本、`captured_at` 和 `payload_json`。月报的明细上限为 31 天、热门文章上限为 20 条，单个 JSON 能满足读取和分页需求。

1. 首次取数且未命中快照时，先尝试按 `job_no` 在事务中插入占位记录。事务取得该行的唯一写入权后，查询全部数据集并填完占位记录，再提交。失败则整笔回滚。
2. 已存在的完整快照通过普通查询读取。失租转移时，若两个 Worker 同时尝试创建快照，竞争者在主键冲突时等待前一个事务结束，随后用 `SELECT ... FOR UPDATE` 读取最新已提交的快照。若前一个事务回滚，竞争者可以接管生成。
3. Blog 仅在拥有任务归属且权限有效时读取快照。更新表级授权要覆盖已有本地账号和容器部署初始化，实际授权逻辑在 `scripts/auth_database_grants.py`。快照表限定 Blog 账号读写和清理，Excel 账号继续访问任务表。用各自的运行账号验证授权。
4. 第一步在通用任务层接入可选的保留期和到期清理，第二步在月报配置里启用，建议默认 7 天、可配置。终态任务写入 `expires_at`，过期后的鉴权下载返回 `410`。清理只处理已终结且过期的任务，文件与快照分别由所属服务删除。清理按到期时间和任务编号向后扫描，本轮失败的记录留到下一轮重试。任务元数据保留用于审计和幂等判断。已有任务继续沿用其原本的保留规则。

## 工作簿渲染

每日统计用 EasyExcel，按同一 writer 反复填充一次或多次分页。通用模板支持固定字段和每个 Sheet 末尾一个追加列表。模板测试检查 Sheet、固定占位符、列表别名和字段，并验证空列表不会留下占位符。

月报用 POI。先读出有上限的数据集，按实际行数计算每个区块的起止行，再自上而下写入。模板提供列宽、颜色、静态表头和样式行。动态合并区域、合计公式和签字栏的位置由代码按最终行号生成，空明细合计为零。文件设置打开时重算公式。EasyExcel 的 `forceNewRow` 会增加内存占用，项目第一版用实际产物检查公式、合并区和行号。 [EasyExcel 官方填充示例](https://github.com/alibaba/easyexcel/blob/master/easyexcel-test/src/test/java/com/alibaba/easyexcel/test/demo/fill/FillTest.java#L81-L100)

## 验收

| 阶段 | 验收场景 |
| --- | --- |
| 每日统计 | 用含成功任务的旧库执行迁移。比对状态、文件名、行数、归属，原用户可以下载原文件。旧请求 ID 按原参数重试返回原 `jobNo`。 |
| 每日统计 | 跨零点或新版发布后用原请求 ID 重试，返回原版本和日期范围。换报表或换 `source`，得到 `409`。并发重复提交只创建一条任务。 |
| 每日统计 | 写入 `row_count=65536` 并读回。按多页导出每日统计，用 POI 验证每天恰好一行、列值和类型正确。 |
| 每日统计 | 内部取数路径拒绝缺失或错误的服务密钥，任务持有者失去权限后取数与下载失败，其他用户无法读取任务或文件。 |
| 运营月报 | 分别用空数据、单页、跨页生成真实 `.xlsx`。用 POI 检查工作表、单元格类型与值、区块边界、合并区域、合计公式、公式重算设置和唯一的签字栏。 |
| 运营月报 | 两个 Worker 竞争快照只固化一份。固化后修改源数据，分页和失租重试仍返回原结果。验证过期任务按归属处理，且仅清理到期文件与快照。 |
| 运营月报 | 接入第二种报表时只新增或注册业务取数、模板和渲染器。`ExcelWorker.java`、`ExcelJobMapper.xml`、`WebMvcConfig.java` 和 `TrustedGatewayFilter.java` 无需为月报修改。 |
