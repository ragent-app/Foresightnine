from datetime import datetime

import pytest

from app.fin_data.adapters.sec_reit_disclosure import extract_reit_disclosures
from app.research_reit_diagnostics import evaluate_reit_diagnostics, evaluate_reit_valuation
from tests.test_v4b_reit_sec_replay import load_filing


def test_earlier_claimed_fact_time_does_not_expose_later_currency_evidence():
    annual = load_filing('O')
    exhibit = load_filing('O-EX-99.1')
    rows = extract_reit_disclosures([annual, exhibit], annual['published_at'], annual['cik'])
    quarter = next(row for row in rows if row['metric_id'] == 'ffo_per_share'
                   and row['period_start'] == '2025-10-01' and row['value'] == '1.07')
    assert datetime.fromisoformat(quarter['currency_published_at']) > datetime.fromisoformat(exhibit['published_at'])
    assert evaluate_reit_diagnostics([quarter], as_of=annual['published_at'])['reported'][0]['value'] == '1.07'

    mistimed = {**quarter, 'published_at': exhibit['published_at']}
    prior = evaluate_reit_diagnostics([mistimed], as_of=exhibit['published_at'])
    assert prior['reported'] == []
    assert prior['rejected'] == [
        {'reason': 'currency_published_at later than observation availability', 'source_ref': quarter['source_ref']},
    ]


@pytest.mark.parametrize('field', ['filing_published_at', 'share_evidence_published_at'])
def test_normalized_fact_must_be_available_with_its_supporting_evidence(field):
    from tests.test_v4b_reit_close import FFO, quote

    fact = {**FFO, field: '2026-02-03T09:00:00-05:00'}
    report = evaluate_reit_valuation([fact], as_of='2026-02-02', price=quote('2026-02-02'))
    assert report['multiples']['ffo_per_share']['value'] is None
    assert report['rejected'] == [{'reason': f'{field} later than observation availability',
                                   'source_ref': fact['source_ref']}]
