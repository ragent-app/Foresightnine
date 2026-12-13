from app.research_radar_scheduler import FilingWatchSubscription, update_tracking_reasons
import app.main as api
from app.research_continuous_task import ContinuousTask
from app.research_continuous import build_initial_continuous_snapshot
from app.research_continuous_coverage import SourceCheck
from tests.test_continuous_tracking_regressions import state


def test_each_topic_keeps_its_own_frequency_and_lookback():
    sub = FilingWatchSubscription(account_id="a", cik="1", enabled=False)
    sub = update_tracking_reasons(sub, topic_id="fast", topic_enabled=True, lookback_days=60, check_interval_minutes=5)
    sub = update_tracking_reasons(sub, topic_id="slow", topic_enabled=True, lookback_days=30, check_interval_minutes=360)
    assert (sub.lookback_days, sub.check_interval_minutes) == (60, 5)
    sub = update_tracking_reasons(sub, topic_id="slow", topic_enabled=False, lookback_days=30, check_interval_minutes=360)
    assert (sub.lookback_days, sub.check_interval_minutes) == (60, 5)
    assert sub.topic_requirements == {"fast": {"lookback_days": 60, "check_interval_minutes": 5}}


def test_disabling_fast_topic_restores_slow_requirement():
    sub = FilingWatchSubscription(account_id="a", cik="1", enabled=False)
    sub = update_tracking_reasons(sub, topic_id="fast", topic_enabled=True, lookback_days=60, check_interval_minutes=5)
    sub = update_tracking_reasons(sub, topic_id="slow", topic_enabled=True, lookback_days=30, check_interval_minutes=360)
    sub = update_tracking_reasons(sub, topic_id="fast", topic_enabled=False)
    assert (sub.lookback_days, sub.check_interval_minutes) == (30, 360)


def test_cache_only_topic_never_authorizes_auxiliary_fetch(state):
    client, headers, topic, snapshot, bundle, _price = state
    task = ContinuousTask(question="Track", goal="valuation", symbols=["JPM"], horizon_months=12,
        currency="USD", as_of=snapshot.as_of, cache_only=True)
    api.CONTINUOUS_RESEARCH_SNAPSHOTS.put(snapshot.snapshot_id, snapshot.model_copy(update={"task": task}))
    response = client.post(f"/v2/research/topics/{topic}/continuous/tracking", headers=headers, json={"enabled": True})
    assert response.status_code == 200, response.text
    assert response.json()["companies"][0]["status"] == "pending_authorization"
    sub = api.WATCH_SUBSCRIPTIONS.get(response.json()["subscription_ids"][0])
    assert not api._radar_external_fetch_authorized(sub)
    # An independently authorized watch allows its own scan, but does not change the topic's status.
    sub = update_tracking_reasons(sub, explicit_watch=True)
    api.WATCH_SUBSCRIPTIONS.put(sub.subscription_id, sub)
    assert api._radar_external_fetch_authorized(sub)
    history = client.get(f"/v2/research/topics/{topic}/continuous/snapshots", headers=headers).json()
    assert history["tracking_companies"][0]["status"] == "pending_authorization"


def test_cache_only_background_chain_does_not_scan_externally(state, monkeypatch):
    client, headers, topic, snapshot, bundle, price = state
    task = ContinuousTask(question="Track", goal="valuation", symbols=["JPM"], horizon_months=12,
        currency="USD", as_of=snapshot.as_of, cache_only=True)
    api.CONTINUOUS_RESEARCH_SNAPSHOTS.put(snapshot.snapshot_id, snapshot.model_copy(update={"task": task}))
    response = client.post(f"/v2/research/topics/{topic}/continuous/tracking", headers=headers, json={"enabled": True})
    sub = api.WATCH_SUBSCRIPTIONS.get(response.json()["subscription_ids"][0])
    seen = []
    def fetch(*args, **kwargs):
        seen.append(kwargs["cache_only"])
        assert kwargs["cache_only"] is True
        return bundle, price
    monkeypatch.setattr(api, "_fetch_continuous_candidate_inputs", fetch)
    scan_attempts = []
    def forbidden(*args, **kwargs):
        scan_attempts.append(True)
        raise AssertionError("auxiliary network scan was attempted")
    monkeypatch.setattr(api, "scan_sec_material_events", forbidden)
    name = f"radar_sub:{sub.subscription_id}"
    holder = api._claim_maintenance_lease(name)
    assert holder
    api._run_background_radar_subscription(sub, name, holder)
    assert seen == [True]
    assert not scan_attempts


def test_mixed_authorization_reads_offline_before_an_independent_online_fetch(state, monkeypatch):
    client, headers, topic, snapshot, bundle, price = state
    task = ContinuousTask(question="Track", goal="valuation", symbols=["JPM"], horizon_months=12,
        currency="USD", as_of=snapshot.as_of, cache_only=True)
    api.CONTINUOUS_RESEARCH_SNAPSHOTS.put(snapshot.snapshot_id, snapshot.model_copy(update={"task": task}))
    other = client.post("/v2/research/topics", headers=headers, json={"question": "Track JPM independently"}).json()["topic_id"]
    peer = build_initial_continuous_snapshot(topic_id=other, account_id=snapshot.account_id, question="Track JPM",
        as_of=snapshot.as_of, candidates=[(bundle, price)], tracking_status="tracked")
    api.CONTINUOUS_RESEARCH_SNAPSHOTS.put(peer.snapshot_id, peer)
    for tid in (topic, other):
        response = client.post(f"/v2/research/topics/{tid}/continuous/tracking", headers=headers, json={"enabled": True})
        assert response.status_code == 200
    sub = api._account_subscriptions(snapshot.account_id)[0]
    sub = sub.model_copy(update={"source_checks": [SourceCheck(symbol="JPM", kind="insider", provider="sec",
        status="ok", checked_at=snapshot.as_of)]})
    api.WATCH_SUBSCRIPTIONS.put(sub.subscription_id, sub)
    offline_history = client.get(f"/v2/research/topics/{topic}/continuous/snapshots", headers=headers).json()
    assert all(row["kind"] != "insider" for row in offline_history["source_checks"])
    assert all(row["kind"] != "insider" for row in offline_history["tracking_companies"][0]["source_checks"])
    seen = []
    def fetch(*args, **kwargs):
        seen.append(kwargs["cache_only"])
        return bundle, price
    monkeypatch.setattr(api, "_fetch_continuous_candidate_inputs", fetch)
    api._refresh_continuous_topics_for_subscription(snapshot.account_id, sub, new_accessions=[])
    assert seen == [True, False]


def test_identity_recovery_activates_original_requirement(state, monkeypatch):
    client, headers, topic, snapshot, bundle, price = state
    unresolved = bundle.model_copy(update={"cik": "0000000000", "entity_id": "sym:JPM", "accession": "unavailable", "open_gaps": ["snapshot_unavailable"]})
    candidate = snapshot.candidates[0].model_copy(update={"cik": unresolved.cik, "fact_bundle": unresolved})
    api.CONTINUOUS_RESEARCH_SNAPSHOTS.put(snapshot.snapshot_id, snapshot.model_copy(update={"candidates": [candidate]}))
    response = client.post(f"/v2/research/topics/{topic}/continuous/tracking", headers=headers,
        json={"enabled": True, "lookback_days": 60, "check_interval_minutes": 5})
    assert response.json()["companies"][0]["status"] == "pending_identity"
    monkeypatch.setattr(api, "_fetch_continuous_candidate_inputs", lambda *args, **kwargs: (bundle, price))
    checked = client.post(f"/v2/research/topics/{topic}/continuous/check-now", headers=headers, json={})
    assert checked.status_code == 200, checked.text
    sub = api._account_subscriptions(snapshot.account_id)[0]
    assert (sub.lookback_days, sub.check_interval_minutes) == (60, 5)


def test_background_does_not_publish_manual_quote_as_a_simulation(state, monkeypatch):
    client, headers, topic, snapshot, bundle, price = state
    response = client.post(f"/v2/research/topics/{topic}/continuous/tracking", headers=headers, json={"enabled": True})
    sub = api.WATCH_SUBSCRIPTIONS.get(response.json()["subscription_ids"][0])
    manual = price.model_copy(update={"provider": "manual", "is_simulated": True, "price_usd": "250"})
    monkeypatch.setattr(api, "_fetch_continuous_candidate_inputs", lambda *args, **kwargs: (bundle, manual))
    api._refresh_continuous_topics_for_subscription(snapshot.account_id, sub, new_accessions=[])
    assert len(api._topic_continuous_snapshots(snapshot.account_id, topic)) == 1


def test_background_refresh_does_not_load_topic_history(state, monkeypatch):
    client, headers, topic, snapshot, bundle, price = state
    response = client.post(f"/v2/research/topics/{topic}/continuous/tracking", headers=headers, json={"enabled": True})
    sub = api.WATCH_SUBSCRIPTIONS.get(response.json()["subscription_ids"][0])
    monkeypatch.setattr(api, "_fetch_continuous_candidate_inputs", lambda *args, **kwargs: (bundle, price))
    def forbidden(*args, **kwargs):
        raise AssertionError("background refresh loaded topic history")
    monkeypatch.setattr(api, "_topic_continuous_snapshots", forbidden)
    counts = {}
    api._refresh_continuous_topics_for_subscription(snapshot.account_id, sub, new_accessions=[], delivery_counts=counts)
    assert counts.get("failed", 0) == 0


def test_radar_peer_callback_uses_supplied_group_and_bound_cache(monkeypatch):
    sub = FilingWatchSubscription(account_id="a", symbol="ALP", cik="1", enabled=True)
    seen = []
    hooks = {"quote_resolver": object()}
    monkeypatch.setattr(api, "_run_peer_compare_core", lambda **kw: seen.append(kw))
    api._radar_peer_comparison(sub, ["bet", "ALP", "BET"], as_of=None, hooks=hooks, cache_only=True)
    assert seen == [dict(account_id="a", primary_symbol="ALP", symbols=["ALP","BET"],
                         as_of=None, cache_only=True, hook_dict=hooks)]
