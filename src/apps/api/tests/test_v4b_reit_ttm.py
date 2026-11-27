"""Quarterly amounts, reported per-share sums and strict annual denominators are distinct."""
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.research_reit_diagnostics import evaluate_reit_valuation


PERIODS = [
    ('2025-01-01', '2025-03-31'),
    ('2025-04-01', '2025-06-30'),
    ('2025-07-01', '2025-09-30'),
    ('2025-10-01', '2025-12-31'),
]
BASIS = dict(share_class='common', share_basis='diluted', split_basis='2025-common-units')


def row(i, metric, value, **changes):
    start, end = PERIODS[i]
    unit = 'shares' if metric == 'weighted_average_shares' else 'USD_per_share' if metric.endswith('_per_share') else 'USD'
    return dict(dict(cik='0000000012', metric_id=metric, value=str(value), unit=unit, basis='ffo',
                     scope='common', definition='reported-ffo-v1', period_start=start, period_end=end,
                     published_at=str(date.fromisoformat(end) + timedelta(days=15)), accession=f'q{i}',
                     source_ref=f'filing/q{i}#{metric}', **BASIS), **changes)


def multiple(rows, **changes):
    price = dict(cik='0000000012', value='40', exchange='NYSE', unit='USD_per_share', source_ref='test-quote',
                 published_at='2026-02-02', period_end='2026-02-02', **BASIS)
    price.update(changes)
    return evaluate_reit_valuation(rows, as_of='2026-02-02', price=price)['multiples']['ffo_per_share']


def test_changing_share_count_requires_weighted_full_period_denominator():
    facts = []
    for i, shares in enumerate([100, 100, 200, 200]):
        facts += [row(i, 'ffo', 100), row(i, 'weighted_average_shares', shares),
                  row(i, 'ffo_per_share', '1' if i < 2 else '0.5')]
    result = multiple(facts)
    full_year_shares = Decimal(100 * (90 + 91) + 200 * (92 + 92)) / 365
    assert abs(Decimal(result['value']) - 40 * full_year_shares / 400) < Decimal('1e-20')
    assert result['denominator']['basis'] == 'ttm_amounts_weighted_shares'
    assert len(result['denominator']['inputs']) == 8
    assert result['quarterly_per_share_sum']['value'] == '3.0'


def test_four_per_share_rows_independently_displayed_without_constant_share_proof():
    rows = [row(i, 'ffo_per_share', x) for i, x in enumerate(['0.9', '1.0', '1.1', '1.0'])]
    r = multiple(rows)
    assert r['quarterly_per_share_sum']['value'] == '4.0'
    assert len(r['quarterly_per_share_sum']['inputs']) == 4
    assert r['value'] is None and r['reason']
    r = multiple(rows + [row(i, 'weighted_average_shares', 100) for i in range(4)])
    assert Decimal(r['value']) == 10
    assert r['denominator']['basis'] == 'ttm_constant_weighted_shares'


@pytest.mark.parametrize('change', [
    {'period_start': '2025-01-01'}, {'period_start': '2025-07-02'}, {'share_basis': 'basic'},
    {'split_basis': 'before-split'}, {'definition': 'core'}, {'basis': 'core_ffo'},
    {'cik': '0000000099'}, {'scope': 'partnership'}, {'published_at': '2026-02-20'},
])
def test_cross_period_and_share_definition_mismatch_cannot_form_ttm(change):
    rows = [row(i, 'ffo_per_share', 1) for i in range(4)]
    rows[2].update(change)
    r = multiple(rows)
    assert r['value'] is None
    assert r.get('quarterly_per_share_sum') is None


def test_reported_annual_preferred_and_later_conflict_or_future_restatement():
    q = [row(i, 'ffo_per_share', 1) for i in range(4)]
    annual = row(3, 'ffo_per_share', 5, period_start='2025-01-01')
    r = multiple([annual, *q])
    assert r['value'] == '8' and r['denominator']['basis'] == 'reported_annual_or_ttm'
    revision = dict(q[1], value='2', published_at='2026-01-22', accession='new', source_ref='amended#ffo')
    r = multiple([*q, revision])
    assert r['quarterly_per_share_sum']['value'] == '5'
    assert 'amended#ffo' in [v['source_ref'] for v in r['quarterly_per_share_sum']['inputs']]
    revision['published_at'] = '2026-02-22'
    assert multiple(q + [revision])['quarterly_per_share_sum']['value'] == '4'
    conflicting = dict(q[2], value='3', source_ref='conflicting')
    assert multiple(q + [conflicting]).get('quarterly_per_share_sum') is None


def share_evidence(fact, source_ref, published_at, split_basis):
    return dict(
        cik=fact['cik'], accession=fact['accession'], period_end=fact['period_end'],
        target_ref=fact['source_ref'], source_ref=source_ref, published_at=published_at,
        share_class='common', share_basis='diluted', scope='common',
        split_basis=split_basis, definition='FFO attributable to diluted common shares',
    )


def test_share_evidence_on_filing_cells_reaches_strict_ttm_from_normal_entry():
    from app.fin_data.adapters.sec_reit_disclosure import extract_reit_disclosures
    from app.research_reit import analyze_reit_documents

    docs = []
    for i, label in enumerate(['March 31', 'June 30', 'September 30', 'December 31']):
        fact = row(i, 'ffo', 100)
        html = f"""<p>The Company is a real estate investment trust. We own and operate industrial properties.</p>
        <p id="shares">All figures are for diluted common shares on the same split-adjusted basis.
        The FFO numerator includes adjustments attributable to dilutive common interests.</p>
        <p>USD in millions except shares in thousands</p>
        <table><tr><th></th><th>Three months ended {label}, 2025</th></tr>
        <tr><td>Diluted FFO available to common stockholders</td><td>100</td></tr>
        <tr><td>Weighted average diluted common shares used in computing FFO (in thousands)</td>
        <td>{100000 if i < 2 else 200000}</td></tr></table>"""
        doc = dict(cik='12', accession=fact['accession'], published_at=fact['published_at'],
                   form='10-Q', currency='USD', source_ref=f'synthetic-filing/{i}', html=html)
        raw = extract_reit_disclosures([doc], '2026-02-02', '12')
        assert {r['unit'] for r in raw} == {'USD', 'shares'}
        doc['share_basis_evidence'] = [
            share_evidence(r, doc['source_ref'] + '#shares', doc['published_at'], BASIS['split_basis'])
            for r in raw
        ]
        docs.append(doc)
    close = dict(cik='12', exchange='XNYS', period_end='2026-02-02', published_at='2026-02-02',
                 value='40', unit='USD_per_share', source_ref='controlled-close', **BASIS)
    def analyze():
        return analyze_reit_documents(cik='12', sic='6798', as_of='2026-02-02', documents=docs,
                                      price=close)['valuation']['multiples']['ffo_per_share']
    r = analyze()
    assert r['denominator']['basis'] == 'ttm_amounts_weighted_shares'
    assert len({v['share_evidence_ref'] for v in r['denominator']['inputs']}) == 4
    assert Decimal(r['value']) == Decimal(multiple(
        [r for i in range(4) for r in (row(i, 'ffo', 100), row(i, 'weighted_average_shares', 100 if i < 2 else 200))]
    )['value'])
    # Field-specific reviewer evidence must not become a global share-basis default.
    docs[1]['share_basis_evidence'][0]['published_at'] = '2026-02-04'
    assert analyze()['value'] is None
    docs[1]['share_basis_evidence'][0]['published_at'] = '2026-01-30'
    docs[1]['share_basis_evidence'][0]['target_ref'] = docs[0]['share_basis_evidence'][0]['target_ref']
    assert analyze()['value'] is None


def test_real_equinix_diluted_shares_and_reported_per_share_denomination():
    import json
    from pathlib import Path
    from app.fin_data.adapters.sec_reit_disclosure import extract_reit_disclosures

    folder = Path(__file__).parent / 'fixtures/v4b_reit/replay'
    samples = json.loads((folder / 'manifest.json').read_text())['samples']
    annual = next(r for r in samples if r['fixture'] == 'EQIX.html')
    exhibit = next(r for r in samples if r['fixture'] == 'EQIX-EX-99.1.html')
    doc = dict(cik=str(exhibit['cik']), accession=exhibit['accessionNumber'], form=exhibit['form'],
               source_ref=exhibit['source_url'], published_at=exhibit['acceptanceDateTime'],
               html=(folder / exhibit['fixture']).read_text(), sha256=exhibit['sha256'], currency='USD',
               currency_source_ref=annual['source_url'], currency_published_at=annual['acceptanceDateTime'],
               table_index_offset=exhibit['table_index_zero_based'])
    rows = extract_reit_disclosures([doc], '2026-02-12', doc['cik'])
    fy = [r for r in rows if r['period_start'] == '2025-01-01']
    count = next(r for r in fy if r['unit'] == 'shares')
    assert count['value'] == '98123000' and count['applies_to'] == ['ffo', 'affo']
    ps = next(r for r in fy if r['metric_id'] == 'ffo_per_share' and r['share_basis'] == 'diluted')
    assert ps['value'] == '27.19' and ps['split_basis'] is None
    # This basis denotes precisely the share units used in this exhibit. It makes no
    # claim about subsequent corporate actions or the units of any real market quote.
    split_basis = 'as-presented:' + doc['accession']
    doc['share_basis_evidence'] = [share_evidence(ps, doc['source_ref'] + '#table=13',
                                                  doc['published_at'], split_basis)]
    updated = extract_reit_disclosures([doc], '2026-02-12', doc['cik'])
    v = evaluate_reit_valuation(updated, as_of='2026-02-12')['multiples']['ffo_per_share']
    assert v['denominator']['value'] == '27.19' and v['denominator']['basis'] == 'reported_annual_or_ttm'
    assert v['denominator']['inputs'][0]['source_sha256'] == doc['sha256']
    assert v['value'] is None


def test_price_cik_scopes_nav_and_funds_and_excludes_unidentified_rows():
    price = dict(cik='12', exchange='XNYS', period_end='2026-02-02', published_at='2026-02-02',
                 value='40', unit='USD_per_share', source_ref='controlled-close', **BASIS)
    facts = [row(3, 'ffo_per_share', '4', period_start='2025-01-01'),
             row(3, 'nav_per_share', '20', period_start=None)]
    foreign = [dict(r, cik='77', value='999', published_at='2026-02-01') for r in facts]
    unassigned = [dict(r, value='777', published_at='2026-02-01') for r in facts]
    for r in unassigned:
        del r['cik']
    def calculate(rows):
        return evaluate_reit_valuation(rows, price=price, as_of='2026-02-02')['multiples']
    assert calculate(facts + foreign + unassigned)['ffo_per_share']['value'] == '10'
    assert calculate(facts + foreign + unassigned)['nav_per_share']['value'] == '100'
    assert calculate(foreign + unassigned)['nav_per_share']['value'] is None
    assert calculate(unassigned)['ffo_per_share']['value'] is None


def test_unadjusted_units_across_quarters_require_common_split_epoch_including_quote():
    rows = [row(i, 'ffo_per_share', '1', split_basis='as_traded') for i in range(4)]
    assert multiple(rows, split_basis='as_traded').get('quarterly_per_share_sum') is None
    for r in rows:
        r['split_epoch'] = 'post-2024-split'
    assert multiple(rows, split_basis='as_traded').get('quarterly_per_share_sum') is None
    assert multiple(rows, split_basis='as_traded', split_epoch='post-2026-split').get('quarterly_per_share_sum') is None
    assert multiple(rows, split_basis='as_traded', split_epoch='post-2024-split')['quarterly_per_share_sum']['value'] == '4'
    rows[1]['split_epoch'] = 'pre-2024-split'
    assert multiple(rows, split_basis='as_traded', split_epoch='post-2024-split').get('quarterly_per_share_sum') is None


def test_same_named_units_do_not_override_conflicting_explicit_price_epoch():
    rows = [row(i, 'ffo_per_share', '1', split_epoch='A') for i in range(4)]
    assert multiple(rows, split_epoch='B').get('quarterly_per_share_sum') is None


def test_standalone_53_week_fiscal_year_supported_without_calendar_quarter_interpolation():
    first = date(2024, 12, 23)
    points = []
    for i, weeks in enumerate((13, 13, 13, 14)):
        end = first + timedelta(weeks=weeks, days=-1)
        points.append(row(i, 'ffo_per_share', 1, period_start=str(first), period_end=str(end),
                          published_at=str(end + timedelta(days=10))))
        first = end + timedelta(days=1)
    r = multiple(points)
    assert r['quarterly_per_share_sum']['value'] == '4'
    assert r['quarterly_per_share_sum']['period_start'] == '2024-12-23'
    points[2]['period_kind'] = 'ytd'
    assert multiple(points).get('quarterly_per_share_sum') is None


def test_newer_same_period_nav_revision_must_match_current_quote_epoch():
    quote = dict(cik='12', exchange='XNYS', period_end='2026-02-02', published_at='2026-02-02',
                 value='40', unit='USD_per_share', source_ref='controlled-close', split_epoch='old', **BASIS)
    first = row(3, 'nav_per_share', 25, period_start=None, split_epoch='old')
    revision = dict(first, value='20', accession='updated-nav', split_epoch='new', published_at='2026-01-28')
    def nav():
        return evaluate_reit_valuation([first, revision], price=quote, as_of='2026-02-02')['multiples']['nav_per_share']
    assert nav()['value'] is None
    quote['split_epoch'] = 'new'
    assert nav()['value'] == '100' and nav()['denominator']['inputs'][0]['accession'] == 'updated-nav'
