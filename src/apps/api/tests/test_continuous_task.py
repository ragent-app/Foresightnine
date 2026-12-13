"""Controlled coordinator tests. No outside fetching, search or model calls."""
import pytest
from app import main as api
from app.research_continuous import CompanyFactBundleRef, ReferencePriceAnchor
from app.research_continuous_coverage import price_state
from tests.test_continuous_research_v1 import env

CUTOFF = "2026-10-20T22:00:00+00:00"
LAUNCH = "/v2/research/continuous/launch"


@pytest.fixture
def observed(env, monkeypatch):
    calls, quotes = [], {"ALP": "120", "BET": "122"}

    def collect(account_id, symbol, **kw):
        assert account_id == env["account_id"]
        calls.append((symbol, kw))
        b = CompanyFactBundleRef(entity_id=symbol, cik=str(ord(symbol[0])).zfill(10), symbol=symbol,
            company_name=symbol, accession=f"q3-{symbol}", form_type="10-Q", period_end_date="2026-09-30",
            period_label="2026Q3", disclosed_at="2026-10-15", obtained_at=CUTOFF,
            content_sha256="abcdefgh", valuation_model="corp_fcf_total_return_v1",
            fcf_per_share_ttm_usd="8", revenue_yoy_pct="10", dividends_per_share_annual_usd="2",
            source_ids=[f"sec:{symbol}"])
        if not kw.get("needs_price", True) or quotes.get(symbol) is None:
            return b, None
        return b, ReferencePriceAnchor(symbol=symbol, price_usd=quotes[symbol], provider="fixture",
            price_date="2026-10-20", status="current_close")

    monkeypatch.setattr(api, "_fetch_continuous_candidate_inputs", collect)
    client = env["client"]
    client.headers.update(env["headers"])
    return client, calls, quotes


def launch(client, **params):
    res = client.post(LAUNCH, json={"symbols": ["ALP"], "as_of": CUTOFF, "question": "ALP 目前值得优先考虑吗", **params})
    assert res.status_code == 200, res.text
    return res.json()["snapshot"]


def test_goal_changes_evidence_not_just_question_and_append_is_versioned(observed):
    client, calls, _ = observed
    src = client.post("/v2/research/sources", json={"title": "Attachment", "text": "ALP dividend and FCF notes.",
        "published_at": "2026-10-12T00:00:00Z", "permissions": {"store": True, "display": True, "model_input": True}}).json()
    params = {"scope": "US", "source_ids": [src["source_id"]], "controls": {"max_model_calls": 0, "max_total_tokens": 0}}
    first = launch(client, auto_track=True, **params)
    assert first["task"]["attachments"][0]["status"] == "lead"
    assert first["task"]["controls"]["max_total_tokens"] == 0 and first["task"]["scope"] == "US"
    assert first["task"]["requested_symbols"] == ["ALP"] and first["task"]["model_calls"] == 0
    assert first["ranking_order"] == ["ALP"] and not first["exportable"]
    dividend = launch(client, **params, question="ALP 现金分红是否安全")
    assert dividend["task"]["goal"] == "dividend_safety"
    assert not dividend["ranking_order"] and not dividend["candidates"][0]["scenarios"]
    assert "4.00 倍" in "".join(dividend["candidates"][0]["decisive_reasons"])
    assert not calls[-1][1]["needs_price"]
    facts = launch(client, question="ALP 的年度股息是多少")
    assert facts["task"]["goal"] == "facts" and not facts["ranking_order"]
    assert not facts["candidates"][0]["scenarios"]
    topic = first["topic_id"]
    response = client.post(LAUNCH, json={"topic_id": topic, "symbols": ["BET"]})
    assert response.status_code == 200, response.text
    revised = response.json()["snapshot"]
    assert revised["parent_snapshot_id"] == first["snapshot_id"] and revised["trigger_kind"] == "candidate_added"
    assert revised["task"]["symbols"] == ["ALP", "BET"] and revised["task"]["controls"] == first["task"]["controls"]
    assert len(revised["ranking_order"]) == 2 and [s for s, _ in calls] == ["ALP", "ALP", "ALP", "BET"]
    history = client.get(f"/v2/research/topics/{topic}/continuous/snapshots").json()
    assert history["snapshots"][0]["task"]["symbols"] == ["ALP"]
    assert len(history["snapshots"]) == 2 and history["tracking_status"] == "tracked"
    assert {s.symbol for s in api._account_subscriptions(first["account_id"]) if s.enabled} == {"ALP", "BET"}
    assert client.post(LAUNCH, json={"topic_id": topic, "symbols": list("CDEFG")}).status_code == 422
    assert client.post(LAUNCH, json={"symbols": list("ABCDEFG")}).status_code == 422
    assert client.post(LAUNCH, json={"symbols": ["ALP"], "source_ids": ["not-my-source"]}).status_code == 404
    assert len(calls) == 4


@pytest.mark.parametrize("restriction", [
    {"discover_sources": False}, {"auto_fetch_official": False}, {"selected_source_ids": []},
    {"max_cost_usd": "0"}, {"max_search_calls": 0}, {"max_elapsed_seconds": 0},
])
def test_explicit_limits_apply_before_fetch_and_across_all_entries(observed, restriction):
    client, calls, _ = observed
    first = launch(client, controls=restriction, auto_track=True)
    assert first["task"]["stop_reason"] and not first["task"]["requested_symbols"]
    assert first["task"]["tracking_requested"]
    assert first["tracking_status"] == "untracked" and not first["ranking_order"]
    path = f"/v2/research/topics/{first['topic_id']}/continuous"
    coverage = client.get(path + "/snapshots").json()["tracking_companies"]
    assert all(row["status"] == "pending_authorization" and row["authorization_reason"] for row in coverage)
    assert client.post(path + "/check-now", json={}).status_code == 409
    assert client.post(path + "/tracking", json={"enabled": True}).status_code == 409
    assert client.post(LAUNCH, json={"topic_id": first["topic_id"], "symbols": ["BET"]}).status_code == 409
    assert calls == []


def test_price_loss_preserves_last_valid_snapshot_and_single_source_recovers(observed, monkeypatch):
    from datetime import datetime
    monkeypatch.setattr(api.lifecycle_clock, "now", lambda: datetime.fromisoformat(CUTOFF))
    client, calls, quotes = observed
    first = launch(client, symbols=["ALP", "BET"], auto_track=True)
    assert "max_cost_usd" not in first["task"]["controls"]
    assert len(calls) == 2 and first["ranking_scope"] == "complete"
    path = f"/v2/research/topics/{first['topic_id']}/continuous"
    quotes["BET"] = quotes["ALP"] = None
    failed = client.post(path + "/check-now", json={"as_of": CUTOFF}).json()
    assert failed["check_status"] == "check_failed" and failed["snapshot"]["snapshot_id"] == first["snapshot_id"]
    history = lambda: client.get(path + "/snapshots").json()
    checks = history()["source_checks"]
    assert {(c["symbol"], c["kind"]) for c in checks} == {(s, k) for s in ("ALP", "BET") for k in ("price", "disclosure", "dividend")}
    assert all(c["status"] == ("missing" if c["kind"] == "price" else "ok") and c["last_successful_at"] for c in checks)
    health = client.get("/v2/research/radar/health").json()
    assert health["degraded_count"] == 2 and health["healthy_count"] == 0
    assert all(any(c["kind"] == "price" and c["status"] == "missing" for c in sub["source_checks"])
               for sub in health["subscriptions"])
    subs = {s.symbol: s for s in api._account_subscriptions(first["account_id"])}
    quotes["ALP"] = "120"
    api._refresh_continuous_topics_for_subscription(first["account_id"], subs["ALP"], new_accessions=[])
    partial = history()
    assert partial["latest_check_status"] == "check_failed" and "BET" in partial["latest_check_error"]
    assert partial["latest_snapshot"]["ranking_order"] == []
    assert partial["latest_snapshot"]["comparison_status"] == "pending"
    assert partial["latest_snapshot"]["last_valid_comparison"]["snapshot_id"] == first["snapshot_id"]
    quotes["BET"] = "122"
    api._refresh_continuous_topics_for_subscription(first["account_id"], subs["BET"], new_accessions=[])
    restored = history()
    assert restored["latest_snapshot"]["ranking_scope"] == "complete"
    assert restored["latest_check_status"] == "checked_changed" and not restored.get("latest_check_error")
    assert all(row["status"] == "ok" for row in restored["source_checks"])
    assert client.get("/v2/research/radar/health").json()["degraded_count"] == 0


def test_quote_cutoff_handles_trading_sessions_and_missing_date():
    # Monday morning in New York: Friday remains the latest settled trading session.
    cutoff = "2026-10-19T14:00:00Z"
    assert price_state("2026-10-16", cutoff, "NYSE", False) == "current_close"
    assert price_state("2026-10-15", cutoff, "NYSE", False) == "stale_close"
    assert price_state("2026-10-19", cutoff, "NYSE", False) == "future_close"
    assert price_state(None, cutoff, "NYSE", False) == "missing_close"


def test_stop_topic_still_explains_ongoing_holding_watch(observed):
    client, _, _ = observed
    first = launch(client, auto_track=True)
    path = f"/v2/research/topics/{first['topic_id']}/continuous"
    position = {"symbol": "ALP", "issuer_id": first["candidates"][0]["cik"],
                "company_name": "ALP", "weight_pct": "12", "is_watchlist": False}
    portfolio = client.put("/v2/research/portfolio", json={"mode": "real", "cache_only": True,
        "auto_watch": True, "positions": [position]})
    assert portfolio.status_code == 200, portfolio.text
    assert client.get(path + "/snapshots").json()["tracking_reasons"]["ALP"] == ["holding", "this_topic"]
    assert client.post(path + "/tracking", json={"enabled": False}).status_code == 200
    after = client.get(path + "/snapshots").json()
    assert after["tracking_status"] == "untracked" and after["tracking_reasons"]["ALP"] == ["holding"]


def test_generated_claims_follow_all_six_companies_and_only_material_price_crossing():
    from app.research_continuous import apply_continuous_update, build_initial_continuous_snapshot
    from app.research_thesis_ledger import build_thesis_draft_from_continuous_snapshot, continuous_claim_inputs
    from tests.test_continuous_ranking import item

    initial = build_initial_continuous_snapshot(topic_id="t", account_id="acct", as_of=CUTOFF,
        question="Compare", candidates=[
            (b, q.model_copy(update={"price_date": CUTOFF[:10]}))
            for i, sym in enumerate("ABCDEF") for b, q in [item(sym, 100 + i * 10)]])
    draft = build_thesis_draft_from_continuous_snapshot(account_id="acct", topic_id="t", snapshot=initial)
    claims = continuous_claim_inputs(draft)
    assert [claim["symbol"] for claim in claims] == list("ABCDEF")
    def proposals(price):
        updated, _ = apply_continuous_update(initial, as_of=CUTOFF, trigger_kind="price_update",
            updated_prices={"F": initial.candidates[-1].reference_price.model_copy(update={"price_usd": price})},
            confirmed_claims=claims)
        return updated.pending_proposals
    assert not proposals(None) and not proposals("149")
    crossing = proposals("99")
    assert len(crossing) == 1 and crossing[0].target_claim_id == draft.claims[-1].claim_id
    assert crossing[0].symbol == "F" and "$150 -> $99" in crossing[0].proposed_statement
    updated, _ = apply_continuous_update(initial, as_of=CUTOFF, trigger_kind="filing_update",
        updated_bundles={"E": initial.candidates[-2].fact_bundle.model_copy(update={"tbvps_reported_usd": "101"})},
        confirmed_claims=claims)
    assert [p.symbol for p in updated.pending_proposals] == ["E"]
    assert "$100 -> $101" in updated.pending_proposals[0].proposed_statement


def test_single_filing_refresh_delivers_and_revises_independent_topic_cards(observed, monkeypatch):
    from datetime import datetime

    monkeypatch.setattr(api.lifecycle_clock, "now", lambda: datetime.fromisoformat(CUTOFF))
    client, calls, _ = observed
    valuation = launch(client, auto_track=True)
    safety = launch(client, auto_track=True, question="ALP 现金分红是否安全")
    account = valuation["account_id"]
    value_id, safety_id = valuation["topic_id"], safety["topic_id"]
    sub, = [s for s in api._account_subscriptions(account) if s.enabled]
    assert set(sub.topic_ids) == {value_id, safety_id}

    collect = api._fetch_continuous_candidate_inputs
    filing = dict(accession="q3-ALP-amended", content_sha256="a" * 64,
                  fcf_per_share_ttm_usd="10", dividends_per_share_annual_usd="2.5")

    def revised_inputs(*args, **kwargs):
        bundle, quote = collect(*args, **kwargs)
        return bundle.model_copy(update=filing), quote

    monkeypatch.setattr(api, "_fetch_continuous_candidate_inputs", revised_inputs)

    def sweep(*, created=0, revised=0):
        calls.clear()
        counts = api._refresh_core_research(account, [sub], {})
        assert not counts.get("failed") and not counts.get("duplicate"), counts
        assert counts["candidate_fetches"] == counts["candidate_reuses"] == 1
        assert [symbol for symbol, _ in calls] == ["ALP"]
        assert counts.get("created", 0) == created and counts.get("revised", 0) == revised, counts
        response = client.get("/v2/research/inbox")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["total_count"] == len(payload["items"]) == 2
        cards = {card["topic_id"]: card for card in payload["items"]}
        assert set(cards) == {value_id, safety_id}
        return cards

    initial = sweep(created=2)
    assert len({card["inbox_item_id"] for card in initial.values()}) == 2
    assert len({card["snapshot_id"] for card in initial.values()}) == 2
    for topic in (valuation, safety):
        card = initial[topic["topic_id"]]
        assert card["topic_question"] == topic["question"]
        assert card["parent_snapshot_id"] == topic["snapshot_id"]
        assert card["event_thread_key"] == "sec:q3-ALP-amended"
        assert card["review_state"] == "unread" and not card["prior_revisions"]
        snap = api.CONTINUOUS_RESEARCH_SNAPSHOTS.get(card["snapshot_id"])
        assert snap.topic_id == topic["topic_id"] and snap.task.goal == topic["task"]["goal"]
        assert (snap.candidates[0].reference_price is not None) == (topic is valuation)
        assert {m.metric_name for m in snap.update_diff.metric_changes} >= {"FCF/Share TTM", "Annual DPS"}

    mark = client.post(f"/v2/research/inbox/{initial[value_id]['inbox_item_id']}/decide",
                       json={"action": "mark_read"})
    assert mark.status_code == 200, mark.text
    read = mark.json()["item"]
    assert read["review_state"] == "read"
    assert sweep() == {value_id: read, safety_id: initial[safety_id]}

    filing.update(content_sha256="b" * 64, fcf_per_share_ttm_usd="9")
    corrected = sweep(revised=2)
    stale = client.post(f"/v2/research/inbox/{initial[value_id]['inbox_item_id']}/decide",
                        json={"action": "mark_read", "expected_snapshot_id": initial[value_id]["snapshot_id"]})
    assert stale.status_code == 409
    assert sweep() == corrected
    for topic_id, card in corrected.items():
        old = initial[topic_id]
        assert card["event_thread_key"] == old["event_thread_key"]
        assert card["inbox_item_id"] == old["inbox_item_id"]
        assert card["snapshot_id"] != old["snapshot_id"] == card["parent_snapshot_id"]
        assert card["review_state"] == "unread"
        prior, = card["prior_revisions"]
        assert prior["snapshot_id"] == old["snapshot_id"]
        assert prior["review_state"] == ("read" if topic_id == value_id else "unread")

    filing.update(content_sha256="c" * 64, revenue_yoy_pct="15")
    revenue = sweep(revised=1)
    assert revenue[safety_id] == corrected[safety_id]
    assert revenue[value_id]["parent_snapshot_id"] == corrected[value_id]["snapshot_id"]
    assert [m["metric_name"] for m in revenue[value_id]["scorecard_diff"]["metric_changes"]] == ["Revenue YoY"]
    assert [row["snapshot_id"] for row in revenue[value_id]["prior_revisions"]] == [
        initial[value_id]["snapshot_id"], corrected[value_id]["snapshot_id"]]


def test_topic_revision_upsert_isolates_raw_cards_accounts_and_historical_decisions():
    from app.research_radar_scheduler import ChangeInboxItem, upsert_inbox_item_with_status

    original = ChangeInboxItem(account_id="owner", topic_id="valuation", cik="0000000065", symbol="ALP",
        source_channel="earnings_delta", event_thread_key="sec:amended", accession="amended",
        headline="ALP", summary="Initial filing", snapshot_id="v1", parent_snapshot_id="base",
        review_state="accepted", user_decision_note="Reviewed v1", resulting_ledger_version=3)
    correction = original.model_copy(update={
        "inbox_item_id": "new", "summary": "Corrected filing", "snapshot_id": "v2", "parent_snapshot_id": "v1",
        "review_state": "unread", "user_decision_note": None, "resulting_ledger_version": None,
    })
    raw = correction.model_copy(update={"inbox_item_id": "raw", "snapshot_id": None, "parent_snapshot_id": None})
    other = original.model_copy(update={"inbox_item_id": "foreign", "account_id": "other"})
    assert upsert_inbox_item_with_status(correction, [raw, other]) == (correction, True, True)
    assert upsert_inbox_item_with_status(raw, [original]) == (raw, True, True)
    latest, created, modified = upsert_inbox_item_with_status(correction, [other, raw, original])
    assert not created and modified and latest.inbox_item_id == original.inbox_item_id
    assert latest.snapshot_id == "v2" and latest.review_state == "unread"
    assert latest.user_decision_note is None and latest.resulting_ledger_version is None
    previous, = latest.prior_revisions
    assert (previous.snapshot_id, previous.parent_snapshot_id, previous.accession) == ("v1", "base", "amended")
    assert (previous.review_state, previous.user_decision_note, previous.resulting_ledger_version) == (
        "accepted", "Reviewed v1", 3)
    decided = latest.model_copy(update={"review_state": "read"})
    for replay in (original, correction):
        assert upsert_inbox_item_with_status(replay, [other, raw, decided]) == (decided, False, False)


def test_publish_failure_does_not_hide_peer_topic_and_retry_delivers_only_once(observed, monkeypatch):
    from datetime import datetime
    monkeypatch.setattr(api.lifecycle_clock, "now", lambda: datetime.fromisoformat(CUTOFF))
    client, _, _ = observed
    first = launch(client, auto_track=True)
    second = launch(client, auto_track=True, question="ALP 现金分红是否安全")
    account = first["account_id"]
    subs = api._account_subscriptions(account)
    publish, fetch = api._publish_continuous_update, api._fetch_continuous_candidate_inputs

    def changed(*args, **kwargs):
        bundle, price = fetch(*args, **kwargs)
        return bundle.model_copy(update={"accession": "new", "content_sha256": "d" * 64,
                                         "dividends_per_share_annual_usd": "3"}), price

    def interrupted(acct, tid, **kwargs):
        if tid == first["topic_id"]:
            raise RuntimeError("interrupted")
        return publish(acct, tid, **kwargs)

    monkeypatch.setattr(api, "_fetch_continuous_candidate_inputs", changed)
    monkeypatch.setattr(api, "_publish_continuous_update", interrupted)
    partial = api._refresh_core_research(account, subs, {})
    assert partial["failed"] == partial["created"] == 1
    assert [row.topic_id for row in api._account_inbox_items(account)] == [second["topic_id"]]
    monkeypatch.setattr(api, "_publish_continuous_update", publish)
    retry = api._refresh_core_research(account, subs, {})
    assert retry["created"] == 1 and not retry.get("revised")
    assert sorted(row.topic_id for row in api._account_inbox_items(account)) == sorted(
        (first["topic_id"], second["topic_id"]))


def test_blocked_supplement_is_distinct_from_missing_but_valid_sec_input_still_works():
    from types import SimpleNamespace
    from app.research_continuous_coverage import checks
    source = SimpleNamespace(open_gaps=["declaration_source_blocked"], dividends_per_share_annual_usd=None)
    def dividend():
        return checks("ALP", CUTOFF, False, None, needs_price=False, bundle=source)[-1]
    assert dividend()["status"] == "blocked"
    source.dividends_per_share_annual_usd = "0"
    assert dividend()["status"] == "ok"
