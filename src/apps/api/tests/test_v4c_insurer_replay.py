"""Golden controls for pinned SEC filings, including mixed-period earnings exhibits."""
import json
from datetime import date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import pytest

from app.fin_data.adapters.sec_insurer_disclosure import extract_insurer_disclosure, qualify_insurer
from app.fin_data.adapters.sec_insurer_supplement import extract_reported_underwriting_ratios

FIXTURES = Path(__file__).parent / "fixtures" / "v4c_insurer"
MANIFEST = json.loads((FIXTURES / "manifest.json").read_text())


def fixture(name):
    raw = (FIXTURES / f"{name}.html").read_bytes()
    entry = MANIFEST[name]
    assert sha256(raw).hexdigest() == entry["fixture_sha256"]
    return raw, entry["source"]


@pytest.mark.parametrize("name", sorted(MANIFEST))
def test_sec_excerpt_integrity(name):
    raw, _ = fixture(name)
    ranges = MANIFEST[name]["source_byte_ranges"]
    assert all(0 <= start < end for start, end in ranges)
    assert all(a[1] <= b[0] for a, b in zip(ranges, ranges[1:]))
    assert len(raw) == sum(end - start + 1 for start, end in ranges)


@pytest.mark.parametrize(("symbol", "subtype", "metric", "amount_millions"), [
    ("TRV", "property_casualty", "pc_loss_reserves", "65737"),
    ("PGR", "property_casualty", "net_premiums_earned", None),
    ("ALL", "property_casualty", "prior_year_claims_development", "-1809"),
    ("PRU", "life", "future_policy_benefits", "266914"),
    ("MET", "multiline", "investment_income", "22559"),
    ("HIG", "multiline", "common_equity", "18645"),
    ("CB", "multiline", "net_premiums_written", "54842"),
    ("AON", "not_applicable", "customer_contract_revenue", "17181"),
    ("AJG", "not_applicable", "customer_contract_revenue", "13942"),
])
def test_frozen_issuer_observation(symbol, subtype, metric, amount_millions):
    raw, meta = fixture(symbol)
    disclosure = extract_insurer_disclosure(raw, meta, meta["filingDate"])
    assert qualify_insurer(meta["sic"], disclosure)["subtype"] == subtype
    fact = disclosure["metrics"][metric]
    if amount_millions is None:
        assert fact is None
        assert any(Decimal(f["value"]) == 81661000000 and f["dimensions"]
                   for f in disclosure["segment_facts"][metric])
    else:
        assert Decimal(fact["value"]) == Decimal(amount_millions) * 1_000_000
        assert fact["accession"] == meta["accessionNumber"]
        assert not fact["dimensions"]


def test_annual_group_table_with_signed_and_adjusted_neighbors():
    raw, meta = fixture("PGR-EX-99.1")
    out = extract_reported_underwriting_ratios(raw, meta, as_of=date.fromisoformat(meta["filingDate"]))
    assert out["data_gaps"] == []
    ratios = out["reported_ratios"]
    assert {k: v["value"] for k, v in ratios.items()} == {
        "loss_and_lae_ratio_pct": "65.9", "expense_ratio_pct": "21.5", "combined_ratio_pct": "87.4"}
    assert all(v["period_end"] == "2025-12-31" and v["basis"] == "reported_gaap"
               and v["accession"] == meta["accessionNumber"] for v in ratios.values())
    assert len({v["source_id"] for v in ratios.values()}) == 3
    assert len({v["table_id"] for v in ratios.values()}) == 1
    early = date.fromisoformat(meta["filingDate"]) - timedelta(days=1)
    assert not extract_reported_underwriting_ratios(raw, meta, as_of=early)["reported_ratios"]


def test_separately_scoped_or_ambiguous_exhibit_has_no_group_ratios():
    segment, meta = fixture("HIG-EX-99.1")
    assert not extract_reported_underwriting_ratios(segment, meta, as_of=date(2026, 3, 3))["reported_ratios"]
    raw, meta = fixture("PGR-EX-99.1")
    for altered in [raw.replace(b"Companywide", b"Business Insurance"),
                    raw.replace(b"GAAP Ratios", b"Underlying Ratios"),
                    raw.replace(b"Full Year", b"Current Month")]:
        assert not extract_reported_underwriting_ratios(altered, meta, as_of=date(2026, 3, 3))["reported_ratios"]


def test_supplement_rejects_intraday_cutoff():
    raw, meta = fixture("PGR-EX-99.1")
    for cutoff in ("2026-01-28T09:00:00Z", datetime(2026, 1, 28, 9)):
        with pytest.raises(ValueError, match="calendar date"):
            extract_reported_underwriting_ratios(raw, meta, as_of=cutoff)


def test_year_end_gaap_ratios_feed_qualified_insurer_analysis():
    from app.research_insurer_diagnostics import evaluate_insurer_diagnostics
    annual, filing = fixture("PGR")
    release, exhibit = fixture("PGR-EX-99.1")
    cutoff = filing["filingDate"]
    disclosure = extract_insurer_disclosure(annual, filing, cutoff)
    qualification = qualify_insurer(filing["sic"], disclosure)
    ratios = extract_reported_underwriting_ratios(release, exhibit, as_of=cutoff)["reported_ratios"]
    analysis = evaluate_insurer_diagnostics(disclosure, as_of=cutoff, insurer_type=qualification["subtype"],
                                            reported_ratios=ratios)
    summary = analysis["reported_underwriting_ratios"]
    assert analysis["metrics"]["combined_ratio_pct"]["status"] == "reported"
    assert summary["reported_combined_pct"] == "87.4"
    assert Decimal(summary["reported_minus_components_pp"]) == 0
    assert summary["recalculated_combined_pct"] is None


def test_multiline_roe_and_future_market_cap():
    from app.research_insurer_diagnostics import evaluate_insurer_diagnostics, evaluate_insurer_valuation
    annual, meta = fixture("HIG")
    cutoff = meta["filingDate"]
    disclosure = extract_insurer_disclosure(annual, meta, cutoff)
    gate = qualify_insurer(meta["sic"], disclosure)
    diagnostics = evaluate_insurer_diagnostics(disclosure, as_of=cutoff, insurer_type=gate["subtype"])
    roe = diagnostics["metrics"]["realized_roe_pct"]
    assert Decimal(roe["value"]).quantize(Decimal("0.01")) == Decimal("21.95")
    assert diagnostics["metrics"]["combined_ratio_pct"]["value"] is None
    scenario = evaluate_insurer_valuation(disclosure, as_of=cutoff, market_cap="37290000000",
        market_cap_currency="USD", market_cap_as_of="2026-02-21", normalized_roe_pct=None,
        coe_pct="10", terminal_g_pct="3")
    assert scenario["p_to_b"] is None


def test_partial_pc_schedule_cannot_establish_group_scope():
    annual, meta = fixture("TRV")
    disclosure = extract_insurer_disclosure(annual, meta, meta["filingDate"])
    assert qualify_insurer(meta["sic"], disclosure)["classification_basis"] == "pc_schedule_matches_consolidated_written_premiums"
    schedule = disclosure["segment_facts"]["pc_written_premiums_schedule"]
    for fact in schedule:
        fact["value"] = "1"
    assert qualify_insurer(meta["sic"], disclosure)["subtype"] == "insurance_unspecified"


def test_unsourced_market_input_and_unattributed_roe_do_not_create_a_valuation():
    from app.research_insurer_diagnostics import evaluate_insurer_valuation
    annual, meta = fixture("HIG")
    disclosure = extract_insurer_disclosure(annual, meta, meta["filingDate"])
    args = dict(as_of=meta["filingDate"], market_cap="37290000000", market_cap_currency="USD",
                market_cap_as_of=meta["filingDate"], normalized_roe_pct="15", coe_pct="10", terminal_g_pct="3")
    assert evaluate_insurer_valuation(disclosure, **args)["reason"] == "missing_common_market_cap_source"
    scenario = evaluate_insurer_valuation(disclosure, **args, market_cap_source="synthetic:test-scenario")
    assert (scenario["p_to_b"], scenario["implied_roe_pct"]) == ("2", "17")
    assert scenario["justified_p_to_b"] is None


def test_call_check_requires_filing_to_be_public_at_time_of_call():
    from dataclasses import replace
    from datetime import timezone
    from app.research_insurer_comparison import match_insurer_call, observation_from_sec_fact
    raw, meta = fixture("PRU")
    fact = extract_insurer_disclosure(raw, meta, meta["filingDate"])["metrics"]["net_premiums_earned"]
    reference = observation_from_sec_fact("net_premiums_earned", fact, insurer_type="life", basis="gaap",
                                         scope="consolidated", measure_basis="net", definition="net_premiums_earned")
    assert reference.published_at == datetime.fromisoformat(meta["acceptanceDateTime"])
    # Constructed claim for a timing control; no actual transcript is being represented.
    opening = datetime.fromisoformat(meta["filingDate"]).replace(tzinfo=timezone.utc)
    claim = replace(reference, published_at=opening, source_ref="synthetic:call-timing",
                    evidence_text="Net earned premiums were $30.797 billion.")
    assert match_insurer_call(claim, [reference], as_of=meta["filingDate"]).status == "unverified"
    later = replace(claim, published_at=reference.published_at + timedelta(seconds=1))
    assert match_insurer_call(later, [reference], as_of=meta["filingDate"]).status == "supported"
