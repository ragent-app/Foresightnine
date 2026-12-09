from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

import app.main as api
from app.research_continuous import CompanyFactBundleRef, ReferencePriceAnchor, compute_corp_holding_period_scenarios
from app.research_continuous_corporate import _four_quarters, _select_ttm, _ttm_amount
from app import research_peer_compare as peer
from app.storage import InMemoryDocumentRepository


def fact(start, end, value, filed, acc):
    return {'start': start, 'end': end, 'val': value, 'filed': filed, 'accn': acc, 'form': '10-Q'}


def test_ttm_weighted_shares_and_eps_use_full_year_and_matched_ytd():
    shares = [fact('2024-07-01', '2025-06-30', 7465000000, '2025-07-30', 'fy'),
              fact('2024-07-01', '2024-12-31', 7469000000, '2025-01-29', 'prior'),
              fact('2025-07-01', '2025-12-31', 7463000000, '2026-01-28', 'current')]
    eps = [fact('2024-07-01', '2025-06-30', '13.64', '2025-07-30', 'fy'),
           fact('2024-07-01', '2024-12-31', '6.53', '2025-01-29', 'prior'),
           fact('2025-07-01', '2025-12-31', '8.87', '2026-01-28', 'current')]
    s = SimpleNamespace(facts_by_line={
        'shares_diluted': {'WeightedAverageNumberOfDilutedSharesOutstanding': {'shares': shares}},
        'eps_diluted': {'EarningsPerShareDiluted': {'USD/shares': eps}}})
    value, sources = _ttm_amount(s, 'eps_diluted', 'EarningsPerShareDiluted', 'USD/shares', date(2025, 12, 31))
    assert value == Decimal('15.98') and set(sources) == {'fy', 'prior', 'current'}
    value, _ = _ttm_amount(s, 'shares_diluted', 'WeightedAverageNumberOfDilutedSharesOutstanding', 'shares', date(2025, 12, 31), weighted=True)
    assert value != Decimal('7463000000') and Decimal('7460000000') < value < Decimal('7465000000')
    s.facts_by_line['eps_diluted']['EarningsPerShareDiluted']['USD/shares'] = eps[1:]
    assert _ttm_amount(s, 'eps_diluted', 'EarningsPerShareDiluted', 'USD/shares', date(2025, 12, 31))[0] is None


def test_unknown_dividends_block_but_confirmed_zero_is_allowed():
    bundle = CompanyFactBundleRef(entity_id='cik:1', cik='1', symbol='A', company_name='A', accession='a',
        form_type='10-Q', period_end_date='2025-09-30', period_label='Q3', disclosed_at='2025-10-30',
        obtained_at='2025-11-05', content_sha256='12345678', valuation_model='corp_fcf_total_return_v1',
        fcf_per_share_ttm_usd='5')
    price = ReferencePriceAnchor(symbol='A', price_usd='100', status='historical_reference')
    scenarios, _, missing = compute_corp_holding_period_scenarios(bundle, price)
    assert not scenarios and 'dividends_per_share_annual_usd' in missing
    scenarios, _, missing = compute_corp_holding_period_scenarios(bundle.model_copy(update={'dividends_per_share_annual_usd':'0'}), price)
    assert len(scenarios) == 3 and not missing


def test_periodic_failure_is_marked_unavailable():
    bundle = CompanyFactBundleRef(entity_id='cik:1', cik='1', symbol='A', company_name='A', accession='unavailable',
        form_type='n/a', period_end_date='2025-11-05', period_label='unavailable', disclosed_at='2025-11-05',
        obtained_at='2025-11-05', content_sha256='12345678', valuation_model='corp_fcf_total_return_v1',
        open_gaps=['periodic_selection_unavailable'])
    assert api._continuous_bundle_unavailable(bundle)


def test_force_refresh_reads_changed_companyfacts_even_when_latest_filing_fingerprint_is_same(monkeypatch, tmp_path):
    import json
    from app.fin_data.adapters.sec_events import pacing
    row = SimpleNamespace(form='10-Q', accession='0000000001-25-000001', filed_at=date(2025, 10, 30), period_of_report=date(2025, 9, 30))
    observed_ttl = []
    def submissions(*args, **kwargs):
        observed_ttl.append(kwargs['use_ttl_cache'])
        return SimpleNamespace(rows=[row], company_name='A', sic='1234', sic_description=None)
    monkeypatch.setattr(peer, 'fetch_company_submissions', submissions)
    count = []
    def download(*args, **kwargs):
        count.append(1)
        path = tmp_path / f'{len(count)}.json'
        value = 10 if len(count) == 1 else 20
        path.write_text(json.dumps({'facts': {'us-gaap': {'RevenueFromContractWithCustomerExcludingAssessedTax': {
            'units': {'USD': [fact('2025-07-01', '2025-09-30', value, '2025-10-30', row.accession)]}}}}}))
        return path, 'application/json', 'sha'
    monkeypatch.setattr(pacing, 'sec_get_to_tempfile', download)
    cache = InMemoryDocumentRepository()
    kwargs = dict(symbol='A', cik='1', user_agent='Research research@example.com', limiter=None, snapshot_cache=cache)
    first, hit = peer.load_or_fetch_company_snapshot(**kwargs)
    cached, hit2 = peer.load_or_fetch_company_snapshot(**kwargs)
    changed, hit3 = peer.load_or_fetch_company_snapshot(**kwargs, force_refresh=True)
    assert not hit and hit2 and not hit3 and len(count) == 2
    assert observed_ttl == [True, True, False]
    get = lambda s: s.facts_by_line['revenue']['RevenueFromContractWithCustomerExcludingAssessedTax']['USD'][0]['val']
    assert get(first) == get(cached) == 10 and get(changed) == 20


def test_corporate_identity_respects_cutoff_and_refresh(monkeypatch):
    from app.fin_data.adapters.sec_events import pacing
    from app import research_continuous_corporate as corp
    snap = SimpleNamespace(cik='0000000001', symbol='A', company_name='A', sic='1234')
    loader_kwargs = []
    def load(**kwargs):
        loader_kwargs.append(kwargs)
        return snap, False
    monkeypatch.setattr(api, 'load_or_fetch_company_snapshot', load)
    monkeypatch.setattr(api, 'qualify_bank_sector_applicability', lambda **kw: SimpleNamespace(is_bank_v4a=False))
    doc = {'filings': {'recent': {
        'accessionNumber': ['0000000001-26-000002', '0000000001-26-000001', '0000000001-25-000001'],
        'form': ['10-Q', '10-Q', '10-Q'], 'filingDate': ['2026-01-29', '2026-01-28', '2025-10-29'],
        'reportDate': ['2025-12-31', '2025-12-31', '2025-09-30'],
        'acceptanceDateTime': ['2026-01-29T21:30:33Z', '2026-01-28T21:07:34Z', '2025-10-29T20:10:48Z'],
        'primaryDocument': ['later.htm', 'current.htm', 'first.htm']}, 'files': []}}
    monkeypatch.setattr(pacing, 'sec_get_json', lambda *args, **kwargs: (doc, 'sha'))
    monkeypatch.setattr(corp, 'corporate_metrics', lambda snap, cutoff, end: {
        'fcf': '1', 'eps': '2', 'dps': '0', 'revenue_yoy': '3', 'operating_margin': '4',
        'accessions': [], 'metric_provenance': {}})
    cache = InMemoryDocumentRepository()
    hooks = {'policy': object(), 'snapshot_cache': cache, 'quote_resolver': lambda *args: (None, None, None)}
    t0, _ = api._fetch_continuous_candidate_inputs('x', 'A', as_of_date=date(2025, 11, 5), as_of_iso='2025-11-05T16:30:00-05:00', hook_dict=hooks)
    t1, _ = api._fetch_continuous_candidate_inputs('x', 'A', as_of_date=date(2026, 1, 29), as_of_iso='2026-01-29T16:30:00-05:00', hook_dict=hooks, refresh_disclosure=True)
    assert t0.accession == '0000000001-25-000001' and t0.period_end_date == '2025-09-30'
    assert t1.accession == '0000000001-26-000001' and t1.period_end_date == '2025-12-31'
    assert loader_kwargs[0]['force_refresh'] is False and loader_kwargs[1]['force_refresh'] is True
    monkeypatch.setattr(pacing, 'sec_get_json', lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError('offline called SEC')))
    offline, _ = api._fetch_continuous_candidate_inputs('x', 'A', as_of_date=date(2026, 1, 29), as_of_iso='2026-01-29T16:30:00-05:00', hook_dict=hooks, cache_only=True)
    assert offline.accession == t1.accession and offline.content_sha256 == t1.content_sha256
    later, _ = api._fetch_continuous_candidate_inputs('x', 'A', as_of_date=date(2026, 1, 30), as_of_iso='2026-01-30T16:30:00-05:00', hook_dict=hooks, cache_only=True)
    assert 'periodic_selection_unavailable' in later.open_gaps
    cache.clear()
    bare, _ = api._fetch_continuous_candidate_inputs('x', 'A', as_of_date=date(2026, 1, 29), as_of_iso='2026-01-29T16:30:00-05:00', hook_dict=hooks, cache_only=True)
    assert 'periodic_selection_unavailable' in bare.open_gaps


def test_quarterly_ttm_single_tag_unit_and_day_weighted_shares():
    periods = [('2025-01-01','2025-03-31'), ('2025-04-01','2025-06-30'),
               ('2025-07-01','2025-09-30'), ('2025-10-01','2025-12-31')]
    rows = [fact(s, e, v, '2026-02-01', str(i)) for i, ((s,e),v) in enumerate(zip(periods, [10,20,30,40]))]
    snap = SimpleNamespace(taxonomy='us-gaap', facts_by_line={'revenue': {'Revenues': {'USD': rows}},
        'shares_diluted': {'WeightedAverageNumberOfDilutedSharesOutstanding': {'shares': rows}}})
    value, acc, tag = _select_ttm(snap, 'revenue', 'USD', date(2025,12,31))
    assert value == 100 and len(acc) == 4 and tag == 'Revenues'
    value, _ = _four_quarters(snap, 'shares_diluted', 'WeightedAverageNumberOfDilutedSharesOutstanding', 'shares', date(2025,12,31), weighted=True)
    assert value == Decimal(10*90 + 20*91 + 30*92 + 40*92) / Decimal(365)
    snap.facts_by_line['revenue']['Revenues']['USD'].pop()
    assert _select_ttm(snap, 'revenue', 'USD', date(2025,12,31))[0] is None


def test_periodic_coverage_is_bounded_and_never_extended_offline():
    from app.fin_data.adapters.sec_periodic import select_periodic_submissions, store_verified_periodic_selection, load_verified_periodic_selection
    cache = InMemoryDocumentRepository()
    start = datetime(2026,1,29,21,30,tzinfo=timezone.utc)
    doc = {'filings': {'recent': {'accessionNumber':['0000000001-26-000001'], 'form':['10-Q'],
        'filingDate':['2026-01-28'], 'acceptanceDateTime':['2026-01-28T21:00:00Z'],
        'reportDate':['2025-12-31'], 'primaryDocument':['a.htm']}, 'files':[]}}
    for i in range(50):
        cutoff = start + timedelta(minutes=i)
        selected = select_periodic_submissions('1', doc, as_of=cutoff)
        store_verified_periodic_selection(cache, '1', cutoff, selected, source_sha256='sha')
    entry = cache.get('periodic-selection:0000000001')
    assert len(entry['receipts']) == 1
    assert load_verified_periodic_selection(cache, '1', start) is not None
    assert load_verified_periodic_selection(cache, '1', start + timedelta(minutes=50)) is None
    assert load_verified_periodic_selection(cache, '1', datetime(2026,1,28,20,59,tzinfo=timezone.utc)) is None


def test_same_day_unknown_acceptance_does_not_establish_complete_coverage():
    from app.fin_data.adapters.sec_periodic import select_periodic_submissions
    doc = {'filings': {'recent': {'accessionNumber':['0000000001-26-000001', '0000000001-25-000001'],
        'form':['10-Q','10-Q'], 'filingDate':['2026-01-29','2025-10-29'],
        'acceptanceDateTime':['','2025-10-29T20:00:00Z'],
        'reportDate':['2025-12-31','2025-09-30'], 'primaryDocument':['a.htm','b.htm']}, 'files':[]}}
    result = select_periodic_submissions('1', doc, as_of=datetime(2026,1,29,21,30,tzinfo=timezone.utc))
    assert result.status == 'partial' and 'periodic_acceptance_unknown_at_cutoff' in result.gaps
