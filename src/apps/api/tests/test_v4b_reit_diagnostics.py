from app.research_reit_diagnostics import evaluate_reit_diagnostics, evaluate_reit_valuation
from app.research_methods import get_industry_pack


def row(metric, value, **kw):
    result = dict(metric_id=metric, value=value, unit='USD', period_start='2025-01-01', period_end='2025-12-31', published_at='2026-02-01', accession='a', basis='reported', scope='common', source_ref='doc#row')
    result.update(kw)
    return result


def price(**kw):
    return dict(value='100', exchange='NYSE', unit='USD_per_share', period_end='2026-02-02', published_at='2026-02-02', source_ref='price', share_class='common', share_basis='diluted', split_basis='test-common-units-2025', **kw)


def test_annual_multiples_require_share_basis_and_distinguish_ffo_affo():
    common = dict(unit='USD_per_share', share_class='common', share_basis='diluted', split_basis='test-common-units-2025')
    rows = [row('ffo_per_share', '4.25', basis='ffo', **common), row('affo_per_share', '4.28', basis='affo', **common), row('ffo_per_share', '1', basis='ffo', period_start='2025-10-01', **common)]
    result = evaluate_reit_valuation(rows, as_of='2026-02-02', price=price())['multiples']
    assert result['ffo_per_share']['value'].startswith('23.529')
    assert result['affo_per_share']['value'].startswith('23.364')
    rows[0]['share_basis'] = 'basic'
    assert evaluate_reit_valuation(rows, as_of='2026-02-02', price=price())['multiples']['ffo_per_share']['value'] is None


def test_zero_conflicts_and_future_revision():
    common = dict(unit='USD_per_share', basis='ffo', share_class='common', share_basis='diluted', split_basis='test-common-units-2025')
    rows = [row('ffo_per_share', '0', **common), row('ffo_per_share', '5', published_at='2026-03-01', **common)]
    result = evaluate_reit_valuation(rows, as_of='2026-02-02', price=price())
    assert result['multiples']['ffo_per_share']['reason'] == 'denominator must be positive'
    assert result['rejected'][0]['reason'] == 'not available at cutoff'
    assert evaluate_reit_diagnostics(rows, as_of='2026-02-02')['reported'][0]['value'] == '0'
    rows[1]['published_at'] = '2026-02-01'
    assert evaluate_reit_valuation(rows, as_of='2026-02-02', price=price())['multiples']['ffo_per_share']['reason'] == 'conflicting evidence'


def test_same_store_cohort_and_positive_base():
    common = dict(cohort='pool1', definition='cash', basis='cash')
    prior = row('same_store_noi', '100', period_start='2024-01-01', period_end='2024-12-31', **common)
    current = row('same_store_noi', '110', **common)
    def value():
        return evaluate_reit_diagnostics([prior, current], as_of='2026-02-02')['derived']['same_store_noi_growth'][0]['value']
    assert value() == '10.0'
    prior['cohort'] = 'other'
    assert value() is None
    prior.update(cohort='pool1', value='0')
    assert value() is None


def test_scenarios_and_unhedged_debt():
    debt = row('net_floating_debt', '1000000', unhedged=True)
    scenarios = [dict(type='rate_shock', rate_change_percent='1', source_ref='assumption'), dict(type='nav', stable_noi='100', cap_rate_percent='5', net_debt='1000', other_equity_adjustments='0', shares='100', share_class='common', share_basis='diluted', split_basis='as_traded', component_sources={k:'source' for k in ('stable_noi','cap_rate_percent','net_debt','other_equity_adjustments','shares')}, source_ref='assumption')]
    result = evaluate_reit_valuation([debt], as_of='2026-02-02', price=price(), scenarios=scenarios)['scenarios']
    assert [r['value'] for r in result] == ['10000', '10']
    debt['unhedged'] = False
    del scenarios[1]['shares']
    result = evaluate_reit_valuation([debt], as_of='2026-02-02', price=price(), scenarios=scenarios)['scenarios']
    assert all(r['value'] is None for r in result)


def test_pack_uses_registered_tools():
    pack = get_industry_pack('kpi_us_reits')
    assert pack.id == 'kpi_us_reits'


def test_missing_price_new_period_and_equal_decimal_revisions():
    common = dict(unit='USD_per_share', basis='ffo', share_class='common', share_basis='diluted', split_basis='test-common-units-2025')
    annual = row('ffo_per_share', '4.0', **common)
    equal = row('ffo_per_share', '4.00', source_ref='other', **common)
    assert evaluate_reit_valuation([annual], as_of='2026-02-02')['multiples']['ffo_per_share']['value'] is None
    assert evaluate_reit_valuation([annual, equal], as_of='2026-02-02', price=price())['multiples']['ffo_per_share']['value'] == '25'
    quarter = row('ffo_per_share', '1.1', period_start='2026-01-01', period_end='2026-03-31', published_at='2026-04-01', **common)
    updated_price = {**price(), 'period_end':'2026-04-02', 'published_at':'2026-04-02'}
    assert evaluate_reit_valuation([annual, quarter], as_of='2026-04-02', price=updated_price)['multiples']['ffo_per_share']['value'] is None


def test_complete_bridge_excludes_reported_subtotal_and_debt_incomplete():
    meta = dict(bridge_id='b', bridge_role='component', bridge_complete=True, adjustment_sign='signed', bridge_definition='common reconciliation', bridge_components=['net_income', 'property_depreciation', 'property_sale_gain'])
    components = [row('net_income', '100', **meta), row('property_depreciation', '30', **meta), row('property_sale_gain', '-10', **meta)]
    subtotal = row('ffo', '120', **{**meta, 'bridge_role':'subtotal'})
    debt = [row('debt_maturity', '100', maturity_years='1', maturity_bucket='one', debt_schedule_complete=True), row('debt_maturity', '50', maturity_bucket='thereafter', debt_schedule_complete=True)]
    result = evaluate_reit_diagnostics(components + [subtotal] + debt, as_of='2026-02-02')['derived']
    assert result['ffo_reconciliation'][0]['value'] == '120'
    assert result['weighted_debt_maturity']['value'] is None
    components.pop()
    assert evaluate_reit_diagnostics(components, as_of='2026-02-02')['derived']['ffo_reconciliation'][0]['value'] is None


def test_revised_same_store_uses_latest_once():
    prior = row('same_store_noi', '100', period_start='2024-01-01', period_end='2024-12-31', cohort='pool', definition='cash')
    current = row('same_store_noi', '110', cohort='pool', definition='cash')
    revision = row('same_store_noi', '120', cohort='pool', definition='cash', published_at='2026-02-02', accession='b')
    growth = evaluate_reit_diagnostics([prior, current, revision], as_of='2026-02-02')['derived']['same_store_noi_growth']
    assert len(growth) == 1 and growth[0]['value'] == '20.0'
