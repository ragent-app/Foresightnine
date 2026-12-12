from decimal import Decimal

import pytest

from app.research_continuous import (
    CompanyFactBundleRef, ReferencePriceAnchor, apply_continuous_update,
    build_initial_continuous_snapshot, build_pinned_snapshot_context,
    render_continuous_snapshot_markdown,
)


def item(symbol, price):
    bundle = CompanyFactBundleRef(entity_id=symbol, cik="1", symbol=symbol, company_name=symbol,
        accession="test", form_type="10-Q", period_end_date="2025-09-30", period_label="Q3",
        disclosed_at="2025-10-01", obtained_at="2025-10-01", content_sha256="12345678",
        sector_plugin="v4a_us_major_banks", tbvps_reported_usd="100", rotce_pct="15",
        dividends_per_share_annual_usd="2")
    quote = ReferencePriceAnchor(symbol=symbol, price_usd=str(price), status="current_close") if price else None
    return bundle, quote


def build(items):
    return build_initial_continuous_snapshot(topic_id="t", account_id="a", question="Compare", as_of="2025-11-01", candidates=items)


@pytest.mark.parametrize("count", range(2, 7))
def test_reprice_each_candidate_matches_independent_full_rebuild(count):
    items = [item(chr(65 + i), 100 + i * 10) for i in range(count)]
    initial = build(items)
    for index, (bundle, price) in enumerate(items):
        for new_price in ("99.99", "200.00", "50.00"):
            replacement = price.model_copy(update={"price_usd": new_price})
            update, _ = apply_continuous_update(initial, as_of="2025-11-01", trigger_kind="price_update", updated_prices={bundle.symbol: replacement})
            rebuilt = build([(b, replacement if i == index else p) for i, (b, p) in enumerate(items)])
            assert update.ranking_groups == rebuilt.ranking_groups
            assert update.ranking_scope == rebuilt.ranking_scope
            assert [c.recommendation_tier for c in update.candidates] == [c.recommendation_tier for c in rebuilt.candidates]
            assert all(c.recommendation_tier == "needs_verification" for c in update.candidates)


def test_ties_partial_single_and_rename_have_honest_scope():
    tied = build([item("B", 100), item("A", 100), item("C", None)])
    assert tied.ranking_groups == [["A", "B"]]
    assert tied.ranking_scope == "partial"
    assert "A = B" in render_continuous_snapshot_markdown(tied)
    assert build_pinned_snapshot_context(tied)["ranking_scope"] == "partial"
    renamed = build([item("Y", 100), item("Z", 100)])
    assert renamed.ranking_groups == [["Y", "Z"]]
    assert all(c.recommendation_tier == "needs_verification" for c in renamed.candidates)
    single = build([item("A", 100)])
    assert single.ranking_groups == [["A"]]
    assert not [f for f in single.flip_conditions if f.kind == "price_threshold"]


def test_report_explains_attribution_for_actual_horizon_and_absent_decision():
    initial = build_initial_continuous_snapshot(
        topic_id="t", account_id="a", question="Compare over two years", as_of="2025-11-01",
        horizon_months=24, candidates=[item("A", 100), item("B", 120)],
    )
    updated, _ = apply_continuous_update(
        initial, as_of="2025-11-02", trigger_kind="price_update", updated_prices={"B": item("B", 80)[1]},
    )
    report = render_continuous_snapshot_markdown(updated, baseline=initial)
    assert "24m Base Return" in report and "1Y" not in report
    assert "24m base total return" in updated.update_diff.assumption_impacts[0]
    change = next(row for row in updated.update_diff.dual_price_decompositions if row.symbol == "B")
    assert change.price_effect_pp is not None and Decimal(change.price_effect_pp) > 0
    assert "$120 → $80" in report and f"基本面贡献 0.00，股价贡献 {change.price_effect_pp}" in report
    assert "披露不能单独核实行情" in report and "当前快照没有待确认" in report


def test_losing_a_comparable_candidate_is_not_a_flip():
    initial = build([item("A", 100), item("B", 120)])
    revised = initial.candidates[1].fact_bundle.model_copy(update={"dividends_per_share_annual_usd": None})
    updated, _ = apply_continuous_update(initial, as_of="2025-11-01", trigger_kind="filing_update", updated_bundles={"B": revised})
    assert updated.ranking_scope == "partial"
    assert updated.update_diff.conclusion_changed
    assert not updated.update_diff.ranking_changed
    assert "scope changed" in updated.update_diff.explanation
    assert "基本面贡献 待核实，股价贡献 待核实" in render_continuous_snapshot_markdown(updated)


@pytest.mark.parametrize("status", ["stale_close", "missing_close"])
def test_unusable_quote_does_not_enter_current_ranking(status):
    a, quote = item("A", 100)
    b, fresh = item("B", 120)
    snapshot = build([(a, quote.model_copy(update={"status": status})), (b, fresh)])
    assert snapshot.ranking_scope == "partial"
    assert snapshot.ranking_order == ["B"]
    assert "reference_price_usd" in next(c for c in snapshot.candidates if c.symbol == "A").missing_inputs


def test_changed_metric_cites_new_source_not_old_disclosure():
    a, quote = item("A", 100)
    a = a.model_copy(update={"source_ids": ["old"]})
    initial = build([(a, quote)])
    revised = a.model_copy(update={"rotce_pct": "14", "source_ids": ["old", "new"]})
    updated, _ = apply_continuous_update(initial, as_of="2025-11-01", trigger_kind="filing_update", updated_bundles={"A": revised})
    change = next(m for m in updated.update_diff.metric_changes if m.metric_name == "ROTCE")
    assert change.source_id == "new"


def test_markdown_includes_source_locations_and_proposal_statements():
    from app.research_continuous import PendingJudgmentProposal
    bundle, quote = item("A", 100)
    bundle = bundle.model_copy(update={"source_ids": ["source-new"], "metric_provenance": {"rotce_pct": {"source_id": "source-new", "location": "page 4"}}})
    snapshot = build([(bundle, quote)]).model_copy(update={"pending_proposals": [PendingJudgmentProposal(
        target_claim_id="claim", symbol="A", old_statement="Original thesis", proposed_statement="Revised thesis",
        rationale="Changed evidence", evidence_refs=["source-new"])]})
    report = render_continuous_snapshot_markdown(snapshot)
    assert "source-new" in report and "page 4" in report
    assert "Original thesis" in report and "Revised thesis" in report
    assert "当前快照没有待确认" not in report


@pytest.mark.parametrize("count", range(2, 7))
def test_background_refresh_each_candidate_matches_full_rebuild(count, monkeypatch):
    """Exercise the subscription fan-out, persisted snapshots and inbox, with no network."""
    from uuid import uuid4
    from fastapi.testclient import TestClient
    import app.main as api

    monkeypatch.setenv("FORESIGHTNINE_LOCAL_AUTH_MODE", "mock")
    api.reset_state()
    client = TestClient(api.app)
    auth = client.post("/v1/auth/local/register", json={"email": f"{uuid4().hex}@example.test", "password": "offline comparison password!"})
    assert auth.status_code in (200, 201), auth.text
    headers = {"Authorization": f"Bearer {auth.json()['access_token']}"}
    account_id = auth.json()["account"]["account_id"]
    try:
        for index in range(count):
            candidates = []
            for i in range(count):
                symbol = chr(65 + i)
                bundle, quote = item(symbol, 100 + 10 * i)
                bundle = bundle.model_copy(update={"cik": f"{i + 1:010d}"})
                quote = quote.model_copy(update={"price_date": "2025-11-01"})
                candidates.append((bundle, quote))
            topic_res = client.post("/v2/research/topics", headers=headers, json={"question": "Offline background comparison"})
            assert topic_res.status_code == 201, topic_res.text
            topic_id = topic_res.json()["topic_id"]
            path = f"/v2/research/topics/{topic_id}/continuous"
            response = client.post(path + "/snapshots", headers=headers, json={"as_of": "2025-11-01", "candidates": [
                {"fact_bundle": b.model_dump(), "reference_price": p.model_dump()} for b, p in candidates]})
            assert response.status_code == 200, response.text
            initial = response.json()
            tracking = client.post(path + "/tracking", headers=headers, json={"enabled": True})
            assert tracking.status_code == 200, tracking.text
            symbol = candidates[index][0].symbol
            subscription = next(api.WATCH_SUBSCRIPTIONS.get(sid) for sid in tracking.json()["subscription_ids"]
                                if api.WATCH_SUBSCRIPTIONS.get(sid).symbol == symbol)
            # Leader moves by a cent without crossing; second ties the leader;
            # each remaining candidate independently passes the leader.
            new_price = "100.01" if index == 0 else "100" if index == 1 else "90"
            bundle, old_price = candidates[index]
            changed_price = old_price.model_copy(update={"price_usd": new_price, "price_date": "2025-11-02"})
            monkeypatch.setattr(api, "_fetch_continuous_candidate_inputs", lambda *args, **kwargs: (bundle, changed_price))
            emitted = api._refresh_continuous_topics_for_subscription(account_id, subscription, new_accessions=[])
            history = client.get(path + "/snapshots", headers=headers)
            assert history.status_code == 200, history.text
            result = history.json()["latest_snapshot"]
            assert result["snapshot_id"] != initial["snapshot_id"]
            rebuilt = build([(b, changed_price if i == index else p) for i, (b, p) in enumerate(candidates)])
            assert result["ranking_groups"] == rebuilt.ranking_groups
            assert result["ranking_scope"] == rebuilt.ranking_scope
            assert {c["symbol"]: c["recommendation_tier"] for c in result["candidates"]} == {
                c.symbol: c.recommendation_tier for c in rebuilt.candidates}
            actual = next(c for c in result["candidates"] if c["symbol"] == symbol)
            expected = next(c for c in rebuilt.candidates if c.symbol == symbol)
            assert actual["scenarios"][0]["total_return_pct"] == expected.scenarios[0].total_return_pct
            assert bool(emitted) == (index != 0)
            if index == 1:
                assert result["ranking_groups"][0] == ["A", "B"]
            if index >= 2:
                assert result["ranking_groups"][0] == [symbol]
            repeated = api._refresh_continuous_topics_for_subscription(account_id, subscription, new_accessions=[])
            again = client.get(path + "/snapshots", headers=headers).json()
            assert repeated == []
            assert again["latest_snapshot"]["snapshot_id"] == result["snapshot_id"]
            assert len(again["snapshots"]) == len(history.json()["snapshots"])
            stopped = client.post(path + "/tracking", headers=headers, json={"enabled": False})
            assert stopped.status_code == 200, stopped.text
    finally:
        api.reset_state()
