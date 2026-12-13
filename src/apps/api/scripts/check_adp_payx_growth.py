"""Retrospective diagnostic of one growth assumption. No quote inputs or provider calls.

From apps/api: PYTHONPATH=.:scripts python scripts/check_adp_payx_growth.py PRIVATE_SEC_DIR
"""
import argparse
from collections import Counter
from datetime import date
from decimal import Decimal as D
import hashlib
import json
from pathlib import Path

from recalculate_continuous_timeline import operating, q, select

PERIOD_ENDS = {"ADP": (9, 30), "PAYX": (8, 31)}


def facts(doc, year, symbol):
    end, cutoff = date(year, *PERIOD_ENDS[symbol]), date(year, 12, 11)
    metrics = operating(doc, {"period_end_date": end.isoformat()}, cutoff)
    fcf, sources = metrics["fcf_per_share_ttm_usd"]
    growth, revenues = metrics["revenue_yoy_pct"]
    return {
        "period_end": end.isoformat(), "filed_before": cutoff.isoformat(),
        "fcf_per_share_usd": q(fcf) if fcf is not None else None,
        "revenue_yoy_pct": q(growth) if growth is not None else None,
        "fcf_tags": [select(doc, k, end, cutoff)[2] for k in ("ocf", "capex", "shares")],
        "fcf_accessions": sorted(sources), "revenue_accessions": sorted(revenues),
    }


def compare(start, finish):
    fcf, actual, revenue = start["fcf_per_share_usd"], finish["fcf_per_share_usd"], start["revenue_yoy_pct"]
    if None in (fcf, actual, revenue):
        return {"missing": "incomplete_input_or_outcome"}
    if fcf <= 0:
        return {"missing": "nonpositive_base"}
    if start["fcf_tags"] != finish["fcf_tags"]:
        return {"missing": "changed_tag"}
    growth = min(D(20), max(D(-5), revenue))

    def estimate(rate):
        return q(max(D(".01"), fcf * (1 + rate / 100)))

    lo, base, hi = (estimate(rate) for rate in (max(D(-10), growth - 6), growth, min(D(25), growth + 4)))
    error, naive = abs(base - actual), abs(fcf - actual)
    return {"base": base, "downside": lo, "upside": hi, "actual": actual,
            "absolute_error": error, "flat_absolute_error": naive,
            "vs_flat": "smaller" if error < naive else "equal" if error == naive else "larger",
            "outcome": "below" if actual < lo else "above" if actual > hi else "within"}


def summarize(rows):
    valid = [item for item in rows if "missing" not in item]

    def mean(key):
        return q(sum(row[key] for row in valid) / len(valid)) if valid else None

    return {"eligible": len(valid), "missing": len(rows) - len(valid),
            "vs_flat": dict(Counter(row["vs_flat"] for row in valid)),
            "outcomes": dict(Counter(row["outcome"] for row in valid)),
            "mae_usd_per_share": mean("absolute_error"), "flat_mae_usd_per_share": mean("flat_absolute_error")}


def evaluate(root):
    from eval_independent_adp_payx import CIKS, verify_capture

    digests = verify_capture(root)
    protocol = Path(__file__).resolve().parents[3] / "docs/product/financial-research-quality-evidence/adp-payx-growth-check-protocol.md"
    result = {"protocol_sha256": hashlib.sha256(protocol.read_bytes()).hexdigest(), "companies": {}}
    for symbol in PERIOD_ENDS:
        doc = json.loads((root / f"{symbol}-companyfacts.json").read_bytes())
        if int(doc["cik"]) != int(CIKS[symbol]):
            raise ValueError("Company identity mismatch")
        history = {year: facts(doc, year, symbol) for year in range(2023, 2027)}
        rows = {year: compare(history[year], history[year+1]) for year in range(2023, 2026)}
        result["companies"][symbol] = {"companyfacts_sha256": digests[symbol, "companyfacts"],
                                       "history": history, "checks_by_start_year": rows,
                                       "summary": summarize(list(rows.values()))}
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sec_dir", type=Path)
    print(json.dumps(evaluate(parser.parse_args().sec_dir), default=str, indent=2))
