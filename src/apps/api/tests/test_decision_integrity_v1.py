import pytest
import app.main as api
from tests.test_continuous_research_v1 import env, _create_t0, _bundle_from_manifest


def setup(env):
    _create_t0(env)
    client, headers, topic = env['client'], env['headers'], env['topic_id']
    url = f'/v2/research/topics/{topic}'
    claims = [dict(claim_id=key, pillar='margin', symbol='JPM', statement=f'{key} premise',
        invalidation_condition='Review below threshold', watch_triggers=[dict(kind='metric_rule',
            description='Threshold', metric_key=metric, operator='<', threshold_decimal=threshold)])
        for key, metric, threshold in [('rotce', 'rotce_pct', '19'), ('cet1', 'cet1_pct', '14.7')]]
    confirm = dict(claims=claims, expected_version=0, request_id='initial')
    assert client.post(url+'/thesis-ledger/confirm', headers=headers, json=confirm).status_code == 200
    assert client.post(url+'/thesis-ledger/confirm', headers=headers, json=confirm).json()['version'] == 1
    assert client.post(url+'/thesis-ledger/confirm', headers=headers, json={**confirm, 'request_id':'stale'}).status_code == 409
    cutoff = env['manifest']['cutoffs']['T1']['as_of']
    bundle = _bundle_from_manifest(env['manifest'], 'JPM_T1_4Q25', source_id=env['sources']['jpm_t1'], obtained_at=cutoff)
    result = client.post(url+'/continuous/updates', headers=headers, json=dict(as_of=cutoff,
        trigger_kind='filing_update', updated_bundles={'JPM':bundle}))
    assert result.status_code == 200, result.text
    snap = result.json()['snapshot']
    assert len(snap['pending_proposals']) == 2
    return client, headers, url, bundle, snap


def decide(client, headers, url, snap, prop, action, key):
    endpoint = f"{url}/continuous/snapshots/{snap['snapshot_id']}/proposals/{prop['proposal_id']}/decide"
    return client.post(endpoint, headers=headers, json={'decision':action, 'request_id':key})


@pytest.mark.parametrize("reverse", [False, True])
def test_independent_decisions_defer_and_replay(env, reverse):
    client, headers, url, _, snap = setup(env)
    a, b = list(reversed(snap['pending_proposals'])) if reverse else snap['pending_proposals']
    assert decide(client, headers, url, snap, b, 'defer', 'later').status_code == 200
    assert len(client.get(url+'/continuous/snapshots', headers=headers).json()['pending_proposals']) == 2
    first = decide(client, headers, url, snap, a, 'accept', 'a')
    assert first.status_code == 200, first.text
    assert decide(client, headers, url, snap, a, 'accept', 'a').json() == first.json()
    assert decide(client, headers, url, snap, a, 'reject', 'a').status_code == 409
    second = decide(client, headers, url, snap, b, 'accept', 'b')
    assert second.status_code == 200, second.text
    assert client.get(url+'/thesis-ledger', headers=headers).json()['latest_confirmed']['version'] == 3


@pytest.mark.parametrize("choice, status", [("accept", "accepted"), ("reject", "rejected"), ("keep_dissent", "kept_dissent")])
def test_correction_and_replay_after_decision(env, choice, status):
    client, headers, url, bundle, snap = setup(env)
    a, b = snap['pending_proposals']
    assert decide(client, headers, url, snap, a, choice, 'a').status_code == 200
    revised = {**bundle, 'content_sha256':'a'*64, 'revised_at':'2026-01-14T00:00:00Z', 'obtained_at':'2026-01-14T00:00:00Z', 'rotce_pct':'21', 'cet1_pct':'15'}
    resp = client.post(url+'/continuous/updates', headers=headers, json=dict(as_of='2026-01-14T00:00:00Z', trigger_kind='filing_update', updated_bundles={'JPM':revised}))
    assert resp.status_code == 200, resp.text
    assert decide(client, headers, url, snap, b, 'accept', 'b').status_code == 409
    old = client.get(url+f"/continuous/snapshots/{snap['snapshot_id']}", headers=headers).json()
    assert next(p for p in old['pending_proposals'] if p['proposal_id']==b['proposal_id'])['status'] == 'superseded'
    linked = next(p for p in resp.json()['snapshot']['pending_proposals'] if p['target_claim_id']==a['target_claim_id'])
    assert (linked['prior_decision_proposal_id'], linked['prior_decision_snapshot_id'], linked['prior_decision']) == (a['proposal_id'], snap['snapshot_id'], status)
    assert not any(p['target_claim_id']==b['target_claim_id'] for p in resp.json()['snapshot']['pending_proposals'])


def test_interrupted_decision_rolls_back(env, monkeypatch):
    client, headers, url, _, snap = setup(env)
    prop = snap['pending_proposals'][0]
    original = api.CONTINUOUS_RESEARCH_SNAPSHOTS.put
    def fail(*args, **kwargs):
        raise RuntimeError('injected failure')
    monkeypatch.setattr(api.CONTINUOUS_RESEARCH_SNAPSHOTS, 'put', fail)
    with pytest.raises(RuntimeError):
        decide(client, headers, url, snap, prop, 'accept', 'fail')
    monkeypatch.setattr(api.CONTINUOUS_RESEARCH_SNAPSHOTS, 'put', original)
    assert client.get(url+'/thesis-ledger', headers=headers).json()['latest_confirmed']['version'] == 1
    assert decide(client, headers, url, snap, prop, 'accept', 'fail').status_code == 200


def test_simulated_proposal_cannot_write(env):
    client, headers, url, _, snap = setup(env)
    stored = api.CONTINUOUS_RESEARCH_SNAPSHOTS.get(snap['snapshot_id'])
    fake = stored.model_copy(update={'snapshot_id':'simulated-injection', 'is_simulated':True})
    api.CONTINUOUS_RESEARCH_SNAPSHOTS.put(fake.snapshot_id, fake)
    result = decide(client, headers, url, {'snapshot_id':fake.snapshot_id}, snap['pending_proposals'][0], 'accept', 'sim')
    assert result.status_code == 409
    assert client.get(url+'/thesis-ledger', headers=headers).json()['latest_confirmed']['version'] == 1


def test_holding_condition_requires_period_unit_and_provenance(env):
    from app.research_continuous import holding_condition_limit
    snap = _create_t0(env)
    candidate = api.CONTINUOUS_RESEARCH_SNAPSHOTS.get(snap['snapshot_id']).candidates[0]
    key = 'rotce_pct'
    assert holding_condition_limit(candidate, key)
    provenance = {'source':'sec_companyfacts', 'unit':'percent', 'period_end':candidate.fact_bundle.period_end_date, 'accessions':'A'}
    bundle = candidate.fact_bundle.model_copy(update={'metric_provenance':{key:provenance}})
    assert holding_condition_limit(candidate.model_copy(update={'fact_bundle':bundle}), key) is None
    for field, value in [('unit','USD'), ('period_end','1900-01-01'), ('source','user')]:
        invalid = bundle.model_copy(update={'metric_provenance':{key:{**provenance, field:value}}})
        assert holding_condition_limit(candidate.model_copy(update={'fact_bundle':invalid}), key)


def test_concurrent_independent_decisions(env):
    from concurrent.futures import ThreadPoolExecutor
    client, headers, url, _, snap = setup(env)
    a, b = snap['pending_proposals']
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda pair: decide(client, headers, url, snap, pair[0], 'accept', pair[1]), [(a,'left'), (b,'right')]))
    assert [r.status_code for r in results] == [200, 200], [r.text for r in results]
    assert client.get(url+'/thesis-ledger', headers=headers).json()['latest_confirmed']['version'] == 3


def test_concurrent_same_request_replays_one_decision(env):
    from concurrent.futures import ThreadPoolExecutor
    client, headers, url, _, snap = setup(env)
    prop = snap['pending_proposals'][0]
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: decide(client, headers, url, snap, prop, 'accept', 'same'), range(2)))
    assert [r.status_code for r in results] == [200, 200], [r.text for r in results]
    assert results[0].json() == results[1].json()
    assert decide(client, headers, url, snap, prop, 'reject', 'different').status_code == 409
    assert client.get(url+'/thesis-ledger', headers=headers).json()['latest_confirmed']['version'] == 2


def test_correction_to_unrelated_metric_does_not_repeat_decided_item(env):
    client, headers, url, bundle, snap = setup(env)
    a, _ = snap['pending_proposals']
    assert a['target_claim_id'] == 'rotce'
    assert decide(client, headers, url, snap, a, 'reject', 'decided').status_code == 200
    revised = {**bundle, 'content_sha256':'d'*64, 'revised_at':'2026-01-14T00:00:00Z',
               'obtained_at':'2026-01-14T00:00:00Z', 'cet1_pct':'15'}
    response = client.post(url+'/continuous/updates', headers=headers, json=dict(as_of='2026-01-14T00:00:00Z',
        trigger_kind='filing_update', updated_bundles={'JPM':revised}))
    assert response.status_code == 200, response.text
    assert all(p['target_claim_id'] != 'rotce' for p in response.json()['snapshot']['pending_proposals'])
