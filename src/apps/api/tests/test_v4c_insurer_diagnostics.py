from app.research_insurer_diagnostics import evaluate_insurer_diagnostics, evaluate_insurer_valuation
from app.research_methods import get_industry_pack, render_industry_pack_for_prompt, MAX_INDUSTRY_PACK_CHARS


def fact(value, start='2025-01-01', end='2025-12-31', unit='iso4217:USD'):
    return {'value': value, 'period_start': start, 'period_end': end, 'unit': unit, 'entity': '123', 'dimensions': [], 'filed_at': '2026-02-01', 'source_url': 'example', 'concept': 'test'}


def snapshot():
    return {'metadata': {'cik': '123', 'reportDate': '2025-12-31'}, 'metrics': {'net_premiums_earned': fact('100'), 'loss_and_lae': fact('60'), 'underwriting_expenses': fact('30'), 'investment_income': fact('0'), 'total_revenue': fact('120'), 'net_income_common': fact('15'), 'common_equity': fact('110', None)}, 'history': {'common_equity': [fact('90', None, '2024-12-31')]}, 'segment_facts': {}, 'data_gaps': []}


def test_pc_roe_period_and_unsupported_proxy():
    data = snapshot()
    data['metrics']['loss_and_lae'].update(basis='gaap', full_loss_and_lae=True, no_additional_components=True)
    data['metrics']['underwriting_expenses'].update(basis='gaap', full_underwriting_expenses=True, no_additional_components=True)
    result = evaluate_insurer_diagnostics(data, as_of='2026-02-10', insurer_type='property_casualty')
    assert result['metrics']['combined_ratio_pct']['value'] == '90'
    assert result['metrics']['investment_income_to_revenue_pct']['value'] == '0'
    assert result['metrics']['realized_roe_pct']['value'] == '15'
    data['metrics']['underwriting_expenses']['period_start'] = '2025-10-01'
    data['metrics']['net_income_common']['period_start'] = '2025-10-01'
    result = evaluate_insurer_diagnostics(data, as_of='2026-02-10', insurer_type='pc')
    assert result['metrics']['combined_ratio_pct']['value'] is None
    assert result['metrics']['realized_roe_pct']['value'] is None
    data['metrics'].pop('loss_and_lae')
    data['metrics']['insurance_claims_and_benefits'] = fact('60')
    assert evaluate_insurer_diagnostics(data, as_of='2026-02-10', insurer_type='pc')['metrics']['combined_ratio_pct']['value'] is None


def test_reported_ratios_require_scope_and_retain_residual():
    base = {'table_id': 't1', 'unit': 'percent', 'scope': 'consolidated', 'basis': 'reported_gaap', 'entity': '123', 'period_start': None, 'period_kind': 'annual', 'period_end': '2025-12-31', 'filed_at': '2026-02-01'}
    ratios = {k: dict(base, value=v, source_id=f't1:row:{i}') for i, (k, v) in enumerate([('loss_and_lae_ratio_pct', '65.9'), ('expense_ratio_pct', '21.5'), ('combined_ratio_pct', '87.5')])}
    result = evaluate_insurer_diagnostics(snapshot(), as_of='2026-02-10', insurer_type='pc', reported_ratios=ratios)['reported_underwriting_ratios']
    assert result['reported_minus_components_pp'] == '0.1'
    assert result['recalculated_combined_pct'] is None
    ratios['no_additional_components'] = True
    assert evaluate_insurer_diagnostics(snapshot(), as_of='2026-02-10', insurer_type='pc', reported_ratios=ratios)['reported_underwriting_ratios']['recalculated_combined_pct'] == '87.4'
    ratios['expense_ratio_pct']['table_id'] = 't2'
    assert evaluate_insurer_diagnostics(snapshot(), as_of='2026-02-10', insurer_type='pc', reported_ratios=ratios)['reported_underwriting_ratios']['status'] == 'unavailable'


def test_valuation_and_pack():
    kw = dict(as_of='2026-02-10', market_cap='220', market_cap_source='synthetic:common_market_cap', normalized_roe_basis='test scenario', market_cap_currency='USD', market_cap_as_of='2026-02-09', normalized_roe_pct='18', coe_pct='10', terminal_g_pct='3')
    result = evaluate_insurer_valuation(snapshot(), **kw)
    assert (result['p_to_b'], result['implied_roe_pct'], result['roe_spread_pp']) == ('2', '17', '1')
    assert evaluate_insurer_valuation(snapshot(), **dict(kw, market_cap_currency='EUR'))['status'] == 'unavailable'
    assert evaluate_insurer_valuation(snapshot(), **dict(kw, coe_pct='3'))['implied_roe_pct'] is None
    pack = get_industry_pack('kpi_us_insurers')
    assert pack is not None
    assert len(render_industry_pack_for_prompt(pack, available_capabilities={})) <= MAX_INDUSTRY_PACK_CHARS


def test_as_of_rejects_intraday_and_invalid_dates():
    from datetime import datetime
    import pytest
    for bad in ('2026-02-10T01:00:00Z', '2026-2-10', datetime(2026, 2, 10)):
        with pytest.raises(ValueError, match='invalid as_of'):
            evaluate_insurer_diagnostics(snapshot(), as_of=bad, insurer_type='pc')
        with pytest.raises(ValueError, match='invalid as_of'):
            evaluate_insurer_valuation(snapshot(), as_of=bad, market_cap='220', market_cap_currency='USD', market_cap_as_of='2026-02-09', normalized_roe_pct='18', coe_pct='10', terminal_g_pct='3')
    assert evaluate_insurer_valuation(snapshot(), as_of='2026-02-10', market_cap='220', market_cap_currency='USD', market_cap_as_of='2026-02-09T20:00:00Z', normalized_roe_pct='18', coe_pct='10', terminal_g_pct='3')['status'] == 'unavailable'


def test_multiline_segments_require_explicit_classification_and_compatible_context():
    data = snapshot()
    dim = [{'axis': 'ex:SegmentAxis', 'member': 'ex:LifeMember', 'kind': 'explicitmember'}]
    premium, benefit = fact('100'), fact('70')
    premium['dimensions'], benefit['dimensions'] = dim, dim
    data['segment_facts'] = {'net_premiums_earned': [premium], 'insurance_claims_and_benefits': [benefit]}
    assert evaluate_insurer_diagnostics(data, as_of='2026-02-10', insurer_type='multiline')['segment_diagnostics'] == {}
    result = evaluate_insurer_diagnostics(data, as_of='2026-02-10', insurer_type='multiline', segment_types={'ex:SegmentAxis=ex:LifeMember': 'life'})
    assert result['segment_diagnostics']['ex:SegmentAxis=ex:LifeMember']['benefits_to_earned_premiums_pct']['value'] == '70'
    benefit['unit'] = 'iso4217:EUR'
    result = evaluate_insurer_diagnostics(data, as_of='2026-02-10', insurer_type='multiline', segment_types={'ex:SegmentAxis=ex:LifeMember': 'life'})
    assert result['segment_diagnostics']['ex:SegmentAxis=ex:LifeMember']['benefits_to_earned_premiums_pct']['reason'] == 'currency_or_unit_mismatch'


def test_conflict_future_and_zero_denominator_remain_unavailable():
    data = snapshot()
    data['metrics']['net_premiums_earned']['value'] = '0'
    data['metrics']['investment_income']['filed_at'] = '2026-02-11'
    data['metrics']['common_equity'] = None
    data['data_gaps'] = ['ambiguous:common_equity']
    result = evaluate_insurer_diagnostics(data, as_of='2026-02-10', insurer_type='pc')
    assert result['metrics']['loss_and_lae_ratio_pct']['reason'] == 'nonpositive_denominator'
    assert result['metrics']['investment_income_to_revenue_pct']['reason'].endswith('future_fact')
    assert result['metrics']['realized_roe_pct']['value'] is None
    assert result['data_gaps'] == ['ambiguous:common_equity']


def test_growth_development_and_explicit_combined_basis():
    data = snapshot()
    data['history']['net_premiums_earned'] = [fact('80', '2024-01-01', '2024-12-31')]
    data['metrics']['prior_year_claims_development'] = fact('-4')
    out = evaluate_insurer_diagnostics(data, as_of='2026-02-10', insurer_type='pc')['metrics']
    assert out['net_premiums_earned_yoy_pct']['value'] == '25'
    assert out['prior_year_claims_development']['value'] == '-4'
    assert out['combined_ratio_pct']['value'] is None
    assert out['general_account_investment_yield_pct']['value'] is None
    data['history']['net_premiums_earned'][0]['unit'] = 'iso4217:EUR'
    assert evaluate_insurer_diagnostics(data, as_of='2026-02-10', insurer_type='pc')['metrics']['net_premiums_earned_yoy_pct']['value'] is None
