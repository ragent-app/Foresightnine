from datetime import date

from app.fin_data.adapters import sec_periodic
from app.fin_data.adapters.sec_events.pacing import SecPacingError


def columnar(rows):
    return {key: [row.get(key, '') for row in rows] for key in
            ('accessionNumber', 'filingDate', 'form', 'items', 'primaryDocument')}


def row(acc, filed, items='2.02', form='8-K'):
    return {'accessionNumber': acc, 'filingDate': filed, 'form': form, 'items': items, 'primaryDocument': 'file.htm'}


def test_earnings_archive_loads_relevant_pages_and_filters_noise(monkeypatch):
    doc = {'filings': {'recent': columnar([row('0000000001-26-000001', '2026-01-13')]), 'files': [
        {'name': 'older.json', 'filingFrom': '2025-09-01', 'filingTo': '2025-10-31'},
        {'name': 'irrelevant.json', 'filingFrom': '2024-01-01', 'filingTo': '2024-12-31'},
    ]}}
    pages = {'older.json': columnar([row('0000000001-25-000001', '2025-10-14'),
                                    row('0000000001-25-000002', '2025-10-16', '8.01')])}
    fetched = []
    def fetch(url, **kwargs):
        name = url.rsplit('/', 1)[-1]
        fetched.append(name)
        return pages[name], 'sha'
    monkeypatch.setattr(sec_periodic, 'sec_get_json', fetch)
    rows, gaps = sec_periodic.earnings_submission_rows('1', doc, period_start=date(2025, 9, 30), as_of=date(2025, 11, 5))
    assert not gaps and fetched == ['older.json']
    assert [r['accession'] for r in rows] == ['0000000001-25-000001']


def test_earnings_archive_failed_relevant_page_is_explicit(monkeypatch):
    doc = {'filings': {'recent': columnar([]), 'files': [
        {'name': 'older.json', 'filingFrom': '2025-09-01', 'filingTo': '2025-10-31'}]}}
    def fail(*args, **kwargs):
        raise SecPacingError('network_failed', 'unavailable')
    monkeypatch.setattr(sec_periodic, 'sec_get_json', fail)
    rows, gaps = sec_periodic.earnings_submission_rows('1', doc, period_start=date(2025, 9, 30), as_of=date(2025, 11, 5))
    assert not rows and gaps and 'network_failed' in gaps[0]
