"""3C protocol checks only. No holdout scores or market data."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.research_valuation_study import ComparisonDesign, StudyVariant, freeze_control
from tests.test_continuous_attribution_evidence import corp
from tests.test_continuous_ranking import item


CUTOFF = datetime(2025, 11, 1, 12, tzinfo=timezone.utc)


def issuer(name="A", bank=False):
    b, q = item(name, 100) if bank else corp(name, "5.6789")
    return (b.model_copy(update={"source_ids": ["sec:1:test"], "revenue_yoy_pct": "7.126"}),
            q.model_copy(update={"source_ref": "fixture:close", "exportable": False}))


def test_single_variable_uses_production_before_rounding():
    b, q = issuer()
    a = freeze_control(b, q, cutoff=CUTOFF, version="v1")
    assert not a.exportable
    assert a.exit_multiple == Decimal("16.2756")
    assert a.metric != a.metric.quantize(Decimal("0.01"))
    for arm in ("forecast", "multiple"):
        variant = StudyVariant(control_sha256=a.fingerprint(), method_id="fixed-test", arm=arm,
                               value="8", evidence=["fixture"], evidence_available_at=CUTOFF, provenance="illustration")
        held = a.exit_multiple if arm == "forecast" else a.metric
        assert variant.evaluate(a) == 8 * held - 100
        with pytest.raises(ValueError, match="another control"):
            variant.evaluate(freeze_control(b, q, cutoff=CUTOFF, version="v2"))
        with pytest.raises(ValueError, match="future evidence"):
            variant.model_copy(update={"evidence_available_at": CUTOFF + timedelta(seconds=1)}).evaluate(a)
    fallback = b.model_copy(update={"fcf_per_share_ttm_usd": "-1", "revenue_yoy_pct": None})
    eps = freeze_control(fallback, q, cutoff=CUTOFF, version="v1")
    assert eps.basis == "eps_ttm" and "illustrative_default_growth" in eps.assumptions


def test_cross_industry_design_requires_complete_common_basis():
    a = freeze_control(*issuer(), cutoff=CUTOFF, version="v1")
    b = freeze_control(*issuer("B", bank=True), cutoff=CUTOFF, version="v1")
    assert b.basis == "tbvps" and "distribution_capacity_not_established" in b.assumptions
    record = dict(controls=(a, b), candidate_ids=("A", "B"), primary_alternative="B",
                  cash_return_pct="1.5", cash_basis_ref="fixture:cash", cash_available_at=CUTOFF,
                  fee_basis="gross_before_fees", joint_shocks=("financing_cost_increase",))
    design = ComparisonDesign(**record)
    assert ComparisonDesign.model_validate_json(design.model_dump_json()) == design
    for bad in (dict(candidate_ids=("A","B","C")), dict(controls=(a, a)),
                dict(controls=(a, b.model_copy(update={"mode": "reconstructed"}))),
                dict(cash_available_at=CUTOFF + timedelta(hours=1)), dict(joint_shocks=())):
        with pytest.raises(ValueError):
            ComparisonDesign(**{**record, **bad})


def test_control_prevents_cross_issuer_after_cutoff_and_simulation():
    b, q = issuer()
    for override in ({"is_simulated": True}, {"provider": "manual_input"}, {"price_date": "2025-10-30"},
                     {"symbol": "OTHER"}, {"published_at": "2025-11-01T12:00:01Z"}):
        with pytest.raises(ValueError):
            freeze_control(b, q.model_copy(update=override), cutoff=CUTOFF, version="v")
    for override in ({"revised_at": "2025-11-02"}, {"valuation_model": "unknown"},
                     {"dividends_per_share_annual_usd": None}, {"source_ids": []}):
        with pytest.raises(ValueError):
            freeze_control(b.model_copy(update=override), q, cutoff=CUTOFF, version="v")
    rebuilt = b.model_copy(update={"obtained_at": "2026-12-13"})
    assert freeze_control(rebuilt, q, cutoff=CUTOFF, version="v").mode == "reconstructed"


def test_annual_forecast_cannot_consume_a_target_or_cross_industry_method():
    from app.research_valuation_study import AnnualForecastDesign
    task = dict(opportunity_id="redacted", evidence_hash="a"*64, origin_filing="annual",
                origin_end="2024-12-31", cutoff=CUTOFF, mode="reconstructed",
                family="corporate_cash_v1", metric="fcf_per_share", unit="USD/share",
                route="working_capital", reference_periods=["2023-12-31", "2024-12-31"])
    assert AnnualForecastDesign(**task).target == "next_original_10k"
    for bad in (dict(actual=12), dict(family="bank_capital_v1"), dict(route="peer_median"),
                dict(reference_periods=["2025-12-31"]), dict(unit="bps")):
        with pytest.raises(ValueError):
            AnnualForecastDesign(**{**task, **bad})
