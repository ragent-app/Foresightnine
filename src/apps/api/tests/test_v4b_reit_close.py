import pytest

from app.research_reit_diagnostics import evaluate_reit_valuation


SHARES = {'share_class': 'common', 'share_basis': 'diluted', 'split_basis': 'as_traded'}
FFO = {**SHARES, 'metric_id': 'ffo_per_share', 'value': '4', 'unit': 'USD_per_share',
       'period_start': '2025-01-01', 'period_end': '2025-12-31', 'published_at': '2026-01-22',
       'accession': 'test-filing', 'basis': 'ffo', 'scope': 'common', 'source_ref': 'filing#ffo'}


def quote(day, published=None, **other):
    return {**SHARES, 'value': '40', 'unit': 'USD_per_share', 'exchange': 'XNYS',
            'source_ref': 'test-close', 'period_end': day, 'published_at': published or day, **other}


@pytest.mark.parametrize(('day', 'as_of', 'status', 'multiple'), [
    ('2020-01-02', '2026-02-02', 'stale_close', None),
    ('2026-01-30', '2026-02-02T10:00:00-05:00', 'current_close', '10'),
    ('2026-01-30', '2026-02-02T17:00:00-05:00', 'stale_close', None),
    ('2026-11-25', '2026-11-27T12:59:00-05:00', 'current_close', '10'),
    ('2026-11-25', '2026-11-27T13:05:00-05:00', 'stale_close', None),
    ('2026-11-27', '2026-11-27T13:05:00-05:00', 'publication_unconfirmed', None),
])
def test_reference_close_as_of(day, as_of, status, multiple):
    report = evaluate_reit_valuation([FFO], as_of=as_of, price=quote(day))
    assert report['multiples']['ffo_per_share']['value'] == multiple
    assert report['price_reference']['status'] == status


def test_price_history_uses_last_visible_final_close_and_exposes_post_close_disclosure():
    friday = quote('2026-01-30', '2026-01-30T16:01:00-05:00')
    monday = quote('2026-02-02', '2026-02-02T16:01:00-05:00')
    ffo = {**FFO, 'published_at': '2026-01-30T18:00:00-05:00'}
    report = evaluate_reit_valuation([ffo], as_of='2026-02-02T09:00:00-05:00', price=[monday, friday])
    assert report['price_reference']['expected_session'] == '2026-01-30'
    multiple = report['multiples']['ffo_per_share']
    assert multiple['value'] == '10'
    assert multiple['price_timing'] == 'close_before_disclosure'


@pytest.mark.parametrize('changes', [
    {'reference_type': 'historical'}, {'trading_status': 'halted'},
    {'exchange': 'unknown'}, {'is_final': False},
    {'published_at': '2026-02-02T09:00:00-05:00'},
])
def test_ineligible_quote_cannot_feed_current_multiple(changes):
    report = evaluate_reit_valuation([FFO], as_of='2026-02-02', price=quote('2026-02-02', **changes))
    assert report['multiples']['ffo_per_share']['value'] is None


def test_historical_reference_separates_multiple_and_requires_contemporaneous_filing():
    def historical(day):
        return evaluate_reit_valuation([FFO], as_of='2026-02-02', price=quote(day, reference_type='historical'))
    report = historical('2026-01-30')
    assert report['multiples']['ffo_per_share']['value'] is None
    reference = report['reference_multiples']['ffo_per_share']
    assert (reference['price_basis'], reference['value']) == ('historical_reference', '10')
    assert 'reference_multiples' not in historical('2020-01-02')


def test_published_day_uses_new_york_time_across_utc_midnight():
    q = quote('2026-02-02', '2026-02-02T16:01:00-05:00')
    ffo = {**FFO, 'published_at': '2026-02-02'}
    as_of = '2026-02-03T01:00:00Z'  # 8pm on the filing date, actual filing time unknown
    result = evaluate_reit_valuation([ffo], as_of=as_of, price=q)
    assert result['price_reference']['status'] == 'current_close'
    assert result['multiples']['ffo_per_share']['value'] is None
    day_end = evaluate_reit_valuation([ffo], as_of='2026-02-02', price=q)
    assert day_end['multiples']['ffo_per_share']['price_timing'] == 'disclosure_order_unknown'


def test_early_close_can_be_used_after_publication_and_conflicts_fail_closed():
    q = quote('2026-11-27', '2026-11-27T13:01:00-05:00')
    as_of = '2026-11-27T13:02:00-05:00'
    assert evaluate_reit_valuation([FFO], as_of=as_of, price=q)['price_reference']['status'] == 'current_close'
    conflict = evaluate_reit_valuation([FFO], as_of=as_of, price=[q, {**q, 'value': '41'}])
    assert conflict['price_reference']['status'] == 'conflicting_closes'
    assert conflict['multiples']['ffo_per_share']['value'] is None


def test_repeated_hour_does_not_expose_a_future_filing():
    ffo = {**FFO, 'published_at': '2026-11-01T01:05:00-05:00'}
    report = evaluate_reit_valuation([ffo], as_of='2026-11-01T01:50:00-04:00', price=quote('2026-10-30'))
    assert report['price_reference']['status'] == 'current_close'
    assert report['multiples']['ffo_per_share']['value'] is None


def test_simultaneous_close_with_conflicting_share_epoch_is_ambiguous():
    q = quote('2026-02-02', split_epoch='before-split')
    report = evaluate_reit_valuation([FFO], as_of='2026-02-02', price=[q, {**q, 'split_epoch': 'after-split'}])
    assert report['price_reference']['status'] == 'conflicting_closes'
