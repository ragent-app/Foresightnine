"""Regression checks for the shared continuous publication boundary."""
from concurrent.futures import ThreadPoolExecutor

from tests.test_continuous_research_v1 import env, _create_t0


def _price(snapshot, symbol, value):
    candidate = next(c for c in snapshot["candidates"] if c["symbol"] == symbol)
    return {**candidate["reference_price"], "price_usd": value}


def test_real_head_survives_simulation_and_old_parent_replay(env):
    t0 = _create_t0(env)
    client, headers = env["client"], env["headers"]
    path = f"/v2/research/topics/{env['topic_id']}/continuous"
    payload = {"parent_snapshot_id": t0["snapshot_id"], "as_of": t0["as_of"],
               "trigger_kind": "price_update", "canonical_event_key": "test:real:1",
               "updated_prices": {"BAC": _price(t0, "BAC", "65")}}
    first = client.post(path + "/updates", headers=headers, json=payload)
    assert first.status_code == 200, first.text
    real = first.json()["snapshot"]
    simulation = client.post(path + "/reprice", headers=headers, json={
        "parent_snapshot_id": t0["snapshot_id"], "as_of": t0["as_of"], "is_simulated": True,
        "prices": {"JPM": _price(t0, "JPM", "80")}})
    assert simulation.status_code == 200, simulation.text
    assert simulation.json()["is_simulated"]
    topic = client.get(f"/v2/research/topics/{env['topic_id']}", headers=headers).json()
    assert topic["versions"][-1]["version_id"] == real["version_id"]
    history = client.get(path + "/snapshots", headers=headers).json()
    assert history["latest_snapshot_id"] == real["snapshot_id"]
    replay = client.post(path + "/updates", headers=headers, json=payload).json()
    assert replay["deduplicated"] and replay["snapshot"]["snapshot_id"] == real["snapshot_id"]
    assert len(client.get(f"/v2/research/topics/{env['topic_id']}", headers=headers).json()["versions"]) == len(topic["versions"])


def test_concurrent_distinct_updates_rebase_on_real_head(env):
    t0 = _create_t0(env)
    client, headers = env["client"], env["headers"]
    path = f"/v2/research/topics/{env['topic_id']}/continuous"
    def update(symbol, value):
        return client.post(path + "/updates", headers=headers, json={
            "parent_snapshot_id": t0["snapshot_id"], "as_of": t0["as_of"],
            "trigger_kind": "price_update", "canonical_event_key": "test:" + symbol,
            "updated_prices": {symbol: _price(t0, symbol, value)}})
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda pair: update(*pair), [("JPM", "250"), ("BAC", "65")]))
    assert all(r.status_code == 200 for r in results), [r.text for r in results]
    latest = client.get(path + "/snapshots", headers=headers).json()["latest_snapshot"]
    prices = {c["symbol"]: c["reference_price"]["price_usd"] for c in latest["candidates"]}
    assert prices == {"JPM": "250", "BAC": "65"}


def test_postgres_publication_rollback_and_reopen(tmp_path):
    import os
    import subprocess
    import sys
    import pytest

    dsn = os.environ.get("FORESIGHTNINE_DISPOSABLE_POSTGRES_DSN")
    if not dsn:
        pytest.skip("disposable PostgreSQL not configured")
    from pathlib import Path
    import psycopg
    migration = Path(__file__).resolve().parents[3] / "infra/migrations/001_research_state.sql"
    with psycopg.connect(dsn) as connection:
        connection.execute(migration.read_text())
    script = r'''
import json, os
from uuid import uuid4
import app.main as api
from app.research_continuous import CompanyFactBundleRef, ReferencePriceAnchor, build_initial_continuous_snapshot
from app.research_topics import ResearchInput
state_path = os.environ["CONTINUOUS_TEST_STATE"]
if os.environ["CONTINUOUS_PHASE"] == "start":
    account = "publish-" + uuid4().hex
    topic = api.research_topics.create(account, ResearchInput(question="Compare", source_ids=[]))
    bundle = CompanyFactBundleRef(entity_id="one", cik="1", symbol="ONE", company_name="One", accession="acc-1", form_type="10-Q", period_end_date="2026-01-01", period_label="Q1", disclosed_at="2026-01-02", obtained_at="2026-01-03", content_sha256="12345678", tbvps_reported_usd="100", rotce_pct="15", dividends_per_share_annual_usd="2")
    price = ReferencePriceAnchor(symbol="ONE", price_usd="100", price_date="2026-01-03", status="current_close")
    snap = build_initial_continuous_snapshot(topic_id=topic.topic_id, account_id=account, question="Compare", as_of="2026-01-03", candidates=[(bundle, price)])
    snap = api._publish_initial_continuous_snapshot(snap, note="initial")
    def crash(*args, **kwargs): raise RuntimeError("injected interruption")
    api._emit_continuous_inbox_item = crash
    try:
        api._publish_continuous_update(account, topic.topic_id, as_of="2026-01-04", trigger_kind="price_update", canonical_event_key="evt-1", updated_prices={"ONE":price.model_copy(update={"price_usd":"80", "price_date":"2026-01-04"})})
        raise AssertionError("injected interruption not raised")
    except RuntimeError as error:
        assert str(error) == "injected interruption"
    assert len(api._topic_continuous_snapshots(account, topic.topic_id)) == 1
    assert len(api.research_topics.get(account, topic.topic_id).versions) == 2
    with open(state_path, "w") as f: json.dump({"account":account,"topic":topic.topic_id,"parent":snap.snapshot_id}, f)
else:
    with open(state_path) as f: state = json.load(f)
    account, topic = state["account"], state["topic"]
    if os.environ["CONTINUOUS_PHASE"] == "verify_delivery":
        items = api._account_inbox_items(account)
        assert len(items) == 2 and {i.topic_id for i in items} == set(state["topic_cards"])
        for card in items:
            assert card.snapshot_id == state["topic_cards"][card.topic_id]
            previous, = card.prior_revisions
            assert previous.review_state == ("read" if card.topic_id == topic else "unread")
            assert previous.snapshot_id == card.parent_snapshot_id
            event = api.CONTINUOUS_RESEARCH_SNAPSHOTS.get(card.snapshot_id)
            assert event.account_id == account and event.topic_id == card.topic_id
            assert event.parent_snapshot_id == previous.snapshot_id
            assert card.review_state == "unread"
        raise SystemExit(0)
    parent = api._resolve_parent_continuous_snapshot(account, topic, None)
    assert parent.snapshot_id == state["parent"]
    price = parent.candidates[0].reference_price.model_copy(update={"price_usd":"80", "price_date":"2026-01-04"})
    args = dict(as_of="2026-01-04", trigger_kind="price_update", canonical_event_key="evt-1", updated_prices={"ONE":price})
    first = api._publish_continuous_update(account, topic, **args)
    second = api._publish_continuous_update(account, topic, **args)
    assert second.deduplicated and second.snapshot.snapshot_id == first.snapshot.snapshot_id
    assert len(api._topic_continuous_snapshots(account, topic)) == 2
    assert len(api.research_topics.get(account, topic).versions) == 3
    try: api.research_topics.get("different-account", topic)
    except Exception: pass
    else: raise AssertionError("cross-account access")

    # One filing arrives concurrently for two different topics. Both delivery
    # records and the pre-correction decision must survive a second restart.
    from concurrent.futures import ThreadPoolExecutor
    peer = api.research_topics.create(account, ResearchInput(question="Review", source_ids=[]))
    twin = build_initial_continuous_snapshot(topic_id=peer.topic_id, account_id=account, question="Review",
        as_of="2026-01-04", candidates=[(parent.candidates[0].fact_bundle, price)])
    api._publish_initial_continuous_snapshot(twin, note="other topic")
    ids = (topic, peer.topic_id)
    def file(tid):
        bundle = parent.candidates[0].fact_bundle.model_copy(update={
            "accession": "acc-2", "content_sha256": revision * 64, "dividends_per_share_annual_usd": revision})
        return api._publish_continuous_update(account, tid, as_of="2026-01-05", trigger_kind="filing_update",
            canonical_event_key="sec:acc-2", updated_bundles={"ONE": bundle})
    revision = "3"
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(file, [*ids, *ids]))
    assert sum(r.deduplicated for r in results) == 2
    cards = api._account_inbox_items(account)
    assert len(cards) == 2
    for card in cards:
        if card.topic_id == topic:
            api.CHANGE_INBOX_ITEMS.put(card.inbox_item_id, card.model_copy(update={"review_state":"read"}))
    revision = "4"
    state["topic_cards"] = {tid: file(tid).snapshot.snapshot_id for tid in ids}
    with open(state_path, "w") as f: json.dump(state, f)
'''
    base = dict(os.environ, FORESIGHTNINE_STORAGE_MODE="postgres", FORESIGHTNINE_POSTGRES_DSN=dsn,
                PYTHONDONTWRITEBYTECODE="1", CONTINUOUS_TEST_STATE=str(tmp_path / "state.json"))
    for phase in ("start", "recover", "verify_delivery"):
        subprocess.run([sys.executable, "-c", script], env={**base, "CONTINUOUS_PHASE": phase}, check=True)


def test_future_price_rejected_and_previous_version_kept(env):
    t0 = _create_t0(env)
    client, headers = env["client"], env["headers"]
    path = f"/v2/research/topics/{env['topic_id']}/continuous"
    future_price = {**_price(t0, "JPM", "200"), "price_date": "2099-01-01"}
    response = client.post(path + "/updates", headers=headers, json={
        "as_of": t0["as_of"], "trigger_kind": "price_update", "updated_prices": {"JPM": future_price}})
    assert response.status_code == 422
    assert client.get(path + "/snapshots", headers=headers).json()["latest_snapshot_id"] == t0["snapshot_id"]


def test_late_correction_records_event_without_replacing_current_facts(env):
    t0 = _create_t0(env)
    client, headers = env["client"], env["headers"]
    path = f"/v2/research/topics/{env['topic_id']}/continuous"
    current = next(c for c in t0["candidates"] if c["symbol"] == "JPM")["fact_bundle"]
    correction = {**current, "period_end_date": "2024-06-30", "period_label": "2024-Q2",
                  "accession": "historical-correction", "content_sha256": "deadbeef1234"}
    response = client.post(path + "/updates", headers=headers, json={
        "as_of": t0["as_of"], "trigger_kind": "filing_update", "canonical_event_key": "sec:historical-correction",
        "updated_bundles": {"JPM": correction}})
    assert response.status_code == 200, response.text
    result = response.json()["snapshot"]
    assert result["parent_snapshot_id"] == t0["snapshot_id"]
    assert next(c for c in result["candidates"] if c["symbol"] == "JPM")["fact_bundle"]["accession"] == current["accession"]
    assert "sec:historical-correction" in result["source_event_keys"]
    assert "Historical correction recorded" in result["update_diff"]["explanation"]
