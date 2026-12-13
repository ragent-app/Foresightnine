"""Run preregistered synthetic controls offline; no model, network or market data."""
import json
from dataclasses import asdict, replace
from decimal import Decimal as D
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.research_method_validation import Snapshot, baseline, candidate


def scenarios(base, stress):
    return (('base', D(base)), ('stress', D(stress)))


def cases():
    s = Snapshot()
    return [
        ('supported_prefer', s, 'prefer', True),
        ('supported_low_appeal', replace(s, subject=scenarios('-10','-20'), alternative=scenarios('10','0')), 'low_appeal', True),
        ('supported_conditional', replace(s, subject=scenarios('11','6')), 'conditional', True),
        ('historical_weak_group', replace(s, subject=scenarios('-10','-20'), alternative=scenarios('-30','-40'), condition_observable=False), 'needs_verification', False),
        ('unknown_industry', replace(s, industry='unknown'), 'needs_verification', False),
        ('industry_unverified', replace(s, industry_verified=False), 'needs_verification', False),
        ('method_missing', replace(s, method_validated=False), 'needs_verification', False),
        ('forecast_missing', replace(s, prediction_supported=False), 'needs_verification', False),
        ('multiple_missing', replace(s, multiple_or_second_method_supported=False), 'needs_verification', False),
        ('bank_capital_missing', replace(s, industry='bank', capital_constraint_checked=False), 'needs_verification', False),
        ('bank_capital_supported', replace(s, industry='bank'), 'prefer', True),
        ('evidence_missing', replace(s, evidence_checked=False), 'needs_verification', False),
        ('counter_missing', replace(s, counterevidence_checked=False), 'needs_verification', False),
        ('basis_mismatch', replace(s, comparison_basis_matched=False), 'needs_verification', False),
        ('uncovered_peer', replace(s, peers_complete=False), 'needs_verification', False),
        ('cash_missing', replace(s, cash_return=None), 'needs_verification', False),
        ('stress_reversal', replace(s, subject=scenarios('20','21')), 'needs_verification', False),
        ('stress_mismatch', replace(s, alternative=(('base', D('5')), ('other', D('0')))), 'needs_verification', False),
        ('stress_tie_boundary', replace(s, subject=scenarios('20','6')), 'conditional', True),
        ('base_tie_boundary', replace(s, subject=scenarios('11','10')), 'conditional', True),
        ('no_actionable_condition', replace(s, subject=scenarios('11','6'), condition_complete=False), 'needs_verification', False),
        ('unsupported_downside', replace(s, downside_acceptable=False, condition_observable=False), 'needs_verification', False),
        ('negative_margin', replace(s, minimum_advantage=D('-1')), 'needs_verification', False),
        ('nonfinite_margin', replace(s, uncertainty=D('NaN')), 'needs_verification', False),
        ('duplicate_scenario', replace(s, subject=(('base',D('20')),('base',D('21')),('stress',D('10')))), 'needs_verification', False),
    ]


def historical_formula_controls():
    """Repeat disclosed synthetic formula controls on the installed source."""
    from app.research_continuous import (CompanyFactBundleRef, ReferencePriceAnchor,
        compute_bank_holding_period_scenarios, compute_corp_holding_period_scenarios)
    b = CompanyFactBundleRef(entity_id='example', cik='0000000000', symbol='LAB',
        company_name='Synthetic', accession='synthetic', form_type='10-Q',
        period_end_date='2025-09-30', period_label='Q3', disclosed_at='2025-10-30',
        obtained_at='2025-10-31', content_sha256='00000000', tbvps_reported_usd='100',
        rotce_pct='-5', dividends_per_share_annual_usd='0')
    p = ReferencePriceAnchor(symbol='LAB', price_usd='100', status='historical_reference', is_simulated=True)
    outputs = []
    for name, kwargs in [('bank_default', {}), ('bank_zero_growth', {'terminal_g_pct':'0'}),
                         ('bank_zero_coe', {'coe_pct':'0'}),
                         ('bank_denominator', {'coe_pct':'0.5', 'terminal_g_pct':'0.25'})]:
        try:
            scenarios, _, missing = compute_bank_holding_period_scenarios(b, p, **kwargs)
            outputs.append({'id': name, 'inputs': kwargs, 'scenarios': [x.model_dump() for x in scenarios], 'missing': missing})
        except Exception as exc:
            outputs.append({'id': name, 'inputs': kwargs, 'error': type(exc).__name__, 'message': str(exc)})
    for growth in ('5', '10', None):
        f = b.model_copy(update={'valuation_model':'corp_fcf_total_return_v1',
                                 'fcf_per_share_ttm_usd':'5', 'revenue_yoy_pct':growth})
        try:
            scenarios, _, missing = compute_corp_holding_period_scenarios(f, p)
            outputs.append({'id': 'corporate_growth_'+str(growth), 'growth':growth,
                            'scenarios':[x.model_dump() for x in scenarios], 'missing':missing})
        except Exception as exc:
            outputs.append({'id':'corporate_growth_'+str(growth), 'error':type(exc).__name__, 'message':str(exc)})
    return outputs


def run():
    rows = []
    for name, snapshot, expected, answerable in cases():
        old = baseline(snapshot)
        new, reasons = candidate(snapshot)
        rows.append(dict(id=name, snapshot=asdict(snapshot), expected=expected, answerable=answerable,
                         offline_baseline=old, candidate=new, reasons=reasons,
                         current_code_production='needs_verification', passed=new == expected))
    def stats(key):
        positive = [r for r in rows if r['answerable']]
        negative = [r for r in rows if not r['answerable']]
        weak = next(r for r in rows if r['id'] == 'historical_weak_group')
        return {'answerable_issued': sum(r[key] != 'needs_verification' for r in positive),
                'answerable_total': len(positive),
                'answerable_refused': sum(r[key] == 'needs_verification' for r in positive),
                'unanswerable_issued': sum(r[key] != 'needs_verification' for r in negative),
                'unanswerable_total': len(negative),
                'weak_group_false_prefer': int(weak[key] == 'prefer'),
                'matches_predefined_expected': sum(r[key] == r['expected'] for r in rows),
                'total': len(rows)}
    return {'protocol': 'synthetic-development-v1', 'scope': 'offline, fixed synthetic development controls; not independent validation',
            'tools': {'network': False, 'model_calls': 0, 'market_data': False},
            'baseline_scope': 'classify_tier; current source assigns needs_verification, deployment not verified here',
            'parameters': '4 and 2 percentage points are synthetic boundary inputs, not financial thresholds',
            'limitations': ['Evidence flags are stipulated, not independently verified.', 'No unseen-company or investment-outcome validation.',
                            'The candidate remains offline; no industry or tier is approved for use.',
                            'Scenario stress and expected labels are synthetic, not calibrated probabilities.',
                            'The two baselines do not inspect the same information; current production behavior is source inspection only.'],
            'metrics': {k: stats(k) for k in ('offline_baseline','candidate','current_code_production')}, 'cases': rows,
            'historical_formula_controls': historical_formula_controls()}


if __name__ == '__main__':
    result = run()
    destination = Path(__file__).resolve().parents[3] / 'docs/product/financial-research-quality-evidence/judgment-methods-v1/method-result.json'
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(result, indent=2, ensure_ascii=False, default=str) + '\n')
    print(json.dumps(result['metrics'], indent=2))
    if not all(r['passed'] for r in result['cases']):
        sys.exit(1)
