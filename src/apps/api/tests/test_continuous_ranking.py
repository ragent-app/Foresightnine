from datetime import datetime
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
    quote = ReferencePriceAnchor(symbol=symbol, price_usd=str(price), price_date="2025-10-31", status="current_close") if price else None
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
    assert updated.ranking_scope == "unavailable" and updated.comparison_status == "pending"
    assert updated.update_diff.conclusion_changed
    assert not updated.update_diff.ranking_changed
    assert updated.last_valid_comparison.snapshot_id == initial.snapshot_id
    assert "暂不能判断相对优劣" in updated.update_diff.explanation
    assert "基本面贡献 待核实，股价贡献 待核实" in render_continuous_snapshot_markdown(updated)


def test_missing_declared_dividend_does_not_imply_a_winner():
    a, quote = item("A", 100)
    b, other = item("B", 120)
    missing = {"dividends_per_share_annual_usd": None}
    incomplete = (b.model_copy(update=missing), other)
    empty = build([(a.model_copy(update=missing), quote), incomplete])
    assert not empty.ranking_order
    assert any("暂不能比较" in w for w in empty.comparability_warnings)
    initial = build([(a, quote), incomplete])
    update, _ = apply_continuous_update(initial, as_of="2025-11-01", trigger_kind="price_update",
        updated_prices={"A": quote.model_copy(update={"price_usd": "101"})})
    assert update.ranking_scope == "unavailable" and update.comparison_status == "pending"
    assert [(f.kind, f.target_symbol) for f in update.flip_conditions] == [("disclosure_event", "B")]
    assert "暂不能判断相对优劣" in update.update_diff.explanation
    assert "ranking maintained" not in update.update_diff.explanation
    assert "支付额不能代替宣告额" in render_continuous_snapshot_markdown(update)


@pytest.mark.parametrize("status", ["stale_close", "missing_close"])
def test_unusable_quote_does_not_enter_current_ranking(status):
    a, quote = item("A", 100)
    b, fresh = item("B", 120)
    snapshot = build([(a, quote.model_copy(update={"status": status})), (b, fresh)])
    assert snapshot.ranking_scope == "unavailable" and snapshot.comparison_status == "pending"
    assert not snapshot.ranking_order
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
def test_background_refresh_each_candidate_matches_full_rebuild(count, monkeypatch, allow_synthetic_continuous_inputs):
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
    monkeypatch.setattr(api.lifecycle_clock, "now", lambda: datetime.fromisoformat("2025-11-01T22:00:00+00:00"))
    try:
        for index in range(count):
            candidates = []
            for i in range(count):
                symbol = chr(65 + i)
                bundle, quote = item(symbol, 100 + 10 * i)
                bundle = bundle.model_copy(update={"cik": f"{i + 1:010d}"})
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
            changed_price = old_price.model_copy(update={"price_usd": new_price})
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


def quote_on(symbol, value, day="2025-11-03", **updates):
    return item(symbol, value)[1].model_copy(update={"price_date": day, **updates})


def revalue(parent, prices, as_of="2025-11-03", **kwargs):
    return apply_continuous_update(parent, as_of=as_of, trigger_kind="price_update", updated_prices=prices, **kwargs)[0]


@pytest.mark.parametrize("order", ["AB", "BA"])
@pytest.mark.parametrize(("final_a", "groups", "changed"), [
    (80, [["A"], ["B"]], False), (90, [["A", "B"]], True), (100, [["B"], ["A"]], True),
])
def test_staggered_quotes_compare_against_last_aligned_group_after_reload(order, final_a, groups, changed):
    start = build([item("A", 100), item("B", 110)])
    ticks = {"A": quote_on("A", final_a), "B": quote_on("B", 90)}
    mid = revalue(start, {order[0]: ticks[order[0]]})
    assert mid.comparison_status == "pending" and mid.ranking_scope == "unavailable"
    assert not mid.ranking_groups and not mid.ranking_order and not mid.flip_conditions
    assert not mid.update_diff.ranking_changed and not mid.update_diff.comparison_scope_changed
    assert all(not c.relative_to for c in mid.candidates)
    assert mid.last_valid_comparison.snapshot_id == start.snapshot_id
    assert mid.last_valid_comparison.price_date == "2025-10-31"
    assert order[1] in " ".join(mid.comparison_issues)
    assert all(not d.ranking_groups_at_new_price for d in mid.update_diff.dual_price_decompositions)
    ctx = build_pinned_snapshot_context(mid)
    assert ctx["last_valid_comparison"]["snapshot_id"] == start.snapshot_id
    assert not ctx["ranking_order"] and not ctx["ranking_groups"]
    assert ctx["comparison_status"] == "pending" and ctx["ranking_scope"] == "unavailable"
    report = render_continuous_snapshot_markdown(mid)
    assert "上次完整真实比较" in report and "暂不发布排序" in report
    assert "ranking maintained" not in report and "B > A" not in report
    mid = type(mid).model_validate_json(mid.model_dump_json())
    end = revalue(mid, {order[1]: ticks[order[1]]})
    assert end.comparison_status == "complete" and end.ranking_groups == groups
    assert end.last_valid_comparison.snapshot_id == end.snapshot_id
    assert end.parent_snapshot_id == mid.snapshot_id
    assert end.update_diff.comparison_baseline_id == end.comparison_baseline_id == start.snapshot_id
    assert end.update_diff.old_ranking_groups == start.ranking_groups
    assert end.update_diff.ranking_changed is changed
    assert not end.update_diff.comparison_became_available
    assert not end.update_diff.comparison_scope_changed
    assert all(not d.ranking_groups_at_old_price for d in end.update_diff.dual_price_decompositions)
    assert end.flip_conditions
    assert start.snapshot_id in render_continuous_snapshot_markdown(end)
    late = revalue(end, {"B": quote_on("B", 110, "2025-10-31")})
    assert late.update_diff.check_status == "checked_unchanged"
    assert late.ranking_groups == end.ranking_groups


@pytest.mark.parametrize("field,value", [
    ("split_basis", "unknown"), ("split_basis", "unadjusted"), ("dividend_basis", "paid"),
    ("price_date", None), ("price_date", "2025-11-04"), ("published_at", "2025-11-05T11:02:05Z"),
])
def test_price_metadata_blocks_ranking_even_if_amount_unchanged(field, value):
    start = build([item("A", 100), item("B", 110)])
    revised = item("B", 110)[1].model_copy(update={field: value})
    blocked = revalue(start, {"B": revised}, as_of=start.as_of)
    assert blocked.comparison_status == "pending" and blocked.comparison_issues
    assert not blocked.ranking_order and not blocked.flip_conditions
    assert not blocked.update_diff.ranking_changed
    assert blocked.update_diff.affected_symbols == ["B"]
    assert blocked.last_valid_comparison == start.last_valid_comparison


def test_partial_comparison_uses_aligned_subset_only_and_retains_full_reference():
    start = build([item("A", 100), item("B", 110), item("C", 120)])
    partial = revalue(start, {"A": quote_on("A", 100), "C": quote_on("C", 80)})
    assert partial.comparison_status == partial.ranking_scope == "partial"
    assert partial.ranking_groups == [["C"], ["A"]]
    assert partial.last_valid_comparison == start.last_valid_comparison
    assert not partial.flip_conditions and not partial.update_diff.ranking_changed
    assert "仅在可比子集" in partial.update_diff.explanation
    assert not next(c for c in partial.candidates if c.symbol == "B").relative_to
    end = revalue(partial, {"B": quote_on("B", 110)})
    assert end.update_diff.ranking_changed
    assert end.update_diff.comparison_baseline_id == start.snapshot_id


def test_first_comparison_and_changed_universe_or_basis_do_not_count_as_flips():
    missing = build([item("A", 100), item("B", None)])
    ready = revalue(missing, {"B": item("B", 90)[1]}, as_of=missing.as_of)
    assert ready.update_diff.comparison_became_available
    assert not ready.update_diff.ranking_changed and not ready.update_diff.comparison_baseline_id
    assert "已可比较" in ready.update_diff.explanation
    c, quote = item("C", 75)
    larger, _ = apply_continuous_update(ready, as_of=ready.as_of, trigger_kind="candidate_added",
                                        updated_bundles={"C": c}, updated_prices={"C": quote})
    assert larger.update_diff.comparison_scope_changed and not larger.update_diff.ranking_changed
    assert not larger.update_diff.comparison_baseline_id
    revised = revalue(larger, {sym: quote_on(sym, val, split_basis="unadjusted")
                               for sym, val in (("A", 90), ("B", 120), ("C", 110))})
    assert revised.update_diff.comparison_scope_changed and not revised.update_diff.ranking_changed
    assert revised.last_valid_comparison.split_basis == "unadjusted"


def test_simulation_and_stale_closes_cannot_replace_last_real_comparison():
    start = build([item("A", 100), item("B", 110)])
    sim, _ = apply_continuous_update(start, as_of="2025-10-31", trigger_kind="price_control_sim",
        updated_prices={"B": quote_on("B", 75, "2025-10-31", is_simulated=True)})
    assert sim.comparison_status == "simulation" and sim.update_diff.ranking_changed
    assert sim.last_valid_comparison == start.last_valid_comparison and not sim.flip_conditions
    stale = revalue(start, {"A": item("A", 90)[1]})
    assert stale.comparison_status == "pending" and not stale.ranking_groups
    assert stale.last_valid_comparison == start.last_valid_comparison
    bundle = start.candidates[0].fact_bundle.model_copy(update={"revised_at": "2025-11-03T22:00:00Z"})
    future, _ = apply_continuous_update(start, as_of=start.as_of, trigger_kind="filing_update", updated_bundles={"A": bundle})
    assert future.comparison_status == "pending" and not future.ranking_order


@pytest.mark.parametrize("order,final_a,missing", [
    ("AB", 80, False), ("BA", 80, False),  # Would flip twice if the first tick were published.
    ("AB", 100, False), ("BA", 100, False),  # The final tick can be an unchanged price on a new day.
    ("BA", 100, True),  # A failed quote, recovered independently after its peer has already updated.
])
def test_staggered_background_delivery_is_per_comparison(order, final_a, missing, monkeypatch, allow_synthetic_continuous_inputs):
    from uuid import uuid4
    from fastapi.testclient import TestClient
    import app.main as api

    monkeypatch.setenv("FORESIGHTNINE_LOCAL_AUTH_MODE", "mock")
    client = TestClient(api.app)
    auth = client.post("/v1/auth/local/register", json={"email": f"{uuid4().hex}@example.test",
                       "password": "offline staggered comparison!"}).json()
    client.headers.update({"Authorization": "Bearer " + auth["access_token"]})
    uid = auth["account"]["account_id"]
    topic = client.post("/v2/research/topics", json={"question": "Compare A and B"}).json()["topic_id"]
    path = f"/v2/research/topics/{topic}/continuous"
    bundles = {s: item(s, 100)[0].model_copy(update={"cik": str(i).zfill(10)}) for i, s in enumerate("AB", 1)}
    initial = client.post(path + "/snapshots", json={
        "as_of": "2025-10-31T22:00:00Z",
        "candidates": [{"fact_bundle": b.model_dump(), "reference_price": item(s, v)[1].model_dump()}
                       for (s, b), v in zip(bundles.items(), [100, 110])],
    }).json()
    assert initial["ranking_order"] == ["A", "B"]
    client.post(path + "/tracking", json={"enabled": True}).raise_for_status()
    subscriptions = {s.symbol: s for s in api._account_subscriptions(uid)}
    monkeypatch.setattr(api.lifecycle_clock, "now", lambda: datetime.fromisoformat("2025-11-03T22:00:00Z"))

    def deliver(symbol, price):
        monkeypatch.setattr(api, "_fetch_continuous_candidate_inputs", lambda *a, **kw: (bundles[symbol], price))
        return api._refresh_continuous_topics_for_subscription(uid, subscriptions[symbol], new_accessions=[])

    ticks = {"A": quote_on("A", final_a), "B": quote_on("B", 90)}
    assert not deliver(order[0], ticks[order[0]])
    if missing:
        assert not deliver(order[1], None)
    mid = client.get(path + "/snapshots").json()["latest_snapshot"]
    assert mid["comparison_status"] == "pending" and not mid["ranking_order"]
    assert not client.get("/v2/research/inbox").json()["items"]
    emitted = deliver(order[1], ticks[order[1]])
    final = client.get(path + "/snapshots").json()["latest_snapshot"]
    assert final["comparison_status"] == "complete"
    assert final["update_diff"]["comparison_baseline_id"] == initial["snapshot_id"]
    changed = final_a == 100
    assert final["ranking_order"] == (["B", "A"] if changed else ["A", "B"])
    assert final["update_diff"]["ranking_changed"] is changed
    assert len(emitted) == int(changed)
    assert not deliver(order[1], ticks[order[1]])
    assert not deliver("B", quote_on("B", 110, "2025-10-31"))
    assert client.get(path + "/snapshots").json()["latest_snapshot_id"] == final["snapshot_id"]
    cards = client.get("/v2/research/inbox").json()["items"]
    assert [c["inbox_item_id"] for c in cards] == emitted
    if changed:
        assert cards[0]["topic_id"] == topic and cards[0]["snapshot_id"] == final["snapshot_id"]
        assert cards[0]["parent_snapshot_id"] == mid["snapshot_id"]
        assert "排序变化" in cards[0]["headline"]
