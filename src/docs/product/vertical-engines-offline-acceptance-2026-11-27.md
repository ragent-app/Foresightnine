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

REITs 的 13 份回放切片逐个复核了完整原文哈希、切片哈希和区间内容。保险在汇总分支重新执行原件回放，9 份年度文件的 52 个集团事实和 25 个维度事实对上原件，两份业绩附件也通过字节级复核。公共契约生成检查通过。
