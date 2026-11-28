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


def test_simulated_filing_and_quote_cannot_enter_real_dossier():
    from app.research_reit import analyze_reit_documents
    html = """<p>The Company is a real estate investment trust. We own and operate industrial properties.</p>
    <table><tr><th></th><th>Year ended December 31, 2025</th></tr>
    <tr><td>Diluted FFO per common share</td><td>4.00</td></tr></table>"""
    filing = doc(html)
    close = dict(cik=filing['cik'], value='40', exchange='NYSE', unit='USD_per_share',
                 source_ref='test-close', published_at='2026-02-13', period_end='2026-02-13',
                 share_class='common', share_basis='diluted', split_basis='as_traded')

    def dossier(documents, prices):
        return analyze_reit_documents(cik=filing['cik'], sic='6798', as_of='2026-02-13',
                                      documents=documents, price=prices)

    simulated = {**filing, 'is_simulated': True, 'accession': 'simulated'}
    fake_close = {**close, 'is_simulated': True, 'value': '999'}
    result = dossier([simulated], fake_close)
    assert not result['qualification']['eligible']
    assert result['observations'] == []
    assert extract_reit_disclosures([simulated], '2026-02-13', filing['cik']) == []
    assert dossier([filing], fake_close)['valuation']['price_reference']['status'] == 'simulated_source'
    mixed = dossier([filing, simulated], [fake_close, close])
    assert [r['value'] for r in mixed['observations']] == ['4.00']
    assert mixed['valuation']['price_reference']['value'] == '40'


def test_simulated_normalized_fact_and_share_evidence_are_isolated():
    from app.research_reit_diagnostics import evaluate_reit_diagnostics, evaluate_reit_valuation
    html = """<table><tr><th></th><th>Year ended December 31, 2025</th></tr>
    <tr><td>Diluted FFO per common share</td><td>4.00</td></tr></table>"""
    filing = doc(html)
    cutoff = '2026-02-13'
    row, = extract_reit_disclosures([filing], cutoff, filing['cik'])
    support = dict(cik=row['cik'], accession=row['accession'], target_ref=row['source_ref'],
                   period_end=row['period_end'], source_ref='share-note', published_at=row['published_at'],
                   share_class='common', share_basis='diluted', split_basis='post-split', scope='common',
                   definition='issuer FFO', is_simulated=True)
    enriched, = extract_reit_disclosures([{**filing, 'share_basis_evidence': [support]}], cutoff, filing['cik'])
    assert enriched['split_basis'] is None
    sim = {**row, 'split_basis': 'post-split', 'is_simulated': True}
    assert evaluate_reit_diagnostics([sim], as_of=cutoff)['reported'] == []
    assert evaluate_reit_valuation([sim], as_of=cutoff)['multiples']['ffo_per_share']['denominator'] is None


def test_historical_guidance_column_is_not_reported_as_actual():
    from app.research_reit import analyze_reit_documents
    html = """<p>The Company is a real estate investment trust. We own and operate industrial properties.</p>
    <table><tr><th></th><th>Prior guidance for the year ended December 31, 2025</th>
    <th>Actual results for the year ended December 31, 2025</th></tr>
    <tr><td>Diluted FFO per common share</td><td>4.00</td><td>3.25</td></tr></table>"""
    report = analyze_reit_documents(cik='1045609', sic='6798', as_of='2026-02-13', documents=[doc(html)])
    assert [(v['kind'], v['value']) for v in report['diagnostics']['reported']] == [('reported', '3.25')]

    # Callers of the normalized entry must see the same result with explicit guidance.
    from app.research_reit_diagnostics import evaluate_reit_diagnostics, evaluate_reit_valuation
    actual = {**report['observations'][0], 'split_basis': 'common-2025'}
    guidance = {**actual, 'kind': 'guidance', 'value': '4.00', 'published_at': '2026-02-13T18:00:00-05:00'}
    assert [v['value'] for v in evaluate_reit_diagnostics([actual, guidance], as_of='2026-02-13')['reported']] == ['3.25']
    denominator = evaluate_reit_valuation([actual, guidance], as_of='2026-02-13')['multiples']['ffo_per_share']['denominator']
    assert denominator['value'] == '3.25'


def test_grouped_guidance_columns_and_forecast_caption():
    html = """<table><tr><th></th><th colspan="2">Prior projections</th><th>Actual</th></tr>
    <tr><th></th><th>Three months ended December 31, 2025</th><th>Year ended December 31, 2025</th>
    <th>Year ended December 31, 2025</th></tr>
    <tr><td>Diluted FFO per common share</td><td>1.50</td><td>4.00</td><td>3.25</td></tr></table>
    <table><caption>Management forecast</caption><tr><th></th><th>Year ended December 31, 2025</th></tr>
    <tr><td>Diluted FFO per common share</td><td>8.00</td></tr></table>"""
    assert [r['value'] for r in extract_reit_disclosures([doc(html)], '2026-02-13', '1045609')] == ['3.25']


def test_rowspan_keeps_actual_and_guidance_headers_on_their_own_columns():
    html = """<table><tr><th rowspan="2">Measure</th><th colspan="2">Year ended December 31, 2025</th></tr>
    <tr><th>Actual results</th><th>Prior guidance</th></tr>
    <tr><td>Diluted FFO per common share</td><td>3.25</td><td>4.00</td></tr></table>"""
    rows = extract_reit_disclosures([doc(html)], '2026-02-13', '1045609')
    assert [r['value'] for r in rows] == ['3.25']


def test_external_guidance_and_pro_forma_headings_keep_the_actual_column():
    body = """<tr><th></th><th>Year ended December 31, 2025</th></tr>
    <tr><td>Diluted FFO per common share</td><td>{}</td></tr>"""
    html = ("<p>Management’s prior guidance</p><table><caption>Per share</caption>" + body.format("4.00") + "</table>"
            "<h3>Pro forma results</h3><p>Amounts per share</p><table>" + body.format("6.00") + "</table>"
            "<h3>Actual results</h3><table>" + body.format("3.25") + "</table>"
            "<table><tr><th></th><th>Pro forma year ended December 31, 2025</th>"
            "<th>Actual year ended December 31, 2025</th></tr>"
            "<tr><td>Diluted FFO per common share</td><td>7.00</td><td>3.25</td></tr></table>")
    assert [r['value'] for r in extract_reit_disclosures([doc(html)], '2026-02-13', '1045609')] == ['3.25', '3.25']


def test_repeated_period_headers_start_a_new_section_in_the_same_table():
    html = """<table><tr><th></th><th>Year ended December 31, 2025</th></tr>
    <tr><td>Diluted FFO per common share</td><td>4.00</td></tr>
    <tr><th></th><th>Three months ended</th></tr><tr><td></td><td>September 30, 2025</td></tr>
    <tr><td>Diluted FFO per common share</td><td>0.50</td></tr></table>"""
    rows = extract_reit_disclosures([doc(html)], '2026-02-13', '1045609')
    assert [(r['value'], r['period_start'], r['period_end'], r['period_kind']) for r in rows] == [
        ('4.00', '2025-01-01', '2025-12-31', 'annual'), ('0.50', '2025-07-01', '2025-09-30', 'quarter'),
    ]


def test_forecast_prose_for_one_table_does_not_suppress_following_financial_tables():
    # Realty Income's annual report introduces its EBITDA reconciliation before its FFO tables.
    html = """<div>The following is a reconciliation of net income (which we believe is the most comparable
    U.S. GAAP measure) to Adjusted EBITDA and Annualized Pro Forma EBITDA calculations for the periods indicated below (in millions):</div>
    <table><tr><td></td><td>Year ended December 31, 2025</td></tr><tr><td>Net income</td><td>15</td></tr>
    <tr><td>Net income attributable to common stockholders</td><td>13</td></tr></table>
    <div>The following summarizes our FFO (in millions, except per share data):</div>
    <table><tr><td></td><td>Year ended December 31, 2025</td></tr>
    <tr><td>FFO per common share (1)</td><td>4.25</td></tr></table>"""
    rows = extract_reit_disclosures([doc(html)], '2026-02-13', '1045609')
    assert [(r['metric_id'], r['value']) for r in rows] == [('net_income', '15000000'), ('ffo_per_share', '4.25')]


def _issuer_valuation_filing(table):
    return doc("<p>The Company is a real estate investment trust. We own and operate industrial properties.</p>" + table,
               published_at='2026-01-15T15:00:00Z')


def _share_note(filing, row, basis, source, published, definition):
    return dict(cik=filing['cik'], accession=filing['accession'], target_ref=row['source_ref'],
                period_end=row['period_end'], scope='common', share_class='common', share_basis='diluted',
                split_basis=basis, definition=definition, published_at=published, source_ref=source)


def _dossier_with_close(filing, day, **changes):
    from app.research_reit import analyze_reit_documents
    close = dict(cik=filing['cik'], value='40', exchange='NYSE', unit='USD_per_share',
                 period_end=day, published_at=day, source_ref='test-close', share_class='common',
                 share_basis='diluted', split_basis='original-units', **changes)
    return analyze_reit_documents(cik=filing['cik'], sic='6798', as_of='2026-02-02',
                                  documents=[filing], price=close)


def test_nav_note_targets_only_its_disclosed_cell_and_reaches_issuer_valuation():
    filing = _issuer_valuation_filing("""<table><tr><td></td><td>As of December 31, 2025</td></tr>
        <tr><td>Net asset value per common share, diluted</td><td>20</td></tr>
        <tr><td>Net asset value per common share, diluted</td><td>100</td></tr></table>""")
    target, other = extract_reit_disclosures([filing], '2026-02-02', filing['cik'])
    note = _share_note(filing, target, 'original-units', 'nav-cell-note', '2026-01-16', 'NAV for diluted common shares')
    report = _dossier_with_close({**filing, 'share_basis_evidence': [note]}, '2026-02-02')
    multiple = report['valuation']['multiples']['nav_per_share']
    assert multiple['value'] == '100' and multiple['unit'] == 'percent'
    assert multiple['denominator']['inputs'][0]['source_ref'] == target['source_ref']
    assert [(r['source_ref'], r['split_basis']) for r in report['observations']] == [
        (target['source_ref'], 'original-units'), (other['source_ref'], None),
    ]


def test_later_share_note_preserves_evidence_at_a_historical_or_halted_close():
    filing = _issuer_valuation_filing("""<table><tr><td></td><td>Year ended December 31, 2025</td></tr>
        <tr><td>Diluted FFO per common share</td><td>5</td></tr></table>""")
    target, = extract_reit_disclosures([filing], '2026-02-02', filing['cik'])
    pre = _share_note(filing, target, 'original-units', 'note-before-close', '2026-01-20', 'issuer diluted FFO')
    post = _share_note(filing, target, 'restated-units', 'note-after-close', '2026-02-01', 'issuer diluted FFO')
    for status in ({'reference_type': 'historical'}, {'trading_status': 'halted'}):
        def research(*notes):
            return _dossier_with_close({**filing, 'share_basis_evidence': notes}, '2026-01-30', **status)
        assert research(pre)['valuation']['reference_multiples']['ffo_per_share']['value'] == '8'
        report = research(pre, post)
        fact = report['diagnostics']['reported'][0]['inputs'][0]
        assert fact['share_evidence_ref'] == 'note-after-close' and fact['split_basis'] == 'restated-units'
        historical = report['valuation']['reference_multiples']['ffo_per_share']
        assert historical['value'] == '8' and historical['denominator']['inputs'][0]['share_evidence_ref'] == 'note-before-close'
        assert 'reference_multiples' not in research(post)['valuation']
