"""Offline checks of news permission, SEC retrieval provenance, timing and copies."""
from datetime import datetime, timezone
from types import SimpleNamespace

import app.main as api
from tests.test_continuous_research_v1 import env, _create_t0


def test_news_requires_retrieved_sec_and_verified_acceptance(env, monkeypatch):
    client, headers = env['client'], env['headers']
    baseline = _create_t0(env)
    period = next(c for c in baseline['candidates'] if c['symbol'] == 'JPM')['fact_bundle']['period_end_date']
    url = 'https://www.sec.gov/Archives/edgar/data/19617/000001961725000001/report.htm'
    original_text = f'For {period}, ROTCE was 18.00%.'
    perms = {'store': True, 'display': True, 'model_input': True, 'export': True}
    def create(**kwargs):
        res = client.post('/v2/research/sources', headers=headers, json={'permissions': perms, **kwargs})
        assert res.status_code == 201, res.text
        return res.json()['source_id']
    lead = create(title='news', text=f'JPM: {period}, ROTCE was 18.00%. {url}')
    forged = create(title='user marked official', text=original_text, kind='official', url=url,
                    published_at='2025-11-06T00:00:00Z')
    monkeypatch.setenv('FORESIGHTNINE_SEC_USER_AGENT', 'Example research team contact@example.com')
    monkeypatch.setattr(api, '_reserve_search_call', lambda *a, **kw: None)
    monkeypatch.setattr(api, 'reserve_sec_request', lambda *a, **kw: True)
    monkeypatch.setattr(api, 'fetch_sec_filing', lambda *a, **kw: SimpleNamespace(text=original_text,
        response_sha256='a' * 64, original_base64=None))
    fetched = client.post('/v2/research/sources/fetch', headers=headers, json={'url': url,
        'title': 'SEC', 'permissions': perms, 'published_at': '2020-01-01T00:00:00Z'})
    assert fetched.status_code == 201, fetched.text
    official = fetched.json()['source_id']
    # This is an SEC-sourced reproduction, not independent evidence.
    same_source = create(title='copy', text=f'JPM {period} ROTCE was 18.00%. {url}', url=url)
    fred = create(title='restricted', text=f'JPM {period} ROTCE was 18.00%. {url}', url='https://stlouisfed.org/news')
    topic = client.get(f"/v2/research/topics/{env['topic_id']}", headers=headers).json()
    attached = client.post(f"/v2/research/topics/{env['topic_id']}/sources", headers=headers,
        json={'parent_version_id': topic['versions'][-1]['version_id'], 'source_ids': [lead, forged, official, same_source, fred]})
    assert attached.status_code == 201, attached.text
    endpoint = f"/v2/research/topics/{env['topic_id']}/continuous/news-check"
    def check(a, b):
        r = client.post(endpoint, headers=headers, json={'symbol': 'JPM', 'source_id': a, 'original_source_id': b})
        assert r.status_code == 200, r.text
        return r.json()
    assert check(lead, forged)['status'] == 'lead_only'
    assert check(lead, official)['status'] == 'lead_only'  # user-provided publication time is not proof
    receipt = {'schema': 'sec-periodic-selection-v1', 'status': 'ok', 'cik': '0000019617',
        'source': 'https://data.sec.gov/submissions/CIK0000019617.json', 'source_sha256': 'b' * 64,
        'accession': '0000019617-25-000001', 'period_of_report': period, 'form': '10-Q', 'filed_at': '2025-11-06',
        'accepted_at': '2025-11-06T10:00:00+00:00', 'cutoff': '2025-11-07T00:00:00+00:00'}
    api.PEER_COMPANY_SNAPSHOTS.put('periodic-selection:0000019617',
        {'schema': 'sec-periodic-coverage-v1', 'receipts': [receipt]})
    assert check(same_source, official)['status'] == 'lead_only'
    assert check(fred, official)['status'] == 'lead_only'
    verified = check(lead, official)
    assert verified['status'] == 'verified', verified
    updated = next(c for c in verified['snapshot']['candidates'] if c['symbol'] == 'JPM')['fact_bundle']
    assert updated['disclosed_at'] == '2025-11-06T10:00:00+00:00'
    assert updated['metric_provenance']['rotce_pct']['independence'] == 'one_primary_disclosure'
    assert check(lead, official)['status'] == 'duplicate'
    # A new captured version of the same accession revises the original and
    # does not turn its earlier version into a new independent report.
    monkeypatch.setattr(api, 'fetch_sec_filing', lambda *a, **kw: SimpleNamespace(
        text=f'For {period}, ROTCE was 17.00%.', response_sha256='c' * 64, original_base64=None))
    changed = client.post('/v2/research/sources/fetch', headers=headers,
        json={'url': url, 'title': 'corrected SEC', 'permissions': perms})
    assert changed.status_code == 201, changed.text
    revised = changed.json()['source_id']
    revised_lead = create(title='correction', text=f'JPM: {period}, ROTCE was 17.00%. {url}')
    topic = client.get(f"/v2/research/topics/{env['topic_id']}", headers=headers).json()
    attached = client.post(f"/v2/research/topics/{env['topic_id']}/sources", headers=headers,
        json={'parent_version_id': topic['versions'][-1]['version_id'], 'source_ids': [revised, revised_lead]})
    assert attached.status_code == 201, attached.text
    corrected = check(revised_lead, revised)
    assert corrected['status'] == 'corrected', corrected
    assert corrected['snapshot']['parent_snapshot_id'] == verified['snapshot']['snapshot_id']
    assert check(lead, official)['status'] == 'duplicate'
