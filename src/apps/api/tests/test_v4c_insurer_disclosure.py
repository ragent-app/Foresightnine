import json
import re
from pathlib import Path
import pytest
from app.fin_data.adapters.sec_insurer_disclosure import extract_insurer_disclosure, qualify_insurer

FIXTURES = Path(__file__).parent / 'fixtures' / 'v4c_insurer'

def load(name):
    metadata = json.loads((FIXTURES / 'manifest.json').read_text())[name]['source']
    return metadata, extract_insurer_disclosure((FIXTURES / f'{name}.html').read_bytes(), metadata, '2026-11-27')

def test_real_inline_fragments_and_separate_segment_evidence():
    _, allstate = load('ALL')
    fact = allstate['metrics']['net_premiums_earned']
    assert fact['value'] == '61449000000'
    assert (fact['period_start'], fact['period_end']) == ('2025-01-01', '2025-12-31')
    assert fact['source_url'] and fact['accession']
    _, progressive = load('PGR')
    assert progressive['metrics']['net_premiums_earned'] is None
    assert any(x['value'] == '81661000000' and x['dimensions'] for x in progressive['segment_facts']['net_premiums_earned'])

@pytest.mark.parametrize('symbol,dominant', [('MET', 'life'), ('HIG', 'property_casualty'), ('CB', 'property_casualty')])
def test_lines_and_dominance_from_product_axis(symbol, dominant):
    metadata, result = load(symbol)
    classification = qualify_insurer(metadata['sic'], result)
    assert classification['subtype'] == 'multiline'
    assert classification['dominant_disclosed_line'] == dominant
    assert classification['group_combined_ratio_applicable'] is False

def test_broker_excluded_even_with_insurer_evidence():
    _, result = load('CB')
    assert not qualify_insurer('6411', result)['is_insurer']

def test_conflict_and_as_of_fail_closed():
    metadata, original = load('ALL')
    body = (FIXTURES / 'ALL.html').read_bytes()
    fact = original['metrics']['net_premiums_earned']
    unit_id = re.search(rb'<(?:xbrli:)?unit\s+id="([^"]+)"[^>]*>\s*<(?:xbrli:)?measure>iso4217:USD', body, re.I).group(1).decode()
    extra = (f'<ix:nonFraction name="{fact["concept"]}" contextRef="{fact["context_ref"]}" '
             f'unitRef="{unit_id}" scale="6">1</ix:nonFraction>').encode()
    result = extract_insurer_disclosure(body + extra, metadata, '2026-11-27')
    assert result['metrics']['net_premiums_earned'] is None
    assert 'ambiguous:net_premiums_earned' in result['data_gaps']
    early = extract_insurer_disclosure(body, metadata, '2026-02-19')
    assert early['data_gaps'] == ['filing_after_as_of']
    assert all(value is None for value in early['metrics'].values())

def test_common_equity_and_insurance_reserve_are_not_invented():
    _, result = load('CB')
    assert result['metrics']['parent_equity'] is not None
    assert result['metrics']['common_equity'] is None
    assert result['metrics']['insurance_reserves'] is None


def test_common_equity_uses_same_period_preferred_carrying_amount():
    _, result = load('HIG')
    fact = result['metrics']['common_equity']
    assert fact['value'] == '18645000000'
    assert [v['value'] for v in fact['input_refs']] == ['18979000000', '334000000']
    assert result['history']['common_equity'][0]['value'] == '16113000000'
    _, met = load('MET')
    assert met['metrics']['common_equity'] is None

def test_missing_or_future_evidence_does_not_qualify():
    assert qualify_insurer('6331')['status'] == 'unverified'
    metadata, _ = load('ALL')
    body = (FIXTURES / 'ALL.html').read_bytes()
    early = extract_insurer_disclosure(body, metadata, '2026-02-19')
    assert not qualify_insurer('6331', early)['is_insurer']

def test_scale_sign_entity_dimension_and_currency_guards():
    metadata = {'cik': 42, 'form': '10-K', 'filingDate': '2026-02-01', 'reportDate': '2025-12-31',
                'accessionNumber': 'a', 'source_url': 'https://www.sec.gov/test'}
    html = b'''<html xmlns:us-gaap="http://fasb.org/us-gaap/2025"><xbrli:context id="c"><xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">42</xbrli:identifier></xbrli:entity><xbrli:period><xbrli:startDate>2025-01-01</xbrli:startDate><xbrli:endDate>2025-12-31</xbrli:endDate></xbrli:period></xbrli:context><xbrli:context id="other"><xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">43</xbrli:identifier></xbrli:entity><xbrli:period><xbrli:startDate>2025-01-01</xbrli:startDate><xbrli:endDate>2025-12-31</xbrli:endDate></xbrli:period></xbrli:context><xbrli:unit id="usd"><xbrli:measure>iso4217:USD</xbrli:measure></xbrli:unit><xbrli:unit id="eur"><xbrli:measure>iso4217:EUR</xbrli:measure></xbrli:unit><ix:nonFraction name="us-gaap:PremiumsEarnedNet" contextRef="c" unitRef="usd" scale="3" sign="-">1.25</ix:nonFraction><ix:nonFraction name="us-gaap:PremiumsEarnedNet" contextRef="other" unitRef="usd">999</ix:nonFraction><ix:nonFraction name="us-gaap:PremiumsEarnedNet" contextRef="c" unitRef="eur">999</ix:nonFraction></html>'''
    result = extract_insurer_disclosure(html, metadata, '2026-02-01')
    assert result['metrics']['net_premiums_earned']['value'] == '-1250.00'
    assert result['as_of_precision'] == 'date'
    assert extract_insurer_disclosure(html.replace(b'http://fasb.org/us-gaap/2025', b'https://example.org/fake'), metadata, '2026-02-01')['data_gaps'] == ['invalid_us_gaap_namespace']
    with pytest.raises(ValueError):
        extract_insurer_disclosure(html, {k: v for k, v in metadata.items() if k != 'filingDate'}, '2026-02-01')


def test_as_of_requires_a_calendar_day():
    from datetime import datetime
    metadata, _ = load('ALL')
    body = (FIXTURES / 'ALL.html').read_bytes()
    for invalid in (datetime(2026, 2, 20), '2026-02-20T00:00:00Z', '2026-02-30', '2026-2-20'):
        with pytest.raises(ValueError):
            extract_insurer_disclosure(body, metadata, invalid)

@pytest.mark.parametrize('symbol,expected', [('AON', '17181000000'), ('AJG', '13942000000')])
def test_broker_customer_contract_revenue_is_separate(symbol, expected):
    _, result = load(symbol)
    assert result['metrics']['customer_contract_revenue']['value'] == expected
    assert result['metrics']['total_revenue'] is None


def test_sic_single_line_conflict_and_product_ambiguity():
    import copy
    metadata, original = load('MET')
    life_only = copy.deepcopy(original)
    life_only['metadata']['sic'] = '6331'
    life_only['segment_facts']['net_premiums_earned'] = [f for f in life_only['segment_facts']['net_premiums_earned'] if 'LifeInsuranceSegmentMember' in f['dimensions'][0]['member']]
    conflict = qualify_insurer('6331', life_only)
    assert conflict['status'] == 'conflict'
    assert not conflict['is_insurer']
    assert conflict['classification_gaps'] == ['sic_product_line_conflict']
    life_only['metadata']['sic'] = '6399'
    classified = qualify_insurer('6399', life_only)
    assert classified['subtype'] == 'life'
    assert classified['segment_types'] == {'srt:ProductOrServiceAxis=us-gaap:LifeInsuranceSegmentMember': 'life'}
    conflicting = copy.deepcopy(life_only['segment_facts']['net_premiums_earned'][0])
    conflicting['value'] = '123'
    life_only['segment_facts']['net_premiums_earned'].append(conflicting)
    ambiguous = qualify_insurer('6399', life_only)
    assert ambiguous['status'] == 'unverified'
    assert not ambiguous['is_insurer']
    assert ambiguous['segment_types'] == {}
    assert ambiguous['classification_gaps'] == ['ambiguous_product_line:life']
