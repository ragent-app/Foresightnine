"""Stage exits. All inputs are development fixtures, independent holdout excluded."""
from datetime import datetime, timezone
from decimal import Decimal

import pytest

import app.main as api
from app.research_continuous import (
    apply_continuous_update, build_pinned_snapshot_context, render_continuous_snapshot_markdown,
    compute_bank_holding_period_scenarios,
)
from app.research_judgments import CASH, GROWTH
from app.research_sources import SourceInput, SourcePermissions
from app.research_thesis_ledger import build_thesis_draft_from_continuous_snapshot
from tests.test_continuous_attribution_evidence import corp
from tests.test_continuous_decision_boundaries import _cached_news_receipt
from tests.test_continuous_followup import _run
from tests.test_continuous_ranking import build, item
from tests.test_continuous_research_v1 import env, _create_t0, _bundle_from_manifest
from tests.test_decision_integrity_v1 import decide


def test_rounding_must_not_hide_zero_denominator():
    bundle, quote = item("A", 100)
    scenarios, _, gaps = compute_bank_holding_period_scenarios(bundle, quote, coe_pct="3.501", terminal_g_pct="3")
    assert not scenarios and "upside_valid_cost_of_equity" in gaps


def test_loss_pair_and_missing_peer_cannot_be_preferred_or_interrupt(monkeypatch):
    a, ap = corp("A", "5")
    b, bp = corp("B", "4")
    initial = build([(a, ap), (b, bp)])
    assert all(Decimal(c.scenarios[0].total_return_pct) < 0 for c in initial.candidates)
    final, _ = apply_continuous_update(initial, as_of=initial.as_of, trigger_kind="price_update",
        updated_prices={"A": ap.model_copy(update={"price_usd":"200"})}, comparison_baseline=initial)
    assert final.update_diff.ranking_changed
    monkeypatch.setattr(api, "_tracking_reasons_for_topic", lambda *_: {"A": ["holding"]})
    iid = api._emit_continuous_inbox_item("a", "t", initial, final)
    alert = api.CHANGE_INBOX_ITEMS.get(iid)
    assert alert.impact_level == "medium" and "relative_opportunity" not in alert.scorecard_diff
    assert alert.scorecard_diff["scenario_comparison"]["scope"] == "illustrative"
    c, _ = corp("C", "12")
    partial = build([(a, ap), (b, bp), (c, None)])
    assert partial.comparison_status == "partial"
    assert next(j for j in partial.judgments if j.symbol == "C").comparison_scope == "unavailable"
    tied = build([corp("X", "4"), corp("Y", "4")])
    assert len(tied.ranking_groups[0]) == 2
    for s in (initial, final, partial, tied):
        assert all(c.recommendation_tier == "needs_verification" for c in s.candidates)
        assert all(j.recommendation_status == "needs_verification" for j in s.judgments)


def operating(period, fcf, acc):
    bundle, price = corp("BIZ", fcf)
    return bundle.model_copy(update={"accession": acc, "period_end_date": period, "period_label": period,
        "revenue_yoy_pct": "5", "source_ids": ["sec:1:" + acc, "sec:1:prior"],
        "metric_provenance": {k: {"source":"sec_companyfacts", "unit": unit, "period_end":period,
            "formula":"same basis", "accessions":acc + ",prior"} for k, unit in [(CASH, "USD/share"), (GROWTH, "percent")]}}), price


def test_cash_conversion_needs_comparable_evidence_and_survives_price_updates():
    first, quote = operating("2025-06-30", "8", "first")
    second, _ = operating("2025-09-30", "7", "second")
    initial = api.build_initial_continuous_snapshot(account_id="a", topic_id="t",
        question="服务收入增长能否稳定转化为每股现金流，如何估值？", as_of="2025-11-01", candidates=[(first, quote)])
    j0 = initial.judgments[0]
    assert "服务收入" in j0.subject and j0.assumptions and "合并营收" in j0.statement and any("服务增长" in g for g in j0.gaps)
    updated, _ = apply_continuous_update(initial, as_of=initial.as_of, trigger_kind="filing_update",
        updated_bundles={"BIZ": second})
    current = updated.judgments[0]
    assert current.status == "weakened" and current.judgment_id == j0.judgment_id
    assert current.review_required and current.prior_statement == j0.statement
    assert current.metric_sources[CASH] == ["sec:1:second", "sec:1:prior"]
    assert updated.update_diff.metric_changes[0].source_ids == current.metric_sources[CASH]
    assert build_pinned_snapshot_context(updated)["judgments"][0]["statement"] == current.statement
    draft = build_thesis_draft_from_continuous_snapshot(account_id="a", topic_id="t", snapshot=updated)
    assert current.statement in draft.claims[0].statement
    assert draft.claims[0].claim_id == "clm_" + current.judgment_id
    prior = updated
    for value in ("125", "90"):
        new, _ = apply_continuous_update(prior, as_of=prior.as_of, trigger_kind="price_update",
            updated_prices={"BIZ":quote.model_copy(update={"price_usd":value})})
        j = new.judgments[0]
        assert j.change_kind == "price_only" and j.status == "unchanged"
        assert j.statement == current.statement and j.previous_version_id == prior.snapshot_id
        assert j.operating_version_id == updated.snapshot_id and not j.review_required
        assert j.operating_version_id in render_continuous_snapshot_markdown(new)
        prior = new
    for override in ({"metric_provenance":{}}, {"source_ids":[]}, {CASH:None}):
        unknown, _ = apply_continuous_update(initial, as_of=initial.as_of, trigger_kind="filing_update",
            updated_bundles={"BIZ":second.model_copy(update=override)})
        assert unknown.judgments[0].change_kind == "evidence_gap" and unknown.judgments[0].review_required
    only_time = first.model_copy(update={"obtained_at":"2026-01-01", "historical_reconstruction":True})
    assert first.material() == only_time.material()


def confirm(env, statement):
    parts = [dict(claim_id="rotce", pillar="margin", symbol="JPM", statement=statement,
        evidence_refs=[f"original-{i}" for i in range(12)],
        invalidation_condition="Review below threshold", watch_triggers=[dict(kind="metric_rule",
            description="Threshold", metric_key="rotce_pct", operator="<", threshold_decimal="19")])]
    url = f"/v2/research/topics/{env['topic_id']}"
    response = env["client"].post(url + "/thesis-ledger/confirm", headers=env["headers"],
        json=dict(claims=parts, expected_version=0, request_id="long-original"))
    assert response.status_code == 200, response.text
    return url


@pytest.mark.parametrize("choice", ["accept", "reject", "defer"])
def test_versions_and_user_decision_do_not_truncate_new_evidence(env, choice):
    initial = _create_t0(env)
    client, headers = env["client"], env["headers"]
    original = "持" * 2000
    url = confirm(env, original)
    cutoff = env["manifest"]["cutoffs"]["T1"]["as_of"]
    sid = env["sources"]["jpm_t1"]
    bundle = _bundle_from_manifest(env["manifest"], "JPM_T1_4Q25", source_id=sid, obtained_at=cutoff)
    response = client.post(url + "/continuous/updates", headers=headers,
        json=dict(as_of=cutoff, trigger_kind="filing_update", updated_bundles={"JPM":bundle}))
    assert response.status_code == 200, response.text
    snap = response.json()["snapshot"]
    j = next(row for row in snap["judgments"] if row["symbol"] == "JPM")
    assert j["previous_version_id"] == initial["snapshot_id"] and j["version_id"] == snap["snapshot_id"]
    assert j["affected_claim_ids"] == ["rotce"]
    topic = client.get(url, headers=headers).json()
    head = topic["versions"][-1]
    assert head["continuous_snapshot_id"] == j["version_id"] and head["review"] == "draft"
    assert head["version_id"] == snap["version_id"]
    prop = snap["pending_proposals"][0]
    assert prop["old_statement"] == original and bundle["rotce_pct"] in prop["proposed_statement"]
    assert original not in prop["proposed_statement"] and "Updated premises" not in prop["proposed_statement"]
    result = decide(client, headers, url, snap, prop, choice, choice)
    assert result.status_code == 200, result.text
    latest = client.get(url + "/thesis-ledger", headers=headers).json()["latest_confirmed"]
    if choice == "accept":
        assert latest["version"] == 2 and latest["claims"][0]["statement"] == prop["proposed_statement"]
        assert len(latest["claims"][0]["evidence_refs"]) == 13 and sid in latest["claims"][0]["evidence_refs"]
        revised = {**bundle, "content_sha256":"a"*64, "rotce_pct":"21"}
        correction = client.post(url + "/continuous/updates", headers=headers,
            json=dict(as_of=cutoff, trigger_kind="filing_update", updated_bundles={"JPM":revised}))
        assert correction.status_code == 200, correction.text
        assert correction.json()["snapshot"]["pending_proposals"][0]["prior_decision_proposal_id"] == prop["proposal_id"]
    else:
        assert latest["version"] == 1 and latest["claims"][0]["statement"] == original
        pending = client.get(url + "/continuous/snapshots", headers=headers).json()["pending_proposals"]
        assert len(pending) == int(choice == "defer")


def test_corroborated_qualitative_event_reaches_version_inbox_and_qa_once(env, monkeypatch):
    account, client, headers = env["account_id"], env["client"], env["headers"]
    period = env["manifest"]["verified_metrics"]["JPM_T0_3Q25"]["period_end_date"]
    _cached_news_receipt(period)
    url = "https://www.sec.gov/Archives/edgar/data/19617/000001961725000001/report.htm"
    perms = SourcePermissions(store=True, model_input=True, display=True, export=True)
    def source(text, official):
        return api.research_sources.create(account, SourceInput(title="test", text=text,
            url=url if official else None, kind="official" if official else "user_supplied",
            published_at=datetime(2025, 11, 6, tzinfo=timezone.utc), permissions=perms),
            retrieval_method="sec_filing_html" if official else "user_supplied",
            response_sha256="a" * 64 if official else None)
    original = source(f"For {period}, the company withdrew its guidance.", True)
    lead = source(f"For {period}, JPM withdrew its guidance.\n{url}", False)
    topic = client.post("/v2/research/topics", headers=headers, json={"question":"Compare banks",
        "source_ids":[*env["sources"].values(), lead.source_id, original.source_id]}).json()["topic_id"]
    # The generic fixture uploads undated snippets, deliberately ineligible for
    # cutoff-bound model input. Bind the two original statements to SEC IDs.
    env = {**env, "topic_id":topic, "sources":{k: "sec:" + k for k in ("jpm_t0", "bac_t0")}}
    initial = _create_t0(env)
    path = confirm(env, "original premise")
    payload = dict(symbol="JPM", source_id=lead.source_id, original_source_id=original.source_id)
    def check():
        response = client.post(path + "/continuous/news-check", headers=headers, json=payload)
        assert response.status_code == 200, response.text
        return response.json()
    result = check()
    assert result["status"] == "verified", result
    snap = result["snapshot"]
    j = next(row for row in snap["judgments"] if row["symbol"] == "JPM")
    assert j["change_kind"] == "counter_evidence" and j["review_required"]
    assert not snap["update_diff"]["metric_changes"] and not snap["pending_proposals"]
    assert j["affected_claim_ids"] == ["rotce"] and j["previous_version_id"] == initial["snapshot_id"]
    assert check()["status"] == "duplicate"
    items = [i for i in api._account_inbox_items(account) if i.topic_id == topic]
    assert len(items) == 1 and items[0].linked_claim_ids == ["rotce"]
    assert items[0].snapshot_id == j["version_id"] and items[0].scorecard_diff["judgments"][0]["judgment_id"] == j["judgment_id"]
    stored = api.CONTINUOUS_RESEARCH_SNAPSHOTS.get(j["version_id"])
    assert j["judgment_id"] in render_continuous_snapshot_markdown(stored)
    assert client.get(path + "/thesis-ledger", headers=headers).json()["latest_confirmed"]["version"] == 1
    topic_view, context = _run(env, monkeypatch, snap["version_id"])
    assert j["judgment_id"] in context and "withdrew its guidance" in context
    _, restricted = _run(env, monkeypatch, topic_view["versions"][-1]["version_id"], selected=[])
    assert j["judgment_id"] not in restricted and "withdrew its guidance" not in restricted


def test_correction_revisits_only_affected_operating_version_and_supersedes_stale_proposal(env):
    from tests.test_decision_integrity_v1 import setup
    client, headers, url, bundle, snap = setup(env)
    prop = snap["pending_proposals"][0]
    assert decide(client, headers, url, snap, prop, "defer", "defer").status_code == 200
    revised = {**bundle, "counter_evidence":["materially changed evidence"], "content_sha256":"f" * 64}
    res = client.post(url + "/continuous/updates", headers=headers, json=dict(
        trigger_kind="filing_update", as_of=snap["as_of"], updated_bundles={"JPM":revised}))
    assert res.status_code == 200, res.text
    current = res.json()["snapshot"]
    assert not current["pending_proposals"]
    assert decide(client, headers, url, snap, prop, "accept", "stale").status_code == 409
    assert client.get(url+"/thesis-ledger", headers=headers).json()["latest_confirmed"]["version"] == 1
    rows = {j["symbol"]: j for j in current["judgments"]}
    assert rows["BAC"]["change_kind"] == "carried" and not rows["BAC"]["review_required"]
    assert rows["JPM"]["review_required"] and rows["JPM"]["operating_version_id"] == current["snapshot_id"]
    correction = {**revised, "rotce_pct":"14", "content_sha256":"b" * 64}
    changed = client.post(url + "/continuous/updates", headers=headers, json=dict(
        trigger_kind="filing_update", as_of=snap["as_of"], updated_bundles={"JPM":correction})).json()["snapshot"]
    fixed = next(j for j in changed["judgments"] if j["symbol"] == "JPM")
    assert fixed["change_kind"] == "correction" and fixed["previous_version_id"] == current["snapshot_id"]


def test_new_disclosure_cannot_grant_export_rights_to_previous_facts():
    original, _ = operating("2025-06-30", "8", "old")
    replacement, _ = operating("2025-09-30", "7", "current")
    initial = api.build_initial_continuous_snapshot(account_id="a", topic_id="t",
        question="每股现金流是多少？", as_of="2025-11-01",
        candidates=[(original.model_copy(update={"exportable": False}), None)])
    changed, _ = apply_continuous_update(initial, as_of=initial.as_of, trigger_kind="filing_update",
        updated_bundles={"BIZ":replacement})
    assert changed.judgments[0].prior_statement and not changed.exportable


def test_continuous_draft_uses_current_real_judgment_even_with_an_old_dossier(env, monkeypatch):
    t0 = _create_t0(env)
    url = f"/v2/research/topics/{env['topic_id']}"
    monkeypatch.setattr(api, "_latest_locked_dossier_for_topic", lambda *_: pytest.fail("old dossier selected"))
    response = env["client"].post(url+"/thesis-ledger/draft", headers=env["headers"], json={})
    assert response.status_code == 200, response.text
    for j in t0["judgments"]:
        assert any(c["claim_id"] == "clm_" + j["judgment_id"] and j["statement"] in c["statement"]
                   for c in response.json()["claims"])
