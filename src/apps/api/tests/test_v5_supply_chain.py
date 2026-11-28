from dataclasses import replace
from datetime import date, datetime, timezone
from decimal import Decimal
from hashlib import sha256
import gzip
import json
from pathlib import Path
import pytest
from app.research_supply_chain import CapexObservation, Evidence, FilingCoverage, Relationship, evaluate_readthrough

TEXT = json.loads((Path(__file__).parent / 'fixtures/v5_supply_chain/synthetic_filings.json').read_text())
UTC = timezone.utc
AS_OF = datetime(2026, 11, 1, tzinfo=UTC)

def evidence(cik, accession, day, key):
    content = TEXT[key]
    return Evidence(cik, accession, day.date(), day, f'https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/doc.htm', content,
                    sha256(content.encode()).hexdigest(), 0, len(content), content, True, True, form='10-K')

def inputs():
    supplier = evidence('1', '0000000001-26-000001', datetime(2026, 2, 1, tzinfo=UTC), 'supplier')
    old = evidence('2', '0000000002-26-000001', datetime(2026, 3, 1, tzinfo=UTC), 'old')
    new = evidence('2', '0000000002-26-000002', datetime(2026, 8, 1, tzinfo=UTC), 'new')
    relation = Relationship('1', '2', '1', 'servers', 'data center', 'active', supplier,
                            True, True, Decimal('.2'), 'total revenue')
    obs = CapexObservation('2', 'guidance', date(2026, 1, 1), date(2026, 12, 31),
                           'data center', 'USD', 'million', Decimal(100), old, True)
    return dict(supplier_cik='1', customer_cik='2', product='servers', relations=[relation],
                coverage=[], previous=obs, current=replace(obs, amount=Decimal(150), evidence=new), as_of=AS_OF)

def test_guidance_has_three_openable_sources():
    result = evaluate_readthrough(**inputs())
    assert not result.gaps
    assert result.readthrough.change == Decimal(50)
    assert result.readthrough.change_percent == Decimal(50)
    assert len({result.readthrough.relation_evidence.evidence_id, result.readthrough.previous_evidence.evidence_id,
                result.readthrough.current_evidence.evidence_id}) == 3
    assert result.readthrough.signal_id.startswith('supply_')
    assert 'profit_impact_unknown' in result.readthrough.limitations

@pytest.mark.parametrize('field,value,gap', [
    ('identity_resolved', False, 'relationship_unverified'), ('relation_verified', False, 'relationship_unverified'),
    ('status', 'terminated', 'relationship_terminated'), ('purpose', '', 'relationship_purpose_unknown'),
    ('concentration_denominator', None, 'invalid_concentration'), ('customer_cik', None, 'named_relation_missing'),
])
def test_relation_refusals(field, value, gap):
    args = inputs(); args['relations'] = [replace(args['relations'][0], **{field: value})]
    assert evaluate_readthrough(**args).gaps == (gap,)

@pytest.mark.parametrize('change,gap', [
    ({'research_allowed': False}, 'source_permission_missing'), ({'display_allowed': False}, 'source_permission_missing'),
    ({'content_sha256': '0' * 64}, 'content_hash_mismatch'), ({'start': 1}, 'quote_location_mismatch'),
    ({'accepted_at': datetime(2026, 12, 1, tzinfo=UTC), 'filed_date': date(2026, 12, 1)}, 'future_disclosure'),
    ({'accepted_at': None, 'filed_date': date(2026, 11, 1)}, 'disclosure_time_unknown'),
    ({'accepted_at': datetime(2026, 8, 1)}, 'acceptance_timezone_required'),
])
def test_invalid_observation_source(change, gap):
    args = inputs(); args['current'] = replace(args['current'], evidence=replace(args['current'].evidence, **change))
    assert evaluate_readthrough(**args).gaps == (gap,)

@pytest.mark.parametrize('change,gap', [
    ({'purpose': 'other'}, 'purpose_not_matched'), ({'purpose_verified': False}, 'purpose_not_matched'),
    ({'currency': 'EUR'}, 'currency_or_unit_mismatch'), ({'unit': 'billion'}, 'currency_or_unit_mismatch'),
    ({'period_end': date(2027, 12, 31)}, 'guidance_period_mismatch'), ({'kind': 'actual'}, 'capex_kind_mismatch'),
    ({'customer_cik': '3'}, 'capex_customer_mismatch'), ({'amount': Decimal('NaN')}, 'invalid_capex_amount'),
])
def test_incomparable_observations(change, gap):
    args = inputs(); args['current'] = replace(args['current'], **change)
    assert evaluate_readthrough(**args).gaps == (gap,)

def test_actual_yoy_and_zero_base():
    args = inputs()
    args['previous'] = replace(args['previous'], kind='actual', period_start=date(2024, 1, 1), period_end=date(2024, 12, 31), amount=Decimal(0))
    args['current'] = replace(args['current'], kind='actual', period_start=date(2025, 1, 1), period_end=date(2025, 12, 31))
    for key, year in (("previous", 2024), ("current", 2025)):
        obs = args[key]
        ev = obs.evidence
        text = f"Capital expenditures for data center totaled USD {obs.amount} million for calendar year {year}."
        args[key] = replace(obs, evidence=replace(ev, content=text, quote=text, end=len(text),
                                                content_sha256=sha256(text.encode()).hexdigest()))
    result = evaluate_readthrough(**args)
    assert result.readthrough.change == 150 and result.readthrough.change_percent is None
    args['current'] = replace(args['current'], period_start=date(2025, 4, 1))
    assert evaluate_readthrough(**args).gaps == ('fiscal_period_unverified',)

def test_later_omission_future_and_termination():
    args = inputs(); later = evidence('1', '0000000001-26-000002', datetime(2026, 9, 1, tzinfo=UTC), 'later')
    args['coverage'] = [FilingCoverage(later, 'servers', True, False)]
    assert evaluate_readthrough(**args).gaps == ('later_filing_requires_review',)
    args['coverage'] = [replace(args['coverage'][0], evidence=replace(later, accepted_at=datetime(2026, 12, 1, tzinfo=UTC), filed_date=date(2026, 12, 1)))]
    assert evaluate_readthrough(**args).readthrough is not None
    args['coverage'] = []
    args['relations'].append(replace(args['relations'][0], status='terminated', evidence=later))
    assert evaluate_readthrough(**args).gaps == ('relationship_terminated',)

def test_as_of_and_naive_time():
    args = inputs(); args['as_of'] = datetime(2026, 3, 2, tzinfo=UTC)
    assert evaluate_readthrough(**args).gaps == ('future_disclosure',)
    args['as_of'] = datetime(2026, 11, 1)
    assert evaluate_readthrough(**args).gaps == ('as_of_timezone_required',)

def test_real_supplier_mention_remains_unresolved_without_mapping():
    path = Path(__file__).resolve().parents[3] / 'docs/product/phase-a/44-reserved-cross-domain/nvidia-2023-sec.html.gz'
    raw = gzip.decompress(path.read_bytes())
    assert sha256(raw).hexdigest() == 'bf8e287df4a1a2d6b37a73c5bcbde2a134e081eb2af3e75009cb98a479d1d85b'
    assert b'We utilize suppliers, such as Taiwan Semiconductor Manufacturing Company Limited and Samsung Electronics Co. Ltd, to produce our semiconductor wafers.' in raw
    from html.parser import HTMLParser
    class TextParser(HTMLParser):
        def __init__(self):
            super().__init__(); self.parts = []
        def handle_data(self, data):
            self.parts.append(data)
    parser = TextParser(); parser.feed(raw.decode())
    assert 'No customer represented 10% or more of total revenue for fiscal years 2023 and 2022.' in ' '.join(''.join(parser.parts).split())


def test_customer_disclosure_and_no_change():
    args = inputs()
    rel = args['relations'][0]
    customer_ev = evidence('2', '0000000002-26-000003', datetime(2026, 9, 1, tzinfo=UTC), 'supplier')
    args['relations'] = [replace(rel, discloser_cik='2', evidence=customer_ev)]
    assert evaluate_readthrough(**args).readthrough is not None
    current = args['current']
    repeated = current.evidence.content.replace("150", "100")
    same = replace(current.evidence, content=repeated, quote=repeated, end=len(repeated),
                   content_sha256=sha256(repeated.encode()).hexdigest())
    args['current'] = replace(current, amount=args['previous'].amount, evidence=same)
    assert evaluate_readthrough(**args).gaps == ('no_change',)

def test_unknown_same_day_and_untrusted_url():
    args = inputs()
    ev = args['current'].evidence
    args['current'] = replace(args['current'], evidence=replace(ev, source_url='https://evil.test/doc'))
    assert evaluate_readthrough(**args).gaps == ('missing_source_identity',)
    args['current'] = replace(args['current'], evidence=replace(ev, accepted_at=None, filed_date=date(2026, 10, 31)))
    assert evaluate_readthrough(**args).gaps == ('disclosure_time_unknown',)


def test_simulated_and_malformed_source_fail_closed():
    args = inputs()
    ev = args['current'].evidence
    for change, gap in [({'is_simulated': True}, 'simulated_source'),
                        ({'source_url': 'https://www.sec.gov:bad/x'}, 'missing_source_identity'),
                        ({'cik': '0'}, 'invalid_cik')]:
        args['current'] = replace(args['current'], evidence=replace(ev, **change))
        assert evaluate_readthrough(**args).gaps == (gap,)


def test_observation_form_and_future_actual_are_not_accepted():
    args = inputs()
    current = args['current']
    args['current'] = replace(current, evidence=replace(current.evidence, form=None))
    assert evaluate_readthrough(**args).gaps == ('capex_form_unsupported',)
    args['current'] = replace(current, kind='actual')
    args['previous'] = replace(args['previous'], kind='actual', period_start=date(2025, 1, 1),
                               period_end=date(2025, 12, 31))
    assert evaluate_readthrough(**args).gaps == ('actual_period_not_ended_at_disclosure',)


def test_future_restricted_relation_does_not_change_historical_as_of():
    args = inputs()
    relation = args['relations'][0]
    future = replace(relation.evidence, filed_date=date(2027, 3, 1),
                     accepted_at=datetime(2027, 3, 1, tzinfo=UTC), display_allowed=False)
    args['relations'].append(replace(relation, evidence=future, status='terminated'))
    assert evaluate_readthrough(**args).readthrough is not None
