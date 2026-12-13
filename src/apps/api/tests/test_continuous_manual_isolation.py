"""User prices must remain hypothetical at every publication boundary."""
from tests.test_continuous_research_v1 import env, _create_t0
from tests.test_continuous_task import observed


def test_manual_prices_cannot_publish_real_updates_or_reprices(env):
    base = _create_t0(env)
    client, headers = env['client'], env['headers']
    path = f"/v2/research/topics/{env['topic_id']}/continuous"
    initial_topic = client.get(f"/v2/research/topics/{env['topic_id']}", headers=headers).json()
    price = {**next(c for c in base['candidates'] if c['symbol'] == 'JPM')['reference_price'], 'provider': 'manual_input', 'price_usd': '123', 'is_simulated': False}
    for endpoint, data in [('/updates', {'trigger_kind': 'price_update', 'updated_prices': {'JPM': price}}),
                           ('/reprice', {'is_simulated': False, 'prices': {'JPM': price}})]:
        response = client.post(path + endpoint, headers=headers, json={'as_of': base['as_of'], **data})
        assert response.status_code == 200, response.text
        snapshot = response.json().get('snapshot', response.json())
        assert snapshot['is_simulated'] and snapshot['comparison_status'] == 'simulation'
        assert next(c for c in snapshot['candidates'] if c['symbol'] == 'JPM')['reference_price']['is_simulated']
    history = client.get(path + '/snapshots', headers=headers).json()
    assert history['latest_snapshot_id'] == base['snapshot_id']
    assert client.get(f"/v2/research/topics/{env['topic_id']}", headers=headers).json()['versions'] == initial_topic['versions']


def test_manual_initial_creates_real_baseline_and_separate_simulation(env):
    base = _create_t0(env)
    client, headers = env['client'], env['headers']
    path = f"/v2/research/topics/{env['topic_id']}/continuous"
    candidates = [{'fact_bundle': c['fact_bundle'], 'reference_price': c['reference_price']} for c in base['candidates']]
    target = next(c for c in candidates if c['fact_bundle']['symbol'] == 'JPM')
    target['reference_price'] = {**target['reference_price'], 'provider': 'manual', 'price_usd': '123'}
    response = client.post(path + '/snapshots', headers=headers, json={'as_of': base['as_of'], 'candidates': candidates})
    assert response.status_code == 200, response.text
    simulated = response.json()
    assert simulated['is_simulated']
    real = client.get(path + '/snapshots', headers=headers).json()['latest_snapshot']
    assert real['snapshot_id'] == simulated['parent_snapshot_id']
    assert next(c for c in real['candidates'] if c['symbol'] == 'JPM').get('reference_price') is None


def test_launch_and_check_now_keep_manual_prices_out_of_real_state(observed, monkeypatch):
    from app import main as api
    from tests.test_continuous_task import CUTOFF, LAUNCH
    client, _, _ = observed
    fetch = api._fetch_continuous_candidate_inputs
    def with_manual(account, symbol, **kw):
        bundle, anchor = fetch(account, symbol, **kw)
        manual = (kw.get('manual_prices') or {}).get(symbol)
        if manual and anchor:
            anchor = anchor.model_copy(update={'provider': 'manual_input', 'price_usd': manual, 'is_simulated': False})
        return bundle, anchor
    monkeypatch.setattr(api, '_fetch_continuous_candidate_inputs', with_manual)
    response = client.post(LAUNCH, json={'symbols': ['ALP'], 'as_of': CUTOFF,
        'question': 'ALP 目前值得优先考虑吗', 'manual_prices': {'ALP': '130'}})
    assert response.status_code == 200, response.text
    simulated = response.json()['snapshot']
    assert simulated['is_simulated']
    path = f"/v2/research/topics/{simulated['topic_id']}/continuous"
    history = client.get(path + '/snapshots').json()
    real = history['latest_snapshot']
    assert real['snapshot_id'] == simulated['parent_snapshot_id']
    assert real['candidates'][0].get('reference_price') is None
    before_checks = history.get('source_checks', [])
    response = client.post(path + '/check-now', json={'as_of': CUTOFF, 'manual_prices': {'ALP': '140'}})
    assert response.status_code == 200, response.text
    assert response.json()['snapshot']['is_simulated']
    after = client.get(path + '/snapshots').json()
    assert after['latest_snapshot_id'] == real['snapshot_id'] and after.get('source_checks', []) == before_checks
