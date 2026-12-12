# ForesightNine Web 极简工作区实施记录

2026 年 12 月 12 日。对应[设计提案](quiet-research-2026-12-12.md)第 8、9 节。以下截图来自应用构建和隔离的模拟账户。示例公司、市场数据及研究结果仅用于验证界面。本次未发布。

[登录](quiet-research-views/login390.png) · [深色首页](quiet-research-views/first375.png) · [手机首次进入](quiet-research-views/first390.png) · [回访](quiet-research-views/home390.png) · [输入双公司问题](quiet-research-views/dual390.png) · [桌面首页](quiet-research-views/home1440.png)

[手机报告](quiet-research-views/report390.png) · [计算与摘录](quiet-research-views/proof390.png) · [定位原文](quiet-research-views/reader390.png) · [桌面并排核查](quiet-research-views/proof1440.png)

[更新](quiet-research-views/inbox390.png) · [更多](quiet-research-views/more390.png) · [横评矩阵](quiet-research-views/matrix390.png) · [自选观察](quiet-research-views/watchedit390.png) · [持仓权重](quiet-research-views/heldedit390.png)

## 视觉修订

采纳用户补充的简约与克制要求，更新原提案第 7 节的分隔、输入和导航处理。参考 [Apple 界面材质指南](https://developer.apple.com/design/human-interface-guidelines/materials) 与 [WWDC 设计系统介绍](https://developer.apple.com/videos/play/wwdc2025/356/)，将悬浮效果集中在导航与操作层。Web 端使用 CSS 背景、阴影和模糊，并为降低透明度、高对比度及减少动态效果提供适配。

- 输入框、搜索、工具列表、资产编辑、报告和证据默认去掉外围描边。浅色用白色和轻灰，深色区分画布和抬起的操作面。始终保留键盘焦点、错误与风险提示。
- 复用 F9 标志。橙黄主要用于品牌、未读数和可用的主操作。正文使用系统中文字体与 Inter。标题、正文、来源说明分别控制字号与粗细。表格以数字对齐、行距和低对比度隔行底色辅助阅读。
- 手机导航采用紧凑的悬浮分段栏。当前项有底色与字重变化。焦点通过光标、底色和轻阴影提示。桌面核查面板与正文以明度差分区。

### 输入连续性修订

首轮截图和下方测量表保留了原始基线。首轮输入框聚焦时从 56 px 变为 94 px，同时隐藏手机标题、最近研究和导航。把操作和文字固定在同一行虽解决了跳动，但 320 px 宽的手机上只剩 126 px 可供书写。

新版参考 [Claude 输入区的模式选择](https://support.claude.com/en/articles/8114491-get-started-with-claude) 和 [AI Elements 的独立文本区与底部操作行](https://elements.ai-sdk.dev/components/prompt-input)。首页和追问框都把整行留给文字，操作固定在下方。手机空框高 96 px，桌面高 104 px。320 px 屏幕的可写宽度增至 254 px。下方同一双公司问题在 320 和 390 px 屏幕分别占两行和一行，含比较范围的整个输入区分别高 164 和 140 px。首轮 52–64 px 的空框目标随此次调整取消。

- 点击和移出焦点保持布局。长文达到高度上限后在框内滚动。多份资料可横向浏览，附加设置和错误提示不会挤窄正文。报告底部为追问框预留其实际高度。
- 手机触屏键盘回车换行，点箭头提交。桌面 Enter 提交，Shift+Enter 换行。输入法确认候选词和按住 Enter 产生的重复事件不提交。按钮和链接使用按压反馈，保留键盘焦点。
- [浏览器回归](../../apps/web/qa/quiet-workspace.cjs)检查可写宽度、聚焦前后各控件位置、换行和长文滚动、模拟附件草稿恢复、底部发送按钮与报告可读区域。缩小视口仅模拟键盘占位。

## 实现与取舍

| 场景 | 用户现在可以怎样操作 | 对应实现 |
| --- | --- | --- |
| 导航与历史 | 手机从研究、更新、更多切换，主题详情只留追问框。桌面保留 248 px 侧栏。历史可搜索、置顶、分组。横评和资产多一步进入，原有链接仍可直达 | [布局](../../apps/web/src/ui/AppLayout.tsx) · [导航](../../apps/web/src/ui/WorkspaceNav.tsx) |
| 新研究 | 首次进入给两条示例。手机回访优先显示等待补充、运行中、最近更新中的一条。桌面侧栏展开时仅突出等待或运行中的研究。输入后收起建议，点加号附资料，点研究方式修改高级设置 | [首页](../../apps/web/src/pages/HomePage.tsx) · [输入框](../../apps/web/src/ui/Composer.tsx) |
| 范围与草稿 | 普通比较不自动弹出投资表单。投资问题显示标的与期限，点摘要可编辑、恢复识别或只研究原问题。按钮和键盘共用校验。保留手填价格、显式零预算、空来源、禁用选择与追踪设置。草稿按账户和会话隔离 | [识别与校验](../../apps/web/src/pages/research/range.ts) · [会话草稿](../../apps/web/src/pages/research/homeDraft.ts) |
| 报告与核查 | 有主表时去掉重复指标。结论后可直接查本轮计算、单位、期间与原文，异常结果在入口旁提示。窄屏用可展开面板，900 至 1279 px 覆盖显示，1280 px 起并排。保留研究记录的直接入口，便于访问完整过程 | [回答](../../apps/web/src/pages/topic/Conversation.tsx) · [核查](../../apps/web/src/pages/topic/CalculationPanel.tsx) · [原文](../../apps/web/src/pages/topic/ReaderPanel.tsx) |
| 持续研究与更新 | 保留版本、模拟、报价日期和复核信息。事件排在管理表单前，筛选、生效条件及监控故障分别展示。返回保留列表位置、筛选和展开的事件。已读与接受修订仍分别执行 | [持续研究](../../apps/web/src/pages/topic/ContinuousComparisonView.tsx) · [更新](../../apps/web/src/pages/InboxPage.tsx) |
| 横评与个人资产 | 横评先读矩阵，再按需看图表、修改公司或发起后续研究。资产先看名单，进入编辑后选择自选或持有，持有才显示权重。明确显示实盘监控选项，模拟不启用实盘监控。编辑中保留开始时的组合版本 | [横评](../../apps/web/src/pages/ComparePage.tsx) · [资产](../../apps/web/src/pages/PortfolioPage.tsx) |
| 登录与设置 | 登录示例按需展开，设置按账户、外观、模型、数据源分组。浅色和深色都使用橙黄底配深色文字。主要依靠字重、留白和背景明度区分内容，警告与模拟保留文字说明 | [登录](../../apps/web/src/pages/LoginPage.tsx) · [设置](../../apps/web/src/pages/SettingsPage.tsx) · [样式](../../apps/web/src/styles/workspace.css) |

原文核查使用该研究版本中的来源和该轮计算输入标识。未授权展示的来源不请求摘录。来源、内容哈希、定位或已记录引文不能对应时显示限制说明。保留原始公式和系统核验状态。普通表格未提供单元格与计算的关联时，从整轮核查进入，不根据表面数值猜测出处。

本次保持现有研究接口、金融计算、授权、预算与发布边界。没有引入行情或模型调用。移出首页的专业工具仍支持原有路径。报告、更新、设置、横评、资产和管理页均按路由加载，入口脚本 gzip 约 163 kB。报告与 ECharts 两个独立分块仍超过 Vite 默认的 500 kB 提醒值。

## 测量与验收

使用 Chrome 和 Playwright、中文、默认字号、同一批固定研究和更新。控件计数采用元素中心点命中法，包含禁用按钮，排除被遮挡的控件。与[提案中的上一轮本地基线](quiet-research-2026-12-12.md#2-基线与证据)比较。不能据此推断在线转化、用户满意度或研究准确率。

| 视口及场景 | 旧基线 | 当前应用 | 设计目标 |
| --- | ---: | ---: | ---: |
| 390 × 844 回访首屏控件 | 21 | 9 | ≤ 10 |
| 390 × 844 新用户首屏控件 | 未单独统计 | 10 | ≤ 10 |
| 390 × 844 空输入框 | 169 px | 56 px | 52–64 px |
| 390 × 844 双公司输入控件 | 25 | 7 | 保留范围编辑与提交 |
| 390 × 844 双公司输入区 | 380 px | 138 px | ≤ 160 px |
| 320 × 640 双公司输入区 | 未单独统计 | 162 px | ≤ 190 px |
| 1440 × 900 空输入框 | 179 px | 56 px | 52–64 px |
| 390 × 844 正常更新列表首条标题上缘 | 旧版首条事件约 480 px | 约 236 px | ≤ 281 px |

固定输入为「MSFT 和 AAPL 未来 2 年哪家更值得投资？」。更新列表含八条模拟记录。标题位置按视口顶部测量，告警或大字可增加高度。

- **工程回归**　完整 Web 测试进程曾被中断。以互不重叠的文件列表复跑，11 个文件 192 项、43 个文件 226 项，合计 54 个文件 418 项通过。最后一轮视觉调整后重跑相关 7 个文件 34 项并通过，计数与之前重叠。最新类型检查、生产构建、十二组布局回放和四组浏览器核心回归通过。
- **布局抽查**　320、375、390、600、768、899、900、1279、1280、1366 和 1440 px，另测 844 × 390 横屏。覆盖浅色、深色、登录、首页、编辑、更多、横评、资产、更新、报告、核查和设置。主页面与滚动容器未见横向溢出，宽矩阵在表格内滚动。390 与 1440 px 另用 Chrome 模拟双指放大到 200%，只验证视口比例和页面宽度，未覆盖系统字体缩放。
- **行为抽查**　验证手动配置、公司与期限冲突、恢复识别、一次提交、模拟 422 保留草稿、原文定位、Escape 关闭与焦点恢复。模拟监控 503 后重试恢复。390 和 1440 px 从更新进入报告再返回，仍保留展开项及非零滚动位置。
- **验证边界**　浏览器模拟视口不能代替真机键盘、Safari 或读屏测试。未进行真人任务计时、真实账户登录、外部模型实验、线上流量采集或部署。

## 本地复测

在 `src/apps/web` 执行。浏览器脚本需要本地 Chrome 和 Playwright Core，可用 `CHROME_PATH`、`PLAYWRIGHT_MODULE` 指定已有安装。可选 `WEB_DIST` 指向构建目录，`QA_OUT` 指向截图目录。

```sh
corepack pnpm typecheck
corepack pnpm test --maxWorkers=2 --minWorkers=1
VITE_FORESIGHTNINE_OAUTH_RETURN_URI=https://app.foresightnine.com/oauth/complete corepack pnpm build
node qa/quiet-workspace.cjs
```

[浏览器回归脚本](../../apps/web/qa/quiet-workspace.cjs)使用仓库中的内存服务和模拟账户，在 320、390、900、1440 px 检查回访、菜单、提交失败、冲突与恢复、核查、焦点及原文。它只向回环地址发出请求。该脚本覆盖核心路径，上方十二组视口与额外故障注入来自本次独立的本地回放。
