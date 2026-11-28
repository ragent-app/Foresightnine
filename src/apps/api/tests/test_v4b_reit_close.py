import pytest

from app.research_reit_diagnostics import evaluate_reit_valuation


SHARES = {'share_class': 'common', 'share_basis': 'diluted', 'split_basis': 'test-common-units-2025'}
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
    # Keep the financial window current while varying only the price/session boundary.
    ffo = FFO
    if as_of.startswith('2026-11'):
        ffo = {**FFO, 'period_start': '2025-10-01', 'period_end': '2026-09-30', 'published_at': '2026-11-12'}
    report = evaluate_reit_valuation([ffo], as_of=as_of, price=quote(day))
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


def test_noncurrent_quote_must_not_produce_a_current_nav_discount():
    nav = {**FFO, 'metric_id': 'nav_per_share', 'basis': 'reported', 'value': '50', 'period_start': None}
    historical = quote('2026-01-30', reference_type='historical')
    report = evaluate_reit_valuation([nav], as_of='2026-02-02', price=historical)
    assert report['multiples']['nav_per_share']['value'] is None
    assert report['reference_multiples']['nav_per_share']['value'] == '-20.0'
    stale = evaluate_reit_valuation([nav], as_of='2026-02-02', price=quote('2026-01-30'))
    assert stale['multiples']['nav_per_share']['value'] is None
    assert not stale.get('reference_multiples')


def test_current_close_cannot_make_fy2019_a_current_earnings_denominator():
    old = {**FFO, 'period_start': '2019-01-01', 'period_end': '2019-12-31', 'published_at': '2020-02-01'}
    report = evaluate_reit_valuation([old], as_of='2026-02-02', price=quote('2026-02-02'))
    r = report['multiples']['ffo_per_share']
    assert r['value'] is None
    assert r['reason'] == 'insufficient_financial_period_coverage'
    assert r['denominator']['value'] == '4' and r['denominator']['period_end'] == '2019-12-31'


def test_january_historical_multiple_uses_facts_available_at_that_close():
    original = {**FFO, 'value': '5', 'source_ref': 'january#ffo'}
    amended = {**FFO, 'value': '8', 'accession': 'feb', 'published_at': '2026-02-02T12:00:00-05:00',
               'source_ref': 'february#ffo'}
    historical = quote('2026-01-30', reference_type='historical')
    report = evaluate_reit_valuation([original, amended], as_of='2026-02-02', price=historical)
    assert report.get('reference_multiples', {}).get('ffo_per_share', {}).get('value') == '8'
    denominator = report['reference_multiples']['ffo_per_share']['denominator']
    assert denominator['inputs'] == [original]


def test_financial_coverage_uses_calendar_month_end_and_not_the_restatement_date():
    august = {**FFO, 'period_start': '2024-09-01', 'period_end': '2025-08-31', 'published_at': '2025-10-01'}
    later_copy = {**august, 'published_at': '2026-03-02T09:00:00-05:00', 'accession': 'amended'}
    def result(day, px_day):
        return evaluate_reit_valuation([august, later_copy], as_of=day, price=quote(px_day))['multiples']['ffo_per_share']
    boundary = result('2026-02-28', '2026-02-27')
    assert boundary['value'] == '10'
    assert boundary['financial_period_coverage']['current_through'] == '2026-02-28'
    old = result('2026-03-02', '2026-03-02')
    assert old['value'] is None and old['denominator']['inputs'][0]['accession'] == 'amended'


def test_coverage_requires_a_comparable_issuer_operating_period():
    subject = {**FFO, 'cik': '1', 'security_id': 'A', 'share_class': 'common-A'}
    q = quote('2026-05-01', cik='1', security_id='A', share_class='common-A')
    financial = {**subject, 'metric_id': 'net_income', 'basis': 'gaap', 'unit': 'USD',
                 'period_start': '2026-01-01', 'period_end': '2026-03-31', 'published_at': '2026-04-30'}
    others = [
        {**financial, 'security_id': 'B'}, {**financial, 'cik': '2'},
        {**financial, 'share_class': 'common-B'}, {**financial, 'scope': 'unconsolidated_JV'},
        {**financial, 'metric_id': 'nav_per_share'}, {**financial, 'metric_id': 'market_price'},
        {**financial, 'basis': 'management_adjusted'}, {**financial, 'kind': 'guidance'},
        {**financial, 'metric_id': 'ffo_per_share', 'unit': 'USD_per_share', 'basis': 'core_ffo'},
    ]
    def result(rows):
        return evaluate_reit_valuation(rows, price=q, as_of='2026-05-01')['multiples']['ffo_per_share']
    assert result([subject, *others])['value'] == '10'
    superseded = result([subject, *others, financial])
    assert superseded['value'] is None and superseded['denominator']['value'] == '4'
    assert superseded['financial_period_coverage']['status'] == 'newer_comparable_operating_period'


def test_historical_close_excludes_same_day_uncertain_time_for_both_nav_and_quarterly_sum():
    split = 'same-verified-2025-shares'
    periods = [('2025-01-01', '2025-03-31'), ('2025-04-01', '2025-06-30'),
               ('2025-07-01', '2025-09-30'), ('2025-10-01', '2025-12-31')]
    facts = [{**FFO, 'period_start': start, 'period_end': end, 'value': '1',
              'split_basis': split, 'published_at': '2026-01-10'} for start, end in periods]
    revision = {**facts[-1], 'published_at': '2026-01-30', 'value': '20'}
    nav = {**FFO, 'metric_id': 'nav_per_share', 'scope': 'common', 'period_start': None,
           'basis': 'reported', 'value': '20', 'split_basis': split}
    changed_nav = {**nav, 'value': '100', 'published_at': '2026-01-30T16:01:00-05:00'}
    price = quote('2026-01-30', split_basis=split, reference_type='historical')
    r = evaluate_reit_valuation([*facts, revision, nav, changed_nav], price=price, as_of='2026-02-02')
    assert r['multiples']['ffo_per_share']['quarterly_per_share_sum']['value'] == '4'
    assert r['multiples']['nav_per_share']['value'] is None
    assert r['reference_multiples']['nav_per_share']['value'] == '100'
    assert r['reference_multiples']['nav_per_share']['denominator']['inputs'] == [nav]


def test_new_single_quarter_keeps_previous_annual_for_inspection():
    interim = {**FFO, 'period_start': '2026-01-01', 'period_end': '2026-03-31',
               'published_at': '2026-04-23', 'accession': 'interim', 'value': '0.9'}
    r = evaluate_reit_valuation([FFO, interim], as_of='2026-05-01',
                                price=quote('2026-05-01'))['multiples']['ffo_per_share']
    assert r['value'] is None and r['denominator']['inputs'] == [FFO]
    assert r['financial_period_coverage']['latest_comparable_period_end'] == '2026-03-31'


@pytest.mark.parametrize('field', ['currency_published_at', 'share_evidence_published_at'])
def test_reference_does_not_backdate_supporting_evidence(field):
    base = {**FFO, 'value': '5'}
    unsupported = {**FFO, 'published_at': '2026-01-28', field: '2026-02-02', 'value': '2'}
    r = evaluate_reit_valuation([base, unsupported], as_of='2026-02-02',
                                price=quote('2026-01-30', reference_type='historical'))
    assert r['reference_multiples']['ffo_per_share']['value'] == '8'
    assert r['reference_multiples']['ffo_per_share']['denominator']['inputs'] == [base]
