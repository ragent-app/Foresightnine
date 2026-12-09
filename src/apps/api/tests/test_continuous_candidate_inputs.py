"""Exercise the production bank input adapter with the frozen T0 metrics."""
from datetime import date
from decimal import Decimal
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import app.main as api
from app.fin_data.adapters.sec_bank_disclosure import _newer_earnings_release_gap


@pytest.mark.parametrize("key", ["JPM_T0_3Q25", "BAC_T0_3Q25"])
@pytest.mark.parametrize("has_dps", [False, True])
def test_bank_input_uses_disclosure_identity_and_exposes_missing_dps(monkeypatch, key, has_dps):
    manifest = json.loads((Path(__file__).parent / "fixtures/continuous_v1_jpm_bac/manifest.json").read_text())
    metric = manifest["verified_metrics"][key]
    source = manifest["sources"][metric["source_key"]]
    snap = SimpleNamespace(cik=source["cik"], sic="6021", company_name=source["symbol"])
    if has_dps:
        rows = [{"start": start, "end": end, "val": "1", "filed": filed, "accn": acc, "form": "10-Q"}
                for start, end, filed, acc in [
                    ("2024-10-01", "2024-12-31", "2025-02-01", "q4"),
                    ("2025-01-01", "2025-03-31", "2025-05-01", "q1"),
                    ("2025-04-01", "2025-06-30", "2025-08-01", "q2"),
                    ("2025-07-01", "2025-09-30", "2025-10-31", "q3"),
                ]]
        snap.facts_by_line = {"common_dividends_per_share_declared": {
            "CommonStockDividendsPerShareDeclared": {"USD/shares": rows}}}
    bridge = SimpleNamespace(tbvps_reported_usd=metric["tbvps_reported_usd"], tbvps_reported_verified=True,
                             tbvps_xbrl_std_usd=None, tbvps_xbrl_std_verified=False)
    disclosure = SimpleNamespace(
        schema_version=api.BANK_DISCLOSURE_VERSION, cik=source["cik"], symbol=source["symbol"],
        company_name=source["symbol"], periodic_accession=source["periodic_10q_accession"],
        periodic_form="10-Q", periodic_filed_at=source["periodic_10q_disclosed_at"],
        earnings_8k_accession=source["accession"], earnings_8k_filed_at=source["disclosed_at"],
        period_end_date=metric["period_end_date"], fiscal_period_label=metric["period_label"],
        tbvps_bridge=bridge, cet1_standardized_pct=metric["cet1_pct"],
        cet1_reg_min_pct=metric["cet1_reg_min_pct"], nii_gaap_q_usd=metric["nii_q_usd"], data_gaps=[],
        verified_newer_earnings_release=None,
    )
    monkeypatch.setattr(api, "load_or_fetch_company_snapshot", lambda **kw: (snap, False))
    monkeypatch.setattr(api, "qualify_bank_sector_applicability", lambda **kw: SimpleNamespace(is_bank_v4a=True))
    monkeypatch.setattr(api, "evaluate_bank_diagnostics", lambda *a, **kw: SimpleNamespace(
        rotce_q_pct=metric["rotce_pct"], cet1_buffer_bps=metric["cet1_buffer_bps"], flags=[]))
    bundle, price = api._fetch_continuous_candidate_inputs(
        "account", source["symbol"], as_of_date=date(2025, 11, 5), as_of_iso=manifest["cutoffs"]["T0"]["as_of"],
        hook_dict={"policy": object(), "disclosure_loader": lambda *a, **kw: (disclosure, False),
                   "quote_resolver": lambda *a: (Decimal("100"), "2025-11-05", "manual")},
    )
    assert bundle.accession == source["periodic_10q_accession"]
    assert bundle.disclosed_at == source["periodic_10q_disclosed_at"]
    assert f"sec:{source['cik']}:{source['accession']}" in bundle.source_ids
    assert bundle.nii_q_usd == metric["nii_q_usd"]
    assert bundle.dividends_per_share_annual_usd == ("4" if has_dps else None)
    assert ("dividends_per_share_annual_unavailable" in bundle.open_gaps) is not has_dps
    if has_dps:
        assert f"sec:{source['cik']}:q4" in bundle.source_ids
    assert price.price_disclosure_order == "disclosure_order_unknown"


def test_missing_bank_disclosure_does_not_use_corporate_model(monkeypatch):
    snap = SimpleNamespace(cik="0000019617", sic="6021", company_name="JPM")
    monkeypatch.setattr(api, "load_or_fetch_company_snapshot", lambda **kw: (snap, False))
    monkeypatch.setattr(api, "qualify_bank_sector_applicability", lambda **kw: SimpleNamespace(is_bank_v4a=True))
    bundle, _ = api._fetch_continuous_candidate_inputs(
        "account", "JPM", as_of_date=date(2025, 11, 5), as_of_iso="2025-11-05T21:30:00Z",
        hook_dict={"policy": object(), "disclosure_loader": lambda *a, **kw: (None, False),
                   "quote_resolver": lambda *a: (None, None, None)},
    )
    assert bundle.valuation_model == "bank_total_return_v1"
    assert "bank_disclosure_unavailable" in bundle.open_gaps


def test_later_earnings_release_is_flagged_without_assuming_its_period():
    release = SimpleNamespace(filed_at=date(2026, 1, 13), accession="0001628280-26-001902")
    assert _newer_earnings_release_gap(release, "2025-11-04T21:18:08+00:00") == (
        "newer_earnings_release_pending_verification:0001628280-26-001902"
    )
    assert _newer_earnings_release_gap(release, "2026-01-13T21:18:08+00:00") is None
    assert _newer_earnings_release_gap(None, "2025-11-04") is None
