"""Phase 0 tests for frozen JPM vs BAC T0/T1 fixtures and shared equity close selector."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from app.research_equity_prices import price_disclosure_order, select_equity_close

FIXTURE_ROOT = Path(__file__).resolve().parent / "fixtures" / "continuous_v1_jpm_bac"


def test_frozen_jpm_bac_excerpts_and_quotes_match_sha256_and_quotes() -> None:
    manifest = json.loads((FIXTURE_ROOT / "manifest.json").read_text(encoding="utf-8"))
    quotes_path = FIXTURE_ROOT / manifest["quotes_file"]
    assert hashlib.sha256(quotes_path.read_bytes()).hexdigest() == manifest["quotes_sha256"]

    excerpt_texts: dict[str, str] = {}
    for key, src in manifest["sources"].items():
        exc_path = FIXTURE_ROOT / src["excerpt_file"]
        raw = exc_path.read_bytes()
        assert hashlib.sha256(raw).hexdigest() == src["excerpt_sha256"], key
        assert len(raw) == src["excerpt_bytes"], key
        excerpt_texts[key] = raw.decode("utf-8")

    for metric_key, vm in manifest["verified_metrics"].items():
        exc_txt = excerpt_texts[vm["source_key"]]
        for label, line in vm["exact_quotes"].items():
            assert line in exc_txt, f"{metric_key}:{label} quote missing from {vm['source_key']}"


def test_select_equity_close_enforces_cutoffs_staggered_t1_and_simulation_boundary() -> None:
    manifest = json.loads((FIXTURE_ROOT / "manifest.json").read_text(encoding="utf-8"))
    quotes = json.loads((FIXTURE_ROOT / manifest["quotes_file"]).read_text(encoding="utf-8"))

    t0_as_of = manifest["cutoffs"]["T0"]["as_of"]
    t1_as_of = manifest["cutoffs"]["T1"]["as_of"]

    jpm_t0, jpm_t0_ref = select_equity_close(quotes["symbols"]["JPM"]["records"], t0_as_of)
    bac_t0, bac_t0_ref = select_equity_close(quotes["symbols"]["BAC"]["records"], t0_as_of)
    assert jpm_t0["value"] == "311.68" and jpm_t0_ref["price_date"] == "2025-11-05"
    assert bac_t0["value"] == "52.45" and bac_t0_ref["price_date"] == "2025-11-05"
    assert jpm_t0_ref["is_simulated"] is False and bac_t0_ref["is_simulated"] is False
    # 2025-11-04 10-Q closed before 2025-11-05 session close -> close_after_disclosure
    assert price_disclosure_order(jpm_t0_ref, manifest["sources"]["jpm_3q25_ex99_2"]["periodic_10q_disclosed_at"]) == "close_after_disclosure"

    # At T0, T1 disclosures/prices must stay invisible
    assert manifest["sources"]["jpm_4q25_ex99_2"]["disclosed_at"] > "2025-11-05T21:30:00Z"

    jpm_t1, jpm_t1_ref = select_equity_close(quotes["symbols"]["JPM"]["records"], t1_as_of)
    bac_t1, bac_t1_ref = select_equity_close(quotes["symbols"]["BAC"]["records"], t1_as_of)
    assert jpm_t1["value"] == "310.90" and jpm_t1_ref["price_date"] == "2026-01-13"
    assert bac_t1["value"] == "54.54" and bac_t1_ref["price_date"] == "2026-01-13"
    # Pre-market 8-K accepted 11:41Z is prior to 16:00 EST (21:00Z) regular close
    assert price_disclosure_order(jpm_t1_ref, manifest["sources"]["jpm_4q25_ex99_2"]["disclosed_at"]) == "close_after_disclosure"

    # Simulation isolation: default real path rejects simulated control; explicit allow_simulated flags is_simulated=True
    sim_quote = manifest["simulated_price_controls"]["t0_jpm_discount_flip"]
    picked_real, ref_real = select_equity_close([sim_quote], t0_as_of, allow_simulated=False)
    assert picked_real == {} and ref_real["status"] == "simulated_source"

    picked_sim, ref_sim = select_equity_close([sim_quote], t0_as_of, allow_simulated=True)
    assert picked_sim["value"] == "240.00" and ref_sim["is_simulated"] is True
