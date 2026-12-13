"""Client data cannot impersonate server-observed filings or market prices."""
from app import main as api
from tests.test_continuous_task import observed, launch, CUTOFF
from tests.test_continuous_research_v1 import env


def test_client_financial_inputs_never_publish_real_state(observed, monkeypatch):
    client, _, _ = observed
    initial = launch(client, symbols=['ALP', 'BET'], auto_track=True)
    topic = initial['topic_id']
    path = f'/v2/research/topics/{topic}/continuous'
    base_history = client.get(path + '/snapshots').json()
    inbox_before = client.get('/v2/research/inbox').json()
    health_before = client.get('/v2/research/radar/health').json()
    candidate = initial['candidates'][0]
    forged = {**candidate['fact_bundle'], 'fcf_per_share_ttm_usd':'1',
              'content_sha256':'f'*64, 'metric_provenance':{'fcf_per_share_ttm_usd':
              {'source':'sec_companyfacts', 'period_end':candidate['fact_bundle']['period_end_date'],
               'unit':'USD/share', 'accessions':'purported'}}}
    price = {**candidate['reference_price'], 'price_usd':'999', 'provider':'fixture',
             'source_ref':'purported-market-source', 'is_simulated':False}
    # Remove the explicit offline fixture override: all following requests exercise
    # the same dependency as production, with a pre-existing server-built topic.
    monkeypatch.delitem(api.app.dependency_overrides, api._allow_raw_continuous_test_fixtures)
    created = client.post(path + '/snapshots', json={'as_of':CUTOFF,
        'candidates':[{'fact_bundle':forged, 'reference_price':price}], 'tracking_status':'tracked'})
    assert created.status_code == 403, created.text
    changed = client.post(path + '/updates', json={'as_of':CUTOFF, 'trigger_kind':'filing_update',
        'updated_bundles':{'ALP':forged}, 'updated_prices':{'ALP':price}})
    assert changed.status_code == 403, changed.text
    disguised = client.post(path + '/updates', json={'as_of':CUTOFF, 'trigger_kind':'price_update',
        'updated_prices':{'ALP':price}})
    assert disguised.status_code == 403, disguised.text
    simulated = client.post(path + '/reprice', json={'as_of':CUTOFF, 'is_simulated':False, 'prices':{'ALP':price}})
    assert simulated.status_code == 200, simulated.text
    assert simulated.json()['is_simulated']
    explicit_simulation = client.post(path+'/updates', json={'as_of':CUTOFF, 'trigger_kind':'price_control_sim',
        'updated_bundles':{'ALP':forged}})
    assert explicit_simulation.status_code == 200, explicit_simulation.text
    assert explicit_simulation.json()['snapshot']['is_simulated']
    history = client.get(path + '/snapshots').json()
    assert history['latest_snapshot_id'] == base_history['latest_snapshot_id']
    assert history['latest_snapshot']['candidates'] == base_history['latest_snapshot']['candidates']
    assert history['source_checks'] == base_history['source_checks']
    assert client.get('/v2/research/inbox').json() == inbox_before
    health = client.get('/v2/research/radar/health').json()
    assert health['pending_decision_count'] == health_before['pending_decision_count']
    # The fixture provider must mirror the production adapter's manual-price classification.
    fetch = api._fetch_continuous_candidate_inputs
    def manual_fixture(account_id, symbol, **kwargs):
        bundle, anchor = fetch(account_id, symbol, **kwargs)
        manual = (kwargs.get('manual_prices') or {}).get(symbol)
        if manual and anchor:
            anchor = anchor.model_copy(update={'price_usd':manual, 'provider':'manual_input', 'is_simulated':True})
        return bundle, anchor
    monkeypatch.setattr(api, '_fetch_continuous_candidate_inputs', manual_fixture)
    # The existing manual-price check remains available as a simulation.
    check = client.post(path+'/check-now', json={'as_of':CUTOFF, 'manual_prices':{'ALP':'135'}})
    assert check.status_code == 200, check.text
    assert check.json()['snapshot']['is_simulated']
    assert client.get(path+'/snapshots').json()['latest_snapshot_id'] == initial['snapshot_id']

    # Server-side adapters continue to publish real, verified observations.
    def changed_provider(account_id, symbol, **kwargs):
        bundle, anchor = fetch(account_id, symbol, **kwargs)
        if symbol == 'ALP':
            bundle = bundle.model_copy(update={'fcf_per_share_ttm_usd':'7', 'content_sha256':'b'*64})
        return bundle, anchor
    monkeypatch.setattr(api, '_fetch_continuous_candidate_inputs', changed_provider)
    server_check = client.post(path+'/check-now', json={'as_of':CUTOFF})
    assert server_check.status_code == 200, server_check.text
    assert not server_check.json()['snapshot']['is_simulated']
    assert server_check.json()['snapshot']['snapshot_id'] != initial['snapshot_id']
