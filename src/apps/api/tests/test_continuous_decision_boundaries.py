from __future__ import annotations

import pytest

import app.main as api
from app.research_radar_scheduler import FilingWatchSubscription, update_tracking_reasons
from tests.test_continuous_research_v1 import env, _create_t0, _bundle_from_manifest


def _cached_news_receipt(period):
    api.PEER_COMPANY_SNAPSHOTS.put("periodic-selection:0000019617", {
        "schema": "sec-periodic-coverage-v1", "receipts": [{
            "schema": "sec-periodic-selection-v1", "status": "ok", "cik": "0000019617",
            "source": "https://data.sec.gov/submissions/CIK0000019617.json", "source_sha256": "b" * 64,
            "accession": "0000019617-25-000001", "period_of_report": period, "form": "10-Q",
            "filed_at": "2025-11-06", "accepted_at": "2025-11-06T00:00:00+00:00",
            "cutoff": "2025-11-07T00:00:00+00:00"}]})


def test_tracking_reasons_and_stale_check():
    sub = FilingWatchSubscription(account_id="acct", cik="123", enabled=False)
    sub = update_tracking_reasons(sub, portfolio_watch=True)
    sub = update_tracking_reasons(sub, topic_id="one", topic_enabled=True)
    sub = update_tracking_reasons(sub, topic_id="two", topic_enabled=True)
    sub = update_tracking_reasons(sub, topic_id="one", topic_enabled=False)
    assert sub.enabled and sub.portfolio_watch and sub.topic_ids == ["two"]
    sub = update_tracking_reasons(sub, topic_id="two", topic_enabled=False)
    assert sub.enabled
    sub = update_tracking_reasons(sub, portfolio_watch=False, explicit_watch=True)
    assert sub.enabled
    disabled = update_tracking_reasons(sub, manually_disabled=True)
    assert not disabled.enabled
    api.WATCH_SUBSCRIPTIONS.put(disabled.subscription_id, disabled)
    api._save_radar_check_subscription(sub)
    assert not api.WATCH_SUBSCRIPTIONS.get(sub.subscription_id).enabled
    assert not update_tracking_reasons(disabled, topic_id="one", topic_enabled=True).enabled
    assert not update_tracking_reasons(sub, explicit_watch=False).enabled


def test_proposal_version_and_conflict(env):
    _create_t0(env)
    client, headers, topic = env["client"], env["headers"], env["topic_id"]
    claim = {"claim_id": "jpm", "pillar": "margin", "statement": "JPM return premise",
             "watch_triggers": [{"kind": "metric_rule", "description": "ROTCE", "metric_key": "rotce_pct", "operator": "<", "threshold_decimal": "19"}],
             "invalidation_condition": "return falls"}
    url = f"/v2/research/topics/{topic}/thesis-ledger/confirm"
    assert client.post(url, headers=headers, json={"expected_version": 0, "request_id": "initial", "claims": [claim, {**claim, "claim_id": "cet1", "watch_triggers": [{"kind": "metric_rule", "description": "unrelated", "metric_key": "revenue_yoy_pct"}]}], "symbol": "JPM"}).status_code == 200
    manifest = env["manifest"]
    cutoff = manifest["cutoffs"]["T1"]["as_of"]
    update = client.post(f"/v2/research/topics/{topic}/continuous/updates", headers=headers,
        json={"as_of": cutoff, "trigger_kind": "filing_update", "updated_bundles": {"JPM":
          _bundle_from_manifest(manifest, "JPM_T1_4Q25", source_id=env["sources"]["jpm_t1"], obtained_at=cutoff)}})
    assert update.status_code == 200, update.text
    snap = update.json()["snapshot"]
    assert len(snap["pending_proposals"]) == 1
    proposal = snap["pending_proposals"][0]
    assert proposal["base_ledger_version"] == 1 and proposal["affected_metric_keys"] == ["rotce_pct"]
    decision_url = f"/v2/research/topics/{topic}/continuous/snapshots/{snap['snapshot_id']}/proposals/{proposal['proposal_id']}/decide"
    first = client.post(decision_url, headers=headers, json={"decision": "accept", "request_id": "accept-first"})
    assert first.status_code == 200, first.text
    assert client.post(decision_url, headers=headers, json={"decision": "accept", "request_id": "accept-first"}).json() == first.json()
    assert client.post(decision_url, headers=headers, json={"decision": "reject", "request_id": "reject-first"}).status_code == 409
    history = client.get(f"/v2/research/topics/{topic}/thesis-ledger", headers=headers)
    assert history.json()["latest_confirmed"]["version"] == 2

    # An undecided proposal based on v1 cannot change the now-confirmed v2 judgment.
    from app.research_continuous import PendingJudgmentProposal
    stored = api.CONTINUOUS_RESEARCH_SNAPSHOTS.get(snap["snapshot_id"])
    stale = PendingJudgmentProposal(target_claim_id="jpm", base_ledger_version=1, symbol="JPM",
        old_statement="JPM return premise", proposed_statement="outdated", rationale="old")
    api.CONTINUOUS_RESEARCH_SNAPSHOTS.put(stored.snapshot_id, stored.model_copy(
        update={"pending_proposals": [*stored.pending_proposals, stale]}))
    stale_url = f"/v2/research/topics/{topic}/continuous/snapshots/{snap['snapshot_id']}/proposals/{stale.proposal_id}/decide"
    assert client.post(stale_url, headers=headers, json={"decision": "accept", "request_id": "accept-stale"}).status_code == 409
    assert api.CONTINUOUS_RESEARCH_SNAPSHOTS.get(stored.snapshot_id).pending_proposals[-1].status == "pending"


def test_news_requires_original_and_deduplicates_corrections(env):
    from datetime import datetime, timezone
    from app.research_sources import SourceInput, SourcePermissions
    client, headers = env["client"], env["headers"]
    account = env["account_id"]
    url = "https://www.sec.gov/Archives/edgar/data/19617/000001961725000001/report.htm"
    period = env["manifest"]["verified_metrics"]["JPM_T0_3Q25"]["period_end_date"]
    _cached_news_receipt(period)
    perms = SourcePermissions(store=True, model_input=True, display=True, export=True)
    def source(text, *, official=False, revised=None):
        return api.research_sources.create(account, SourceInput(title="test", text=text,
            url=url if official else None, kind="official" if official else "user_supplied",
            published_at=datetime(2025, 11, 6, tzinfo=timezone.utc) if official else None,
            revised_at=datetime(2025, 11, revised, tzinfo=timezone.utc) if revised else None,
            permissions=perms), retrieval_method="sec_filing_html" if official else "user_supplied",
            response_sha256="a" * 64 if official else None)
    original = source(f"For {period}, ROTCE was 18.00%.", official=True, revised=6)
    lead = source(f"JPM: {period}, ROTCE was 18.00%. {url}")
    corrected = source(f"For {period}, ROTCE was 17.00%.", official=True, revised=7)
    correction_lead = source(f"JPM: {period}, ROTCE was 17.00%. {url}")
    topic = client.post("/v2/research/topics", headers=headers, json={"question": "Compare banks",
        "source_ids": [*env["sources"].values(), lead.source_id, original.source_id,
                       correction_lead.source_id, corrected.source_id]}).json()["topic_id"]
    env = {**env, "topic_id": topic}
    t0 = _create_t0(env)
    endpoint = f"/v2/research/topics/{topic}/continuous/news-check"
    payload = {"symbol": "JPM", "source_id": lead.source_id}
    lead_only = client.post(endpoint, headers=headers, json=payload)
    assert lead_only.status_code == 200 and lead_only.json()["status"] == "lead_only"
    first = client.post(endpoint, headers=headers, json={**payload, "original_source_id": original.source_id})
    assert first.status_code == 200, first.text
    assert first.json()["status"] == "verified", first.text
    assert first.json()["snapshot"]["parent_snapshot_id"] == t0["snapshot_id"]
    duplicate = client.post(endpoint, headers=headers, json={**payload, "original_source_id": original.source_id})
    assert duplicate.json()["status"] == "duplicate"
    second = client.post(endpoint, headers=headers, json={"symbol": "JPM", "source_id": correction_lead.source_id,
        "original_source_id": corrected.source_id})
    assert second.status_code == 200, second.text
    assert second.json()["status"] == "corrected"
    assert second.json()["snapshot"]["parent_snapshot_id"] == first.json()["snapshot"]["snapshot_id"]
    unauthorized = client.post(endpoint, headers=headers, json={"symbol": "JPM", "source_id": "unknown"})
    assert unauthorized.status_code == 403


def test_news_attached_sources_permissions_and_reprints(env):
    from datetime import datetime, timezone
    from app.research_continuous_task import ContinuousTask, TaskControls
    from app.research_sources import SourceInput, SourcePermissions
    client, headers, account = env["client"], env["headers"], env["account_id"]
    snapshot = _create_t0(env)
    stored = api.CONTINUOUS_RESEARCH_SNAPSHOTS.get(snapshot["snapshot_id"])
    task = ContinuousTask(question="Compare", goal="valuation", symbols=["JPM", "BAC"],
        horizon_months=12, currency="USD", as_of=snapshot["as_of"], source_ids=list(env["sources"].values()))
    api.CONTINUOUS_RESEARCH_SNAPSHOTS.put(stored.snapshot_id, stored.model_copy(update={"task": task}))
    period = env["manifest"]["verified_metrics"]["JPM_T0_3Q25"]["period_end_date"]
    _cached_news_receipt(period)
    url = "https://www.sec.gov/Archives/edgar/data/19617/000001961725000001/report.htm"
    allowed = SourcePermissions(store=True, display=True, model_input=True, export=True)
    hidden = SourcePermissions(store=True, display=False, model_input=False, export=False)
    def create(title, text, *, official=False, revised=None, perms=allowed, owner=account):
        return api.research_sources.create(owner, SourceInput(title=title, text=text,
            url=url if official else None, kind="official" if official else "user_supplied",
            published_at=datetime(2025, 11, 6, tzinfo=timezone.utc) if official else None,
            revised_at=datetime(2025, 11, revised, tzinfo=timezone.utc) if revised else None,
            permissions=perms), retrieval_method="sec_filing_html" if official else "user_supplied",
            response_sha256="a" * 64 if official else None)
    first_original = create("first filing", f"For {period}, ROTCE was 18.00%.", official=True, revised=6)
    identical_original = create("same filing copy", f"For {period}, ROTCE was 18.00%.", official=True, revised=6)
    hidden_original = create("Restricted original", f"For {period}, ROTCE was 18.00%.", official=True, revised=6, perms=hidden)
    lead_a = create("First title", f"JPM: {period}, ROTCE was 18.00%. {url}")
    lead_b = create("Different headline", f"JPM: {period}, ROTCE was 18.00%. {url}")
    mismatch = create("Mismatch", f"JPM: {period}, ROTCE was 19.00%. {url}")
    concealed = create("Restricted", f"JPM: {period}, ROTCE was 18.00%. {url}", perms=hidden)
    revised = create("corrected filing", f"For {period}, ROTCE was 17.00%.", official=True, revised=7)
    revised_lead = create("Correction", f"JPM: {period}, ROTCE was 17.00%. {url}")
    foreign = create("Other account", "unrelated", owner="other-account")
    endpoint = f"/v2/research/topics/{env['topic_id']}/continuous/news-check"
    payload = lambda lead, original: {"symbol": "JPM", "source_id": lead.source_id, "original_source_id": original.source_id}
    assert client.post(endpoint, headers=headers, json=payload(lead_a, first_original)).status_code == 403
    topic = client.get(f"/v2/research/topics/{env['topic_id']}", headers=headers).json()
    attach_path = f"/v2/research/topics/{env['topic_id']}/sources"
    parent_id = topic["versions"][-1]["version_id"]
    assert client.post(attach_path, headers=headers, json={"parent_version_id": parent_id, "source_ids": [foreign.source_id]}).status_code == 404
    attached = client.post(attach_path, headers=headers, json={"parent_version_id": parent_id,
        "source_ids": [x.source_id for x in [first_original, identical_original, hidden_original, lead_a, lead_b, mismatch, concealed, revised, revised_lead]]})
    assert attached.status_code == 201, attached.text
    # Explicit empty selection remains binding even for new, attached sources.
    stored = api.CONTINUOUS_RESEARCH_SNAPSHOTS.get(snapshot["snapshot_id"])
    api.CONTINUOUS_RESEARCH_SNAPSHOTS.put(stored.snapshot_id, stored.model_copy(update={"task": task.model_copy(update={"controls": TaskControls(selected_source_ids=[])})}))
    assert client.post(endpoint, headers=headers, json=payload(lead_a, first_original)).status_code == 403
    stored = api.CONTINUOUS_RESEARCH_SNAPSHOTS.get(snapshot["snapshot_id"])
    api.CONTINUOUS_RESEARCH_SNAPSHOTS.put(stored.snapshot_id, stored.model_copy(update={"task": task}))
    assert client.post(endpoint, headers=headers, json=payload(concealed, first_original)).json()["status"] == "lead_only"
    assert client.post(endpoint, headers=headers, json=payload(lead_a, hidden_original)).json()["status"] == "lead_only"
    assert client.post(endpoint, headers=headers, json=payload(mismatch, first_original)).json()["status"] == "lead_only"
    first = client.post(endpoint, headers=headers, json=payload(lead_a, first_original))
    assert first.status_code == 200 and first.json()["status"] == "verified", first.text
    repeat = client.post(endpoint, headers=headers, json=payload(lead_b, identical_original))
    assert repeat.json()["status"] == "duplicate"
    assert repeat.json()["snapshot"]["snapshot_id"] == first.json()["snapshot"]["snapshot_id"]
    assert client.post(endpoint, headers=headers, json=payload(mismatch, first_original)).json()["status"] == "lead_only"
    correction = client.post(endpoint, headers=headers, json=payload(revised_lead, revised))
    assert correction.status_code == 200 and correction.json()["status"] == "corrected", correction.text
    replay = client.post(endpoint, headers=headers, json=payload(lead_b, identical_original))
    assert replay.json()["status"] == "duplicate"
    assert replay.json()["snapshot"]["snapshot_id"] == correction.json()["snapshot"]["snapshot_id"]
    assert client.get(f"/v2/research/topics/{env['topic_id']}/continuous/snapshots", headers=headers).json()["latest_snapshot_id"] == correction.json()["snapshot"]["snapshot_id"]
