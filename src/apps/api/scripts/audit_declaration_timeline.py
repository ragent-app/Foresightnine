"""Offline controlled comparison, emitting only statistics and booleans.

Usage: python audit_declaration_timeline.py INPUT BEFORE AFTER KO_JSON
The new declaration package is checked against an external five-release oracle.
Raw documents, links, identifiers, prices, rankings and returns are never printed.
"""
from collections import Counter, defaultdict
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

from audit_continuous_timeline import evaluate, facts, mixed, read
from recalculate_continuous_timeline import number

# Independent expected values frozen in the reliability proposal, section 3.1.
# Declaration date -> (article, amount, payment date, fiscal period end)
RELEASES = {
    "2024-07-29": ("1114", "0.485", "2024-10-01", "2024-09-27"),
    "2024-10-17": ("1120", "0.485", "2024-12-16", "2024-12-31"),
    "2025-02-20": ("1129", "0.510", "2025-04-01", "2025-03-28"),
    "2025-05-01": ("1132", "0.510", "2025-07-01", "2025-06-27"),
    "2025-07-17": ("1136", "0.510", "2025-10-01", "2025-09-26"),
}
TOTALS = {"2025-06-27": Decimal("1.990"), "2025-09-26": Decimal("2.015")}
FIELD = "dividends_per_share_annual_usd"
HOST = "investors.coca-colacompany.com"


def release_index(package):
    issuers = package["issuers"]
    if len(issuers) != 1:
        raise ValueError("issuer count")
    issuer = issuers[0]
    if (issuer["symbol"] != "KO" or issuer["cik"] != "0000021344" or issuer["split_basis"] != "unadjusted"
            or issuer["allowed_hosts"] != [HOST]):
        raise ValueError("issuer")
    docs = {}
    for doc in issuer["documents"]:
        for level in (issuer, doc):
            permissions = level.get("permissions", issuer["permissions"])
            if (not all(permissions.get(k) is True for k in ("use", "store", "display"))
                    or permissions.get("export") is not False):
                raise ValueError("permissions")
        day = doc["published_at"]
        article, expected, _, _ = RELEASES[day]
        url = urlsplit(doc["url"])
        if (day in docs or doc["kind"] != "issuer_release" or url.netloc != HOST or url.scheme != "https"
                or f"/detail/{article}/" not in url.path or url.query or url.fragment
                or hashlib.sha256(doc["text"].encode()).hexdigest() != doc["sha256"]):
            raise ValueError("document")
        # Independent presence check in the original statement; the oracle fixes which
        # amount actually applies even where the same sentence mentions the old amount.
        raw = " ".join(re.sub("<[^>]*>", " ", doc["text"]).split())
        amounts = {Decimal(x) for x in re.findall(r"\$\s*(\d*\.\d+)\b", raw)}
        amounts.update(Decimal(x) / 100 for x in re.findall(r"\b(\d+(?:\.\d+)?)\s*cents?\b", raw, re.I))
        if Decimal(expected) not in amounts:
            raise ValueError("statement")
        docs[day] = doc
    if docs.keys() != RELEASES.keys() or len({d["sha256"] for d in docs.values()}) != 5:
        raise ValueError("missing or repeated release")
    return docs


def verify_events(docs, bundle, stage):
    end = bundle["period_end_date"]
    selected = [key for key, (_, _, _, period) in RELEASES.items() if period <= end][-4:]
    expected = TOTALS[end]
    start = selected[0]
    visible = {day for day in RELEASES if start <= day < stage["cutoff"][:10]}
    prov = bundle.get("metric_provenance", {}).get(FIELD, {})
    events = json.loads(prov.get("events_json", "[]"))
    ids = [s for s in bundle["source_ids"] if s.startswith("declaration:")]
    ok = (len(selected) == 4 and len(events) == len(visible) == len(ids)
          and {e["declared_on"] for e in events} == visible
          and set(ids) == {"declaration:" + docs[day]["sha256"] for day in visible}
          and bundle.get("exportable") is False and prov.get("source") == "declared_dividend_evidence"
          and prov.get("period_end") == end and prov.get("unit") == "USD/share"
          and number(prov.get("unrounded_usd")) == expected and not prov.get("accessions"))
    total = Decimal(0)
    for event in events:
        day = event["declared_on"]
        _, amount, payable, quarter = RELEASES[day]
        doc = docs[day]
        location = re.fullmatch(r"normalized_text:(\d+)-(\d+)", event.get("location", ""))
        ok &= bool(event["symbol"] == "KO" and event["cik"] == "0000021344" and event["published_at"] == day
                   and event["kind"] == "issuer_release" and event["sha256"] == doc["sha256"]
                   and event["url"] == doc["url"] and event["source_id"] == "declaration:" + doc["sha256"]
                   and event["currency"] == "USD" and event["share_class"] == "common"
                   and event["dividend_type"] == "regular" and event["split_basis"] == "unadjusted"
                   and number(event["amount"]) == Decimal(amount) and event.get("payable_on") == payable
                   and location and 0 <= int(location[1]) < int(location[2]) <= len(doc["text"]))
        if day in selected:
            ok &= event.get("status") == "included" and event.get("period_end") == quarter
            total += Decimal(event["amount"])
        else:
            ok &= event.get("status") == "post_period" and day > end and not event.get("period_end")
    return expected, ok and total == expected


def summarize(history, result, supplemented):
    checks = result["checks"]
    snapshots = history["snapshots"]
    extras = defaultdict(Counter)
    valid_dividend_checks = 0
    for r in history["rounds"]:
        for row in r["history"]["source_checks"]:
            kind = row["kind"]
            if kind in ("disclosure", "price"):
                continue
            if kind not in {"directory", "filing", "scale", "dividend", "insider", "ownership"}:
                raise ValueError("unknown coverage channel")
            if row["status"] not in {"ok", "missing", "failed", "stale", "future", "throttled", "disabled", "blocked"}:
                raise ValueError("unknown channel status")
            extras[kind][row["status"]] += 1
            if kind == "dividend":
                expected = "ok" if supplemented or row["symbol"] == "PEP" else "missing"
                valid_dividend_checks += int(row["status"] == expected)
    checks["dividend_checks"] = valid_dividend_checks == 10 and sum(extras["dividend"].values()) == 10
    result["additional_source_statuses"] = dict(extras)
    checks["alert_quote_warnings"] = all(i["mixed_quotes"] == i["date_warning_in_original_card"]
                                         for i in result["delivery"])
    pending = [s for s in snapshots if mixed(s)]
    checks["mixed_session_paused"] = len(pending) == 2 and all(
        s["comparison_status"] == "pending" and not s["ranking_order"] and not s["ranking_groups"]
        and not s["update_diff"]["ranking_changed"] for s in pending)
    checks["expected_scenarios"] = result["scenarios"] == {"KO": 15 if supplemented else 0, "PEP": 15}
    checks["coverage_boundary"] = (result["complete_valuation"] == supplemented
        and result["math"]["scenarios_missing"] == (0 if supplemented else 15)
        and result["math"]["scenarios_checked"] == (30 if supplemented else 15)
        and result["math"]["decompositions_checked"] == 8 and len(snapshots) == 5)
    checks["all_computations"] = result["math"]["mismatches"] == 0
    checks["round_end_comparisons"] = all(
        s["comparison_status"] == ("complete" if supplemented else "pending")
        for s in snapshots if not mixed(s))
    checks["ko_gap_or_exact_amount"] = all(
        number(facts(s)["KO"].get(FIELD)) == (TOTALS[facts(s)["KO"]["period_end_date"]].quantize(
            Decimal(".01"), rounding=ROUND_HALF_UP) if supplemented else None)
        for s in snapshots)
    result["complete_comparisons"] = sum(s["comparison_status"] == "complete" for s in snapshots)
    result["pending_comparisons"] = sum(s["comparison_status"] == "pending" for s in snapshots)
    result["ranking_change_count"] = sum(bool((s.get("update_diff") or {}).get("ranking_changed")) for s in snapshots)
    # The historic verifier includes identifiers from the frozen protocol. Keep only aggregate counts here.
    result["filing_alerts"] = len(result.pop("delivery"))
    result["verified_primary_checks"] = sum(
        row["kind"] in ("disclosure", "price") and row["status"] == "ok"
        for r in history["rounds"] for row in r["history"]["source_checks"])
    if not result["math"]["mismatches"]:
        result.pop("checks_by_version")


def main(root, before_dir, after_dir, ko_json):
    before, after = [read(folder / "history.json") for folder in (before_dir, after_dir)]
    if (before["input_sha256"] != after["input_sha256"] or before.get("declaration_input_sha256")
            or after.get("declaration_input_sha256") != hashlib.sha256(ko_json.read_bytes()).hexdigest()):
        raise ValueError("input mismatch")
    docs = release_index(read(ko_json))
    def declaration(bundle, stage):
        return verify_events(docs, bundle, stage)
    base = evaluate(root, before_dir, require_pair=True)
    expanded = evaluate(root, after_dir, require_pair=True, declarations=declaration)
    summarize(before, base, False)
    summarize(after, expanded, True)
    unchanged = []
    for i in (0, 1, 3):
        a, b = [run["rounds"][i]["history"]["latest_snapshot"] for run in (before, after)]
        for sym in ("KO", "PEP"):
            x, y = facts(a)[sym], facts(b)[sym]
            keys = ["accession", "period_end_date", "fcf_per_share_ttm_usd", "eps_ttm_usd",
                    "revenue_yoy_pct", "operating_margin_pct", "valuation_model"]
            if sym == "PEP":
                keys.extend((FIELD, "metric_provenance"))
            unchanged.append(all(x.get(k) == y.get(k) for k in keys))
    ok = all(unchanged) and all(all(run["checks"].values()) for run in (base, expanded))
    print(json.dumps({"input_matched": True, "documents_checked": len(docs),
                      "unchanged_other_facts": all(unchanged), "baseline": base, "supplemented": expanded,
                      "comparison_protocol_passed": ok,
                      "full_monitoring_healthy": not any(r["degraded"] or r["errors"] for r in expanded["rounds"])}, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    try:
        sys.exit(main(*(Path(arg) for arg in sys.argv[1:])))
    except Exception as error:
        codes = {"issuer count", "issuer", "permissions", "document", "statement", "missing or repeated release",
                 "input mismatch", "input digest", "Unexpected timeline", "unknown coverage channel",
                 "unknown channel status", "rounds", "stage or horizon", "round latest snapshot"}
        reason = str(error) if str(error) in codes else "schema"
        print(json.dumps({"input_valid": False, "error_type": type(error).__name__, "reason": reason}))
        sys.exit(2)
