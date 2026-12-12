"""Continuous snapshot context at the ordinary research entry."""
import json
import time
from uuid import uuid4

import app.main as api
from tests.test_continuous_research_v1 import env, _create_t0, _bundle_from_manifest, _ScriptedModel
from tests.test_research_runtime import turn


def _run(env, monkeypatch, parent_version, *, pinned=None, selected=None):
    model = _ScriptedModel(lambda _m, _kw: turn("submit_research", {
        "report": "Research is incomplete.", "claims": [], "limitations": ["Evidence needs review."],
        "stopping_reason": "insufficient_evidence", "status": "completed"}, "s1"))
    monkeypatch.setattr(api, "challenge_provider", model)
    payload = {"parent_version_id": parent_version, "question_override": "What changed?",
               "discover_sources": False, "auto_fetch_official": False, "allow_auto_squad": False}
    if pinned is not None:
        payload["pinned_snapshot_id"] = pinned
    if selected is not None:
        payload["selected_source_ids"] = selected
    client, headers = env["client"], env["headers"]
    path = f"/v2/research/topics/{env['topic_id']}"
    response = client.post(path + "/runs", headers={**headers, "Idempotency-Key": uuid4().hex}, json=payload)
    assert response.status_code == 202, response.text
    operation = response.json()["operation"]["operation_id"]
    for _ in range(300):
        state = client.get(path + "/runs/" + operation, headers=headers).json()["operation"]["status"]
        if state in ("completed", "failed", "cancelled"):
            break
        time.sleep(0.01)
    assert state == "completed"
    topic = client.get(path, headers=headers).json()
    return topic, json.dumps(model.seen_messages[0], ensure_ascii=False)


def test_default_followup_uses_real_update_not_simulation_and_sec_key(env, monkeypatch):
    t0 = _create_t0(env)
    m = env["manifest"]
    cutoff = m["cutoffs"]["T1"]["as_of"]
    bundle = _bundle_from_manifest(m, "JPM_T1_4Q25", source_id="sec:0000019617:filing", obtained_at=cutoff)
    path = f"/v2/research/topics/{env['topic_id']}/continuous"
    client, headers = env["client"], env["headers"]
    result = client.post(path + "/updates", headers=headers, json={"as_of": cutoff,
        "trigger_kind": "filing_update", "updated_bundles": {"JPM": bundle}})
    assert result.status_code == 200, result.text
    real = result.json()["snapshot"]
    original_price = next(c for c in t0["candidates"] if c["symbol"] == "JPM")["reference_price"]
    simulation = client.post(path + "/reprice", headers=headers, json={"as_of": t0["as_of"],
        "parent_snapshot_id": t0["snapshot_id"], "is_simulated": True,
        "prices": {"JPM": {**original_price, "price_usd": "50"}}})
    assert simulation.status_code == 200, simulation.text
    topic, context = _run(env, monkeypatch, real["version_id"])
    assert real["snapshot_id"] in context
    assert simulation.json()["snapshot_id"] not in context
    assert bundle["rotce_pct"] in context
    assert topic["versions"][-1]["content"]["turns"][-1]["pinned_snapshot_id"] == real["snapshot_id"]
    # The default adds current facts but leaves ordinary retrieval policy under user control.
    restricted_topic, restricted = _run(env, monkeypatch, topic["versions"][-1]["version_id"], selected=[])
    assert bundle["rotce_pct"] not in restricted
    assert "Source is not authorized for this run" in restricted
    _, historical = _run(env, monkeypatch, restricted_topic["versions"][-1]["version_id"], pinned=simulation.json()["snapshot_id"])
    assert simulation.json()["snapshot_id"] in historical
    assert real["snapshot_id"] not in historical


def test_snapshot_context_does_not_leak_disallowed_source_facts(env, monkeypatch):
    t0 = _create_t0(env)
    client, headers = env["client"], env["headers"]
    source = client.post("/v2/research/sources", headers=headers, json={
        "title": "Restricted report", "text": "private unique contents",
        "permissions": {"store": True, "display": True, "model_input": False}})
    assert source.status_code == 201, source.text
    m = env["manifest"]
    cutoff = m["cutoffs"]["T1"]["as_of"]
    bundle = _bundle_from_manifest(m, "JPM_T1_4Q25", source_id=source.json()["source_id"], obtained_at=cutoff)
    bundle["rotce_pct"] = "98.7654321"
    path = f"/v2/research/topics/{env['topic_id']}/continuous"
    update = client.post(path + "/updates", headers=headers, json={"as_of": cutoff,
        "trigger_kind": "filing_update", "updated_bundles": {"JPM": bundle}})
    assert update.status_code == 200, update.text
    latest = update.json()["snapshot"]
    _, context = _run(env, monkeypatch, latest["version_id"])
    assert latest["snapshot_id"] in context
    assert "98.7654321" not in context
    assert "private unique contents" not in context
    assert "Source is not authorized for this run" in context
