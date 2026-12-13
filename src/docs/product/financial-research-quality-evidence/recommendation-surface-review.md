# 推荐度展示静态核查

日期：2026-12-13。范围为持续研究快照的 API、主题页及 JSON/Markdown 导出。仅阅读当前代码，以下场景是根据代码构造的边界分析，不是交互验收、真实研究结果或 heldout 实验；未运行烟测，也未修改运行时。

## 已有边界

- [快照模型与计算](../../../apps/api/app/research_continuous.py#L178)分别保存 `recommendation_tier`、情景、`verification_reasons`、反证与缺失输入。[估值路径](../../../apps/api/app/research_continuous.py#L869)当前无论是否算出情景，正式档位均为 `needs_verification`；[离线分档规则](../../../apps/api/app/research_recommendation_rules.py#L1)明确不是默认生产门控。
- [快照 API 和导出](../../../apps/api/app/main.py#L15305)返回结构化快照，导出允许 JSON 或 Markdown，并检查来源导出权限。网页将待核实映射为“待核实”，局部可比标记局部、不足两项时不显示完整排名；Markdown 写出排序范围、候选档位和核验缺口（[网页](../../../apps/web/src/pages/topic/ContinuousComparisonView.tsx#L70)、[报告](../../../apps/api/app/research_continuous.py#L1760)）。这些是代码路径，不代表已验证浏览器实际交互。

## 值得复核的用户可见边界

1. **两项情景均亏损，仍有第一名。** 假设两家公司在同一期限下的基准回报分别为 -20% 和 -40%，满足可比条件时，排序按基准情景数值而非绝对收益、现金替代或风险约束产生（[排序](../../../apps/api/app/research_continuous.py#L817)、[分组](../../../apps/api/app/research_continuous.py#L982)）。网页可显示 `#1`，同时档位仍为“待核实”；报告头部显示 `Scenario ranking`，档位在后续候选段落。用户可能将相对排序误读为值得买入，特别是只看标题或名次时。应在后续交互验收核实排序旁能否明确看到“情景相对次序、不是推荐”。
2. **只有两家可比、第三家缺输入。** 代码允许可比子集排序，页面写“局部可比，全组待核实”，候选显示“局部 #”；报告标 `partial`，并输出缺失输入和警告（[比较构造](../../../apps/api/app/research_continuous.py#L831)、[网页](../../../apps/web/src/pages/topic/ContinuousComparisonView.tsx#L84)）。风险是报告头部英文 `partial` 和较后面的解释不一定让读者理解第三家未参与排序；局部第一也不是全组第一。需检查实际导出阅读体验。
3. **无可核实反证，但有模板风险文字。** 估值路径在缺少 `bundle.counter_evidence` 时仍构造敏感性或披露不足文字作为 `strongest_counterpoint`，同时添加 `counter_evidence_missing`（[代码](../../../apps/api/app/research_continuous.py#L885)）。网页“关键反证”直接展示该文字，缺失原因放在默认折叠的“为什么待核实”中；Markdown 同时写 `Counterpoint` 与机器代码 `counter_evidence_missing`（[网页](../../../apps/web/src/pages/topic/ContinuousComparisonView.tsx#L467)、[缺口](../../../apps/web/src/pages/topic/ContinuousComparisonView.tsx#L755)、[报告](../../../apps/api/app/research_continuous.py#L1876)）。模板风险可能被看成已经取得来源支持的反证；应明确区分待验证风险与已取得的证据。
4. **个人损失承受和现金需求未知或与高回报候选冲突。** 持续研究候选模型和排名计算使用公开资料、估值输入与比较范围，未见读取个人画像或约束来判断适合性（[候选模型](../../../apps/api/app/research_continuous.py#L178)、[比较](../../../apps/api/app/research_continuous.py#L817)）。故页面/报告的情景排名只能用于公共比较，不能据此判断用户可承受损失、持仓或调仓金额；即使用户已有相关信息，也不能从此路径推断已纳入。应在未来个人方案接线和交互验收中明确范围与缺口。

上述问题为静态分析指出的潜在理解风险；实际是否误解及影响大小需要独立的交互观察和质量评估。
