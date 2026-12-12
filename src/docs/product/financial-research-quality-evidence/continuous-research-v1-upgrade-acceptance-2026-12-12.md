# 首版持续研究四批升级验收

2026 年 12 月 12 日。本地 master 在 `ba0728c5` 之上的工作区。范围为[实施规格第 6 节](../continuous-research-v1-implementation-spec-2026-11-28.md#6-首版升级顺序与验收)。原①至④的样本结果仍按当时的数据和代码解释。

**结论**　第一、二批的主要故障有修复和隔离回归证据。第三批把受支持的问题接到了同一任务和主题。第四批完成四场景离线对照、两种页面阅读和默认页路径检查。可以继续在开发环境按真实资料验证。尚无长期在线送达、真人操作、推荐度校准、投资效果或扩大试用的证据。未部署。

## 1. 哪一版判断有效，谁作出了决定

[升级前观察](continuous-research-v1-decision-audit-2026-12-12.json)与[升级后观察](continuous-research-v1-decision-after-2026-12-12.json)使用同一份[决策脚本](../../../apps/api/scripts/eval_continuous_v1_decisions.py)，校验值相同。两个子任务分别运行。输入为虚构公司，时间戳、ID 和运行耗时不作相等断言。脚本保留旧字段名，以下按实际内容解读。

| 操作 | 升级前 | 升级后 |
| --- | --- | --- |
| 真实判断后从首研模拟 CCC 领先 | 默认草稿引用模拟的 CCC | 默认草稿引用真实的 AAA。追问可显式指定历史或模拟版 |
| 同一实质事件用当前及旧父版重试 | 共 3 版，旧父版重试又生效 | 包括首研共 2 版，两次重试均去重。迟到事件未把首位退回 AAA |
| 连续接受同一修改两次，再尝试拒绝 | 判断版本 1 → 2 → 3 → 3，最后请求仍返回成功 | 版本 1 → 2 → 2 → 2，响应依次为 200、200、409 |
| 在已有持仓上开启、关闭主题跟踪 | 关闭后持仓停追 | 前、中、后三次持仓跟踪都有效。页面说明剩余原因 |
| 只更新 CCC 价格 | 未关联前提也被建议修改，有的提案均归给 AAA | 两条无关联前提无提案。带明确条件的另一组只命中 CCC。第六个候选的小幅变动保持安静，跨过条件才复核 |

手动、后台和直接更新共用按账户及主题加锁的发布过程。写入前重读真实版本，校验时点，保留更正记录。模拟独立。临时 PostgreSQL 中注入收件箱写入异常，确认未留下半次发布。新进程重新打开同一库，再处理两次只新增一版，其他账户无法读取。本次临时库已停止并移除。另用并发测试检查两个不同事件均保留。未测试线上多节点失联或外部推送。见[发布与恢复](../../../apps/api/tests/test_continuous_publication.py)、[追问上下文](../../../apps/api/tests/test_continuous_followup.py)、[提案和订阅](../../../apps/api/tests/test_continuous_decision_boundaries.py)。

## 2. 价格、排序、推荐和提醒如何分开

- 逐一替换 2 至 6 家公司中的每一家报价，后台共 20 个位置，对照固定经营资料的全量重建。另测小幅更新、并列、末位反超、缺价、改名、单家公司和全组负回报。CCC 反超从漏报变为首位更新且收件箱新增一项。增量路径与全量重建共用估值公式，只证明更新一致性。见[排序对照](../../../apps/api/tests/test_continuous_ranking.py)。
- 当所有报价缺失，检查状态从 `checked_unchanged` 改为 `check_failed`。旧快照中的 `current_close` 只描述原时点。查看当前有效性要结合主题的 `source_checks`，分别显示报价日、披露和价格检查时间、最近成功时间。单家恢复只恢复相应范围，另一家恢复后才恢复完整比较。不同报价日期提示非同步重估。见[逐源检查](../../../apps/api/app/research_continuous_coverage.py)。
- 保留三档加待核实的产品约定。当前模型假设尚未通过校准，估值示例只展示情景顺序、下行、敏感性和待核实理由。相对第一名、孤立的正回报或持有状态均不会自动提高公共推荐度。持仓可改变需要复核的前提。
- [异动计算](../../../apps/api/app/research_continuous_signals.py)独立检查自身波动和相对市场、行业的残差。输入缺失、交易期间不同、回归不可解时保留未知。只有权重时点及简单组合前提可核实，才用期初权重乘单日回报检查默认正负 1 个百分点的组合影响。[边界测试](../../../apps/api/tests/test_continuous_signals.py)使用实验输入。异常判据未做市场校准，未据此开启实时推送。

## 3. 从提问到可继续跟踪的主题

[普通入口与专业表单](../../../apps/web/src/pages/HomePage.test.tsx)以相同的 JPM、BAC、24 个月、同一附件、截止时刻、授权和预算提交同一请求。[任务测试](../../../apps/api/tests/test_continuous_task.py)另验附带资料、改变研究目标、原主题追加公司及逐步恢复。两层分别验证，未对真实外部数据重复取数。

- 能明确识别的美股代码及价值、分红安全问题进入持续研究，支持 1 至 6 家、美元口径。追加保留原主题、时点和限制。超限显示提示。事实问答、明确深度研究和无法可靠识别的普通问题沿用通用研究。分红安全核对现金覆盖和已知约束，无需取价或强制排名。
- 任务保存问题、期限、范围、资料版本、命中位置、停止原因和取数记录。附件为线索。选定资料、空选择、明确关闭、搜索或总时长或费用为零均限制自动取数。零模型或总 token 预算允许无模型的确定性工具。未设置预算保持未设置。当前连接器无法保证显式总耗时或费用上限时，保留限制并停止外部取数，页面说明原因。请求公司数表示协调者调用范围，不能替代下游 HTTP 用量账单。
- [新闻核查](../../../apps/api/app/research_continuous_news.py)仅处理已授权线索和 SEC 原文，要求匹配公司、原文链接、报告期和受支持的百分比指标。缺原文或数值冲突先留作线索，同源转载去重，实质更正保留新旧版本。尚未覆盖全网自动发现、任意新闻解读和全部财务指标。

## 4. 用户能看懂什么，还有什么无法判断

| 固定场景 | 最终观察 | 应用内提醒 |
| --- | --- | --- |
| H1 经营改善 | ETB 每股自由现金流 10 → 11 美元，基准回报增加 9.07 个百分点，仍落后 DTA。变化引用新资料 | 有 |
| H2 只改价格 | ETB 参考价 200 → 120 美元，价格贡献 60.81 个百分点，反超 DTA。两者参考价日期不同 | 有 |
| H3 缺必要资料 | ETB 股息待核实，只剩 DTA 可计算，不能宣称全组翻转 | 有 |
| H4 无关指标 | 利润率变化未影响基准回报，保留版本 | 无 |

[四场景记录](continuous-research-v1-holdout-2026-12-12.md)保留首轮和修正后结果。首轮暴露 H4 误报、H3 标题错误及 H1 引用错位。首轮预设了排序和可比范围，提醒判据在首次观察后补充。修复后同样本应提醒 3 项均送达，不应提醒 1 项未送达。这是回归结果，不能据此估算长期误报率。最终离线内存 API 首研 8.71–9.99 毫秒，更新 10.76–11.86 毫秒。无产品模型调用或外部费用。实际送达时延、单位有效成果成本未知。

[独立八事件序列](continuous-research-v1-sequence-2026-12-12.md)在运行前单独固定提醒判据。一个新主题内连续输入三家公司的变化，4 次应提醒全部送达，4 次应安静没有新增通知，跨日重试未增版。四项通知提交至本地读取为 13.366–15.870 毫秒。仅覆盖固定合成事件轴。

[浏览器对照](continuous-research-v1-holdout-web-observation-2026-12-12.md)覆盖 1440 和 390 像素。主题页原文打开使用本地回调。两位[独立代理读者](continuous-research-v1-reader-2026-12-12.md)均正确解释四案的排序及范围，主题页读者能更明确指出报价依据缺口。读后已补齐导出报告的归因、实际持有期和提案状态，未重复盲读。四案都无待确认提案，另有组件及 API 测试覆盖提案操作。真人 0 人，无法评价实际查找时间、错误确认、求助情况和留存。

[默认页策略](continuous-research-v1-landing-2026-12-12.md)在五个等权预设任务中，固定研究、固定更新、按上下文分别需要 2、3、0 次栏目切换。目标由脚本预设，保留默认研究页及原深链接行为。持续停留页面时的新事件可见性和真实用户偏好仍需观察。

## 5. 工程检查与复现

后端联合运行 146 项通过，包含临时 PostgreSQL。随后修正报告，定向运行排序和研究两组 27 项通过，其中新增 1 项，其他与前次重叠。Web 四个测试文件 91 项通过，TypeScript、OpenAPI 和生成的 V2 类型核对通过。测试日志有 Starlette 和 React Router 等依赖提示。范围限于相关模块，未跑全仓无关套件。

在仓库根目录运行。PostgreSQL 用例仅指向一次性数据库，未提供 `FORESIGHTNINE_DISPOSABLE_POSTGRES_DSN` 时该用例会跳过。复现评估脚本时使用新目录以保留原始观察。

```sh
(
  cd src/apps/api
  export PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1
  .venv/bin/python scripts/export_openapi.py --check
  .venv/bin/python -m pytest -p no:cacheprovider -o addopts='' -q tests/test_*continuous*.py tests/test_direction_b_radar_inbox.py tests/test_phase_d_portfolio.py tests/test_storage.py
  out=$(mktemp -d)
  .venv/bin/python scripts/eval_continuous_v1_decisions.py > "$out/decisions.json"
  .venv/bin/python scripts/eval_continuous_v1_decisions.py --lifecycle > "$out/lifecycle.json"
  .venv/bin/python scripts/eval_continuous_v1_holdout.py "$out/holdout.json"
  .venv/bin/python scripts/eval_continuous_v1_sequence.py "$out/sequence.json"
)
(cd src/packages/contracts && node scripts/generate-research-v2.mjs --check)
(
  cd src/apps/web
  ./node_modules/.bin/tsc --noEmit --incremental false
  ./node_modules/.bin/vitest run src/pages/TopicPage.test.tsx src/pages/HomePage.test.tsx src/pages/topic/ContinuousComparisonView.test.tsx src/pages/ComparePage.test.tsx
)
```

## 6. 下一阶段

先固定新公司、观察期、授权资料、可比口径及需要提醒的事件清单，再按时间推进真实披露和行情。独立记录应提醒、实际送达、送达时间、来源故障和每次核查用量。把漏报、误报、未知覆盖及成本分别统计。异常阈值与推荐依据在新样本上校准，保留未参与调整的验证集。真人操作和投资效果独立取证，未取得时明确留空。个人仓位、交易和真实收益归因仍按[后端后续阶段](../personal-investment-agent-backend-plan-2026-11-27.md)推进。
