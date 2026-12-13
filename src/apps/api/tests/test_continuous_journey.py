"""Offline multi-company delivery, pending decisions and correction journey."""
import pytest
from app import main as api
from app.research_continuous import CompanyFactBundleRef
from tests.test_continuous_task import observed, launch, CUTOFF
from tests.test_continuous_research_v1 import env


def setup_journey(observed):
    client, _, _ = observed
    initial = launch(client, symbols=['ALP', 'BET'], auto_track=True)
    topic, account = initial['topic_id'], initial['account_id']
    root = f'/v2/research/topics/{topic}'
    claims = [dict(claim_id=symbol, pillar='cash_quality', symbol=symbol,
        statement=f'{symbol} cash flow supports the thesis', invalidation_condition='Cash flow below 5',
        watch_triggers=[dict(kind='metric_rule', description='Below 5', metric_key='fcf_per_share_ttm_usd',
                             operator='<', threshold_decimal='5')]) for symbol in ('ALP', 'BET')]
    response = client.post(root+'/thesis-ledger/confirm', json={'claims':claims, 'expected_version':0, 'request_id':'initial'})
    assert response.status_code == 200, response.text
    bundles = {}
    for candidate in initial['candidates']:
        symbol = candidate['symbol']
        bundles[symbol] = {**candidate['fact_bundle'], 'accession':f'q4-{symbol}', 'period_end_date':'2026-10-31',
            'period_label':'2026Q4', 'disclosed_at':'2026-11-01T10:00:00Z', 'obtained_at':'2026-11-01T11:00:00Z',
            'content_sha256': ('a' if symbol == 'ALP' else 'b') * 64, 'fcf_per_share_ttm_usd':'4'}
    return client, root, account, topic, bundles


def filtered(client, topic, symbol):
    result = client.get('/v2/research/inbox', params={'symbol':symbol, 'pending_decision':'true'}).json()
    return [item for item in result['items'] if item['topic_id'] == topic]


def test_two_company_manual_filing_and_read_pending(observed):
    client, root, account, topic, bundles = setup_journey(observed)
    payload = dict(as_of='2026-11-01T12:00:00Z', trigger_kind='filing_update', updated_bundles=bundles)
    response = client.post(root+'/continuous/updates', json=payload)
    assert response.status_code == 200, response.text
    snap = response.json()['snapshot']
    assert len(snap['pending_proposals']) == 2
    assert {'sec:q4-ALP', 'sec:q4-BET'} <= set(snap['source_event_keys'])
    alp, = filtered(client, topic, 'ALP')
    bet, = filtered(client, topic, 'BET')
    assert alp['inbox_item_id'] != bet['inbox_item_id']
    assert alp['pending_proposal_count'] == bet['pending_proposal_count'] == 1
    assert client.post('/v2/research/inbox/'+alp['inbox_item_id']+'/decide', json={'action':'mark_read'}).status_code == 200
    assert len(filtered(client, topic, 'ALP')) == len(filtered(client, topic, 'BET')) == 1
    assert client.get('/v2/research/radar/health').json()['pending_decision_count'] == 2
    assert client.post(root+'/continuous/updates', json=payload).json()['deduplicated']
    assert len(filtered(client, topic, 'ALP')) == len(filtered(client, topic, 'BET')) == 1
    # The same filing later observed through background delivery stays on the same card.
    api._publish_continuous_update(account, topic, as_of='2026-11-01T12:00:00Z', trigger_kind='filing_update',
        canonical_event_key='sec:q4-ALP', event_symbol='ALP',
        updated_bundles={'ALP':CompanyFactBundleRef.model_validate(bundles['ALP'])})
    assert len(filtered(client, topic, 'ALP')) == len(filtered(client, topic, 'BET')) == 1


def test_separate_background_delivery_and_same_accession_correction(observed):
    client, root, account, topic, bundles = setup_journey(observed)
    def deliver(symbol, data):
        return api._publish_continuous_update(account, topic, as_of='2026-11-02T12:00:00Z',
            trigger_kind='filing_update', canonical_event_key='sec:'+data['accession'], event_symbol=symbol,
            updated_bundles={symbol:CompanyFactBundleRef.model_validate(data)})
    first = deliver('ALP', bundles['ALP'])
    second = deliver('BET', bundles['BET'])
    assert first.inbox_item_id != second.inbox_item_id
    assert len(filtered(client, topic, 'ALP')) == len(filtered(client, topic, 'BET')) == 1
    alp, = filtered(client, topic, 'ALP')
    assert client.post('/v2/research/inbox/'+alp['inbox_item_id']+'/decide', json={'action':'mark_read'}).status_code == 200
    corrected = {**bundles['ALP'], 'fcf_per_share_ttm_usd':'9', 'content_sha256':'c'*64,
                 'revised_at':'2026-11-02T10:00:00Z', 'obtained_at':'2026-11-02T10:00:00Z'}
    revised = deliver('ALP', corrected)
    assert revised.inbox_item_id == first.inbox_item_id
    assert deliver('ALP', corrected).deduplicated
    items = [it for it in client.get('/v2/research/inbox').json()['items'] if it['topic_id']==topic]
    assert len(items) == 2
    assert len(filtered(client, topic, 'ALP')) == 0
    assert len(filtered(client, topic, 'BET')) == 1
    assert client.get('/v2/research/radar/health').json()['pending_decision_count'] == 1
    history = client.get(root+'/continuous/snapshots').json()
    assert len(history['pending_proposals']) == 1 and history['pending_proposals'][0]['symbol'] == 'BET'
    keys = history['latest_snapshot']['source_event_keys']
    assert {'sec:q4-ALP', 'sec:q4-BET'} <= set(keys)
    assert any('q4-ALP' in k and 'c'*64 in k for k in keys)


def test_unrelated_same_filing_revision_preserves_pending_item(observed):
    client, root, account, topic, bundles = setup_journey(observed)
    payload = dict(as_of='2026-11-01T12:00:00Z', trigger_kind='filing_update', updated_bundles=bundles)
    initial = client.post(root+'/continuous/updates', json=payload)
    assert initial.status_code == 200, initial.text
    alp, = filtered(client, topic, 'ALP')
    revised = {**bundles['ALP'], 'dividends_per_share_annual_usd':'3', 'content_sha256':'d'*64,
               'revised_at':'2026-11-02T10:00:00Z', 'obtained_at':'2026-11-02T10:00:00Z'}
    update = client.post(root+'/continuous/updates', json=dict(as_of='2026-11-02T12:00:00Z',
        trigger_kind='filing_update', updated_bundles={'ALP':revised}))
    assert update.status_code == 200, update.text
    after, = filtered(client, topic, 'ALP')
    assert after['inbox_item_id'] == alp['inbox_item_id']
    assert after['pending_proposal_count'] == 1
    assert len(filtered(client, topic, 'BET')) == 1
    assert client.get('/v2/research/radar/health').json()['pending_decision_count'] == 2
