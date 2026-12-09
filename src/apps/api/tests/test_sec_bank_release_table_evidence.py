from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.fin_data.adapters.sec_bank_disclosure import _period_table_metrics
from app.fin_data.adapters.sec_deep import EarningsReleaseExhibit, EarningsReleasePeriod, ParsedHtmlTable


def extract(rows, *, end=date(2025, 12, 31), headers=None):
    table = ParsedHtmlTable(headers=headers or ['Consolidated financial highlights', '', '', ''], rows=rows)
    exhibit = EarningsReleaseExhibit(exhibit_type='EX-99.2', filename='x', url='https://sec.test/x', text='', tables=[table], content_sha256='x')
    period = EarningsReleasePeriod(period_role='current', accession='acc', filed_at=end + timedelta(days=13), period_of_report=end, index_json_url='x', ex99_2=exhibit)
    return _period_table_metrics(period, end)


def full_year_rows(label='Cash dividends declared per share', heading='FULL YEAR', year='2025'):
    return [
        ['(in millions, except per share and ratio data)', '', '', ''],
        ['', 'QUARTERLY TRENDS', '', heading],
        ['SELECTED DATA', '4Q25', '3Q25', year],
        ['Cash dividends per share', '$1.50', '$1.50', '$5.80'],
        [label, '1.50', '1.50', '5.80'],
    ]


def test_explicit_full_year_declared_is_distinct_from_quarter():
    result = extract(full_year_rows())
    assert result['dividends_per_share_annual_usd'] == Decimal('5.80')
    evidence = result['dividends_per_share_annual_usd_provenance']
    assert evidence['column'] == 'FULL YEAR 2025'
    assert evidence['period_start'] == '2025-01-01'
    assert evidence['dividend_basis'] == 'declared'
    assert evidence['unit'] == 'USD/share'


@pytest.mark.parametrize('rows', [
    full_year_rows(label='Cash dividends paid per share'),
    full_year_rows(heading='QUARTER'),
    full_year_rows(year='2024'),
    full_year_rows()[:-1] + [['Cash dividends declared per share', '$1.50', '$1.50', '']],
    full_year_rows()[:-1] + [['Cash dividends declared per share', '$1.50', '$1.50', '5.80'], ['', '', '', '']] + [['Cash dividends declared per share', '$1.50', '$1.50', '5.90']],
])
def test_unproven_or_conflicting_annual_dividend_is_not_returned(rows):
    assert 'dividends_per_share_annual_usd' not in extract(rows)


def test_mixed_ytd_quarter_scope_and_ratio_units_are_bound_to_quarter():
    rows = [
        ['', 'Nine Months Ended September 30', 'Third Quarter 2025', 'Second Quarter 2025'],
        ['', '2025', '', ''],
        ['Performance ratios', '', '', ''],
        ['Return on average assets', '1.0%', '2.0%', '3.0%'],
        ["Return on average tangible common shareholders' equity (2)", '10', '15.43', '13.40'],
    ]
    r = extract(rows, end=date(2025, 9, 30))
    assert r['rotce_q_pct'] == Decimal('15.43')
    assert r['rotce_q_pct_provenance']['column'] == 'Third Quarter 2025'
    # No percent anchor in this section means the bare ratio has no proved unit.
    rows[3] = ['Return on average assets', '1.0', '2.0', '3.0']
    assert 'rotce_q_pct' not in extract(rows, end=date(2025, 9, 30))


def test_foreign_currency_and_section_break_do_not_inherit_evidence():
    rows = [['', '4Q25', '', ''], ['Tangible book value per share', '$10.00', '', '']]
    assert 'tbvps_usd' not in extract(rows, headers=['Consolidated results in CAD', '', '', ''])
    rows = [
        ['', '4Q25', '', ''], ['Financial ratios', '', '', ''],
        ['Return on common equity', '17%', '', ''], ['Business segment', '', '', ''],
        ['Return on tangible common equity', '20', '', ''],
    ]
    assert 'rotce_q_pct' not in extract(rows)
