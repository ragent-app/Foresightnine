from decimal import Decimal, ROUND_HALF_UP

from app.research_continuous import (
    CompanyFactBundleRef, ReferencePriceAnchor, _raw_attribution_return,
    _attribution_unresolved,
    apply_continuous_update, build_initial_continuous_snapshot, compute_bank_holding_period_scenarios,
    compute_corp_holding_period_scenarios, render_continuous_snapshot_markdown,
)


def bank(symbol='A', **fields):
    data = dict(entity_id=symbol, cik='1', symbol=symbol, company_name=symbol,
                accession='a', form_type='10-Q', period_end_date='2025-09-30', period_label='Q3',
                disclosed_at='2025-10-01', obtained_at='2025-10-01', content_sha256='12345678',
                sector_plugin='v4a_us_major_banks', tbvps_reported_usd='100', rotce_pct='15',
                dividends_per_share_annual_usd='0')
    data.update(fields)
    return CompanyFactBundleRef(**data)


def price(symbol='A'):
    return ReferencePriceAnchor(symbol=symbol, price_usd='100', price_date='2025-10-31', status='current_close')


def test_bank_zero_parameters_and_each_scenario_domain():
    scenarios, _, gaps = compute_bank_holding_period_scenarios(bank(), price(), terminal_g_pct='0')
    assert not gaps and scenarios[0].terminal_g_pct == '0.00'
    assert compute_bank_holding_period_scenarios(bank(), price(), coe_pct='0')[2]
    assert compute_bank_holding_period_scenarios(bank(), price(), coe_pct='0.5', terminal_g_pct='0.25')[2]
    assert not compute_bank_holding_period_scenarios(bank(), price(), coe_pct='1.4', terminal_g_pct='0.8')[2]
    assert compute_bank_holding_period_scenarios(bank(rotce_pct='-5'), price())[2]
    assert compute_bank_holding_period_scenarios(bank(rotce_pct='3', dividends_per_share_annual_usd='1'), price())[2]


def test_center_sensitivity_matches_published_base_and_attribution():
    for bundle, compute in [(bank(tbvps_reported_usd='100.123', rotce_pct='15.12'), compute_bank_holding_period_scenarios),
                            (bank(valuation_model='corp_fcf_total_return_v1', sector_plugin=None,
                                  fcf_per_share_ttm_usd='5.123', revenue_yoy_pct='6.37'), compute_corp_holding_period_scenarios)]:
        scenarios, grid, gaps = compute(bundle, price())
        assert not gaps
        assert scenarios[0].formula_version.endswith('_v2')
        assert grid[4].total_return_pct == scenarios[0].total_return_pct
        raw = _raw_attribution_return(bundle, price(), 12)
        assert raw is not None and raw != Decimal(scenarios[0].total_return_pct)
        assert raw.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP) == Decimal(scenarios[0].total_return_pct)


def test_invalid_bank_cannot_rank_or_create_price_flip():
    snapshot = build_initial_continuous_snapshot(topic_id='t', account_id='a', question='compare', as_of='2025-11-01',
        candidates=[(bank(), price()), (bank('B', rotce_pct='-5'), price('B'))])
    assert snapshot.ranking_scope == 'unavailable'
    assert not [f for f in snapshot.flip_conditions if f.kind == 'price_threshold']
    invalid = next(c for c in snapshot.candidates if c.symbol == 'B')
    assert not invalid.scenarios and invalid.fact_bundle.rotce_pct == '-5'


def test_price_flip_uses_unrounded_proceeds_and_published_rank():
    a = bank(tbvps_reported_usd='100.123', rotce_pct='15.12')
    b = bank('B', tbvps_reported_usd='100.123', rotce_pct='15.12')
    quote_b = price('B').model_copy(update={'price_usd': '110'})
    snapshot = build_initial_continuous_snapshot(topic_id='t', account_id='a', question='compare', as_of='2025-11-01',
                                                 candidates=[(a, price()), (b, quote_b)])
    flip = next(f for f in snapshot.flip_conditions if f.target_symbol == 'A' and f.kind == 'price_threshold')
    threshold = Decimal(flip.threshold_value)
    peer = Decimal(next(c for c in snapshot.candidates if c.symbol == 'B').scenarios[0].total_return_pct)
    def result_at(value):
        quote = price().model_copy(update={'price_usd': str(value)})
        scenarios, _, gaps = compute_bank_holding_period_scenarios(a, quote)
        assert not gaps
        return Decimal(scenarios[0].total_return_pct)
    assert result_at(threshold) < peer <= result_at(threshold - Decimal('0.01'))


def test_multiple_sec_accessions_are_reported_as_factual_sources_not_forecast_validation():
    bundle = bank(valuation_model='corp_fcf_total_return_v1', sector_plugin=None, fcf_per_share_ttm_usd='5',
                  revenue_yoy_pct='6', metric_provenance={'revenue_yoy_pct': {'source': 'sec_companyfacts',
                  'accessions': 'fy,ytd,prior', 'formula': 'TTM revenue growth'}})
    snapshot = build_initial_continuous_snapshot(topic_id='t', account_id='a', question='value', as_of='2025-11-01',
                                                 candidates=[(bundle, price())])
    assert snapshot.candidates[0].assumption_provenance['revenue_growth'] == 'unverified_projection_from_historical_revenue'
    assert 'SEC accessions: fy,ytd,prior' in render_continuous_snapshot_markdown(snapshot)


def test_invalid_intermediate_attribution_is_explicit(monkeypatch):
    import app.research_continuous as continuous
    first = bank(valuation_model='corp_fcf_total_return_v1', sector_plugin=None,
                 fcf_per_share_ttm_usd='5', revenue_yoy_pct='6')
    snapshot = build_initial_continuous_snapshot(topic_id='t', account_id='a', question='value', as_of='2025-11-01',
                                                 candidates=[(first, price())])
    replacement = first.model_copy(update={'fcf_per_share_ttm_usd': '6', 'revenue_yoy_pct': '8'})
    real_compute = continuous._raw_attribution_return
    def fail_intermediate(bundle, anchor, horizon):
        if bundle.fcf_per_share_ttm_usd == '6' and bundle.revenue_yoy_pct == '6':
            return None
        return real_compute(bundle, anchor, horizon)
    monkeypatch.setattr(continuous, '_raw_attribution_return', fail_intermediate)
    updated, _ = apply_continuous_update(snapshot, as_of='2025-11-02', trigger_kind='filing_update',
                                          updated_bundles={'A': replacement})
    row = updated.update_diff.dual_price_decompositions[0]
    assert row.unresolved_reason == 'inputs_not_recomputable'
    assert row.fundamental_effect_pp is None and row.price_effect_pp is None


def test_formula_version_change_does_not_claim_comparable_attribution():
    snapshot = build_initial_continuous_snapshot(topic_id='t', account_id='a', question='value', as_of='2025-11-01',
                                                 candidates=[(bank(), price())])
    current = snapshot.candidates[0]
    old_scenarios = [s.model_copy(update={'formula_version': 'bank_total_return_v1'}) for s in current.scenarios]
    old = current.model_copy(update={'scenarios': old_scenarios})
    assert _attribution_unresolved(old, current) == 'valuation_method_changed'
