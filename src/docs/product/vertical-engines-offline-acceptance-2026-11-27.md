# V5／阶段 D、V4b、V4c 并行开发验收记录

开发基线为 `e0d2ba8`，对应 V4a Batch 5 六项 Gate 的验收记录提交。三个方向各由一名 GPT-6.2 Astra high 负责人指挥两名 GPT-6.1 Terra high 执行，负责人复核实现、真实切片和定向测试。由于协作树有四个活动槽位，同一方向的两名执行者并行，下一方向在前一方向释放槽位后开工。成果汇总在本地 `codex/vertical-parallel`。

## 已交付的离线入口

| 方向 | 入口 | 验证结果和边界 |
| --- | --- | --- |
| V5／阶段 D | `extract_named_suppliers`、`evaluate_readthrough`、`portfolio_factor_from_readthrough`、`calculate_exposure` | 已有 NVIDIA 10-K 的具名供应商、关系方向、原文偏移与内容哈希通过回放。新旧 CapEx 到持仓的完整三份证据链用合成夹具验证。固定算例的直接红灯为 30%、共同客户仓位 45%、已检查 45%、未知 20%、未分配 35%。真实多公司双期 CapEx 覆盖尚待实测。 |
| V4b REITs | `analyze_reit_documents`、`compare_reit_peers`、`match_reit_call`、`reit_peer_watch` | 11 家 10-K 得到 8 家权益型、1 家抵押型及 2 家 SIC 负例。O、EQIX 的完整 8-K 与冻结切片年度每股数据一致；O 披露的 FFO、Normalized FFO、AFFO 每股值分别为 4.25、4.27、4.28。无有效报价、分母或适用口径时返回缺口。 |
| V4c 保险 | `extract_insurer_disclosure`、`qualify_insurer`、`evaluate_insurer_diagnostics`、`evaluate_insurer_valuation`、`compare_insurer_peers`、`match_insurer_call`、`evaluate_insurer_watch` | 9 家真实 10-K 的测试切片带原文哈希与字节区间。PGR 业绩附件的集团 GAAP 综合成本率为 87.4%，损失及理赔费用率为 65.9%，费用率为 21.5%。MET 分部证据表明业务为多线；AON、AJG 的经纪业务构成负对照。 |

共用的方法包选择按已确认的行业资格及匹配 SIC 取包。相同 SIC 的另一发行人仍须独立通过行业资格判定。按财险、寿险或物业经营口径提取的证据与数值，均由行业私有模块负责。

## 复核范围

- 供应链的[原文回放与组合投影测试](../../apps/api/tests/test_supply_chain_projection.py)保存真实关系和合成跨期场景的断言。
- REITs 的[样本说明](../../apps/api/tests/fixtures/v4b_reit/replay/README.md)记录发行人、原始附件、口径、数值与无报价时的预期行为。保险的[样本清单](../../apps/api/tests/fixtures/v4c_insurer/manifest.json)和[离线回放程序](../../apps/api/scripts/replay_v4c_insurer_fixtures.py)保存对应的证据和复核入口。
- 为本次离线开发读取 SEC 公开资料，并以本地固定快照回放。未运行产品 LLM 实验。账户持仓持久化及资产页、行业研究运行时的采集与调度接线、真实行情估值、独立质量留出集和单容器 Live 验收均待完成。此次交付保存在开发分支。

## 汇总分支复验

三条开发提交分别为 `d2b24a1`、`ba09076`、`81ede99`。合并后首次联合回归发现 5 个方法包渲染用例失败：金融行业门控也拦住了未指定发行人的独立方法包预览。修复后保留预览功能，同时对实际研究上下文验证 SIC 和已确认的插件资格。

在 `src/apps/api` 内执行以下两组离线测试，分别通过 319 项和 26 项，共计 **345 项通过、1 项跳过**。跳过项为需显式启用的原有 A4 实网 SEC 验证；原有 Starlette TestClient 弃用警告仍存在。

```bash
PYTHONDONTWRITEBYTECODE=1 python -m pytest -p no:cacheprovider -rs \
  tests/test_v4c_insurer_*.py tests/test_v4b_reit_*.py tests/test_v4a_*.py \
  tests/test_phase_d_portfolio.py tests/test_v5_supply_chain.py tests/test_supply_chain_projection.py \
  tests/test_research_earnings_squad.py tests/test_research_earnings_diagnostics.py tests/test_sec_deep.py \
  tests/test_direction_b_radar_inbox.py tests/test_v2_peer_compare.py tests/test_v3a0_foundation.py \
  tests/test_v3a1_parsers_and_collision.py tests/test_v3a2_call_verification.py \
  tests/test_a2_method_packs.py tests/test_a4_golden_eval.py
PYTHONDONTWRITEBYTECODE=1 python -m pytest -p no:cacheprovider tests/test_research_methods.py
```

REITs 的 13 份回放切片逐个复核了完整原文哈希、切片哈希和区间内容。保险在汇总分支重新执行原件回放，9 份年度文件的 52 个集团事实和 25 个维度事实对上原件，两份业绩附件也通过字节级复核。公共契约的当次记录曾标为通过，本次复验发现已有 OpenAPI 快照差异，详见下节。

## 四项缺陷修复复验

基于汇总提交 `c89405d`，按固定时钟重放了四个反例。以下结果适用于离线研究入口。

| 原问题 | 修复后的验收条件 |
| --- | --- |
| 旧报价和新财报得出当前 P/FFO | 只接受在截止时点已公开、与最近一个已收盘常规交易日匹配的收盘价。周末、节假日和提前收盘按交易所当地时间处理。2020 年报价配 FY2025 FFO 时，当前倍数为空。估值标出收盘与披露的先后。显式历史价或停牌参考价仅在分母届时已公开时产生单列的参考倍数。 |
| 无证据的标记计入红灯和已检查仓位 | 把观察与受信规则结果逐项匹配，解析每条来源的位置、账户权限、真实或模拟模式、公开和入库时间、失效时间。空引用与虚构引用的 40% 测试仓位均归入未知，红灯与已检查均为 0%。规则结果与组合持仓分别版本化。 |
| 调用方能将 FY2025 金额指定到 2020 年 | 根据同一发行人、披露时已可见的财历原文校验金额对应的起止日期，投影时再校验。NVIDIA 真实 10-K 的表头支持 FY2023 为 2022-01-31 至 2023-01-29。52 周对 53 周的原始同比保留缺口。此例中的 CapEx 金额为合成数据。 |
| 只识别年报分母，遗漏连续四个单季 | 优先取最新财务期间的已披露年度或 TTM 每股数。四季重建校验连续性、指标定义、股份和拆股口径，按各季天数加权平均股数。仅能核验季度每股数时，保留可比季度的每股数之和及输入；严格 TTM 倍数须有另外的股数依据。 |

行情日历覆盖 NYSE 和 Nasdaq 的 2024–2027 年，输入为调用方提供的报价。只有日期的美股资料按纽约当地日末处理。收盘表参考 [Nasdaq 交易日历](https://www.nasdaq.com/market-activity/stock-market-holiday-schedule)、[NYSE 2024–2026 年日历](https://ir.theice.com/press/news-details/2023/NYSE-Group-Announces-2024-2025-and-2026-Holiday-and-Early-Closings-Calendar/default.aspx)及 [NYSE 2026–2028 年日历](https://ir.theice.com/press/news-details/2025/NYSE-Group-Announces-2026-2027-and-2028-Holiday-and-Early-Closings-Calendar/)。组合入口由受信调用方提供规则结果和来源权限，线上账户服务及实时行情接线仍待验收。

重放时逐项核对了 13 份 REIT 完整原件、切片与原始字节区间。EQIX FY2025 归档表的摊薄 FFO 为每股 27.19 美元，股数从披露单位千股换算为 98,123,000 股。完整四季重建使用受控材料。保险重跑了 9 份年报和 2 份业绩附件的原件回放。

公共契约复验中，TypeScript 类型和资产注册表检查通过，OpenAPI 快照检查失败。使用同一 Python 环境从基线与修复后代码分别生成完整 OpenAPI，v1 均为 43 条路径，SHA-256 为 `4ebc88e7a545d2714a53852715e389fcf1ad9967b1ccd4d0b496e2cd90c01faf`；v2 均为 84 条路径，SHA-256 为 `32ce916c5d72c72e9d4d6f4a9958a2bd1d36e4a418c3fce043257d356bb10088`。仓库提交的三份快照与基线生成结果已有差异。

最终联合回归沿用上节两组测试，并加入 `test_capex_fiscal_calendar.py`、`test_research_clock.py` 和 `test_runtime_research_clock.py`。REIT 新增的估值与 TTM 文件由原有通配符收录。合计 **421 项通过、1 项跳过**，跳过项为需显式启用的 A4 实网 SEC 验证。

## 七项后续缺陷的回归验收

回归基线为 `50b8f84`。固定报价、财报、披露时间及持仓权重，各用例只改动触发缺陷所需的输入。

| 缺陷 | 修复后的回归样例 |
| --- | --- |
| 参考价进入当前 NAV | 每股 NAV 为 50、报价为 40 时，过期、停牌和显式历史价的当前折溢价均为空。符合时点条件的参考价仍可单列参考折溢价。 |
| 供应商误指向持仓 | 原供应商持仓为 15%，另一发行人持仓为 40%。仅改信号的供应商 CIK 会被拒绝。投影以调用方独立提供的受信关系为依据，核对供客方向、双方 CIK、名称所在的原文位置和可见时间。 |
| CapEx 金额偏离引句 | 原文的 100→120 百万美元得到 +20。结构化金额改为 900、改动币种、单位或用途、单改差额或百分比均被拒绝。可解析的披露格式限于有明确用途和单一金额的年度陈述。 |
| 模拟资料进入研究 | 显式模拟文档不能确立 REIT 资格或贡献事实。模拟报价和模拟股份口径证据不参与真实估值。同批真实输入仍可用。入口沿用已有约定，未标记资料由调用方保证其来源。 |
| 指引列被当作实绩 | 含“历史指引 4.00、实际业绩 3.25”的表只输出 3.25。覆盖表标题、跨行与跨列列头、同表混合列，以及已规范化输入中的显式指引。 |
| 当前报价配过时分母 | 2026 年报价配 FY2019 每股 FFO 4 时，当前倍数为空，旧分母与出处可查。美股季报企业的 FFO/AFFO 采用期末后六个日历月的覆盖上限，月末按目标月天数截断；若已披露同主体可比口径的更新经营期间，则旧分母提前失去当前估值资格。这是离线估值的覆盖约定。 |
| 后来的重述抹掉历史估值 | 1 月 30 日收盘价 40、当时已知的 FFO 每股 5，参考倍数为 8。2 月 2 日重述后回放，仍选原版本；当日仅知日期的资料或收盘后披露的修订，均不进入当时的历史分母。 |

估值和资料回归见[收盘与估值](../../apps/api/tests/test_v4b_reit_close.py)、[披露提取](../../apps/api/tests/test_v4b_reit_disclosure.py)。关系和金额回归见[组合投影](../../apps/api/tests/test_supply_chain_projection.py)、[年度 CapEx](../../apps/api/tests/test_capex_fiscal_calendar.py)。

最终在代码汇总后重跑上轮联合套件，并加入 `tests/fin_data/test_policy_ratelimit_models.py`，结果为 **454 项通过，1 项跳过**。跳过项是显式启用的实网 SEC 验证。并行开发期间一轮运行中的 A4 墙钟加速断言曾失败，最终联合重跑通过，测试阈值保持原值。

## 第二轮缺陷修复验收

本轮基线为 `fd4a5de`。先修 P1，联合定向回归 **187 项通过**后开始 P2。每个原始反例先在修复前复现，再验证修复后的结果和可用输入的正例。

| 优先级 | 路径 | 覆盖内容 |
| --- | --- | --- |
| P1 | SEC REIT 披露 | Realty Income 实际 FFO 总额与非控股权益调整、累计调整分别判定。表外指引、备考列及分节新期间有单独用例。币种佐证的模拟状态、发行人身份及实际公开时间纳入检查。 |
| P1 | REIT 估值 | 四季金额、股数和每股数按证券归属核对。通用股份基准标签要求报价和分母另外具备一致的拆股口径。当前 NAV 的工程覆盖上限为计量日后六个日历月，过期数值仍附原始证据。 |
| P1 | 财报与供应链组合 | 红灯主体由原始诊断结果确定并核对事实来源。假设语境中的关系、缺少发行人身份依据的具名 CapEx，以及同一 SEC 申报的冲突版本会返回缺口。正常关系归属和同文件的年度实际值同比保留。 |
| P2 | 历史与当前估值 | 历史报价按对应收盘时点重新选择股份证据。当前报价不受同证券拆股前报价干扰，其他证券披露不替代所报价证券的证据。已核验 NAV 股份口径可由 SEC 入口传入。利率冲击先确认最新一期浮债暴露，再处理零值或证据缺口。 |
| P2 | 组合重放与 REIT 比较 | 基于当时可知、当前账户范围内的证据检查规则冲突。同行比较先确定物业分部再选择最新披露，电话会实际值核验要求同店定义一致。 |

全件回放核对了 Realty Income 年报和 8-K 附件，以及 EQIX 8-K 附件的源哈希。Realty Income 年度 FFO 每股 4.25、Normalized FFO 每股 4.27 仍可提取，误认的 FFO 调整项被排除。另在 Realty Income 年报表 71 发现既有净利润规则误识别 `Net (decrease) increase to net income`，留作单独缺陷。

冻结实现后重跑上一轮联合套件，结果为 **495 项通过、1 项跳过**。跳过项为需显式启用的 SEC 实网测试。

### Realty Income 净利润科目修复

净利润规则现在匹配完整科目名称。Realty Income 原始 10-K 表 71 的衍生品重分类调整 −724,000 美元及 40,453,000 美元不再进入净利润事实。表 36 的 FY2025 和 FY2024 合并净利润仍为 1,069,783,000 美元和 867,341,000 美元。回归测试使用两表的原始 SEC 字节切片，保留源哈希、原始字节区间、披露时间和单元格定位。完整原件回放与联合回归均通过，联合结果为 **496 项通过、1 项实网 SEC 测试跳过**。
