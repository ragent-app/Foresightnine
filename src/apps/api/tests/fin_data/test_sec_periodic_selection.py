from datetime import date, datetime, timezone

import pytest

from app.fin_data.adapters.sec_periodic import select_periodic_submissions


def _columns(rows):
    keys = ('accessionNumber', 'form', 'filingDate', 'acceptanceDateTime', 'primaryDocument')
    return {key: [row[i] for row in rows] for i, key in enumerate(keys)}


def test_archives_select_only_relevant_page_and_cutoff_amendments(monkeypatch):
    recent = _columns([('0000019617-26-000001', '10-Q', '2026-05-01', '2026-05-01T20:00:00Z', 'q.htm')])
    archive = _columns([
        ('0000019617-24-000002', '10-K/A', '2024-03-01', '2024-03-01T20:00:00Z', 'a.htm'),
        ('0000019617-24-000001', '10-K', '2024-02-01', '2024-02-01T20:00:00Z', 'k.htm'),
    ])
    root = {'filings': {'recent': recent, 'files': [
        {'name': 'CIK0000019617-submissions-001.json', 'filingFrom': '2023-01-01', 'filingTo': '2025-12-31'},
        {'name': 'CIK0000019617-submissions-002.json', 'filingFrom': '2000-01-01', 'filingTo': '2022-12-31'},
    ]}}
    calls = []
    def get(url, **kwargs):
        calls.append(url)
        return archive, 'hash'
    monkeypatch.setattr('app.fin_data.adapters.sec_periodic.sec_get_json', get)
    result = select_periodic_submissions('19617', root, as_of=datetime(2024, 3, 1, 19, tzinfo=timezone.utc))
    assert result.status == 'ok' and result.row.accession == '0000019617-24-000001'
    assert result.pages_fetched == 1 and len(calls) == 1
    result = select_periodic_submissions('19617', root, as_of=date(2024, 3, 1))
    assert result.row.form == '10-K/A'
    result = select_periodic_submissions('19617', root, as_of=date(1990, 1, 1))
    assert result.status == 'no_periodic_filing' and result.row is None


def test_relevant_archive_failure_is_partial(monkeypatch):
    from app.fin_data.adapters.sec_events.pacing import SecPacingError
    root = {'filings': {'recent': _columns([]), 'files': [
        {'name': 'CIK0000019617-submissions-001.json', 'filingFrom': '2020-01-01', 'filingTo': '2025-01-01'}]}}
    def fail(*args, **kwargs):
        raise SecPacingError('source_unavailable', 'offline', retryable=True)
    monkeypatch.setattr('app.fin_data.adapters.sec_periodic.sec_get_json', fail)
    result = select_periodic_submissions('19617', root, as_of=date(2024, 1, 1))
    assert result.status == 'partial' and result.row is None
    assert result.gaps == ('submissions_page_failed:CIK0000019617-submissions-001.json:source_unavailable',)


def test_peer_cik_identity_deduplication_and_unavailable_are_visible(monkeypatch):
    from app import main
    from app.research_peer_compare import PeerCompanySnapshot
    from app.fin_data.adapters.sec_events.pacing import SecPacingError
    calls = []
    def load(*, symbol, cik=None, **kwargs):
        calls.append((symbol, cik))
        if symbol == 'MISSING':
            raise SecPacingError('ticker_not_found', 'unknown', retryable=False)
        return PeerCompanySnapshot(cik=cik or '123', symbol=symbol, company_name=symbol,
            sic='3571', projection_version=6), False
    monkeypatch.setattr(main, 'load_or_fetch_company_snapshot', load)
    matrix = main._run_peer_compare_core(account_id='test', primary_symbol='OLD',
        symbols=['OLD', 'NEW', 'MISSING'], as_of=date(2020, 1, 1),
        symbol_ciks={'OLD': '123', 'NEW': '123'}, hook_dict={'quote_resolver': lambda *_: (None, None, None)})
    assert set(calls) == {('OLD', '123'), ('NEW', '123'), ('MISSING', None)}
    outcomes = {item.symbol: item for item in matrix.symbol_results}
    assert outcomes['OLD'].identity_source == 'caller_cik'
    assert outcomes['OLD'].gaps == ['security_price_identity_unverified']
    assert outcomes['NEW'].status == 'duplicate' and outcomes['NEW'].duplicate_of == 'OLD'
    assert outcomes['MISSING'].status == 'unavailable' and outcomes['MISSING'].reason == 'ticker_not_found'
    assert len(matrix.companies) == 1


@pytest.mark.parametrize(('cutoff', 'pages', 'accession', 'filed'), [
    (date(2024, 12, 1), ['011', '012'], '0000019617-24-000611', date(2024, 10, 30)),
    (date(2025, 11, 5), ['001'], '0001628280-25-048859', date(2025, 11, 4)),
])
def test_frozen_jpm_full_archive_shape_selects_old_period(monkeypatch, cutoff, pages, accession, filed):
    import gzip
    import hashlib
    import json
    from pathlib import Path
    fixture = Path(__file__).parent / 'fixtures' / 'sec_periodic_jpm'
    expected = {'submissions': 'cbce732c341df15ac7e1ab2cbdaaac896ca1c2f62866d3af4681451e811107d2',
        '001': '3f3932030be8520807aacc1e8d91d76935aad61e8516b6cadf2023820c4b6b7c',
        '011': '474c1a2911cdc894b08354372e62b7c23a7ddcc273ea9ead073b1ae2d06b35f6',
        '012': 'c7e820632f98725e26130c19fded47e71bdfa2ed23344c7288822fd7657c53c2'}
    docs = {}
    for key, digest in expected.items():
        raw = gzip.decompress((fixture / f'{key}.json.gz').read_bytes())
        assert hashlib.sha256(raw).hexdigest() == digest
        docs[key] = json.loads(raw)
    calls = []
    def get(url, **kwargs):
        key = url.rsplit('-', 1)[-1].removesuffix('.json')
        calls.append(key)
        return docs[key], expected[key]
    monkeypatch.setattr('app.fin_data.adapters.sec_periodic.sec_get_json', get)
    result = select_periodic_submissions('19617', docs['submissions'], as_of=cutoff)
    assert result.status == 'ok' and calls == pages
    assert result.row.accession == accession
    assert result.row.filed_at == filed
