"""Join independent SEC evidence to a single-topic-per-issuer observation.

This module has no access to application stores, credentials, or write methods.
The observer provides frozen baseline exports, read-only API captures and an
independent SEC feed. No simulated/generated accession can count as a positive.
"""
from decimal import Decimal, ROUND_HALF_UP

from score_live_sec_observation import score, timestamp

KEY = "revenue_yoy_pct"


def rounded(reference):
    if reference.get("value") is None:
        return None
    return Decimal(reference["value"]).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def extension(index, previous, baseline, seen_at):
    """Keep first observation times across restarts. Amendments are separate."""
    rows = index["filings"]["recent"]
    fields = ("accessionNumber", "acceptanceDateTime", "form", "reportDate", "filingDate", "items")
    if not rows["accessionNumber"] or len({len(rows[k]) for k in fields}) != 1:
        raise ValueError("Incomplete SEC index")
    if not baseline.intersection(rows["accessionNumber"]):
        raise ValueError("Index no longer covers the baseline")
    result = dict(previous)
    for i, acc in enumerate(rows["accessionNumber"]):
        if acc in baseline:
            continue
        item = {k: rows[k][i] for k in fields}
        timestamp(item["acceptanceDateTime"])
        old = result.get(acc)
        if old is None:
            result[acc] = {**item, "seen_at": seen_at}
        else:
            change = {k: v for k, v in item.items() if v and old[k] != v}
            if change:
                conflict = any(old[k] and k in ("reportDate", "form", "acceptanceDateTime") for k in change)
                history = [*old.get("corrections", []), {"at": seen_at, "previous": {k: old[k] for k in change}}]
                result[acc] = {**old, **change, "corrections": history,
                               "conflict": bool(old.get("conflict") or conflict)}
    return result


def labels(subject, baseline_at, plan):
    """Derive labels before looking at inbox items or proposal outcomes."""
    rows = []
    anchor = subject["baseline"]
    prior = rounded(anchor["reference"])
    end = anchor["period_end"]
    for acc, item in sorted(subject["new"].items(), key=lambda pair: timestamp(pair[1]["acceptanceDateTime"])):
        accepted = item["acceptanceDateTime"]
        form = item["form"]
        if timestamp(accepted) <= timestamp(baseline_at):
            continue
        row = dict(accession=acc, company_id=subject["cik"], form=form, accepted_at=accepted,
                   published_at=None, first_reference_at=item["seen_at"], should_deliver=False,
                   should_alert=False, should_review=False, cross_zero=None, report_date=item["reportDate"])
        if item.get("conflict"):
            row.update(should_deliver=None, should_alert=None, should_review=None, reference_conflict=True)
            prior = None
        elif form in plan["inspection_only"] or form in plan["eligible"]:
            later = bool(item["reportDate"] and item["reportDate"] > end and form in plan["eligible"])
            row.update(should_deliver=True if later else None, should_alert=None, should_review=None)
            ref = item.get("reference") or {}
            current = rounded(ref) if later and ref.get("period_end") == item["reportDate"] else None
            row["metric_first_verified_at"] = ref.get("observed_at") if current is not None else None
            if prior is not None and current is not None:
                row.update(should_review=current != prior, should_alert=current != prior,
                           cross_zero=(current < 0) != (prior < 0), prior_yoy=str(prior), new_yoy=str(current))
            # An unresolved amendment prevents inferring a comparable previous value.
            prior = current
            if later:
                end = item["reportDate"]
        rows.append(row)
    return rows


def capture_topic(subject, history, ledger, when):
    anchor = subject["baseline"]
    if history["topic_id"] != anchor["topic_id"] or ledger["topic_id"] != anchor["topic_id"]:
        raise ValueError("Wrong topic")
    subject["ledger_unchanged"] = subject.get("ledger_unchanged", True) and (
        ledger.get("latest_confirmed") == anchor["ledger"])
    subject["holding_monitoring"] = any(
        c["claim_id"] == subject["symbol"].lower() + "-sign" and c["status"] == "monitoring"
        for c in history["holding_conditions"])
    subject["tracking"] = history["tracking_status"]
    subject["latest_check_status"] = history.get("latest_check_status")
    subject["latest_id"] = history["latest_snapshot_id"]
    subject["coverage"] = [c.get("status") for c in history["tracking_companies"]]
    subject["last_seen_at"] = when
    for snap in history["snapshots"]:
        sid = snap["snapshot_id"]
        if snap.get("is_simulated") or sid == anchor["id"]:
            continue
        if len(snap["candidates"]) != 1:
            raise ValueError("Unplanned scope change")
        b = snap["candidates"][0]["fact_bundle"]
        provenance = b.get("metric_provenance", {}).get(KEY) or {}
        source_matches = (provenance.get("unit") == "percent" and
                          provenance.get("source") == "sec_companyfacts" and
                          provenance.get("period_end") == b["period_end_date"] and
                          b["accession"] in provenance.get("accessions", "").split(","))
        previous = subject["versions"].get(sid, {})
        observed = {"parent": snap.get("parent_snapshot_id"), "accession": b["accession"],
                    "created_at": snap["created_at"], "seen_at": previous.get("seen_at", when),
                    "period_end": b["period_end_date"],
                    "source_matches": source_matches, "check_started_at": b.get("obtained_at"),
                    "source_ids": b.get("source_ids", []), "yoy": b.get(KEY), "proposals": [],
                    "bound": snap["topic_id"] == anchor["topic_id"] and b["cik"] == subject["cik"]
                             and b["symbol"] == subject["symbol"]}
        required = f"sec:{b['cik']}:{b['accession']}"
        proposals = {p["id"]: p for p in previous.get("proposals", [])}
        for proposal in snap.get("pending_proposals", []):
            pid = proposal["proposal_id"]
            first = proposals.get(pid, {})
            proposals[pid] = {
                "id": pid, "seen_at": first.get("seen_at", when),
                "target": proposal["target_claim_id"], "kind": proposal["target_kind"],
                "symbol": proposal["symbol"], "version": proposal.get("base_ledger_version"),
                "evidence": required in proposal["evidence_refs"] and required in b.get("source_ids", []),
                "metric": KEY in proposal["affected_metric_keys"], "status": first.get("status", proposal["status"])}
        observed["proposals"] = list(proposals.values())
        if previous and observed != previous:
            subject.setdefault("version_changes", []).append({"at": when, "previous": previous})
        subject["versions"][sid] = observed


def capture_inbox(state, inbox, when):
    for card in inbox["items"]:
        # Folded cards keep their ID. Count each distinct delivery revision once.
        key = (card["inbox_item_id"], card.get("snapshot_id"), card.get("accession"))
        previous = next((c for c in state["cards"] if tuple(c["key"]) == key), None)
        revised = any(c["key"][0] == key[0] for c in state["cards"])
        current = {"key": list(key), "issuer": card["cik"], "symbol": card.get("symbol"),
                   "topic": card.get("topic_id"), "parent": card.get("parent_snapshot_id"),
                   "impact": card["impact_level"], "claims": card.get("linked_claim_ids", [])}
        if previous:
            if any(previous[k] != v for k, v in current.items()):
                state.setdefault("card_changes", []).append({"at": when, "previous": dict(previous)})
                previous.update(current, revised_at=when)
        else:
            state["cards"].append({**current, "seen_at": when,
                                   "delivered_at": card["updated_at"] if revised else card["created_at"]})


def _valid_parent(subject, sid):
    seen = set()
    while sid != subject["baseline"]["id"]:
        if sid in seen or sid not in subject["versions"] or not subject["versions"][sid]["bound"]:
            return False
        seen.add(sid)
        sid = subject["versions"][sid]["parent"]
    return True


def evaluate(state, plan):
    start, end = state["baseline_at"], state["observed_until"]
    cutoff = min(timestamp(end), timestamp(plan["cutoff"]))
    subjects = state["subjects"]
    records = [row for sub in subjects.values() for row in labels(sub, start, plan)]
    baseline = {acc for sub in subjects.values() for acc in sub["baseline"]["excluded"]}
    lookup = {row["accession"]: row for row in records}
    for sub in subjects.values():
        # Only relevant historical records are needed to classify stale deliveries.
        for candidate in ({c["key"][2] for c in state["cards"]} |
                          {snap["accession"] for snap in sub["versions"].values()}):
            if candidate in sub["baseline"]["excluded"] and candidate not in lookup:
                lookup[candidate] = dict(accession=candidate, company_id=sub["cik"], published_at=None,
                                         accepted_at=sub["baseline"]["accepted_at"][candidate],
                                         should_deliver=None, should_alert=None, should_review=None)
    deliveries, reviews, chains, extra = [], [], [], []
    for i, card in enumerate(state["cards"]):
        _, sid, acc = card["key"]
        sub = subjects.get(card["symbol"])
        snap = sub["versions"].get(sid) if sub else None
        linked = bool(snap and card["issuer"] == sub["cik"] and card["topic"] == sub["baseline"]["topic_id"]
                      and snap["accession"] == acc and snap["parent"] == card["parent"] and _valid_parent(sub, sid))
        deliveries.append(dict(id=str(i), company_id=card["issuer"], accession=acc or "unknown",
                               delivered_at=card["delivered_at"], impact=card["impact"], link_ok=linked))
        if acc in baseline:
            extra.append({"accession": acc, "reason": "pre-window accession or same-filing correction"})
    for symbol, sub in subjects.items():
        for sid, snap in sub["versions"].items():
            acc = snap["accession"]
            target = symbol.lower() + "-yoy-premise"
            proposals = snap["proposals"]
            valid = {p["target"] for p in proposals if p["symbol"] == symbol and p["version"] == 1
                     and p["metric"] and p["status"] == "pending" and p["evidence"]
                     and (p["target"], p["kind"]) in {
                         (target, "confirmed_thesis"), (symbol.lower() + "-sign", "holding_reason")}}
            if not _valid_parent(sub, sid) or not snap.get("source_matches"):
                valid.clear()
            candidates = [card for card, delivery in zip(state["cards"], deliveries)
                          if card["key"][1] == sid and delivery["link_ok"]]
            card = candidates[0] if candidates else None
            source = lookup.get(acc, {}) if acc not in baseline else {}
            metric_ok = None if source.get("new_yoy") is None else (
                snap["yoy"] is not None and Decimal(snap["yoy"]) == Decimal(source["new_yoy"])
                and snap["period_end"] == source["report_date"])
            premise = [p for p in proposals if p["kind"] == "confirmed_thesis" or p["target"] == target]
            for p in premise:
                reviews.append(dict(company_id=sub["cik"], accession=acc, triggered_at=p["seen_at"],
                                    link_ok=p["target"] == target and target in valid and p["evidence"]
                                    and p["metric"] and p["symbol"] == symbol and p["version"] == 1
                                    and p["kind"] == "confirmed_thesis" and metric_ok is not False))
            chain = {"symbol": symbol, "accession": acc, "accepted_at": source.get("accepted_at"),
                     "reference_first_seen_at": source.get("first_reference_at"),
                     "metric_first_verified_at": source.get("metric_first_verified_at"),
                     "check_started_at": snap.get("check_started_at"),
                     "metric_source_matches_filing": snap.get("source_matches"),
                     "snapshot_created_at": snap["created_at"], "snapshot_first_seen_at": snap["seen_at"],
                     "inbox_written_at": card["delivered_at"] if card else None,
                     "inbox_first_readable_at": card["seen_at"] if card else None,
                     "valid_parent_chain": _valid_parent(sub, sid), "metric_match": metric_ok,
                     "expected_premise_review": source.get("should_review"), "premise_review": target in valid,
                     "proposal_first_read_at": min((p["seen_at"] for p in premise), default=None),
                     "holding_review": symbol.lower() + "-sign" in valid, "expected_holding_review": source.get("cross_zero"),
                     "unverified_proposals": len(proposals) - len(valid),
                     "original_ledger_intact": sub["ledger_unchanged"],
                     "card_links_premise": bool(card and target in card["claims"])}
            if source:
                chain["acceptance_to_snapshot_seconds"] = (
                    timestamp(snap["created_at"]) - timestamp(source["accepted_at"])).total_seconds()
            if card and source and timestamp(source["accepted_at"]) <= timestamp(card["delivered_at"]):
                chain["acceptance_to_card_seconds"] = (
                    timestamp(card["delivered_at"]) - timestamp(source["accepted_at"])).total_seconds()
                chain["acceptance_to_first_read_seconds"] = (
                    timestamp(card["seen_at"]) - timestamp(source["accepted_at"])).total_seconds()
                chain["snapshot_to_card_seconds"] = (
                    timestamp(card["delivered_at"]) - timestamp(snap["created_at"])).total_seconds()
            chains.append(chain)
    complete = dict(state["complete"])
    checks = []
    for sub in subjects.values():
        checks.extend(sub["checks"])
        if timestamp(sub["next_due"]) <= timestamp(end):
            checks.append(dict(company_id=sub["cik"], scheduled_at=sub["next_due"],
                               completed_at=None, succeeded=None))
    args = dict(baseline_at=start, observed_until=end, event_cutoff_at=cutoff.isoformat(),
                grace_seconds=plan["grace_seconds"], check_tolerance_seconds=300,
                baseline_accessions=sorted(baseline), completeness=complete, sec_records=list(lookup.values()),
                deliveries=deliveries, reviews=reviews, checks=checks)
    result = score(args)
    periodic = [row for row in records if row["should_deliver"] and timestamp(row["accepted_at"]) <= cutoff]
    for row in periodic:
        candidates = [c for c in chains if c["accession"] == row["accession"] and c["valid_parent_chain"]
                      and subjects[c["symbol"]]["cik"] == row["company_id"]]
        row["detected"] = bool(candidates)
        row["inbox_linked"] = any(c["inbox_written_at"] for c in candidates)
        row["full_review_chain"] = None if row["should_review"] is not True else any(
            c["metric_match"] and c["metric_source_matches_filing"] and c["inbox_written_at"]
            and c["premise_review"] and c["card_links_premise"] and c["original_ledger_intact"]
            and not c["unverified_proposals"] and c["holding_review"] == c["expected_holding_review"]
            for c in candidates)
    result["periodic"] = dict(eligible=len(periodic), detected=sum(r["detected"] for r in periodic),
                              linked=sum(r["inbox_linked"] for r in periodic),
                              full_review_chains=sum(r["full_review_chain"] is True for r in periodic))
    result.update(chains=chains, other_deliveries=extra, independent_index=records,
                  phase="final" if timestamp(end) >= timestamp(plan["stop"]) else "observing",
                  last_reference_at={s: sub.get("reference_at") for s, sub in subjects.items()})
    result["companies"] = {s: {"accession": sub["baseline"]["accession"], "as_of": sub["baseline"]["period_end"],
                                "yoy_pct": sub["baseline"]["yoy"], "independent_yoy_pct": str(rounded(sub["baseline"]["reference"])),
                                "checks": len(sub["checks"]), "next_due": sub["next_due"],
                                **{k: sub.get(k) for k in ("coverage", "latest_check_status", "tracking",
                                                           "ledger_unchanged", "holding_monitoring")}}
                           for s, sub in subjects.items()}
    return result


if __name__ == "__main__":
    import argparse
    import json
    from pathlib import Path

    parser = argparse.ArgumentParser(description="Recompute a private window from frozen evidence, without network access.")
    parser.add_argument("directory", type=Path, help="Private directory with plan.json and state.json")
    directory = parser.parse_args().directory
    print(json.dumps(evaluate(json.loads((directory / "state.json").read_text()),
                              json.loads((directory / "plan.json").read_text())),
                     ensure_ascii=False, indent=2, allow_nan=False))
