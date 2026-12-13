from dataclasses import replace

from app.research_bank_capital import CapitalActual, CapitalRequirement, CapitalScenario, bank_capital_review
from app.research_continuous import CompanyFactBundleRef


def inputs():
    b = CompanyFactBundleRef(entity_id='BNY', cik='1390777', symbol='BK', company_name='BNY', accession='0001390777-25-000159', form_type='10-Q', period_end_date='2025-09-30', period_label='2025 Q3', disclosed_at='2025-10-31', obtained_at='2025-10-31', content_sha256='12345678', source_ids=['sec:1390777:0001390777-25-000159'], cet1_pct='11.70')
    a = CapitalActual('BNY', 'standardized', '2025-09-30', '11.70', '0001390777-25-000159 p. Capital ratios, standardized CET1')
    r = CapitalRequirement('BNY', 'standardized', '2024-10-01', '2025-09-30', '2024-08-28', '8.5', {'minimum': '4.5', 'scb': '2.5', 'gsib': '1.5'}, 'Fed 2024 table 1, BNY')
    return b, a, r


def get(result, key):
    return next((c.value for c in result.components if c.key == key), None)


def test_actual_real_development_sample_and_missing_requirement():
    b, a, r = inputs()
    result = bank_capital_review(b, actual=a, requirement=r)
    assert get(result, 'cet1_buffer_bps') == '320.00'
    assert result.interpretation == 'capital_headroom'
    assert any('无法判断未来分派' in gap for gap in result.gaps)
    assert get(bank_capital_review(b, actual=a), 'cet1_buffer_bps') is None
    assert bank_capital_review(b).status == 'unavailable'


def test_requirement_scope_and_double_counting():
    b, a, r = inputs()
    for bad in [replace(r, entity_id='subsidiary'), replace(r, basis='advanced'), replace(r, effective_from='2025-10-01'), replace(r, published_at='2025-11-04'), replace(r, components_pct={'minimum': '4.5', 'scb': '2.5', 'gsib': '1.5', 'extra': '2.5'})]:
        assert get(bank_capital_review(b, actual=a, requirement=bad), 'cet1_buffer_bps') is None
    assert get(bank_capital_review(b, actual=replace(a, period_end='2025-06-30'), requirement=r), 'cet1_pct') is None
    assert get(bank_capital_review(b, actual=replace(a, pct='12'), requirement=r), 'cet1_pct') is None
    assert get(bank_capital_review(b, actual=replace(a, entity_id='subsidiary'), requirement=r), 'cet1_pct') is None


def test_scenario_bridge_and_constraints():
    b, a, r = inputs()
    r = replace(r, effective_to='2026-09-30')  # synthetic extension, never actual evidence
    base = CapitalScenario('base', 'BNY', 'standardized', '2025-09-30', '2026-09-30', 'USD', '117', '130', '1000', '20', '4', '5', '2', '3', '1050', '10', 'synthetic inputs', 'capital adjustment', 'tbv adjustment')
    stress = replace(base, name='stress', income='10', ending_rwa='1100')
    result = bank_capital_review(b, actual=a, requirement=r, scenarios=(base, stress))
    assert get(result, 'base_cet1') == '130'
    assert get(result, 'base_tbvps') == '14.4'
    assert get(result, 'stress_cet1') == '120'
    for bad in [replace(stress, income='1'), replace(stress, ending_rwa='0.001'), replace(stress, income='30'), replace(stress, cet1_adjustment_explanation=''), replace(stress, entity_id='child'), replace(stress, currency='USDm'), replace(stress, amount_scale='0')]:
        result = bank_capital_review(b, actual=a, requirement=r, scenarios=(base, bad))
        assert get(result, 'base_cet1') is None
        assert result.gaps


def test_disclosure_adapter_does_not_reuse_old_period_or_unverified_table():
    from datetime import date
    from types import SimpleNamespace
    from app.research_bank_capital import bank_review_from_disclosure
    b, a, _ = inputs()
    evidence = {'source': '10q_capital_table', 'accession': b.accession, 'period_end': b.period_end_date, 'scope': 'consolidated', 'approach': 'standardized', 'url': 'https://www.sec.gov/Archives/edgar/data/1390777/000139077725000159/bk-20250930.htm', 'row': 'CET1 ratio', 'column': 'September 30, 2025', 'raw_value': '11.7%', 'content_sha256': 'f' * 64}
    disclosure = SimpleNamespace(cik=b.cik, period_end_date=b.period_end_date, periodic_accession=b.accession, periodic_filed_at='2025-10-31', cet1_standardized_source='10q_final', cet1_standardized_pct='11.70', provenance_sources=[evidence])
    result = bank_review_from_disclosure(b, disclosure, date(2025, 11, 5))
    assert get(result, 'cet1_pct') == '11.70'
    assert get(result, 'cet1_buffer_bps') == '320.00'
    assert bank_review_from_disclosure(b, disclosure, date(2025, 10, 31)).status == 'unavailable'
    assert bank_review_from_disclosure(b.model_copy(update={'period_end_date': '2025-12-31'}), disclosure, date(2026, 2, 1)).status == 'unavailable'
    disclosure.provenance_sources = [{**evidence, 'scope': 'subsidiary'}]
    assert bank_review_from_disclosure(b, disclosure, date(2025, 11, 5)).status == 'unavailable'


def test_amount_unit_conversion_and_no_headroom_at_boundary():
    b, a, r = inputs()
    r = replace(r, effective_to="2026-09-30", total_pct="11.70", components_pct={"minimum": "4.5", "scb": "5.7", "gsib": "1.5"})
    base = CapitalScenario('base', 'BNY', 'standardized', '2025-09-30', '2026-09-30', 'USD',
                           '117', '130', '1000', '20', '4', '5', '0', '0', '1050', '10',
                           'synthetic', amount_scale='1000', share_scale='100')
    result = bank_capital_review(b, actual=a, requirement=r, scenarios=(base, replace(base, name='stress', income='10')))
    assert result.interpretation == 'capital_constraint'
    assert get(result, 'base_cet1') == '128000'
    assert get(result, 'base_tbvps') == '141'
