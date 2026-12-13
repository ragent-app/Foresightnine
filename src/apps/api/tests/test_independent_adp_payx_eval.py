"""Offline guards for the independent evaluation; no real source or quote data."""
import json
import sys
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from eval_independent_adp_payx import metric_comparison, sanitize_snapshot, validate_filing
from recalculate_continuous_timeline import select


def test_filing_cutoff_rejects_same_day_future_acceptance_and_future_period():
    cutoff = datetime(2026, 12, 11, 21, 30, tzinfo=timezone.utc)
    good = dict(filed_at=date(2026, 12, 10), accepted_at=datetime(2026, 12, 10, 12, tzinfo=timezone.utc),
                period_of_report=date(2026, 9, 30))
    validate_filing(SimpleNamespace(**good), cutoff)
    for change in ({'filed_at': date(2026, 12, 11)},
                   {'accepted_at': datetime(2026, 12, 12, tzinfo=timezone.utc)},
                   {'period_of_report': date(2026, 12, 12)}, {'accepted_at': None}):
        with pytest.raises(ValueError):
            validate_filing(SimpleNamespace(**(good | change)), cutoff)


def test_distinct_revenue_tags_stay_distinct_and_respect_cutoff():
    def item(value, filed='2026-02-01'):
        return {'start': '2025-01-01', 'end': '2025-12-31', 'filed': filed,
                'val': value, 'accn': 'fixture', 'form': '10-K'}
    doc = {'facts': {'us-gaap': {
        'Revenues': {'units': {'USD': [item(110), item(999, '2027-01-01')]}},
        'RevenueFromContractWithCustomerExcludingAssessedTax': {'units': {'USD': [item(100)]}},
    }}}
    args = (doc, 'revenue', date(2025, 12, 31), date(2026, 12, 11))
    assert select(*args)[0::2] == (Decimal(110), 'Revenues')
    assert select(*args, tag_only='RevenueFromContractWithCustomerExcludingAssessedTax')[0] == Decimal(100)


def test_independent_mismatch_and_missing_value_are_not_passes():
    assert metric_comparison('5.01', Decimal('5.00'), {'fixture'})['matches'] is False
    assert metric_comparison(None, None, set())['matches'] is None
    assert metric_comparison('5.00', Decimal('5.004'), {'fixture'})['matches'] is True


def test_sanitized_snapshot_excludes_private_price_and_derived_values():
    marker = '987654321.123456789'
    snapshot = {'exportable': False, 'comparison_status': 'complete', 'ranking_scope': 'complete',
                'ranking_order': ['ADP', 'PAYX'], 'reference_price': marker,
                'candidates': [{'price_usd': marker, 'scenarios': [{'total_return_pct': marker}]}],
                'flip_conditions': [{'price_usd': marker}]}
    row = {'scenarios': 3, 'independent_scenarios': 3, 'matches': False,
           'tier': 'needs_verification', 'missing_inputs': [], 'counter_evidence_count': 0,
           'verification_reasons': ['independent_method_validation_missing'], 'raw_return': marker}
    result = sanitize_snapshot(snapshot, {'ADP': row}, False)
    assert marker not in json.dumps(result)
    assert result['scenario_audit']['ADP']['matches'] is False
    assert result['ranking_matches_independent'] is False
    row['verification_reasons'].append('price=' + marker)
    with pytest.raises(ValueError):
        sanitize_snapshot(snapshot, {'ADP': row}, False)


def test_retrospective_growth_only_scores_eligible_fcf_and_includes_bounds():
    from check_adp_payx_growth import compare, summarize

    start = dict(fcf_per_share_usd=Decimal("10"), revenue_yoy_pct=Decimal("60"), fcf_tags=["same"])
    outcome = dict(start, fcf_per_share_usd=Decimal("11.40"))
    low = compare(start, outcome)
    assert (low["base"], low["downside"], low["upside"]) == (Decimal("12"), Decimal("11.40"), Decimal("12.40"))
    assert low["outcome"] == "within" and low["vs_flat"] == "smaller"
    miss = compare(start, dict(outcome, fcf_tags=["different"]))
    tie = compare(start, dict(outcome, fcf_per_share_usd=Decimal("11")))
    assert tie["vs_flat"] == "equal" and tie["outcome"] == "below"
    assert compare(dict(start, fcf_per_share_usd=Decimal("0")), outcome)["missing"] == "nonpositive_base"
    assert compare(dict(start, revenue_yoy_pct=None), outcome)["missing"] == "incomplete_input_or_outcome"
    assert summarize([miss])["mae_usd_per_share"] is None
    summary = summarize([low, miss, tie])
    assert summary["missing"] == 1 and summary["mae_usd_per_share"] == Decimal("0.80")
