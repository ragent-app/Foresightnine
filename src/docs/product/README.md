# ForesightNine 产品方案导读

ForesightNine 帮助自主投资者持续判断公司发生了什么变化、以当前价格它在备选机会中有多大吸引力，以及这些变化对自己的持仓和资金目标意味着什么。首版交付研究、比较、持续跟踪、情景模拟和持有理由复核。个人配置、调仓和收益复盘按后续阶段建设。

## 当前首版从哪里继续

[投资判断第三阶段](investment-judgment-stage3-implementation-2026-12-13.md)已完成[3A 评估流程、3B 本地接入及 3C 契约准备](financial-research-quality-evidence/judgment-methods-v2/README.md)。先补齐历史公开时间和独立样本的证据，再做正式方法对照。目前不切换线上算法，推荐度维持“待核实”。

[投资判断质量评估与架构升级方案](investment-judgment-quality-review-2026-12-13.md)核查了研究主张、估值、推荐度和用户确认的衔接，补充六个公司年度的基线对照及银行压力情景反例。[第一、二阶段](financial-research-quality-evidence/judgment-upgrade-acceptance-2026-12-13.md)已上线。[第三阶段首轮离线验证](financial-research-quality-evidence/judgment-methods-v1/README.md)发现现金流驱动法在其他公司上没有稳定优势，推荐度保持“待核实”。

2026 年 12 月 13 日的[三线阶段验收](financial-research-quality-evidence/parallel-stage-2026-12-13.md)记录了三条真实订阅的第二轮检查、ADP 与 PAYX 的独立复算和历史情景偏差。阶段 D 已启动[投资画像、账户与资金目标](personal-capital-data-architecture-2026-12-13.md)的数据接口，本批尚未接入网页或开放个人调仓。

[真实订阅观察](financial-research-quality-evidence/live-sec-observation.md)已在独立测试账户开启。ORCL、COST、GIS 的真实财务基线与首轮后台检查已核对，新增申报送达和判断复核仍待自然事件。

[本轮方案](continuous-research-v1-improvement-proposal.md)与[工程验收](financial-research-quality-evidence/continuous-improvement-acceptance.md)是当前入口。新版已接通多目标研究、独立决定、更正复核、条件跟踪与分项调度。真实事件效果、独立推荐度验证和用户理解仍待积累证据。以下为前一轮方案与样本沿革。

2026 年 12 月 12 日确认[首版升级顺序与验收](continuous-research-v1-implementation-spec-2026-11-28.md#6-首版升级顺序与验收)。**四批的本地实施与隔离验收见[升级验收记录](financial-research-quality-evidence/continuous-research-v1-upgrade-acceptance-2026-12-12.md)。** 原①至④是[样本验收记录](continuous-research-v1-implementation-spec-2026-11-28.md#5-分步交付与验收)。[升级评估](continuous-research-v1-upgrade-review-2026-12-12.md)记录了样本之外的反例，包括第三名反超时漏报、模拟结果进入默认草稿和重复确认增版。

| 阶段 B、C 内的批次 | 要解决的用户问题 |
| --- | --- |
| 第一批（P0）保护真实判断和用户决定 | 做过模拟、收到迟到的更正或关闭一个主题后，当前判断、已确认的理由和持仓跟踪还可靠吗？ |
| 第二批（P0）保证比较和监测可信 | 所有候选都检查了吗？缺价、并列或排名变化时，哪些结论仍成立，为什么要复核？ |
| 第三批（P1）接通协调者和主题 | 用自然语言、附件或专业表单提出同一问题，能否沿用相同资料、限制和研究目标？ |
| 第四批（P1）验证是否值得长期使用 | 用户能否找到原文、解释变化，决定维持、修改或暂缓？持续更新需要多少时间和成本？ |

[首个独立时序样本](financial-research-quality-evidence/continuous-research-v1-sec-timeline-2026-12-12.md)使用百事和可口可乐的真实披露及历史日线。后台回放在两次错峰披露后分别送达一条提醒，重复检查保持安静。原材料只有百事具备计算含息回报的输入。

[可靠性改进方案](continuous-research-reliability-proposal-2026-12-12.md)已完成本地实施。[分项验收](financial-research-quality-evidence/continuous-research-reliability-2026-12-12.md)记录了两组对照、苹果留出样本和一次隔离账户自然到期。使用[授权补充资料](dividend-evidence-inputs.md)后，历史样本的三个时点均可完整比较，两个异日中间版本暂停排名。自动获得充分股息依据、真实新事件送达时延和长期成本仍需验证。

当前开发版保留默认研究页。已检查四个合成场景和两种呈现。真人理解、核验时间、长期送达成本与投资效果仍需分别验证。

## 按手头的问题选文档

| 我想了解 | 从这里读 | 文档负责回答什么 |
| --- | --- | --- |
| 产品为谁服务，长期要做到哪里 | [产品定位与核心体验](fusion-finance-ai-macro-plan-2026-11-11.md)第 1、2 节 | 用户任务、研究与个性化服务的边界、从提问到复盘的体验 |
| 后端怎么支撑这些任务 | [个人投资决策 Agent 后端宏观规划](personal-investment-agent-backend-plan-2026-11-27.md) | 公司研究、机会比较、个人组合选择之间的分工，协调 Agent、确定性计算和版本化记录如何配合，以及分期交付顺序 |
| 首个可试用版本要交付什么 | [首版持续研究实施规格](continuous-research-v1-implementation-spec-2026-11-28.md) | 研究如何形成判断，多家公司和连续事件如何更新判断，每批以什么证据验收 |
| 用户在网页上从哪里开始，回来后看什么 | [持续研究 Web 前端功能层级与使用体验](continuous-research-web-experience-2026-11-29.md) | “研究”和“更新”两个入口、主题页的阅读顺序、默认页候选策略及其试用方法 |
| 具体情形下 Agent 如何判断，何时需要用户确认 | [投资决策规则](personal-investment-decision-rules-2026-11-27.md) | 第 1–3 节查跟踪、异动与证据修订，第 4–8 节查推荐度、画像、仓位与执行，第 9–10 节查复盘及通知 |

产品评审可先读定位与首版规格，再用 Web 方案走一遍用户任务。开发排期和运行约束从仓库根目录的[执行计划](../../../plan.md)进入；某项功能的业务口径到上表相应文档查阅。

## 把几份方案放到同一条用户路径上

1. **首次问一个问题。** 用户直接问“未来一年，两家银行哪家更值得关注？”行业工具核实经营差异，估值计算统一参考价格、期限和币种，协调 Agent 在主题页给出有条件的推荐度、依据和排序翻转条件。缺关键数据时交付能支持的判断。
2. **带着上次判断回来。** 持仓和明确要求跟踪的公司自动跟踪，一次性比较由用户决定。取得新报价后重算所有可比候选，再决定是否提醒。更新项指向具体修订，用户能核对比较起点、当前真实判断和资料缺口，也能按上次的证据追问。
3. **按需关联自己的钱。** 首版可指出变化涉及哪项持仓或哪条已确认的持有理由。后续结合资金用途、风险和替代机会比较补仓、持有或减仓，再分别核算事前预期、建议模拟与用户实际收益。

## 规划与代码如何对照

下表依据 2026 年 12 月 12 日工作区（`ba0728c5` 加第④步本地修改）核对入口。文件和路由说明功能接在哪里，实际效果查对应的验收记录。

| 容易混淆的问题 | 阅读口径 |
| --- | --- |
| 研究页还是更新页作为默认页 | Web 方案第 2、5 节保留固定进入研究、固定进入更新、按情境进入三种试用策略。从通知或书签直达指定版本另有规则。此版本已登录用户从根入口进入研究页。见[根路由](../../apps/web/src/app/RootRedirect.tsx)。 |
| 已有组合页面是否代表个人配置已交付 | 当前代码已有手动持仓、观察名单、实盘与模拟区分及供应链暴露入口。宏观规划另列目标仓位、调仓、实际成交与收益对账的交付要求。见[资产与风险暴露页](../../apps/web/src/pages/PortfolioPage.tsx)。 |
| 样例和测试能证明什么 | [持续研究模块](../../apps/api/app/research_continuous.py)和[集成测试](../../apps/api/tests/test_p0_continuous_integration.py)展示既有路径。另见[离线诊断脚本](../../apps/api/scripts/eval_continuous_v1_decisions.py)与[修复前的观察结果](financial-research-quality-evidence/continuous-research-v1-decision-audit-2026-12-12.json)。后者用于定位缺陷，修复验收以首版规格第 6 节为准。 |

## 专项设计与验收材料

| 需要往下查时 | 参考材料 |
| --- | --- |
| 研究协调、财报工具、变化跟踪 | [公司研究与变化雷达分工](product-paradigm-a-engine-b-radar-2026-11-24.md) · [持续判断台账](direction-b-continuous-thesis-tracking-plan-2026-11-24.md) · [雷达与收件箱](direction-b-radar-and-inbox-execution-plan-2026-11-24.md) |
| 公司比较及行业口径 | [同业对齐与相对估值](v2-peer-alignment-relative-valuation-design-2026-11-25.md) · [大型银行插件](v4a-us-major-bank-plugin-design-2026-11-26.md) · [REIT、保险及供应链离线验收范围](vertical-engines-offline-acceptance-2026-11-27.md) |
| 网页工作台如何承载研究过程 | [多轮研究工作台](web-research-workbench-plan-2026-11-18.md)保留运行进度、原文阅读和追问设计；持续研究的入口、默认落点和首屏顺序查上表的 Web 体验方案。 |
| 研究质量与历史基线 | [阶段 A 范围与基线](phase-a-implementation-plan-2026-11-11.md) · [阶段 B 首次研究规格](phase-a/06-phase-b-spec.md) · [金融研究质量证据目录](financial-research-quality-evidence/) |
