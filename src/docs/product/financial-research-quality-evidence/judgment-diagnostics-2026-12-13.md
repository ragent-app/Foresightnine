# 投资判断评估的补充复算与合成反例

2026 年 12 月 13 日。对应[架构和方法评估](../investment-judgment-quality-review-2026-12-13.md)。复算基于仓库 `bdb041e4` 的后端和冻结的公开指标，仅调用本地确定性计算函数。本次没有重新取数或修改首次记录。

## 计算约定

- [首次脱敏快照](independent-adp-payx-result-2026-12-13.json)保留当时的空值处理。下方第一行输出依次是指标总数、非空且相等的数量、原始匹配标志为真的数量。ADP 营业利润率双方为空，不能计为已验证。
- 从[逐期观察](adp-payx-growth-check.json)的历史序列重建情景，按[事前约定](adp-payx-growth-check-protocol.md)限制增长率。原始 6 组均未触及上下行的额外封顶或利润下限。输入已按分和百分数两位舍入。每个年度依次列下行、基准、上行、实际、固定 6% 估计、基准绝对误差、零增长绝对误差、固定 6% 绝对误差。按公司分别求误差均值，单位美元/股。
- 新的固定 6% 对照来自[现有默认参数](../../../apps/api/app/research_continuous.py#L524)，在已知原始结果后提出，不得当作盲测。这里检验对基线的敏感性，未重新审计历史原始申报、股价、全部公司行为或数据首次发布时点。
- LAB 为虚构输入。银行输出按情景列股权成本、长期增长和含息回报百分数。后两种参数异常仅在函数层验证。企业输出列营收增速、期末每股指标、倍数和期末情景价格。离线分档参数按 `TierEvidence` 定义顺序给出，把所有检查设为真以隔离相对差额的影响。−10% 与 −30% 为合成说明，函数只接收 20 个百分点的差值。
- 未使用私人行情、真实持仓、生产凭据或模型调用。只在 `src/apps/api` 目录、已配置的 Python 环境中执行下列代码。历史结果保留原貌。

## 本轮输出

```text
paired, equal, reported_true 10 9 10
ADP 2023 8.93 9.46 9.81 10.77 9.24 1.31 2.05 1.53
ADP 2024 10.84 11.48 11.91 11.28 11.42 0.20 0.51 0.14
ADP 2025 11.40 12.08 12.53 13.08 11.96 1.00 1.80 1.12
MAE ADP 0.84 1.45 0.93
PAYX 2023 5.15 5.46 5.66 4.40 5.38 1.06 0.68 0.98
PAYX 2024 4.33 4.59 4.77 5.14 4.66 0.55 0.74 0.48
PAYX 2025 5.30 5.61 5.81 5.62 5.45 0.01 0.48 0.17
MAE PAYX 0.54 0.63 0.54
synthetic bank {} [('base', '10.00', '3.00', '-71.50'), ('downside', '11.00', '2.50', '-69.70'), ('upside', '9.50', '3.00', '-71.05')]
synthetic bank {'terminal_g_pct': '0'} [('base', '10.00', '3.00', '-71.50'), ('downside', '11.00', '2.50', '-69.70'), ('upside', '9.50', '3.00', '-71.05')]
synthetic bank {'coe_pct': '0'} [('base', '10.00', '3.00', '-71.50'), ('downside', '11.00', '2.50', '-69.70'), ('upside', '9.50', '3.00', '-71.05')]
synthetic bank {'coe_pct': '0.5', 'terminal_g_pct': '0.25'} DivisionByZero
synthetic corp 5 5.25 15.00 78.75
synthetic corp 10 5.50 18.00 99.00
synthetic corp None 5.30 15.60 82.68
offline rule prefer
```

## 可复核计算

```python
from decimal import Decimal as D, ROUND_HALF_UP
import json
from pathlib import Path
from app.research_continuous import (CompanyFactBundleRef, ReferencePriceAnchor,
    compute_bank_holding_period_scenarios as bank,
    compute_corp_holding_period_scenarios as corp)
from app.research_recommendation_rules import TierEvidence, classify_tier

root=Path('../../docs/product/financial-research-quality-evidence')
load=lambda name: json.loads((root/name).read_text())
cent=lambda x: D(x).quantize(D('.01'),rounding=ROUND_HALF_UP)
x=load('independent-adp-payx-result-2026-12-13.json')
ms=[v for c in x['samples'].values() for v in c['metrics'].values()]
print('paired, equal, reported_true',len(ms),sum(m['actual'] is not None and m['actual']==m['independent'] for m in ms),sum(m['matches'] is True for m in ms))
d=load('adp-payx-growth-check.json')
for sym,data in d['companies'].items():
    series=data['history']
    errors=[[],[],[]]
    for y in ['2023','2024','2025']:
        v=D(series[y]['fcf_per_share_usd'])
        g=max(D(-5),min(D(20),D(series[y]['revenue_yoy_pct'])))
        a=D(series[str(int(y)+1)]['fcf_per_share_usd'])
        sim=lambda rate:cent(v*(1+rate/100))
        lo,mid,hi=map(sim,[max(D(-10),g-6),g,min(D(25),g+4)])
        assert [lo,mid,hi,a]==[D(data['checks_by_start_year'][y][k]) for k in ('downside','base','upside','actual')]
        for vec,estimate in zip(errors,[mid,v,sim(D(6))]):
            vec.append(abs(estimate-a))
        print(sym,y,lo,mid,hi,a,sim(D(6)),*[e[-1] for e in errors])
    print('MAE',sym,*[cent(sum(e)/len(e)) for e in errors])
b=CompanyFactBundleRef(entity_id='example',cik='0000000000',symbol='LAB',company_name='Synthetic',
    accession='synthetic',form_type='10-Q',period_end_date='2025-09-30',period_label='Q3',
    disclosed_at='2025-10-30',obtained_at='2025-10-31',content_sha256='00000000',
    tbvps_reported_usd='100',rotce_pct='-5',dividends_per_share_annual_usd='0')
p=ReferencePriceAnchor(symbol='LAB',price_usd='100',status='historical_reference',is_simulated=True)
for args in [{},{'terminal_g_pct':'0'},{'coe_pct':'0'},{'coe_pct':'0.5','terminal_g_pct':'0.25'}]:
    try:
        r=bank(b,p,**args)[0]
        print('synthetic bank',args,[(s.scenario_name,s.coe_pct,s.terminal_g_pct,s.total_return_pct) for s in r])
    except ArithmeticError as exc:
        print('synthetic bank',args,type(exc).__name__)
for g in ('5','10',None):
    f=b.model_copy(update=dict(valuation_model='corp_fcf_total_return_v1',fcf_per_share_ttm_usd='5',revenue_yoy_pct=g))
    s=corp(f,p)[0][0]
    print('synthetic corp',g,s.projected_ending_metric_per_share_usd,s.target_multiple,s.ending_price_usd)
print('offline rule',classify_tier(TierEvidence(True,True,True,True,True,True,D(20),D(4),D(2))))
```
