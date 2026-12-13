from datetime import date
from types import SimpleNamespace

from app.research_continuous_corporate import prior_day_snapshot, revenue_ttm_history


def row(start, end, value, filed, accession):
    return {'start': start, 'end': end, 'val': value, 'filed': filed, 'accn': accession}


def snapshot(rows):
    class Snapshot(SimpleNamespace):
        def model_copy(self, *, update):
            return Snapshot(**{**self.__dict__, **update})
    return Snapshot(taxonomy='us-gaap', facts_by_line={'revenue': {'Revenues': {'USD': rows}}}, dei_shares_outstanding=[])


def test_history_tracks_fy_ytd_sources_and_does_not_bridge_missing_years():
    rows = [row('2024-01-01','2024-12-31',100,'2025-02-01','fy24'),
        row('2025-01-01','2025-09-30',90,'2025-10-20','ytd25'),
        row('2024-01-01','2024-09-30',70,'2024-10-20','ytd24'),
        row('2023-01-01','2023-12-31',80,'2024-02-01','fy23'),
        row('2023-01-01','2023-09-30',60,'2023-10-20','ytd23'),
        row('2021-01-01','2021-12-31',50,'2022-02-01','fy21'),
        row('2021-01-01','2021-09-30',40,'2021-10-20','ytd21')]
    safe = prior_day_snapshot(snapshot(rows), date(2025, 11, 1), date(2025, 9, 30))
    history, gaps = revenue_ttm_history(safe, date(2025, 9, 30), 'Revenues')
    assert [(x['period_end'], x['value']) for x in history] == [('2025-09-30', '120'), ('2024-09-30', '90')]
    assert set(history[0]['accessions']) == {'fy24', 'ytd24', 'ytd25'}
    assert any(g.startswith('revenue_ttm_2023-09-30_incomplete') for g in gaps)
    assert 'revenue_ttm_3y_missing_period' in gaps


def test_same_day_and_future_filings_cannot_enter_historical_ttm():
    rows = [row('2024-01-01','2024-12-31',100,'2025-02-01','fy'),
        row('2024-01-01','2024-09-30',70,'2024-10-20','prior'),
        row('2025-01-01','2025-09-30',90,'2025-10-20','same-day')]
    safe = prior_day_snapshot(snapshot(rows), date(2025, 10, 20), date(2025, 9, 30))
    history, gaps = revenue_ttm_history(safe, date(2025, 9, 30), 'Revenues')
    assert all(x['period_end'] != '2025-09-30' for x in history)
    assert 'revenue_ttm_2025-09-30_incomplete' in gaps


def test_candidate_emits_one_datum_per_sec_source(monkeypatch):
    from datetime import datetime, timezone
    from app import main as api
    from app import research_continuous_corporate as corp
    from app import research_declaration_evidence as declaration
    from app.fin_data.adapters.sec_events import pacing
    from app.storage import InMemoryDocumentRepository

    snap = SimpleNamespace(cik='0000000001', symbol='A', company_name='A', sic='1234')
    monkeypatch.setattr(api, 'load_or_fetch_company_snapshot', lambda **kw: (snap, False))
    monkeypatch.setattr(api, 'qualify_bank_sector_applicability', lambda **kw: SimpleNamespace(is_bank_v4a=False))
    doc = {'filings': {'recent': {'accessionNumber': ['0000000001-25-000001'], 'form': ['10-Q'],
        'filingDate': ['2025-10-29'], 'reportDate': ['2025-09-30'],
        'acceptanceDateTime': ['2025-10-29T20:10:48Z'], 'primaryDocument': ['x.htm']}, 'files': []}}
    monkeypatch.setattr(pacing, 'sec_get_json', lambda *a, **kw: (doc, 'sha'))
    history = [{'period_end': '2025-09-30', 'value': '120', 'tag': 'Revenues', 'accessions': ['fy24', 'ytd25', 'ytd24']},
               {'period_end': '2024-09-30', 'value': '90', 'tag': 'Revenues', 'accessions': ['fy23']}]
    monkeypatch.setattr(corp, 'corporate_metrics', lambda *a: {'fcf': '1', 'eps': '2', 'dps': '0',
        'revenue_yoy': '3', 'operating_margin': '4', 'accessions': ['fy24', 'ytd25', 'ytd24', 'fy23'],
        'metric_provenance': {}, 'revenue_ttm_history': history, 'revenue_ttm_gaps': ['revenue_ttm_2y_missing_period']})
    monkeypatch.setattr(declaration, 'supplement_declared_dividends', lambda values, *a, **kw: values)
    bundle, _ = api._fetch_continuous_candidate_inputs('x', 'A', as_of_date=date(2025, 11, 5),
        as_of_iso='2025-11-05T16:30:00-05:00', hook_dict={'policy': object(),
            'snapshot_cache': InMemoryDocumentRepository(), 'quote_resolver': lambda *a: (None, None, None)})
    rows = bundle.operating_metrics
    assert len(rows) == 4 and all(r.name == 'revenue_ttm_usd' and r.unit == r.currency == 'USD' for r in rows)
    assert {r.source_id for r in rows} == {'sec:0000000001:fy24', 'sec:0000000001:ytd25', 'sec:0000000001:ytd24', 'sec:0000000001:fy23'}
    assert set(r.source_id for r in rows).issubset(bundle.source_ids)
    assert 'revenue_ttm_2y_missing_period' in bundle.open_gaps
