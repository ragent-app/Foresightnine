from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
import app.main as api
from app.research_continuous import CompanyFactBundleRef, ReferencePriceAnchor, build_initial_continuous_snapshot, apply_continuous_update
from app.research_radar_scheduler import FilingWatchSubscription

@pytest.fixture
def state(monkeypatch):
    monkeypatch.setenv('FORESIGHTNINE_LOCAL_AUTH_MODE', 'mock')
    api.reset_state()
    client = TestClient(api.app)
    response = client.post('/v1/auth/local/register', json={'email': f'{uuid4().hex}@example.test', 'password': 'correct horse battery staple!'})
    assert response.status_code in (200, 201), response.text
    body = response.json()
    headers = {'Authorization': f"Bearer {body['access_token']}"}
    topic = client.post('/v2/research/topics', headers=headers, json={'question': 'Track JPM'}).json()['topic_id']
    bundle = CompanyFactBundleRef(entity_id='cik:0000019617', cik='0000019617', symbol='JPM', company_name='JPMorgan', accession='acc-1', form_type='10-Q', period_end_date='2026-06-30', period_label='2026Q2', disclosed_at='2026-07-01', obtained_at='2026-07-01', content_sha256='abcdefgh', tbvps_reported_usd='100', rotce_pct='15', cet1_pct='13')
    price = ReferencePriceAnchor(symbol='JPM', price_usd='150', price_date='2026-07-01', status='ok')
    snapshot = build_initial_continuous_snapshot(topic_id=topic, account_id=body['account']['account_id'], question='Track JPM', as_of='2026-07-01T00:00:00+00:00', candidates=[(bundle, price)], tracking_status='tracked')
    api.CONTINUOUS_RESEARCH_SNAPSHOTS.put(snapshot.snapshot_id, snapshot)
    yield client, headers, topic, snapshot, bundle, price
    api.reset_state()

def test_stale_subscription_link_cannot_fetch_for_untracked_snapshot_without_metadata(state, monkeypatch):
    _client, _headers, topic, snapshot, bundle, price = state
    snapshot = snapshot.model_copy(update={'tracking_status': 'untracked'})
    api.CONTINUOUS_RESEARCH_SNAPSHOTS.put(snapshot.snapshot_id, snapshot)
    sub = FilingWatchSubscription(account_id=snapshot.account_id, topic_id=topic, topic_ids=[topic],
                                  cik=bundle.cik, symbol=bundle.symbol)
    api.WATCH_SUBSCRIPTIONS.put(sub.subscription_id, sub)
    assert not api._radar_external_fetch_authorized(sub)
    calls = []
    def fetch(*args, **kwargs):
        calls.append(kwargs['cache_only'])
        return bundle, price
    monkeypatch.setattr(api, '_fetch_continuous_candidate_inputs', fetch)
    counts = api._refresh_core_research(snapshot.account_id, [sub], {})
    assert calls == []
    assert counts == {}
    assert api.CONTINUOUS_RESEARCH_EVENTS.get(api._topic_check_key(snapshot.account_id, topic)) is None

def test_stopped_topic_is_not_refreshed_after_simulation(state, monkeypatch):
    client, headers, topic, snapshot, bundle, price = state
    simulated, _ = apply_continuous_update(snapshot, as_of='2026-07-02T00:00:00+00:00', trigger_kind='price_control_sim', updated_prices={'JPM': price.model_copy(update={'price_usd': '90', 'is_simulated': True})})
    api.CONTINUOUS_RESEARCH_SNAPSHOTS.put(simulated.snapshot_id, simulated)
    response = client.post(f'/v2/research/topics/{topic}/continuous/tracking', headers=headers, json={'enabled': False})
    assert response.status_code == 200, response.text
    sub = FilingWatchSubscription(account_id=snapshot.account_id, topic_id=topic, topic_ids=[topic], cik=bundle.cik, symbol='JPM', company_name='JPMorgan')
    calls = []
    monkeypatch.setattr(api, '_fetch_continuous_candidate_inputs', lambda *args, **kwargs: (calls.append(True) or (bundle, price)))
    api._refresh_continuous_topics_for_subscription(snapshot.account_id, sub, new_accessions=['acc-2'])
    assert not calls
    assert len(api._topic_continuous_snapshots(snapshot.account_id, topic)) == 2

def test_radar_does_not_write_snapshot_for_unchanged_inputs(state, monkeypatch):
    client, headers, topic, snapshot, bundle, price = state
    response = client.post(f'/v2/research/topics/{topic}/continuous/tracking', headers=headers, json={'enabled': True})
    assert response.status_code == 200, response.text
    sub = api.WATCH_SUBSCRIPTIONS.get(response.json()['subscription_ids'][0])
    monkeypatch.setattr(api, '_fetch_continuous_candidate_inputs', lambda *args, **kwargs: (bundle, price))
    api._refresh_continuous_topics_for_subscription(snapshot.account_id, sub, new_accessions=['acc-2'])
    assert len(api._topic_continuous_snapshots(snapshot.account_id, topic)) == 1

def test_check_now_reuses_real_parent_and_records_only_changed_inputs(state, monkeypatch):
    client, headers, topic, snapshot, bundle, price = state
    simulated, _ = apply_continuous_update(snapshot, as_of='2026-07-02T00:00:00+00:00', trigger_kind='price_control_sim', updated_prices={'JPM': price.model_copy(update={'price_usd': '90', 'is_simulated': True})})
    api.CONTINUOUS_RESEARCH_SNAPSHOTS.put(simulated.snapshot_id, simulated)
    current = [bundle, price]
    monkeypatch.setattr(api, '_fetch_continuous_candidate_inputs', lambda *args, **kwargs: tuple(current))
    path = f'/v2/research/topics/{topic}/continuous/check-now'
    unchanged = client.post(path, headers=headers, json={})
    assert unchanged.status_code == 200, unchanged.text
    assert unchanged.json()['check_status'] == 'checked_unchanged'
    assert unchanged.json()['snapshot']['snapshot_id'] == snapshot.snapshot_id
    assert len(api._topic_continuous_snapshots(snapshot.account_id, topic)) == 2
    current[1] = price.model_copy(update={'price_usd': '155'})
    changed = client.post(path, headers=headers, json={})
    assert changed.status_code == 200, changed.text
    data = changed.json()
    assert data['check_status'] == 'checked_changed'
    assert data['snapshot']['parent_snapshot_id'] == snapshot.snapshot_id
    assert not data['snapshot']['is_simulated']
    repeated = client.post(path, headers=headers, json={})
    assert repeated.status_code == 200, repeated.text
    assert repeated.json()['check_status'] == 'checked_unchanged'
    assert repeated.json()['snapshot']['snapshot_id'] == data['snapshot']['snapshot_id']
    assert len(api._topic_continuous_snapshots(snapshot.account_id, topic)) == 3

def test_radar_records_actual_changed_disclosure_once(state, monkeypatch):
    client, headers, topic, snapshot, bundle, price = state
    response = client.post(f'/v2/research/topics/{topic}/continuous/tracking', headers=headers, json={'enabled': True})
    assert response.status_code == 200, response.text
    sub = api.WATCH_SUBSCRIPTIONS.get(response.json()['subscription_ids'][0])
    changed_bundle = bundle.model_copy(update={'accession': 'acc-2', 'content_sha256': 'ijklmnop', 'rotce_pct': '13'})
    monkeypatch.setattr(api, '_fetch_continuous_candidate_inputs', lambda *args, **kwargs: (changed_bundle, price))
    api._refresh_continuous_topics_for_subscription(snapshot.account_id, sub, new_accessions=['acc-2'])
    snapshots = api._topic_continuous_snapshots(snapshot.account_id, topic)
    assert len(snapshots) == 2
    assert snapshots[-1].parent_snapshot_id == snapshot.snapshot_id
    assert snapshots[-1].candidates[0].fact_bundle.accession == 'acc-2'
    api._refresh_continuous_topics_for_subscription(snapshot.account_id, sub, new_accessions=['acc-2'])
    assert len(api._topic_continuous_snapshots(snapshot.account_id, topic)) == 2

def test_partial_check_preserves_failed_bank_and_saves_successful_peer(state, monkeypatch):
    client, headers, topic, snapshot, bundle, price = state
    bac = bundle.model_copy(update={'cik': '0000070858', 'entity_id': 'cik:0000070858', 'symbol': 'BAC', 'company_name': 'Bank of America', 'accession': 'bac-1'})
    bac_price = price.model_copy(update={'symbol': 'BAC', 'price_usd': '40'})
    parent = build_initial_continuous_snapshot(topic_id=topic, account_id=snapshot.account_id, question='Compare banks', as_of=snapshot.as_of, candidates=[(bundle, price), (bac, bac_price)], tracking_status='tracked')
    api.CONTINUOUS_RESEARCH_SNAPSHOTS.put(parent.snapshot_id, parent)
    unavailable = bundle.model_copy(update={'accession': 'unavailable', 'content_sha256': 'badbadbad', 'open_gaps': ['bank_disclosure_unavailable']})
    changed = bac.model_copy(update={'accession': 'bac-2', 'content_sha256': 'newnewnew', 'rotce_pct': '12'})
    monkeypatch.setattr(api, '_fetch_continuous_candidate_inputs', lambda _account, sym, **kwargs: (unavailable, price) if sym == 'JPM' else (changed, bac_price))
    response = client.post(f'/v2/research/topics/{topic}/continuous/check-now', headers=headers, json={})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data['check_status'] == 'check_failed'
    assert 'JPM' in data['snapshot']['update_diff']['check_error']
    candidates = {c['symbol']: c for c in data['snapshot']['candidates']}
    assert candidates['JPM']['fact_bundle']['accession'] == 'acc-1'
    assert candidates['BAC']['fact_bundle']['accession'] == 'bac-2'
    history = client.get(f'/v2/research/topics/{topic}/continuous/snapshots', headers=headers).json()
    assert history['latest_check_status'] == 'check_failed'
    assert 'JPM' in history['latest_check_error']
    assert history['last_successful_check_at'] == parent.created_at


def test_radar_failure_preserves_disclosure_and_allows_later_recovery(state, monkeypatch):
    client, headers, topic, snapshot, bundle, price = state
    response = client.post(f'/v2/research/topics/{topic}/continuous/tracking', headers=headers, json={'enabled': True})
    sub = api.WATCH_SUBSCRIPTIONS.get(response.json()['subscription_ids'][0])
    unavailable = bundle.model_copy(update={'accession': 'unavailable', 'content_sha256': 'badbadbad', 'open_gaps': ['bank_disclosure_unavailable']})
    new_price = price.model_copy(update={'price_usd': '155'})
    current = [unavailable, new_price]
    monkeypatch.setattr(api, '_fetch_continuous_candidate_inputs', lambda *args, **kwargs: tuple(current))
    api._refresh_continuous_topics_for_subscription(snapshot.account_id, sub, new_accessions=['acc-2'])
    snapshots = api._topic_continuous_snapshots(snapshot.account_id, topic)
    assert len(snapshots) == 2
    assert snapshots[-1].candidates[0].fact_bundle.accession == 'acc-1'
    assert snapshots[-1].update_diff.check_status == 'check_failed'
    assert 'JPM' in snapshots[-1].update_diff.check_error
    current[0] = bundle.model_copy(update={'accession': 'acc-2', 'content_sha256': 'newnewnew'})
    api._refresh_continuous_topics_for_subscription(snapshot.account_id, sub, new_accessions=['acc-2'])
    snapshots = api._topic_continuous_snapshots(snapshot.account_id, topic)
    assert len(snapshots) == 3
    assert snapshots[-1].candidates[0].fact_bundle.accession == 'acc-2'
    history = client.get(f'/v2/research/topics/{topic}/continuous/snapshots', headers=headers).json()
    assert history['latest_check_status'] == 'checked_changed'
    assert history.get('latest_check_error') is None

def test_inbox_binds_jpm_disclosure_not_alphabetical_bac_price(state):
    _client, _headers, topic, snapshot, bundle, price = state
    bac = bundle.model_copy(update={'cik': '0000070858', 'entity_id': 'cik:0000070858', 'symbol': 'BAC', 'company_name': 'Bank of America', 'accession': 'bac-1', 'period_label': '2025-Q3', 'disclosed_at': '2025-10-31', 'period_end_date': '2025-09-30'})
    bac_price = price.model_copy(update={'symbol': 'BAC', 'price_usd': '40'})
    parent = build_initial_continuous_snapshot(topic_id=topic, account_id=snapshot.account_id, question='Compare banks', as_of=snapshot.as_of, candidates=[(bundle, price), (bac, bac_price)])
    jpm_update = bundle.model_copy(update={'accession': 'jpm-2', 'content_sha256': 'newnewnew', 'period_label': '2026-Q3', 'disclosed_at': '2026-10-15', 'period_end_date': '2026-09-30', 'rotce_pct': '12'})
    updated, _ = apply_continuous_update(parent, as_of='2026-10-16', trigger_kind='filing_update', updated_bundles={'JPM': jpm_update}, updated_prices={'BAC': bac_price.model_copy(update={'price_usd': '42'})})
    assert updated.update_diff.affected_symbols == ['BAC', 'JPM']
    item_id = api._emit_continuous_inbox_item(snapshot.account_id, topic, parent, updated)
    item = api.CHANGE_INBOX_ITEMS.get(item_id)
    assert item.symbol == 'JPM'
    assert item.headline.startswith('[JPM]')
    assert item.accession == 'jpm-2'
    assert item.disclosed_at == '2026-10-15'
    assert item.report_date == '2026-09-30'


def test_price_inbox_uses_quote_date_instead_of_old_filing_date(state):
    _client, _headers, topic, parent, _bundle, price = state
    updated, _ = apply_continuous_update(parent, as_of='2026-08-01', trigger_kind='price_update', updated_prices={'JPM': price.model_copy(update={'price_usd': '90', 'price_date': '2026-07-31'})})
    item_id = api._emit_continuous_inbox_item(parent.account_id, topic, parent, updated, event_symbol='JPM', force_emit_reason='Price flip triggered')
    item = api.CHANGE_INBOX_ITEMS.get(item_id)
    assert item.symbol == 'JPM'
    assert item.disclosed_at == '2026-07-31'
    assert item.report_date is None and item.accession is None
    assert item.source_channel == 'peer_relative'
    assert '报价日期不同' not in item.summary


def test_inbox_identifies_mixed_dates_and_no_relative_ranking(state):
    _, _, topic, snapshot, bundle, price = state
    known = bundle.model_copy(update={'dividends_per_share_annual_usd': '2'})
    peer = bundle.model_copy(update={'symbol': 'BAC', 'cik': '0000070858', 'entity_id': 'cik:0000070858'})
    price = price.model_copy(update={'status': 'current_close'})
    parent = build_initial_continuous_snapshot(topic_id=topic, account_id=snapshot.account_id,
        question='Compare', as_of=snapshot.as_of, candidates=[(known, price), (peer, price.model_copy(update={'symbol': 'BAC'}))])
    updated, _ = apply_continuous_update(parent, as_of='2026-10-16', trigger_kind='filing_update',
        updated_bundles={'JPM': known.model_copy(update={'accession': 'jpm-2', 'rotce_pct': '12'})},
        updated_prices={'JPM': price.model_copy(update={'price_date': '2026-10-16'})})
    item_id = api._emit_continuous_inbox_item(snapshot.account_id, topic, parent, updated)
    item = api.CHANGE_INBOX_ITEMS.get(item_id)
    assert item.snapshot_id == updated.snapshot_id
    assert '披露更新，暂不能比较相对优劣' in item.headline
    assert '报价日期不同' in item.summary

def test_radar_rechecks_tracking_after_fetch(state, monkeypatch):
    client, headers, topic, snapshot, bundle, price = state
    response = client.post(f'/v2/research/topics/{topic}/continuous/tracking', headers=headers, json={'enabled': True})
    sub = api.WATCH_SUBSCRIPTIONS.get(response.json()['subscription_ids'][0])
    def fetch(*args, **kwargs):
        stopped = client.post(f'/v2/research/topics/{topic}/continuous/tracking', headers=headers, json={'enabled': False})
        assert stopped.status_code == 200
        return bundle.model_copy(update={'accession': 'acc-2', 'content_sha256': 'newnewnew'}), price
    monkeypatch.setattr(api, '_fetch_continuous_candidate_inputs', fetch)
    api._refresh_continuous_topics_for_subscription(snapshot.account_id, sub, new_accessions=['acc-2'])
    assert len(api._topic_continuous_snapshots(snapshot.account_id, topic)) == 1
    assert api.CONTINUOUS_RESEARCH_EVENTS.get(api._topic_check_key(snapshot.account_id, topic))['tracking_status'] == 'untracked'

def test_verified_new_release_requires_period_source_and_cutoff(state):
    from datetime import date, datetime, timezone
    from decimal import Decimal
    from app.fin_data.adapters.sec_deep import EarningsReleaseExhibit, EarningsReleasePeriod, ParsedHtmlTable
    from app.research_continuous_bank_release import extract_verified_new_release, bundle_from_verified_release
    _client, _headers, _topic, snapshot, bundle, _price = state
    accession = '0000019617-26-000123'
    url = 'https://www.sec.gov/Archives/edgar/data/19617/000001961726000123/ex99.htm'
    table = ParsedHtmlTable(title='Consolidated results', headers=['Metric', 'September 30, 2026'], rows=[['Tangible book value per share', '$110.00']])
    exhibit = EarningsReleaseExhibit(exhibit_type='EX-99.1', filename='ex99.htm', url=url, text='', tables=[table], content_sha256='abcdefghi')
    release = EarningsReleasePeriod(period_role='current', accession=accession, filed_at=date(2026, 10, 15), accepted_at=datetime(2026, 10, 15, 12, tzinfo=timezone.utc), index_json_url=url, ex99_1=exhibit)
    evidence = {'source': '8k_supplement', 'accession': accession, 'url': url, 'exhibit': 'EX-99.1', 'period_end': '2026-09-30', 'column': 'September 30, 2026', 'row': 'Tangible book value per share', 'raw_value': '$110.00', 'unit': 'USD/share', 'unit_evidence': '$110.00', 'scale_evidence': 'unscaled per share'}
    def extractor(_period, end):
        return {'tbvps_usd': Decimal('110'), 'tbvps_usd_provenance': evidence} if end == date(2026, 9, 30) else {}
    verified = extract_verified_new_release(release, bundle.cik, '2026-06-30', extractor)
    assert verified is not None
    assert bundle_from_verified_release(bundle, verified, '2026-10-15T11:59:00+00:00') is None
    result = bundle_from_verified_release(bundle, verified, '2026-10-15T12:01:00+00:00')
    assert result.accession == accession and result.period_end_date == '2026-09-30'
    assert result.tbvps_reported_usd == '110'
    assert result.rotce_pct is None and result.cet1_pct is None and result.dividends_per_share_annual_usd is None
    assert result.operating_metrics[0].location.startswith(url)
    assert result.metric_provenance['tbvps_reported_usd']['unit_evidence'] == '$110.00'
    assert 'dividends_per_share_annual_unavailable' in result.open_gaps
    evidence['url'] = 'https://example.test/forged'
    assert extract_verified_new_release(release, bundle.cik, '2026-06-30', extractor) is None
    assert extract_verified_new_release(release, bundle.cik, '2026-09-30', extractor) is None

def test_new_release_helper_uses_real_table_extractor(state):
    from datetime import date, datetime, timezone
    from app.fin_data.adapters.sec_bank_disclosure import _extract_8k_supplement_metrics
    from app.fin_data.adapters.sec_deep import EarningsReleaseExhibit, EarningsReleasePeriod, ParsedHtmlTable
    from app.research_continuous_bank_release import extract_verified_new_release
    bundle = state[4]
    accession = '0000019617-26-000123'
    url = 'https://www.sec.gov/Archives/edgar/data/19617/000001961726000123/ex99.htm'
    table = ParsedHtmlTable(title='Consolidated results', headers=['Metric', 'September 30, 2026'], rows=[['Tangible book value per share', '$110.00']])
    exhibit = EarningsReleaseExhibit(exhibit_type='EX-99.1', filename='ex99.htm', url=url, text='', tables=[table], content_sha256='abcdefghi')
    release = EarningsReleasePeriod(period_role='current', accession=accession, filed_at=date(2026, 10, 15), accepted_at=datetime(2026, 10, 15, 12, tzinfo=timezone.utc), index_json_url=url, ex99_1=exhibit)
    verified = extract_verified_new_release(release, bundle.cik, '2026-06-30', _extract_8k_supplement_metrics)
    assert verified['metrics']['tbvps_usd']['value'] == '110.00'

def test_annual_dps_requires_declared_full_year_evidence(state):
    from datetime import date
    from decimal import Decimal
    from app.fin_data.adapters.sec_deep import EarningsReleaseExhibit, EarningsReleasePeriod, ParsedHtmlTable
    from app.research_continuous_bank_release import extract_verified_new_release, bundle_from_verified_release
    bundle = state[4]
    accession = '0000019617-26-000123'
    url = 'https://www.sec.gov/Archives/edgar/data/19617/000001961726000123/ex99.htm'
    table = ParsedHtmlTable(title='Consolidated', headers=['Metric', 'December 31, 2025'])
    ex = EarningsReleaseExhibit(exhibit_type='EX-99.1', filename='ex99.htm', url=url, text='', tables=[table], content_sha256='abcdefghi')
    release = EarningsReleasePeriod(period_role='current', accession=accession, filed_at=date(2026, 1, 15), index_json_url=url, ex99_1=ex)
    evidence = {'accession': accession, 'url': url, 'exhibit': 'EX-99.1', 'period_start': '2025-01-01', 'period_end': '2025-12-31', 'column': '2025', 'row': 'Dividends declared per share', 'raw_value': '$5.80', 'unit': 'USD/share', 'unit_evidence': '$5.80', 'scale_evidence': 'unscaled per share', 'dividend_basis': 'declared'}
    extract = lambda _release, _end: {'dividends_per_share_annual_usd': Decimal('5.80'), 'dividends_per_share_annual_usd_provenance': evidence}
    verified = extract_verified_new_release(release, bundle.cik, '2025-09-30', extract)
    result = bundle_from_verified_release(bundle, verified, '2026-01-16T00:00:00+00:00')
    assert result.dividends_per_share_annual_usd == '5.80'
    assert 'dividends_per_share_annual_unavailable' not in result.open_gaps
    evidence['dividend_basis'] = 'paid'
    assert extract_verified_new_release(release, bundle.cik, '2025-09-30', extract) is None
    evidence['dividend_basis'] = 'declared'
    evidence['period_start'] = '2025-10-01'
    assert extract_verified_new_release(release, bundle.cik, '2025-09-30', extract) is None

def test_event_date_in_table_body_cannot_create_reporting_period(state):
    from datetime import date
    from decimal import Decimal
    from app.fin_data.adapters.sec_deep import EarningsReleaseExhibit, EarningsReleasePeriod, ParsedHtmlTable
    from app.research_continuous_bank_release import extract_verified_new_release
    bundle = state[4]
    accession = '0000019617-26-000123'
    url = 'https://www.sec.gov/Archives/edgar/data/19617/000001961726000123/ex99.htm'
    table = ParsedHtmlTable(title='Consolidated', headers=['Metric', '4Q26'], rows=[['Dividend record date', 'December 15, 2026']])
    ex = EarningsReleaseExhibit(exhibit_type='EX-99.1', filename='ex99.htm', url=url, text='', tables=[table], content_sha256='abcdefghi')
    release = EarningsReleasePeriod(period_role='current', accession=accession, filed_at=date(2026, 12, 20), index_json_url=url, ex99_1=ex)
    def extractor(_period, end):
        return {'tbvps_usd': Decimal('110'), 'tbvps_usd_provenance': {'accession': accession, 'url': url, 'exhibit': 'EX-99.1', 'period_end': end.isoformat(), 'column': '4Q26', 'row': 'Tangible book value per share', 'raw_value': '$110', 'unit': 'USD/share', 'unit_evidence': '$110', 'scale_evidence': 'unscaled per share'}}
    assert extract_verified_new_release(release, bundle.cik, '2026-09-30', extractor) is None

def test_initial_bank_bundle_only_binds_adopted_verified_evidence(monkeypatch):
    from datetime import date
    from types import SimpleNamespace
    accession = '0000019617-25-000123'
    url = 'https://www.sec.gov/Archives/edgar/data/19617/000001961725000123/ex99.htm'
    common = {'source': '8k_supplement', 'accession': accession, 'url': url, 'exhibit': 'EX-99.1', 'period_end': '2025-09-30', 'column': '3Q25', 'unit_evidence': 'verified', 'scale_evidence': 'unscaled per share'}
    tbv = {**common, 'row': 'Tangible book value per share', 'raw_value': '$105.70', 'unit': 'USD/share'}
    rotce = {**common, 'row': 'Return on tangible common equity', 'raw_value': '20%', 'unit': 'percent'}
    bridge = SimpleNamespace(tbvps_reported_usd='105.70', tbvps_reported_verified=True, tbvps_reported_provenance=tbv, tbvps_xbrl_std_usd='104', tbvps_xbrl_std_verified=True)
    disc = SimpleNamespace(schema_version=api.BANK_DISCLOSURE_VERSION, cik='0000019617', symbol='JPM', company_name='JPMorgan', periodic_accession='periodic', periodic_form='10-Q', periodic_filed_at='2025-11-01', earnings_8k_accession=accession, earnings_8k_filed_at='2025-10-14', period_end_date='2025-09-30', fiscal_period_label='2025-Q3', tbvps_bridge=bridge, rotce_q_verified=True, rotce_q_reported_pct='20.00', rotce_q_provenance=rotce, cet1_standardized_pct=None, cet1_reg_min_pct=None, nii_gaap_q_usd=None, data_gaps=[], verified_newer_earnings_release=None)
    snap = SimpleNamespace(cik=disc.cik, sic='6021', company_name=disc.company_name)
    monkeypatch.setattr(api, 'load_or_fetch_company_snapshot', lambda **kw: (snap, False))
    monkeypatch.setattr(api, 'qualify_bank_sector_applicability', lambda **kw: SimpleNamespace(is_bank_v4a=True))
    selected_rotce = ['20']
    monkeypatch.setattr(api, 'evaluate_bank_diagnostics', lambda *a, **kw: SimpleNamespace(rotce_q_pct=selected_rotce[0], cet1_buffer_bps=None, flags=[]))
    def fetch():
        return api._fetch_continuous_candidate_inputs('acct', 'JPM', as_of_date=date(2025, 11, 5), as_of_iso='2025-11-05T12:00:00Z', hook_dict={'policy': object(), 'disclosure_loader': lambda *a, **kw: (disc, False), 'quote_resolver': lambda *a: (None, None, None)})[0]
    bundle = fetch()
    assert bundle.metric_provenance == {'tbvps_reported_usd': tbv, 'rotce_pct': rotce}
    assert bundle.metric_provenance['tbvps_reported_usd']['url'] == url
    assert 'tbvps_xbrl_std_usd' not in bundle.metric_provenance
    original_digest = bundle.content_sha256
    bridge.tbvps_reported_provenance = {**tbv, 'row': 'Tangible book value per share (verified)'}
    assert fetch().content_sha256 != original_digest
    bridge.tbvps_reported_provenance = tbv
    selected_rotce[0] = '19'
    bridge.tbvps_reported_verified = False
    changed = fetch()
    assert changed.metric_provenance == {}
    assert changed.content_sha256 != original_digest
    selected_rotce[0] = '20'
    bridge.tbvps_reported_verified = True
    disc.rotce_q_provenance = {**rotce, 'period_end': '2025-06-30'}
    assert set(fetch().metric_provenance) == {'tbvps_reported_usd'}
