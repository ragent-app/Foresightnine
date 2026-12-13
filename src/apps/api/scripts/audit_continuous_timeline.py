"""Verify the 2026-12-12 protocol on two private runs. No application imports.

Usage: python audit_continuous_timeline.py INPUT_DIR BEFORE_DIR AFTER_DIR
The output contains only public SEC identifiers, counters and test outcomes.
An incomplete valuation deliberately exits 1 even if delivery checks pass.
"""
import json
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

from recalculate_continuous_timeline import check

# Independent expectations from the protocol. Never passed to the scheduler.
CIK = {"KO": "0000021344", "PEP": "0000077476"}
EXCHANGE = {"KO": "NYSE", "PEP": "NASDAQ"}
PERIOD = {
    "KO": [("0000021344-25-000061", "2025-06-27"), ("0001628280-25-046054", "2025-09-26")],
    "PEP": [("0000077476-25-000044", "2025-06-14"), ("0000077476-25-000053", "2025-09-06")],
}
DAYS = ["2025-10-08", "2025-10-10", "2025-10-24"]
ROUNDS = [("t0", 0, None), ("t1", 1, "PEP"), ("t1_repeat", 1, None),
          ("t2", 2, "KO"), ("t2_repeat", 2, None)]


def read(path):
    return json.loads(path.read_bytes())


def capture(root):
    sec = [json.loads(line) for line in (root / "capture.jsonl").read_text().splitlines()]
    costs = read(root / "quote_cost.json")
    wires = [w for row in costs for w in row["wire"]]
    verified = (len(costs) == len(wires) == 2 and {r["symbol"] for r in costs} == CIK.keys()
                and all(r["exchange"] == EXCHANGE[r["symbol"]] and r["found"] == DAYS
                        and r["status"] == "ok" and r["export"] is False for r in costs)
                and all(w["confirmed"] for w in wires))
    return {
        "sec_requests": len(sec), "sec_failed": sum(r["status"] != 200 for r in sec),
        "sec_bytes": sum((root / r["path"]).stat().st_size for r in sec if r["status"] == 200),
        "sec_ms": sum(r["ms"] for r in sec), "quote_requests": len(wires),
        "quote_metadata_verified": verified, "quote_bytes": sum(w["bytes"] for w in wires),
        "quote_ms": sum(r["ms"] for r in costs), "quote_credits_estimated": sum(r["cost"]["credits"] for r in costs),
        "product_model_calls": 0, "billed_cost": None,
    }


def channel(url):
    u = urlsplit(url)
    if u.netloc == "efts.sec.gov":
        return "efts"
    if "/companyconcept/" in u.path:
        return "companyconcept"
    return "filing_xml" if u.path.endswith(".xml") else "other"


def facts(snapshot):
    return {c["symbol"]: c["fact_bundle"] for c in snapshot["candidates"]}


def mixed(snapshot):
    return len({(c.get("reference_price") or {}).get("price_date") for c in snapshot["candidates"]}) > 1


def evaluate(root, directory, *, require_pair=False, declarations=None):
    history = read(directory / "history.json")
    receipt = read(directory / "receipt.json")
    math = check(read(root / "manifest.json"), history, root, require_pair=require_pair, declarations=declarations)
    checks = {}
    def verify(key, condition):
        checks[key] = checks.get(key, True) and bool(condition)

    rounds = []
    previous, seen = [], {}
    quotes, linked = set(), []
    topic = history["topic_id"]
    for (name, stage, expected), r, log in zip(ROUNDS, history["rounds"], receipt["rounds"], strict=True):
        day = DAYS[stage]
        repeat = name.endswith("_repeat")
        clock = day + ("T16:36:00-04:00" if repeat else "T16:30:00-04:00")
        if name != r["round"] or name != log["round"] or log["clock"] != clock:
            raise ValueError("Unexpected timeline")
        h = r["history"]
        snaps = h["snapshots"]
        latest = snaps[-1]
        fresh = snaps[len(previous):]
        verify("version_chain", snaps[:len(previous)] == previous and h["latest_snapshot"] == latest
               and h["latest_snapshot_id"] == latest["snapshot_id"] and h["topic_id"] == topic)
        subs = r["subscriptions"]
        verify("due_checks", r["processed"] == len(subs) == 2 and {s["symbol"] for s in subs} == CIK.keys()
               and all(s["last_checked_at"] == clock and s["enabled"] and topic in s["topic_ids"] for s in subs))
        sources = h["source_checks"]
        if require_pair:
            sources = [s for s in sources if s["kind"] in ("price", "disclosure")]
            verify("four_primary_checks", len(sources) == 4)
        verify("source_checks", {(s["symbol"], s["kind"]) for s in sources}
               == {(sym, kind) for sym in CIK for kind in ("price", "disclosure")}
               and all(s["status"] == "ok" and s["checked_at"] == clock for s in sources))
        for sym, f in facts(latest).items():
            new = int(stage >= (1 if sym == "PEP" else 2))
            verify("latest_filings", f["form_type"] == "10-Q" and f["cik"] == CIK[sym]
                   and (f["accession"], f["period_end_date"]) == PERIOD[sym][new])
            if previous and expected != sym:
                old = facts(previous[-1])[sym]
                verify("peer_facts_preserved", all(old[k] == f[k] for k in ("accession", "content_sha256", "metric_provenance")))
        for c in latest["candidates"]:
            q = c.get("reference_price") or {}
            sym = c["symbol"]
            if (q.get("price_date") == day and q.get("price_usd") and q["provider"] == "twelve_data"
                    and q["exchange"] == EXCHANGE[sym] and q["split_basis"] == "unadjusted"
                    and not q["is_simulated"] and q["status"] == "current_close"):
                quotes.add((sym, day))
        parent = previous[-1]["snapshot_id"] if previous else None
        for s in fresh:
            verify("version_chain", s.get("parent_snapshot_id") == parent and s["topic_id"] == topic)
            parent = s["snapshot_id"]
            verify("no_export", not s["exportable"] and all(not c["reference_price"]["exportable"] for c in s["candidates"]))
            verify("usd_actual", s["currency"] == "USD" and not s["is_simulated"])
            verify("date_warning", mixed(s) == any("报价日期不同" in w for w in s["comparability_warnings"]))
            if sum(bool(c["scenarios"]) for c in s["candidates"]) < 2:
                verify("no_false_leader", len(s["ranking_order"]) < 2 and not (s.get("update_diff") or {}).get("ranking_changed")
                       and not any(f["kind"] == "price_threshold" for f in s["flip_conditions"])
                       and all(c["recommendation_tier"] == "needs_verification" for c in s["candidates"]))
        cards = r["inbox"]["items"]
        items = {i["inbox_item_id"]: i for i in cards if i.get("snapshot_id")}
        added = [i for key, i in items.items() if key not in seen]
        verify("old_links_retained", all(items.get(key) == val for key, val in seen.items()))
        if require_pair:
            # A genuine order change may arrive as a second, price-only delivery.
            # Recalculation independently compares the final groups against the last
            # valid pair. Never count this as an extra or missing filing.
            price_changes = [s for s in fresh if s["trigger_kind"] == "price_update"
                             and (s.get("update_diff") or {}).get("ranking_changed")]
            price_alerts = [i for i in added if i["source_channel"] == "peer_relative"]
            verify("price_alerts_match_only_verified_flips", len(price_changes) == len(price_alerts)
                   and all(any(i["snapshot_id"] == s["snapshot_id"] and i["topic_id"] == topic
                               and i["parent_snapshot_id"] == s["parent_snapshot_id"]
                               and s["comparison_status"] == "complete" for i in price_alerts)
                           for s in price_changes))
            added = [i for i in added if i["source_channel"] != "peer_relative"]
        verify("expected_delivery", len(added) == int(expected is not None)
               and len(items) == sum(bool(i.get("snapshot_id")) for i in cards))
        if repeat:
            verify("repeat_quiet", not fresh and items == seen and h["latest_check_status"] == "checked_unchanged")
        for item in added:
            matched = next((s for s in fresh if s["snapshot_id"] == item["snapshot_id"]), None)
            valid = (expected and matched and item["symbol"] == expected and item["topic_id"] == topic
                     and item["cik"] == CIK[expected] and item["source_channel"] == "earnings_delta"
                     and item["accession"] == PERIOD[expected][1][0] == facts(matched)[expected]["accession"]
                     and item["parent_snapshot_id"] == matched["parent_snapshot_id"]
                     and matched["trigger_kind"] == "filing_update")
            verify("expected_delivery", valid)
            if valid:
                linked.append({"symbol": expected, "accession": PERIOD[expected][1][0],
                               "intermediate": matched != latest, "mixed_quotes": mixed(matched),
                               "date_warning_in_original_card": "报价日期不同" in item["summary"]})
        rounds.append({"round": name, "processed": r["processed"], "new_versions": len(fresh),
                       "new_topic_alerts": len(added), "raw_cards_total": len(cards) - len(items),
                       "degraded": sum(s["health_status"] == "degraded" for s in subs),
                       "sec_lookups": log["sec_requests"], "unmapped": log["sec_requests_unmapped"],
                       "seconds_to_read": log["through_history_and_inbox_seconds"]})
        if require_pair:
            rounds[-1].update(new_price_alerts=len(price_alerts),
                              errors=sum(s["health_status"] == "error" for s in subs))
        previous, seen = snaps, items
    verify("version_chain", previous == history["snapshots"] and len({s["version_id"] for s in previous}) == len(previous))
    verify("six_quotes", len(quotes) == 6)
    verify("expected_delivery", len(linked) == 2)
    return {
        "rounds": rounds, "delivery": linked, "distinct_quotes": len(quotes), "checks": checks,
        "mixed_versions": sum(mixed(s) for s in previous),
        "unmapped_requests": dict(Counter(channel(i["url"]) for i in history["requests"] if not i["mapped"])),
        "scenarios": {sym: sum(len(c["scenarios"]) for s in previous for c in s["candidates"] if c["symbol"] == sym)
                      for sym in CIK},
        "math": math["counts"], "complete_valuation": math["complete_coverage"],
        **({"checks_by_version": [v["matches"] for v in math["versions"]]} if require_pair else {}),
    }


def main(root, before, after):
    if read(before / "history.json")["input_sha256"] != read(after / "history.json")["input_sha256"]:
        raise ValueError("Run input mismatch")
    result = {"capture": capture(root), "before": evaluate(root, before), "after": evaluate(root, after)}
    print(json.dumps(result, indent=2))
    final = result["after"]
    ok = (all(final["checks"].values()) and final["complete_valuation"] and not final["math"]["mismatches"]
          and result["capture"]["quote_metadata_verified"] and not any(r["degraded"] for r in final["rounds"]))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(*(Path(x) for x in sys.argv[1:])))
