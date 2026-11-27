# 社区统计 Excel 导出

管理后台的「社区数据 → 导出 Excel」提交一个后台任务，沿用页面的近 7、30 或 90 天和数据来源。导出文件只有「每日统计」工作表，包含日期、新增用户、首次发布文章、有效阅读秒数和有效阅读用户数。没有数据的日期填零。

「社区数据 → 运营月报」可选择已结束的自然月，默认上个月。月报使用当前数据来源，在同一张工作表内生成每日明细、月度合计、累计阅读量 Top 20 和审核签字栏。月份在提交时确定，Blog 在第一次取数时固化数据。每日报表和月报共用 [报表定义和数据集协议](../architecture/excel-export-design.md)。

浏览器经网关调用 Blog。Blog 用当前登录用户检查 `statistics.read`，按北京时间固定包含今天的日期区间，然后把任务交给 Excel 服务。Excel 每次按一个日期子区间向 Blog 取数，并用同一个 EasyExcel writer 在同一模板上连续填充。每页有独立的只读事务，区间固定，执行期间新增的业务数据仍可能被后续页读到。

任务写入最终状态后，Excel 服务调用 Blog 的内部接口，Blog 通过现有 `/ws/chat` 连接向任务提交者发送 `excel_export_finished`。管理后台收到匹配的 `jobNo` 后立即查询状态，成功后鉴权下载。断线时每 1.5 秒查询，重连后立即补查。连接正常时保留每 15 秒一次的状态查询，覆盖通知发送失败或丢失。

## 本地启动

本机启动器默认启动 Excel。若数据库还没有 `excel_export_job` 表，先停止本机的 Blog、Agent 和 Excel，再从仓库根目录执行带迁移的命令。

```powershell
.\启动项目.cmd -Migrate
# 后续启动
.\启动项目.cmd
# 调试时跳过启动 Excel
.\启动项目.cmd -SkipExcel
```

启动器从现有本地 MySQL 配置生成被 Git 忽略的 `temp/excel-runtime.yml`，首次生成服务密钥，后续复用。Blog 和 Excel 读取同一文件。启动器检查两端是否接受该密钥，以及 Excel 能否查询任务表。如果已有 Blog 进程尚未加载配置，执行 `./scripts/restart-java.ps1` 后再运行启动器。Excel 监听本机 8083，日志在 `logs/excel.out.log` 和 `logs/excel.err.log`，文件默认写入 `temp/excel-exports`。

如需单独启动 Excel，先用启动器准备好配置并启动 Blog，然后在仓库根目录执行：

```powershell
mvn -f services/excel-service/pom.xml package
& 'D:\jdk\bin\java.exe' -jar services/excel-service/target/easyjob-excel-0.0.1-SNAPSHOT.jar --spring.config.additional-location=file:./temp/excel-runtime.yml
```

## 服务间通信

| 调用方向 | 内部 HTTP 接口 | 作用 |
| --- | --- | --- |
| Blog → Excel | `/internal/excel/jobs` 及其子路径 | 提交、查状态、获取生成文件。 |
| Excel → Blog | `GET /internal/excel/community-daily` | 按页读取统计数据，Blog 复核任务提交者的统计权限。 |
| Excel → Blog | `POST /internal/excel/job-finished` | 最终状态写入 MySQL 后通知 Blog，由 Blog 通过 `/ws/chat` 推给提交者。 |

两端使用相同的 `X-Excel-Key`，内部路径由网关拒绝对外访问。本地互访用 8080 和 8083，Compose 中使用 `http://blog:8080` 和 `http://excel:8083`。

## 端到端验收

另开一个 PowerShell 窗口执行。脚本会提示输入管理员密码。也可以提供当前登录会话的 `EXCEL_ADMIN_TOKEN` 环境变量。

```powershell
Invoke-RestMethod 'http://127.0.0.1:8083/actuator/health'
python scripts/checks/excel-export-smoke.py --base-url http://127.0.0.1:8090 --email YOUR_ADMIN_EMAIL --days 30 --source business --output temp/community-daily-check.xlsx
```

月报按已结束的月份验收。脚本同时检查重复提交、匿名下载拦截、每日行、合计公式和签字栏。

```powershell
python scripts/checks/excel-export-smoke.py --base-url http://127.0.0.1:8090 --email YOUR_ADMIN_EMAIL --month 2026-10 --source business --output temp/community-monthly-check.xlsx
```

脚本并发提交两次相同请求，确认只返回一个任务号，再轮询、检查匿名下载被拒绝、下载文件并校验工作表、连续日期和数值列。默认每页 10 天，30 天会读取三页。Excel 服务日志中可按任务号查找失败记录。单独执行 `mvn -f services/excel-service/pom.xml test` 可用 11、11、8 行验证三次连续填充，逐行比较数值。

页面验收可从 `http://127.0.0.1:3000` 登录管理员账号，进入「管理后台 → 社区数据」，选择来源和日期范围，点击「导出 Excel」，等待浏览器下载。

## Docker Compose

新环境运行 `python scripts/deploy.py init-env` 会生成 Excel 库密码和服务间密钥。现有 `deploy/.env` 追加独立生成的 `EXCEL_DB_PASSWORD` 与 `EASYJOB_EXCEL_SERVICE_KEY`，分别至少 32 字符，再使用原 Compose 项目启动。

```powershell
python scripts/deploy.py validate
docker compose --env-file deploy/.env -f deploy/compose.yml up -d --build --wait --wait-timeout 600
```

先执行迁移 `050` 至 `052`，再启动新版 Blog 与 Excel。本地用启动脚本的 `-Migrate` 参数更新表和已有 Blog 账号的快照权限。容器部署由 `database-permissions` 授予 Excel 运行账号任务表与模板表权限，以及 Blog 账号的快照表权限。生成文件落在 `excel-exports` 卷。多实例部署时，所有 Excel 实例使用同一个支持原子重命名的文件目录。月报的结果文件和快照默认保留 7 天，通过 `EASYJOB_EXCEL_MONTHLY_RETENTION_DAYS` 配置。每日统计保持原保留规则。

## 接口和任务字段

| 字段或接口 | 用途 |
| --- | --- |
| `POST /api/admin/statistics/export-jobs` | 每日统计接收 `requestId`、`days` 和 `source`。月报传 `reportCode=community-monthly`、`month`、`requestId` 和 `source`。相同用户和请求号重试返回原任务，改用其他报表或筛选条件时返回 HTTP 409。 |
| `GET /api/admin/statistics/export-jobs/{jobNo}` | 查询自己的任务状态。 |
| `GET /api/admin/statistics/export-jobs/{jobNo}/file` | 检查当前统计权限和任务归属后下载已完成的 XLSX。 |
| `owner_id, request_id` | 联合唯一键。请求号由前端为每次新导出生成，提交结果不确定时用原号重试。 |
| `job_no` | Excel 服务生成的任务主键，用于查询和下载。 |
| `report_code, report_version` | 首次受理时固定的报表和模板版本。 |
| `request_params_json, params_hash` | 规范化的原始筛选条件和用于幂等检查的 SHA-256。 |
| `params_json` | 提交时固定的统计日期和来源，重试时继续使用这组条件。 |
| `status, attempts, available_at` | 排队、执行、成功或失败。每次抢占增加尝试次数，重试前等待，最多执行三次。 |
| `lease_token, lease_until` | 每次抢占生成独立令牌，租约默认 60 秒，每页读取前和渲染期间续期。租约过期后另一实例可以抢占，旧令牌无法续期或提交结果。 |
| `row_count, file_name, last_error` | 成功后记录数据行数和实际文件名，失败时记录可展示的错误码。 |
| `expires_at, purged_at` | 月报下载过期时间和清理时间，过期后的鉴权下载返回 HTTP 410。 |

Excel 扫描候选任务后通过条件更新抢占。写入以本次租约命名的临时文件，完成后原子重命名，再以相同租约更新任务状态。进程在完成前退出时，下次执行从第一页重新生成。

## 发布报表模板

管理员在管理后台打开「报表模板」，选择「社区每日统计」或「社区运营月报」，下载示例后在 Excel 中调整格式、列和 Sheet 名。上传 `.xlsx` 后，为每张明细 Sheet 绑定数据集。下载样例预览可用示例数据检查填充位置，发布后新任务自动使用新版本。可以在发布记录中下载原模板，或将历史版本设为在用。切回月报内置 v1 会恢复带公式和签字栏的单 Sheet 版式。已创建的任务继续读取创建时选定的版本。

每份上传模板最多 1 MB、12 张 Sheet。固定字段使用 `{from}`、`{to}`、`{source}`，其中 `{source}` 填中文来源名称。每张 Sheet 可在最后一个有内容的行放一组 `{别名.字段名}`，例如 `{data.date}`。尾部仅有格式的空行可以保留。模板中的字段由当前报表的数据集提供。预检会拒绝宏、外链、外部数据和超过解压上限的文件。内置的运营月报使用专用布局。上传的月报版本使用通用模板规则，适合把汇总、每日明细、热门文章放在不同 Sheet。

模板内容和 Sheet 绑定保存在 `excel_template_version`，由 `excel_template_head` 指向当前版本。`statistics.templates.manage` 控制管理入口，统计查看和导出继续使用 `statistics.read`。迁移 `052` 增加模板表，模板发布无需重启服务。

升级已有环境时，在执行 `052` 后刷新运行账号权限。本地启动脚本的 `-Migrate` 会给本机账号清单中的 Excel 账号补授权。已有 Compose 环境可重新运行 `docker compose --env-file deploy/.env -f deploy/compose.yml up -d --force-recreate database-permissions`。Excel 运行账号对模板版本表可读和新增，对在用版本表可读和更新 `active_version`。
