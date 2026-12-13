from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import app.main as api
from app.research_continuous_bank_release import bundle_from_verified_release


def test_historical_cutoff_uses_utc_day_and_explicit_flag():
    now = datetime(2026, 12, 13, 12, tzinfo=timezone.utc)
    assert not api._continuous_historical_reconstruction('2026-12-13T00:00:00Z', now)
    assert api._continuous_historical_reconstruction('2026-12-13T00:00:00Z', now, True)
    assert api._continuous_historical_reconstruction('2026-12-12T23:59:59Z', now)
    assert not api._continuous_historical_reconstruction('2026-12-13T12:00:05Z', now)


def test_unavailable_bundle_reports_actual_attempt_time():
    before = datetime.now(timezone.utc)
    bundle = api._unavailable_continuous_bundle('ABC', '2020-01-01T00:00:00Z')
    after = datetime.now(timezone.utc)
    assert before <= datetime.fromisoformat(bundle.obtained_at) <= after
    assert bundle.historical_reconstruction
    assert bundle.source_cached_at is None


def test_cached_company_timestamp_and_current_attempt_are_distinct(monkeypatch):
    cached = datetime.now(timezone.utc) - timedelta(days=3)
    snap = SimpleNamespace(cik='0000019617', sic='6021', company_name='JPM', cached_at=cached)
    monkeypatch.setattr(api, 'load_or_fetch_company_snapshot', lambda **kw: (snap, True))
    monkeypatch.setattr(api, 'qualify_bank_sector_applicability', lambda **kw: SimpleNamespace(is_bank_v4a=True))
    before = datetime.now(timezone.utc)
    bundle, _ = api._fetch_continuous_candidate_inputs(
        'account', 'JPM', as_of_date=before.date(), as_of_iso=before.isoformat(), needs_price=False,
        hook_dict={'policy': object(), 'disclosure_loader': lambda *a, **kw: (None, False)},
    )
    assert before <= datetime.fromisoformat(bundle.obtained_at) <= datetime.now(timezone.utc)
    assert bundle.source_cached_at == cached.isoformat()
    assert not bundle.historical_reconstruction


def test_release_preserves_collection_provenance():
    base = api.CompanyFactBundleRef(
        entity_id='cik:0000019617', cik='0000019617', symbol='JPM', company_name='JPM',
        accession='old', form_type='10-Q', period_end_date='2025-06-30', period_label='old',
        disclosed_at='2025-07-01', obtained_at='2026-12-13T12:00:00+00:00',
        source_cached_at='2026-12-12T12:00:00+00:00', historical_reconstruction=True,
        content_sha256='12345678',
    )
    release = {'accession': '0000019617-25-000001', 'filed_at': '2025-10-15',
        'accepted_at': '2025-10-15T12:00:00+00:00', 'period_end': '2025-09-30',
        'metrics': {'tbvps_usd': {'value': '110', 'provenance': {
            'row': 'TBVPS', 'column': 'Q3', 'raw_value': '110', 'url': 'https://example.test', 'exhibit': 'EX-99.1'}}}}
    result = bundle_from_verified_release(base, release, '2025-10-16T00:00:00Z')
    assert result is not None
    assert (result.obtained_at, result.source_cached_at, result.historical_reconstruction) == (
        base.obtained_at, base.source_cached_at, True)
