from dataclasses import replace
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
import json
import pytest

from app.fin_data.adapters.sec_insurer_disclosure import extract_insurer_disclosure
from app.research_insurer_comparison import (InsurerObservation, compare_insurer_peers,
                                             match_insurer_call, observation_from_sec_fact)

UTC = timezone.utc
AT = date(2026, 11, 27)

def obs(cik='1', **changes):
    base = InsurerObservation(cik, 'combined_ratio_pct', Decimal('95'), 'percent', date(2025, 1, 1),
        date(2025, 12, 31), datetime(2026, 2, 1, tzinfo=UTC), f'https://sec.test/{cik}#1',
        'gaap', 'consolidated', 'property_casualty', 'net', 'loss_lae_and_expense_over_net_earned')
    return replace(base, **changes)


def test_real_product_level_facts_peer_median_and_scope_guard():
    folder = Path(__file__).parent / 'fixtures/v4c_insurer'
    manifest = json.loads((folder / 'manifest.json').read_text())
    axis = 'srt:ProductOrServiceAxis=us-gaap:PropertyLiabilityAndCasualtyInsuranceSegmentMember'
    rows = []
    for ticker in ('ALL', 'CB', 'HIG'):
        snap = extract_insurer_disclosure((folder / f'{ticker}.html').read_bytes(), manifest[ticker]['source'], '2026-11-27')
        fact = next(f for f in snap['segment_facts']['net_premiums_earned'] if len(f['dimensions']) == 1 and f['dimensions'][0]['axis'] + '=' + f['dimensions'][0]['member'] == axis)
        row = observation_from_sec_fact('net_premiums_earned', fact, insurer_type='property_casualty',
                basis='gaap', scope=axis, measure_basis='net', definition='net_premiums_earned')
        rows.append(row)
        with pytest.raises(ValueError):
            observation_from_sec_fact('net_premiums_earned', fact, insurer_type='property_casualty',
                basis='gaap', scope='consolidated', measure_basis='net', definition='net_premiums_earned')
    result = compare_insurer_peers(rows[0], rows, as_of=AT)
    assert result.median == Decimal('30087500000')
    assert len(result.included) == 2
    assert result.primary_minus_median == Decimal('30415500000')


def test_peer_filter_and_conflicting_revision():
    p = obs()
    rows = [obs('2', value=Decimal('90')), obs('3', value=Decimal('100')),
            obs('4', insurer_type='life'), obs('5', measure_basis='gross'),
            obs('6', basis='adjusted'), obs('7', scope='segment'),
            obs('8', period_start=date(2025, 4, 1)), obs('9', definition='different'),
            obs('10', kind='forecast'), obs('11', value=Decimal('99')),
            obs('11', value=Decimal('101'))]
    result = compare_insurer_peers(p, rows, as_of=AT)
    assert result.median == Decimal('95')
    assert {x.cik for x in result.included} == {'0000000002', '0000000003'}
    assert len(result.excluded) == 8
    assert result.excluded['0000000011'] == 'conflicting_latest_observations'
    revision = obs('2', basis='adjusted', published_at=datetime(2026, 3, 1, tzinfo=UTC))
    assert compare_insurer_peers(p, rows + [revision], as_of=AT).median is None


def test_call_requires_observed_quote_initial_public_and_exact_basis():
    claim = obs(source_ref='https://call.test/call#paragraph', published_at=datetime(2026, 2, 4, tzinfo=UTC),
                evidence_text='The combined ratio was 95 percent.')
    fact = obs(source_ref='https://sec.test/release#ratio')
    assert match_insurer_call(claim, [fact], as_of=AT).status == 'supported'
    assert match_insurer_call(replace(claim, evidence_text='The combined ratio was 96 percent.', value=Decimal('96')), [fact], as_of=AT).status == 'contradicted'
    assert match_insurer_call(replace(claim, evidence_text='The combined ratio was expected to be 95 percent.'), [fact], as_of=AT).status == 'unverified'
    assert match_insurer_call(replace(claim, kind='forecast'), [fact], as_of=AT).status == 'unverified'
    assert match_insurer_call(claim, [replace(fact, published_at=datetime(2026, 2, 5, tzinfo=UTC))], as_of=AT).status == 'unverified'
    assert match_insurer_call(claim, [replace(fact, source_ref='https://call.test/call#other')], as_of=AT).status == 'unverified'
    assert match_insurer_call(claim, [replace(fact, basis='adjusted')], as_of=AT).status == 'unverified'
    assert match_insurer_call(claim, [replace(fact, measure_basis='gross')], as_of=AT).status == 'unverified'
    assert match_insurer_call(claim, [replace(fact, period_start=date(2025, 4, 1))], as_of=AT).status == 'unverified'
    assert match_insurer_call(claim, [replace(fact, cik='2')], as_of=AT).status == 'unverified'
    assert match_insurer_call(claim, [fact, replace(fact, value=Decimal('96'), source_ref='https://sec.test/other#1')], as_of=AT).status == 'conflicting_sources'


def test_unit_type_and_cutoff_guards():
    with pytest.raises(ValueError):
        obs(unit='bps')
    with pytest.raises(ValueError):
        obs(metric_id='claims_usd', unit='percent')
    with pytest.raises(ValueError):
        compare_insurer_peers(obs(), [], as_of=datetime(2026, 3, 1))
    claim = obs(metric_id='ratio_change_pp', unit='pp', evidence_text='The change was 95 basis points.', source_ref='https://call.test/1')
    assert match_insurer_call(claim, [obs(metric_id='ratio_change_pp', unit='pp')], as_of=AT).status == 'unverified'


def test_forward_period_forecast_and_first_report_are_not_misrepresented():
    forecast = obs(period_end=date(2027, 12, 31), kind='forecast', evidence_text='The combined ratio was expected to be 95 percent.')
    assert match_insurer_call(forecast, [], as_of=AT).status == 'unverified'
    claim = obs(source_ref='https://call.test/1#claim', published_at=datetime(2026, 3, 1, tzinfo=UTC), evidence_text='The ratio was 95 percent.')
    first = obs(source_ref='https://call.test/1#first')
    revised = obs(source_ref='https://sec.test/later#1', published_at=datetime(2026, 2, 10, tzinfo=UTC))
    assert match_insurer_call(claim, [first, revised], as_of=AT).status == 'unverified'


@pytest.mark.parametrize("quote", [
    "The combined ratio was not 95 percent.",
    "The combined ratio was above 95 percent.",
    "The combined ratio was approximately 95 percent.",
    "The combined ratio wasn't 95 percent.",
    "The combined ratio was ≤95 percent.",
])
def test_nonexact_claim_cannot_confirm_reported_value(quote):
    fact = obs(source_ref='https://sec.test/release#ratio')
    claim = obs(source_ref='https://call.test/call#p1', published_at=datetime(2026, 2, 4, tzinfo=UTC),
                evidence_text=quote)
    assert match_insurer_call(claim, [fact], as_of=AT).status == 'unverified'
