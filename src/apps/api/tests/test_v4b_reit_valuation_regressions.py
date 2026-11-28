"""Security identity, split units and NAV measurement dates at the valuation entry."""
from datetime import date, timedelta

import pytest

from app.research_reit_diagnostics import evaluate_reit_valuation


BASIS = dict(cik='12', share_class='common', share_basis='diluted', split_basis='common-units-2025')
PERIODS = [('2025-01-01', '2025-03-31'), ('2025-04-01', '2025-06-30'),
           ('2025-07-01', '2025-09-30'), ('2025-10-01', '2025-12-31')]


def fact(metric, value, **changes):
    units = {'ffo_per_share': 'USD_per_share', 'affo_per_share': 'USD_per_share',
             'nav_per_share': 'USD_per_share', 'weighted_average_shares': 'shares', 'ffo': 'USD'}
    row = {**BASIS, 'metric_id': metric, 'value': str(value), 'unit': units[metric],
           'period_start': '2025-01-01', 'period_end': '2025-12-31', 'published_at': '2026-01-15',
           'accession': 'annual', 'basis': 'reported' if metric == 'nav_per_share' else metric.removesuffix('_per_share'),
           'scope': 'common', 'source_ref': f'filing#{metric}'}
    return {**row, **changes}


def quote(day='2026-02-02', **changes):
    return {**BASIS, 'unit': 'USD_per_share', 'value': '40', 'exchange': 'NYSE',
            'period_end': day, 'published_at': day, 'source_ref': f'close/{day}', **changes}


def multiples(rows, price):
    return evaluate_reit_valuation(rows, as_of=price['published_at'], price=price)['multiples']


def quarterly(metric, security_ids):
    value = {'ffo_per_share': 1, 'weighted_average_shares': 100, 'ffo': 100}[metric]
    return [fact(metric, value, basis='ffo', security_id=security_ids[i], period_start=start,
                 period_end=end, published_at=str(date.fromisoformat(end) + timedelta(days=15)),
                 accession=f'q{i}', source_ref=f'q{i}#{metric}') for i, (start, end) in enumerate(PERIODS)]


@pytest.mark.parametrize('ids', [('A', 'A', 'B', 'A'), ('A', 'A', None, 'A')])
def test_ttm_cannot_combine_securities_across_periods(ids):
    facts = quarterly('ffo_per_share', ids) + quarterly('weighted_average_shares', ids)
    result = multiples(facts, quote())['ffo_per_share']
    assert result['value'] is None and result['quarterly_per_share_sum'] is None


def test_funds_and_weighted_shares_must_belong_to_same_security():
    funds = quarterly('ffo', 'AAAA')
    assert multiples(funds + quarterly('weighted_average_shares', 'BBBB'), quote())['ffo_per_share']['value'] is None
    assert multiples(funds + quarterly('weighted_average_shares', 'AAAA'), quote())['ffo_per_share']['value'] == '10'


@pytest.mark.parametrize(('metric', 'denominator', 'expected'), [
    ('ffo_per_share', 4, '10'), ('affo_per_share', 5, '8'), ('nav_per_share', 20, '100'),
])
def test_annual_comparisons_require_verified_units(metric, denominator, expected):
    for asset_epoch, quote_epoch in [('before-split', None), (None, None), (None, 'after-split'),
                                     ('before-split', 'after-split')]:
        row = fact(metric, denominator, split_basis='as_traded', split_epoch=asset_epoch)
        px = quote(split_basis='as_traded', split_epoch=quote_epoch)
        assert multiples([row], px)[metric]['value'] is None
    row = fact(metric, denominator, split_basis='as_traded', split_epoch='before-split')
    assert multiples([row], quote(split_basis='as_traded', split_epoch='before-split'))[metric]['value'] == expected
    assert multiples([fact(metric, denominator)], quote())[metric]['value'] == expected
    row = fact(metric, denominator, split_epoch='before-split')
    assert multiples([row], quote(split_epoch='after-split'))[metric]['value'] is None


def test_republished_2019_nav_remains_inspectable_without_current_premium():
    nav = fact('nav_per_share', 20, period_start=None, period_end='2019-12-31', published_at='2026-01-31')
    res = multiples([nav], quote())['nav_per_share']
    assert res['value'] is None and res['denominator']['inputs'] == [nav]
    assert res['financial_period_coverage']['current_through'] == '2020-06-30'


def test_nav_window_uses_calendar_month_end_and_historical_close():
    nav = fact('nav_per_share', 20, period_start=None, period_end='2025-08-31', published_at='2025-10-01')
    cutoff = '2026-02-28'
    result = evaluate_reit_valuation([nav], as_of=cutoff, price=quote('2026-02-27'))['multiples']['nav_per_share']
    assert result['value'] == '100' and result['financial_period_coverage']['current_through'] == cutoff
    assert multiples([nav], quote('2026-03-02'))['nav_per_share']['value'] is None
    hist = evaluate_reit_valuation([nav], as_of='2026-10-01', price=quote('2026-02-27', reference_type='historical'))
    assert hist['reference_multiples']['nav_per_share']['value'] == '100'


def test_current_quote_survives_prior_split_but_other_securities_and_conflicts_do_not():
    row = fact('ffo_per_share', 4, security_id='A')
    after = quote(security_id='A')
    before = quote('2026-01-30', security_id='A', value='80', split_basis='pre-split-units')
    def evaluate(history):
        return evaluate_reit_valuation([row], price=history, as_of='2026-02-02')
    out = evaluate([before, after])
    assert out['price_reference']['status'] == 'current_close'
    assert out['multiples']['ffo_per_share']['value'] == '10'
    assert evaluate([after, dict(before, security_id='B')])['price_reference']['status'] == 'mixed_quote_identity'
    assert evaluate([after, dict(after, split_basis='pre-split-units')])['multiples']['ffo_per_share']['value'] is None


def test_newer_filing_for_other_security_does_not_revise_the_quoted_security():
    a = fact('ffo_per_share', 4, security_id='A')
    b = fact('ffo_per_share', 9, security_id='B', published_at='2026-01-25', source_ref='filing/B')
    assert multiples([a, b], quote(security_id='A'))['ffo_per_share']['value'] == '10'
    q = quarterly('ffo_per_share', 'AAAA') + quarterly('weighted_average_shares', 'AAAA')
    later_b = {**q[1], 'value': '9', 'security_id': 'B', 'published_at': '2026-01-25'}
    assert multiples(q + [later_b], quote(security_id='A'))['ffo_per_share']['value'] == '10'


def test_rate_shock_uses_latest_net_exposure_including_full_hedge_or_unknown():
    old = {**fact('ffo', 100000000), 'metric_id': 'net_floating_debt', 'basis': 'reported',
           'period_start': None, 'period_end': '2025-09-30', 'published_at': '2025-11-02', 'unhedged': True}
    new = {**old, 'period_end': '2025-12-31', 'published_at': '2026-01-25', 'accession': 'q4',
           'unhedged': False, 'value': '0', 'source_ref': 'q4#net-debt'}
    scenario = {'type': 'rate_shock', 'rate_change_percent': '1', 'source_ref': 'user/shock'}
    def calculate(rows):
        return evaluate_reit_valuation(rows, as_of='2026-02-02', scenarios=[scenario])['scenarios'][0]
    flat = calculate([old, new])
    assert flat['value'] == '0' and flat['inputs'][0]['source_ref'] == new['source_ref']
    for replacement in [dict(new, value='900', unhedged=None), dict(new, value='900')]:
        assert calculate([old, replacement])['value'] is None
    assert calculate([old, dict(new, unhedged=True, value='500')])['value'] == '5'
    conflict = dict(new, unhedged=True, value='500')
    assert calculate([old, conflict, dict(conflict, unhedged=False)])['value'] is None


def test_rate_shock_filing_revision_beats_later_currency_enrichment_of_older_balance():
    old = {**fact('ffo', 100000000), 'metric_id': 'net_floating_debt', 'basis': 'reported',
           'period_start': None, 'filing_published_at': '2026-01-05', 'published_at': '2026-02-01',
           'currency_published_at': '2026-02-01', 'unhedged': True}
    revision = {**old, 'filing_published_at': '2026-01-25', 'published_at': '2026-01-25',
                'currency_published_at': '2026-01-25', 'value': '0', 'unhedged': False, 'source_ref': 'revision'}
    result = evaluate_reit_valuation(
        [old, revision], as_of='2026-02-02',
        scenarios=[{'type': 'rate_shock', 'rate_change_percent': '1', 'source_ref': 'user/shock'}],
    )['scenarios'][0]
    assert result['value'] == '0' and result['inputs'][0]['source_ref'] == 'revision'
