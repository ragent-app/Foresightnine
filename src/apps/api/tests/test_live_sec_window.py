"""Only the evidence join is under test. No calls or writes to a running service."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    from live_sec_window import capture_inbox, capture_topic, evaluate, extension
finally:
    sys.path.pop(0)

START = "2026-01-01T00:00:00Z"
ACCEPT = "2026-01-02T00:00:00Z"
CHECK = "2026-01-02T00:04:00Z"
CARD = "2026-01-02T00:04:03Z"
READ = "2026-01-02T00:05:00Z"
END = "2026-01-03T00:00:00Z"
PLAN = dict(cutoff=END, stop=END, grace_seconds=3600, eligible=["10-Q", "10-K"], inspection_only=["10-Q/A"])


def scenario():
    baseline = dict(id="initial", excluded=["old"], accepted_at={"old": "2025-11-01T00:00:00Z"},
                    reference=dict(value="2"), topic_id="topic", ledger={"version": 1},
                    accession="old", period_end="2025-09-30", yoy="2.00")
    item = dict(form="10-Q", reportDate="2025-12-31", acceptanceDateTime=ACCEPT,
                seen_at=CHECK, reference=dict(value="-1.125", observed_at=CHECK, period_end="2025-12-31"))
    subject = dict(symbol="AAA", cik="001", baseline=baseline, versions={}, new={"new": item},
                   next_due="2026-01-04T00:00:00Z", checks=[])
    state = dict(baseline_at=START, observed_until=END, subjects={"AAA": subject}, cards=[],
                 complete=dict(sec=True, checks=True, deliveries=True, reviews=True))
    targets = [("aaa-yoy-premise", "confirmed_thesis"), ("aaa-sign", "holding_reason")]
    proposals = [dict(proposal_id=t, target_claim_id=t, target_kind=k, symbol="AAA", base_ledger_version=1,
                      evidence_refs=["sec:001:new"], status="pending", affected_metric_keys=["revenue_yoy_pct"])
                 for t, k in targets]
    b = dict(symbol="AAA", cik="001", source_ids=["sec:001:new"], accession="new", period_end_date="2025-12-31",
             revenue_yoy_pct="-1.13", metric_provenance={"revenue_yoy_pct": dict(
                 unit="percent", source="sec_companyfacts", period_end="2025-12-31", accessions="old,new")})
    snap = dict(snapshot_id="v2", parent_snapshot_id="initial", topic_id="topic", pending_proposals=proposals,
                created_at=CHECK, candidates=[dict(fact_bundle=b)])
    history = dict(topic_id="topic", holding_conditions=[dict(claim_id="aaa-sign", status="monitoring")],
                   tracking_status="tracked", latest_snapshot_id="v2", snapshots=[snap], tracking_companies=[])
    card = dict(inbox_item_id="item", topic_id="topic", parent_snapshot_id="initial", cik="001", symbol="AAA",
                snapshot_id="v2", accession="new", created_at=CARD, linked_claim_ids=["aaa-yoy-premise"],
                impact_level="high")
    return state, history, card


def joined(state, history, card):
    capture_topic(state["subjects"]["AAA"], history, dict(topic_id="topic", latest_confirmed={"version": 1}), READ)
    capture_inbox(state, dict(items=[card]), READ)
    return evaluate(state, PLAN)


def test_independent_event_to_readable_review_and_idempotent_sampling():
    state, history, card = scenario()
    first = joined(state, history, card)
    assert joined(state, history, card) == first
    assert first["periodic"] == dict(eligible=1, detected=1, linked=1, full_review_chains=1)
    assert first["delivery"]["latency_seconds"] == [243]
    assert first["chains"][0]["acceptance_to_first_read_seconds"] == 300
    assert first["review"]["triggered_events"] == 1
    assert first["high_impact"]["precision"] == 1


def test_mismatched_parent_never_completes_chain():
    state, history, card = scenario()
    card["parent_snapshot_id"] = "unrelated"
    out = joined(state, history, card)
    assert out["periodic"]["detected"] == 1 and out["periodic"]["linked"] == 0
    assert out["delivery"]["wrong_association"] == 1
    assert out["high_impact"]["precision"] == 0


def test_lagging_companyfacts_and_unmatched_source_do_not_confirm_review():
    state, history, card = scenario()
    state["subjects"]["AAA"]["new"]["new"]["reference"]["value"] = None
    history["snapshots"][0]["candidates"][0]["fact_bundle"]["metric_provenance"] = {}
    out = joined(state, history, card)
    assert out["high_impact"]["precision"] is None
    assert out["review"]["triggered_events"] == 0
    assert not out["chains"][0]["metric_source_matches_filing"]


def test_index_keeps_first_seen_and_detects_missing_history():
    rows = dict(accessionNumber=["new", "old"], acceptanceDateTime=[ACCEPT, START], form=["10-Q", "10-K"],
                reportDate=["2025-12-31", "2025-09-30"], filingDate=["2026-01-02", "2026-01-01"], items=["", ""])
    index = dict(filings=dict(recent=rows))
    records = extension(index, {}, {"old"}, CHECK)
    assert list(records) == ["new"]
    assert extension(index, records, {"old"}, READ)["new"]["seen_at"] == CHECK
    with pytest.raises(ValueError, match="baseline"):
        extension(index, {}, {"absent"}, READ)


def test_companyfacts_backfill_keeps_first_visibility_and_updates_claims():
    state, history, card = scenario()
    index = dict(filings=dict(recent=dict(accessionNumber=["new", "old"], acceptanceDateTime=[ACCEPT, START],
        form=["10-Q", "10-K"], reportDate=["", "2025-09-30"], filingDate=["2026-01-02", "2026-01-01"], items=["", ""])))
    previous = extension(index, {}, {"old"}, CHECK)
    index["filings"]["recent"]["reportDate"][0] = "2025-12-31"
    new = extension(index, previous, {"old"}, READ)["new"]
    assert new["reportDate"] == "2025-12-31" and new["seen_at"] == CHECK and not new["conflict"]
    subject = state["subjects"]["AAA"]
    pending = history["snapshots"][0].pop("pending_proposals")
    capture_topic(subject, history, dict(topic_id="topic", latest_confirmed={"version": 1}), CHECK)
    capture_inbox(state, dict(items=[dict(card, linked_claim_ids=[], impact_level="medium")]), CARD)
    history["snapshots"][0]["pending_proposals"] = pending
    out = joined(state, history, card)
    assert out["delivery"]["duplicates"] == 0
    assert out["chains"][0]["snapshot_first_seen_at"] == CHECK
    assert out["chains"][0]["proposal_first_read_at"] == READ
    assert out["periodic"]["full_review_chains"] == 1


def test_claim_citing_unrelated_bundle_source_is_an_invalid_trigger():
    state, history, card = scenario()
    snap = history["snapshots"][0]
    snap["candidates"][0]["fact_bundle"]["source_ids"].append("sec:001:old")
    snap["pending_proposals"][0]["evidence_refs"] = ["sec:001:old"]
    out = joined(state, history, card)
    assert out["review"]["invalid_triggers"] == 1
    assert out["review"]["precision"] == 0
    assert out["periodic"]["full_review_chains"] == 0
