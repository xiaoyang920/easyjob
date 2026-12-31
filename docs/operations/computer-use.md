# Computer Use 运行与验收

## 当前流程

1.4.0 在同一窗口内按完整网址复用当前会话的任务页。不同路径与查询参数保留独立页面。未固定、未加入其他分组的任务页归到「✦ EasyJob AI」，断开时解除分组并保留页面。已授权页面上符合过滤条件的 HTTPS 跨站入口通过 externalLinks 呈现，Agent 按原地址请求 browser_open，新来源仍需独立授权。外链含查询参数、片段或疑似敏感路径时不提供其地址。

授权后先读取目标页。连续两次读取无变化时，暂停提供原地读取操作。遇到可见的密码、一次性验证码输入框或明确的扫码登录提示时，支持交接的助手会暂停，交还后重新读取。

Agent 根据页面来源、路径、标题、可见正文和控件状态识别读过的画面。打开网页、点击链接、切换标签或滚动连续四次回到已读画面时，浏览器助手停止调用工具，用已有内容回答并说明缺失信息。读取到新画面会重置计数。标签编号、快照编号和滚动坐标变化不计作新内容。回看次数与整轮操作上限分别计算。

当前任务在内存中保留最近 24 个画面指纹和最多 5 份正文摘录，每份不超过 900 字符。浏览器助手每次最多取 3 份同源摘录，跳过登录验证页。清理任务观察时同步丢弃这些记录。可用 `tests/test_browser_progress.py` 在隔离环境回放循环和正常翻页，无需登录真实网站。

加载 EasyJob 浏览器助手 1.4.0 后，登录并打开独立 AI 聊天页。页面向当前站点申请 30 秒有效的一次性票据，通过 Chrome 外部端口交给扩展。扩展连接同站 WebSocket，后端核对扩展来源和当前登录会话。只有持有活动连接凭证的聊天请求才会启用按需浏览器入口。编辑器和禁用网页能力的请求仍受原有限制。

“浏览器助手已就绪”仅代表扩展在线。探测通道不申请网站权限、不读取标签页，也不接收浏览器指令。操作前仍需在聊天卡片确认目标网站，首次使用时 Chrome 还会请求网站权限。关闭聊天页会结束在线探测。操作连接仍按原有授权时限和断开逻辑处理。

Agent 在后台打开网页和切换任务目标。任务页上的绿色 AI 光标保留最近一次点击、键入或填写的位置。用户可点「查看任务页」，在该页点击或键入时接手。聊天页显示授权倒计时及「交还 AI 继续」「结束本轮」。在授权有效期内交还后，Agent 在同一运行里重新观察网页，再继续任务。普通同源新标签链接在后台打开。站点自行弹出新标签页时，Chrome 可能短暂激活新页，扩展尝试恢复同一窗口中被弹窗顶掉的标签页。

扩展在当前文档内保护接手期间改过的原生字段和纯文本编辑区。页面观察只显示字段是否被用户修改。自定义下拉框需要发出可识别的原生字段变更事件才能受到这项保护。暂停前已经派发且结果未知的提交，在原文档中会拦住自动重发。授权到期或交还失败时，这次运行会结束。

DOM 能识别目标时使用最新快照的元素 ID。普通输入框、纯文本编辑区、原生选择控件，以及 Element、Ant Design、Arco、Naive UI 下拉控件有专门处理。开放 Shadow DOM 中的控件参与观察、填写、文本回读和视觉命中。表单填写后核对控件值，业务保存结果仍通过页面反馈确认。允许使用观察到的常见同源分页参数，例如 `?page=2`。

目标网站没有打开时，Agent 可按用户提供的链接或明确的官网地址主动打开。最近标签列表保留在 `browser_context.latest_tabs`，避免重复列出相同页面；浏览器观察仅保存在当前会话内，不会压缩成必须由公共结果工具回读的目录。

`browser_scroll(dy)` 支持页面内的滚动容器。`browser_wait(durationMs)` 在 200 到 4000 毫秒内等待页面变化并返回快照，适用于站点加载、流式回复和延迟打开的新页。页面也会采集主内容区外可见的语义弹窗和状态提示。

`browser_press` 只点击按钮。`browser_keypress(snapshotId, elementId, key)` 在最新观察到的字段或按钮上派发 `Enter`、`Escape`、`ArrowUp`、`ArrowDown`，用于聊天输入框回车发送等操作，并沿用新标签页跟随和页面回读。它是 DOM 键盘事件，不是操作系统级的可信输入，不保证触发浏览器默认行为；网站不响应时需改用按钮或视觉定位。无标签图标按钮保留为“未命名图标按钮”，不能猜测其用途。发送后须依据页面结果确认，不能仅凭按键回执宣称成功。

DOM 没有目标、视觉已启用时，使用 `browser_visual_click(target)`：

1. 对授权的目标标签页短时附加 Chrome debugger，通过 `Page.captureScreenshot` 获取当前视口。在 Chrome 的工具栏下方可能出现原生调试提示。
2. 向配置的视觉模型发送截图和目标描述，要求归一化坐标。
3. 验证响应坐标、文档、视口和落点附近的元素。目标或遮挡变化时，返回新观察供 Agent 重新定位。
4. 命中普通元素或 Canvas 后派发带坐标的鼠标事件。
5. 与 DOM 按钮点击共用后续处理。新开一个标签页时跟随并回读，打开多个页面时让 Agent 根据标签列表确定目标。
6. 工具回执区分点击已执行与业务操作成功。Agent 根据新页面反馈汇报，不能只凭点击回执声称已发送成功。

截图句柄只能用一次，最长有效期 20 秒。截图调用间隔至少 550 毫秒。DeepSeek 视觉请求关闭 thinking 并要求 JSON，兼容接口也可以返回 JSON 代码块。定位日志只记录结果类别和耗时。

## 更新后启用

1. 应用 Agent 数据库迁移 `047_browser_run_resume.sql` 并启动新版 Agent 与前端。项目原有迁移入口会自动读取 047。
2. 在 `chrome://extensions` 加载 1.4.0 扩展目录。旧版未固定公钥，升级后 ID 可能改变，请停用旧版避免混淆。源码目录仅允许本地开发站点。生产包按下方命令生成。
3. 需要视觉操作时，在扩展选项启用该功能。已连接的会话需断开后重新连接。Agent 读取以下本机环境变量。

```dotenv
# 默认留空使用随包 ID。disabled 关闭。自定义扩展填对应的 32 位 ID。
BROWSER_EXTENSION_ID=
BROWSER_VISION_URL=完整的Chat-Completions接口地址
BROWSER_VISION_MODEL=支持图像输入的模型名称
BROWSER_VISION_API_KEY=对应服务的密钥
```

本地环境读取 `services/python-agent/.env.runtime.local`。按项目现有启动方式启动或重启 Agent 后，再从聊天页授权。更新扩展不会热更新已经运行的 service worker，重新连接也不能代替重新加载扩展。

### 生成单站点扩展包

在项目根目录执行以下命令，替换为部署站点的 HTTPS 来源。配置脚本的第二个参数 `-` 表示沿用随包公钥。清单中的公钥用于固定解压扩展 ID，不能证明安装包的真实性。只加载可信渠道提供的文件。

```sh
mkdir -p output/easyjob-browser
cp browser-extension/{manifest.json,worker.js,page-actions.js,options.js,options.html} output/easyjob-browser/
node browser-extension/configure.mjs https://example.org - output/easyjob-browser
```

在线凭证与授权连接均保存在 Agent 进程内，部署多个实例时需确保探测、WebSocket 和聊天请求抵达同一进程。默认只启用按任务确认的连接。显式配置有效的自定义扩展 ID 还会保留旧版整会话连接接口。

## 自动验收

从仓库根目录运行。需要已安装 `frontend` 的 npm 依赖和 Playwright Chromium。

```powershell
node --test browser-extension/tests/browser.spec.mjs
```

测试启动真实 Chromium，加载当前扩展的临时副本，使用隔离浏览器配置和本地 HTTP 测试页。只在这个临时副本中预授予网站访问权限。

离线部分覆盖双标签页焦点隔离、用户接手、延迟开页、普通页面截图、自定义下拉选项、开放 Shadow DOM、Canvas 坐标、动态页面变化、禁用控件、保护字段和一次性截图句柄。GitHub 的 Integration and browser checks 已加入此命令。

同轮交还验收会在提交已发出但页面回执尚未完成时接手，修改字段后交还两次，并检查只有一次交还成功、手改字段保持、原提交仍只发出一次。Python 回归另外检查两个并发恢复请求只取得一个执行代次，以及恢复后先读取页面再交给 Main。

真实视觉模型联调按需开启，会向本机配置的模型接口发送合成测试页截图并产生调用费用：

```powershell
$env:EASYJOB_BROWSER_LIVE_VISION = '1'
node --test browser-extension/tests/browser.spec.mjs
Remove-Item Env:EASYJOB_BROWSER_LIVE_VISION
```

实时用例通过实际视觉模型定位民族按钮、选择汉族、定位发送按钮并验证新标签页内容。Windows 默认使用 `services/python-agent/.venv/Scripts/python.exe`。结果写入 `temp/browser-live-vision-result.json`，成功时四个检查项均为 true。坐标来自模型，不由测试脚本代填。该用例不运行 Main Agent 的规划循环，也不代表牛客、DeepSeek 真实站点已经验收。

Python 回归：

```powershell
Set-Location services/python-agent
$env:EASYJOB_TRACING_ENABLED = 'false'
$env:EASYJOB_TRACING_LAB_ONLY = 'true'
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_browser_control.py
```

## 能力边界与实际站点验收

当前没有通用 iframe 操作、关闭的 Shadow DOM 读取、系统文件选择器、拖拽或任意键盘组合。可见的嵌入框、密码、支付或验证码控件会触发截图保护。站点要求可信输入事件（`isTrusted`）或富文本编辑器有独立文档模型时，部分操作可能需要手动完成。

对于牛客场景，在用户已登录的测试简历上，要求填写姓名和民族，核对字段实际值；只有任务明确包含保存时才检查保存后的页面反馈。对于 DeepSeek 场景，要求发送一个测试问题，核对新标签页归属、问题确实出现以及最终回复可读取。不要将合成测试页通过写成这两个外部网站已通过。

2026-11-17 本机实际验收：从 EasyJob 聊天页发起“用浏览器向 DeepSeek 询问杭州今日及未来三天天气”，开始时无 DeepSeek 标签页。Agent 自主列出标签页、打开对话网站、填写问题、通过 `browser_keypress` 回车发送、回读回答并在 EasyJob 输出天气表格及来源说明，页面显示“处理完成 · 18 项活动”，耗时约 18 秒。此结果验证该次已登录会话的流程，不代表所有站点或所有控件均已适配。
