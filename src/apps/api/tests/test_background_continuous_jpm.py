"""Frozen SEC submissions and archives replayed through the actual background lifecycle.

The reduced submissions JSON preserves real JPM filing metadata; the Q3 10-Q
and Q3 8-K rows were reconstructed from the recorded SEC manifest. The SEC
archive files are captured source bytes. T0/T1 clock and one $200 manual QA quote
are fixed; no candidate event, earnings release, or new result is injected.
"""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import gzip, hashlib, json, time
from pathlib import Path
from uuid import uuid4
from fastapi.testclient import TestClient
import app.main as api
import app.research_radar_scheduler as scheduler
from app.fin_data.adapters.sec_events import SecPacingLimiter
from app.research_peer_compare import project_companyfacts_to_snapshot
from tests.fin_data.helpers import Reply

FIX = Path(__file__).parent / 'fixtures/background_sec_jpm'
ACC = '0001628280-26-001902'
CIK = '0000019617'

def wait_for(predicate, timeout=120):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value: return value
        time.sleep(.05)
    raise AssertionError('background lifecycle did not reach expected state')

def test_background_lifespan_discovers_sec_release_and_deduplicates(monkeypatch, allow_synthetic_continuous_inputs):
    monkeypatch.setenv('FORESIGHTNINE_LOCAL_AUTH_MODE', 'mock')
    monkeypatch.setenv('FORESIGHTNINE_RADAR_BG_ENABLED', '1')
    monkeypatch.setenv('FORESIGHTNINE_SEC_USER_AGENT', 'ForesightNine Test ops@example.com')
    api.reset_state()
    raw_submissions = json.loads((FIX / 'submissions.json').read_text())
    companyfacts = json.loads(gzip.decompress((FIX / 'jpm-companyfacts.json.gz').read_bytes()))
    assert hashlib.sha256(gzip.decompress((FIX / 'jpm_4q25_ex99_2.htm.gz').read_bytes())).hexdigest() == '6f987a86fdfcc523e5a7e4f40bfb045ec4ec69422c6bca0c8b9ecd2eebb3cedc'
    stage = ['T0']
    calls = []
    def transport(method, url, headers, body, timeout):
        calls.append((stage[0], url))
        if url.endswith('/api/xbrl/companyfacts/CIK0000019617.json'):
            return Reply(200, gzip.decompress((FIX / 'jpm-companyfacts.json.gz').read_bytes()))
        if url.endswith('/submissions/CIK0000019617.json'):
            raw = json.loads(json.dumps(raw_submissions))
            if stage[0] == 'T0':
                recent = raw['filings']['recent']; n = len(recent['accessionNumber'])
                idx = [i for i, acc in enumerate(recent['accessionNumber']) if acc != ACC]
                raw['filings']['recent'] = {k: [v[i] for i in idx] if isinstance(v, list) and len(v) == n else v for k,v in recent.items()}
            return Reply(200, json.dumps(raw).encode())
        if url.endswith('/company_tickers.json'):
            return Reply(200, json.dumps({'0': {'cik_str': 19617, 'ticker': 'JPM', 'title': 'JPMORGAN CHASE & CO'}}).encode())
        old = '/000162828025044845/' in url
        new = '/000162828026001902/' in url
        if old or new:
            name = url.rsplit('/', 1)[-1]
            if name.endswith('supplement.htm'):
                source = 'jpm_3q25_ex99_2.htm.gz' if old else 'jpm_4q25_ex99_2.htm.gz'
                return Reply(200, gzip.decompress((FIX / source).read_bytes()), {'content-type': 'text/html'})
            path = FIX / (('t0-' if old else '') + name)
            if path.exists(): return Reply(200, path.read_bytes(), {'content-type': 'application/json' if name.endswith('.json') else 'text/html'})
        return Reply(404, b'Not found', {'content-type': 'text/plain'})
    limiter = SecPacingLimiter(rate_per_sec=9, burst=1000)
    snap = project_companyfacts_to_snapshot(cik=CIK, symbol='JPM', company_name='JPMORGAN CHASE & CO', sic='6021', sic_description='National Commercial Banks', latest_periodic_accession='0001628280-25-048859', latest_periodic_filed_at='2025-11-04', companyfacts_doc=companyfacts)
    api.PEER_COMPANY_SNAPSHOTS.put('snap:' + CIK, snap.model_dump(mode='json'))
    api.PEER_COMPANY_SNAPSHOTS.put('sym:JPM', {'symbol': 'JPM', 'cik': CIK})
    hook = {'transport': transport, 'limiter': limiter, 'quote_resolver': lambda sym, dt: (Decimal('200.00'), '2025-11-05', 'fixture_market')}
    api.set_sec_events_hook(hook)
    current = [datetime(2025, 11, 5, 21, 30, tzinfo=timezone.utc)]
    client = TestClient(api.app)
    reg = client.post('/v1/auth/local/register', json={'email': f'{uuid4().hex}@example.test', 'password': 'correct horse battery staple!'})
    headers = {'Authorization': 'Bearer ' + reg.json()['access_token']}
    monkeypatch.setattr(api.lifecycle_clock, 'now', lambda: current[0])
    monkeypatch.setattr(scheduler, '_utcnow', lambda: current[0])
    monkeypatch.setattr(api, '_radar_bg_sweep_interval_seconds', lambda: .2)
    topic_response = client.post('/v2/research/topics', headers=headers, json={'question': 'Track JPM disclosures'})
    assert topic_response.status_code in (200, 201), topic_response.text
    topic = topic_response.json()['topic_id']
    bundle, price = api._fetch_continuous_candidate_inputs(reg.json()['account']['account_id'], 'JPM', as_of_date=date(2025,11,5), as_of_iso=current[0].isoformat(), hook_dict=hook)
    assert bundle.accession == '0001628280-25-048859'
    assert bundle.tbvps_reported_usd == '105.70'
    candidate = {'fact_bundle': bundle.model_dump(mode='json'), 'reference_price': price.model_dump(mode='json')}
    created = client.post(f'/v2/research/topics/{topic}/continuous/snapshots', headers=headers, json={'as_of': current[0].isoformat(), 'candidates': [candidate]})
    assert created.status_code == 200, created.text
    parent_id = created.json()['snapshot_id']
    tracked = client.post(f'/v2/research/topics/{topic}/continuous/tracking', headers=headers, json={'enabled': True, 'check_interval_minutes': 5})
    sid = tracked.json()['subscription_ids'][0]
    try:
        with client:
            def getsub():
                response = client.get('/v2/research/radar/subscriptions', headers=headers)
                assert response.status_code == 200, response.text
                return next(s for s in response.json() if s['subscription_id'] == sid)
            def gethistory():
                response = client.get(f'/v2/research/topics/{topic}/continuous/snapshots', headers=headers)
                assert response.status_code == 200, response.text
                return response.json()
            wait_for(lambda: (api.RUNTIME_MAINTENANCE_LEASES.get(f'lease:radar_sub:{sid}') or {}).get('last_completed_at') == current[0].isoformat())
            sub0 = getsub()
            initial_history = gethistory()['snapshots']
            assert sub0['next_check_at'] and len(initial_history) == 1, [(s['snapshot_id'], s.get('parent_snapshot_id'), s.get('created_at'), s.get('is_simulated'), s.get('update_diff')) for s in initial_history]
            assert not client.get('/v2/research/inbox', headers=headers).json()['items']
            stage[0] = 'T1'; current[0] = datetime(2026, 1, 13, 21, 30, tzinfo=timezone.utc)
            account_id = reg.json()['account']['account_id']
            # Wait for the sweep boundary, then verify its receipt and delivered state.
            # Parsing the archived exhibit can outlive a short snapshot polling window.
            wait_for(lambda: (api.RUNTIME_MAINTENANCE_LEASES.get(f'lease:radar_sub:{sid}') or {}).get('last_completed_at') == current[0].isoformat())
            receipts = [r for k, r in api.CONTINUOUS_RESEARCH_EVENTS.items()
                        if k.startswith(f"radar_receipt:{account_id}:") and r["started_at"] == current[0].isoformat()]
            receipt, = receipts
            assert not receipt.get("error") and receipt["topic_delivery"].get("created") == 1
            assert receipt["event_scan_responses"].get("submissions:200", 0) > 0
            assert sum(receipt["event_scan_responses"].values()) <= receipt["event_scan_requests"]
            history = gethistory()
            assert len(history["snapshots"]) == 2
            latest = history['latest_snapshot']
            assert latest['parent_snapshot_id'] == parent_id
            assert latest['candidates'][0]['fact_bundle']['accession'] == ACC
            assert latest['candidates'][0]['fact_bundle']['tbvps_reported_usd'] == '107.56'
            assert any(ACC in key for key in latest['source_event_keys'])
            inbox = client.get('/v2/research/inbox', headers=headers).json()['items']
            inbox_ids = sorted(i['inbox_item_id'] for i in inbox)
            item = next(i for i in inbox if i.get('snapshot_id') == latest['snapshot_id'])
            assert item['symbol'] == 'JPM' and item['accession'] == ACC
            assert client.get(f"/v2/research/topics/{topic}/continuous/snapshots/{item['snapshot_id']}", headers=headers).status_code == 200
            sub1 = getsub()
            assert sub1['last_checked_at'] != sub0['last_checked_at'] and sub1['next_check_at']
            scans1 = len([u for stage_i,u in calls if stage_i == 'T1' and '/submissions/' in u])
            current[0] += timedelta(minutes=6)
            wait_for(lambda: (api.RUNTIME_MAINTENANCE_LEASES.get(f'lease:radar_sub:{sid}') or {}).get('last_completed_at') == current[0].isoformat())
            sub2 = getsub()
            assert sub2['last_checked_at'] != sub1['last_checked_at']
            assert sub2['next_check_at'] != sub1['next_check_at']
            assert len([u for stage_i,u in calls if stage_i == 'T1' and '/submissions/' in u]) > scans1
            assert len(gethistory()['snapshots']) == 2
            repeated_inbox = client.get('/v2/research/inbox', headers=headers).json()['items']
            assert sorted(i['inbox_item_id'] for i in repeated_inbox) == inbox_ids
            assert len([i for i in repeated_inbox if i.get('snapshot_id') == latest['snapshot_id']]) == 1
            print('background_replay_receipt', json.dumps({'baseline_snapshot': parent_id, 'new_snapshot': latest['snapshot_id'], 'new_parent': latest['parent_snapshot_id'], 'disclosure_accession': ACC, 't0_subscription': {'last': sub0['last_checked_at'], 'next': sub0['next_check_at']}, 't1_subscription': {'last': sub1['last_checked_at'], 'next': sub1['next_check_at']}, 'repeat_subscription': {'last': sub2['last_checked_at'], 'next': sub2['next_check_at']}, 'inbox_ids': inbox_ids, 'snapshot_card_count': len([i for i in repeated_inbox if i.get('snapshot_id') == latest['snapshot_id']]), 'index_sha256': hashlib.sha256((FIX / 'index.json').read_bytes()).hexdigest(), 'exhibit_sha256': hashlib.sha256(gzip.decompress((FIX / 'jpm_4q25_ex99_2.htm.gz').read_bytes())).hexdigest()}))
    finally:
        api.set_sec_events_hook(None)
        api.reset_state()
