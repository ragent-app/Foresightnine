"""Attribution covers the full comparable interval and refuses method changes."""
from app.research_continuous import (apply_continuous_update, build_initial_continuous_snapshot,
    build_pinned_snapshot_context, render_continuous_snapshot_markdown)
from tests.test_continuous_ranking import item


def corp(symbol, fcf):
    bundle, price = item(symbol, 100)
    return bundle.model_copy(update={'valuation_model': 'corp_fcf_total_return_v1', 'sector_plugin': None,
        'tbvps_reported_usd': None, 'rotce_pct': None, 'fcf_per_share_ttm_usd': fcf,
        'eps_ttm_usd': '10', 'revenue_yoy_pct': '0', 'dividends_per_share_annual_usd': '0'}), price


def test_cumulative_explains_earlier_operating_change_when_last_update_only_fills_price():
    a, ap = corp('A', '8')
    b, bp = corp('B', '6')
    base = build_initial_continuous_snapshot(topic_id='t', account_id='a', question='Compare',
        as_of='2025-11-01', candidates=[(a, ap), (b, bp)])
    missing = bp.model_copy(update={'price_usd': None, 'status': 'missing_close'})
    mid, _ = apply_continuous_update(base, as_of=base.as_of, trigger_kind='filing_update',
        updated_bundles={'A': a.model_copy(update={'fcf_per_share_ttm_usd': '4'})}, updated_prices={'B': missing})
    final, _ = apply_continuous_update(mid, as_of=base.as_of, trigger_kind='price_update',
        updated_prices={'B': bp}, comparison_baseline=base)
    diff = final.update_diff
    assert diff.ranking_changed and diff.primary_driver_symbol == 'A'
    a_effect = next(d for d in diff.cumulative_decompositions if d.symbol == 'A')
    assert a_effect.fundamental_effect_pp == '-48.00' and a_effect.price_effect_pp == '0.00'
    assert next(d for d in diff.dual_price_decompositions if d.symbol == 'A').fundamental_effect_pp == '0.00'
    context = build_pinned_snapshot_context(final)
    assert context['update_diff']['primary_driver_symbol'] == 'A'
    report = render_continuous_snapshot_markdown(final, baseline=base)
    assert '本轮累计归因' in report and '-48.00' in report and 'Verification gaps' in report


def test_changed_valuation_basis_or_unknown_growth_are_not_operating_effects():
    a, ap = corp('A', '-0.01')
    b, bp = corp('B', '6')
    base = build_initial_continuous_snapshot(topic_id='t', account_id='a', question='Compare',
        as_of='2025-11-01', candidates=[(a, ap), (b, bp)])
    changed, _ = apply_continuous_update(base, as_of=base.as_of, trigger_kind='filing_update',
        updated_bundles={'A': a.model_copy(update={'fcf_per_share_ttm_usd': '0.01'})})
    row = next(d for d in changed.update_diff.cumulative_decompositions if d.symbol == 'A')
    assert row.unresolved_reason == 'valuation_method_changed' and row.fundamental_effect_pp is None
    assert not changed.update_diff.ranking_changed
    assert 'valuation_method_changed' in render_continuous_snapshot_markdown(changed)
    unknown = a.model_copy(update={'revenue_yoy_pct': None})
    initial = build_initial_continuous_snapshot(topic_id='t', account_id='a', question='Compare',
        as_of='2025-11-01', candidates=[(unknown, ap), (b, bp)])
    known, _ = apply_continuous_update(initial, as_of=initial.as_of, trigger_kind='filing_update', updated_bundles={'A': a})
    assert next(d for d in known.update_diff.cumulative_decompositions if d.symbol == 'A').unresolved_reason == 'assumption_replaced_by_evidence'
    candidate = initial.candidates[0]
    assert candidate.recommendation_tier == 'needs_verification'
    assert 'independent_method_validation_missing' in candidate.verification_reasons


def test_unknown_industry_never_gets_bank_dividend_requirements():
    a, ap = corp('A', '8')
    unknown = a.model_copy(update={'valuation_model': 'unknown', 'cet1_buffer_bps': '250'})
    snapshot = build_initial_continuous_snapshot(topic_id='t', account_id='a', question='A 股息安全吗',
        as_of='2025-11-01', candidates=[(unknown, ap)])
    candidate = snapshot.candidates[0]
    text = ' '.join(candidate.decisive_reasons + candidate.missing_inputs)
    assert '行业与适用' in text and '资本缓冲' not in text and '银行分派' not in text
    valuation = build_initial_continuous_snapshot(topic_id='t', account_id='a', question='Compare A',
        as_of='2025-11-01', candidates=[(unknown, ap)])
    assert not valuation.candidates[0].scenarios
    assert 'valuation_method_and_industry' in valuation.candidates[0].missing_inputs
