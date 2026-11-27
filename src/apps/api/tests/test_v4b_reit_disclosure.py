"""Offline B1 tests: archived PLD 10-K table and controlled edge cases."""
from pathlib import Path
from app.fin_data.adapters.sec_reit_disclosure import classify_reit, extract_reit_disclosures

FIX = Path(__file__).parent / 'fixtures/v4b_reit/b1'

def doc(html, **overrides):
    return {'form': '10-K', 'html': html, 'currency': 'USD', 'cik': '1045609', 'accession': '0001193125-26-051453',
            'published_at': '2026-02-13T21:21:28Z', 'source_ref': 'https://www.sec.gov/Archives/edgar/data/1045609/000119312526051453/pld-20251231.htm', **overrides}

def test_actual_pld_statement_amount_and_publication_replay():
    d = doc((FIX / 'pld-table-48.html').read_text(), table_index_offset=47)
    assert not extract_reit_disclosures([d], '2026-02-13T21:21:27Z', 1045609)
    rows = extract_reit_disclosures([d], '2026-02-13T21:21:28Z', 1045609)
    r = next(r for r in rows if r['raw_label'] == 'Net earnings attributable to common stockholders' and r['period_end'] == '2025-12-31')
    assert (r['value'], r['unit'], r['period_start'], r['scope'], r['scale']) == ('3322349000', 'USD', '2025-01-01', 'common', 1000)
    assert '#table=48&row=' in r['source_ref'] and r['raw_value'] == '3,322,349'
    assert not extract_reit_disclosures([d], '2026-12-01', 999)
    assert not extract_reit_disclosures([{**d, 'accession': ''}], '2026-12-01', 1045609)

def test_gate_rejects_mortgage_investment_identity_and_future_or_wrong_issuer():
    mortgage = doc('The Company is a real estate investment trust. The Company owns a portfolio of real estate related investments, including mortgage pass-through certificates.')
    assert classify_reit('6798', [mortgage], '2026-12-01', 1045609)['status'] == 'mortgage_or_hybrid'
    equity = doc('The Company is a real estate investment trust. We own and operate industrial properties.')
    assert classify_reit('6798', [equity], '2026-12-01', 1045609)['eligible']
    assert not classify_reit('6798', [equity], '2026-01-01', 1045609)['eligible']
    assert not classify_reit('6798', [equity], '2026-12-01', 1)['eligible']
    assert not classify_reit('6021', [equity], '2026-12-01', 1045609)['eligible']

def test_8k_multi_period_shares_and_scaled_cells():
    html = '''<p>In millions, except per share amounts</p><table>
    <tr><th></th><th>Three Months Ended December 31, 2025</th><th>Years Ended December 31, 2025</th></tr>
    <tr><td>FFO per share diluted</td><td>1.20</td><td>4.25</td></tr>
    <tr><td>Shares used in computing diluted FFO per share and AFFO per share</td><td>98,123</td><td>99,000</td></tr>
    <tr><td>Net income attributable to common stockholders</td><td>0</td><td>(20)</td></tr></table>'''
    rows = extract_reit_disclosures([doc(html, form='8-K')], '2026-12-01', 1045609)
    assert [(r['value'], r['period_start']) for r in rows if r['metric_id'] == 'ffo_per_share'] == [('1.20', '2025-10-01'), ('4.25', '2025-01-01')]
    assert all(r['share_basis'] == 'diluted' for r in rows if r['metric_id'] == 'ffo_per_share')
    assert [(r['value'], r['unit']) for r in rows if r['metric_id'] == 'net_income'] == [('0', 'USD'), ('-20000000', 'USD')]
    assert not any(r['raw_value'] == '98,123' for r in rows)


def test_currency_and_percentage_are_not_silently_relabelled():
    html = "<p>In millions</p><table><tr><th></th><th>Years Ended December 31, 2025</th><th>Years Ended December 31, 2025</th></tr><tr><td>Same store NOI</td><td>12</td><td>4%</td></tr></table>"
    rows = extract_reit_disclosures([doc(html)], '2026-12-01', 1045609)
    assert [(r['value'], r['unit']) for r in rows] == [('12000000', 'USD'), ('4', 'percent')]
    unscaled = html.replace('<p>In millions</p>', '')
    assert [(r['value'], r['unit']) for r in extract_reit_disclosures([doc(unscaled, currency='')], '2026-12-01', 1045609)] == [('4', 'percent')]
    for currency in ('CAD', ''):
        rows = extract_reit_disclosures([doc(html, currency=currency)], '2026-12-01', 1045609)
        assert [(r['value'], r['unit']) for r in rows] == [('4', 'percent')]

def test_identity_must_come_from_latest_filing_not_mixed_periods():
    old = doc('The Company is a real estate investment trust. We own and operate properties.', accession='old', published_at='2025-01-01')
    newer = doc('The Company owns a portfolio of real estate related investments, including mortgage pass-through certificates.', accession='new', published_at='2026-01-01')
    assert classify_reit('6798', [old, newer], '2026-12-01', 1045609)['status'] == 'mortgage_or_hybrid'
    newer['html'] = 'The Company is a real estate investment trust.'
    assert not classify_reit('6798', [old, newer], '2026-12-01', 1045609)['eligible']
    assert classify_reit('6798', [old, newer], '2025-12-01', 1045609)['eligible']


def test_later_currency_evidence_respects_publication_time():
    html = '<table><tr><th></th><th>Years Ended December 31, 2025</th></tr><tr><td>FFO per share diluted</td><td>4.25</td></tr></table>'
    d = doc(html, currency='USD', currency_published_at='2026-02-14T12:00:00Z', currency_source_ref='filing-currency-note')
    assert extract_reit_disclosures([d], '2026-02-14T11:59:59Z', 1045609) == []
    rows = extract_reit_disclosures([d], '2026-02-14T12:00:00Z', 1045609)
    assert rows[0]['currency_source_ref'] == 'filing-currency-note'


def test_local_currency_overrides_usd_and_future_result_is_skipped():
    html = """<p>In millions</p><table>
    <tr><th></th><th>Years ended December 31, 2025 CAD</th>
    <th>Years ended December 31, 2026</th><th>Years ended December 31, 2025</th></tr>
    <tr><td>Adjusted funds from operations available to common stockholders (AFFO)</td>
    <td>9</td><td>99</td><td>2</td></tr></table>"""
    rows = extract_reit_disclosures([doc(html)], '2027-12-01', 1045609)
    assert [(r['metric_id'], r['value']) for r in rows] == [('affo', '2000000')]


def test_forwarding_row_locks_availability_to_latest_supporting_input():
    from app.research_reit_diagnostics import evaluate_reit_diagnostics
    html = '<table><tr><th></th><th>Years Ended December 31, 2025</th></tr><tr><td>FFO per share diluted</td><td>4.25</td></tr></table>'
    d = doc(html, currency_published_at='2026-02-18T10:10:00Z', currency_source_ref='currency-note')
    rows = extract_reit_disclosures([d], '2026-02-20', 1045609)
    assert len(rows) == 1 and rows[0]['filing_published_at'] == d['published_at']
    assert evaluate_reit_diagnostics(rows, as_of='2026-02-18T10:09:59Z')['reported'] == []
