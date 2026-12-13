import importlib.util
import json
from decimal import Decimal
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location('stage3a', Path(__file__).parents[1] / 'scripts/judgment_stage3a.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
extract_spec = importlib.util.spec_from_file_location('stage3a_extract', Path(__file__).parents[1] / 'scripts/judgment_stage3a_extract.py')
extract = importlib.util.module_from_spec(extract_spec)
extract_spec.loader.exec_module(extract)
pair_spec = importlib.util.spec_from_file_location('stage3a_pairs', Path(__file__).parents[1] / 'scripts/judgment_stage3a_pairs.py')
pairs = importlib.util.module_from_spec(pair_spec)
pair_spec.loader.exec_module(pairs)
outcome_spec = importlib.util.spec_from_file_location('stage3a_outcomes', Path(__file__).parents[1] / 'scripts/judgment_stage3a_outcomes.py')
outcomes = importlib.util.module_from_spec(outcome_spec)
outcome_spec.loader.exec_module(outcomes)


def test_visibility_separates_channel_and_capture():
    args = dict(cutoff='2024-05-02T00:00:00Z', accepted='2024-05-01T23:00:00Z',
                published='2024-05-01T23:00:00Z', observed=None, captured=None,
                filed_date='2024-05-02', channel='original')
    assert m.visibility(**args) == 'retrospective'
    assert m.visibility(**{**args, 'channel': 'structured'}) == 'unknown'
    assert m.visibility(**{**args, 'captured': '2024-05-01T23:59:00Z'}) == 'system_capture'
    assert m.visibility(**{**args, 'accepted': '2024-05-02T00:00:01Z'}) == 'future'
    assert m.visibility(**{**args, 'published': None}) == 'unknown'
    assert m.visibility(**{**args, 'filed_date': '2024-05-03'}) == 'unknown'


def test_selection_zero_period_identity_conflict_and_future():
    query = dict(cik='1', accession='A', start='2023-01-01', end='2023-12-31', unit='USD', cutoff='2024-02-01T00:00:00Z')
    row = {**{k: query[k] for k in ('cik', 'accession', 'start', 'end', 'unit')},
           'value': 0, 'visible': 'retrospective', 'accepted': '2024-01-31T00:00:00Z'}
    assert m.select([row], **query) == 0
    for changes in ({'cik': '2'}, {'end': '2022-12-31'}, {'accession': 'B'},
                    {'unit': 'EUR'}, {'visible': 'unknown'}, {'accepted': '2024-02-02T00:00:00Z'}):
        assert m.select([{**row, **changes}], **query) is None
    assert m.select([row, {**row, 'value': 1}], **query) is None
    assert m.select([row, row], **query) is None
    assert m.select([{**row, 'value': '1.2500'}], **query) == Decimal('1.2500')
    assert m.select([{**row, 'value': Decimal('2.5')}], **query) == Decimal('2.5')
    for invalid in ('NaN', 'Infinity', float('inf'), float('nan'), 'not-a-number', True):
        assert m.select([{**row, 'value': invalid}], **query) is None


def test_coverage_does_not_turn_missing_into_refusal_or_score():
    cases = [dict(id='a', visible=True, generated=True, reference='answerable', outcome='correct'),
             dict(id='b', visible=True, generated=True, reference='forbidden', outcome='accepted'),
             dict(id='c', visible=False, generated=False, reference='answerable', outcome='absent'),
             dict(id='d', visible=True, generated=True, reference='unknown', outcome='refused')]
    result = m.aggregate(cases)
    assert (result['total'], result['generated'], result['scorable'], result['consistent']) == (4, 3, 2, 1)
    assert (result['false_accept'], result['forbidden_denominator'], result['over_refusal'], result['unknown']) == (1, 1, 0, 2)
    with pytest.raises(ValueError):
        m.aggregate(cases + [cases[0]])


def test_ranking_is_stable_and_cik_specific():
    assert m.rank('1') == m.rank('0000000001')
    assert m.rank('1') != m.rank('2')
    with pytest.raises(ValueError):
        m.rank('bad')


def test_original_inline_xbrl_context_unit_and_scaled_zero():
    parser = extract.Filing()
    parser.feed('''<xbrli:context id="c"><xbrli:entity><xbrli:identifier>123</xbrli:identifier></xbrli:entity>
      <xbrli:period><xbrli:startDate>2023-01-01</xbrli:startDate><xbrli:endDate>2023-12-31</xbrli:endDate></xbrli:period></xbrli:context>
      <xbrli:unit id="u"><xbrli:measure>iso4217:USD</xbrli:measure></xbrli:unit>
      <ix:nonFraction name="us-gaap:Revenues" contextRef="c" unitRef="u" scale="6">0</ix:nonFraction>''')
    assert parser.contexts['c']['identifier'] == '123'
    assert parser.contexts['c']['enddate'] == '2023-12-31'
    assert parser.units['u']['measure'] == 'iso4217:USD'
    assert extract.number(parser.facts[0]) == 0
    assert extract.number({'attrs': {}, 'text': 'NaN'}) is None


def test_pair_update_requires_trigger_filing_and_excludes_future(tmp_path):
    for name in ('visibility', 'exploratory'):
        (tmp_path / name).mkdir()
    ops = [dict(id='one', cik='1', cutoff='2024-01-01T00:00:00Z'),
           dict(id='two', cik='2', cutoff='2024-01-01T00:00:00Z'),
           dict(id='future', cik='1', cutoff='2025-01-01T00:00:00Z')]
    (tmp_path / 'visibility/opportunities-supplemented.json').write_text(json.dumps({'annual_opportunities': ops}))
    pair = dict(id='p', issuers=['1', '2'], as_of='2024-06-01T00:00:00Z', state='new_filing',
                basis='retrospective', price='unavailable', trigger_accession='NEW')
    (tmp_path / 'visibility/pair-timeline.json').write_text(json.dumps([pair]))
    excerpts = [dict(id=x['id'], state='exploratory_filing_date_proxy', source={'accession': 'OLD'},
                     items=[{'state': 'source_extracted'}]) for x in ops]
    (tmp_path / 'exploratory/excerpts.json').write_text(json.dumps(excerpts))
    pairs.build(tmp_path)
    status = json.loads((tmp_path / 'visibility/exploratory-pair-manifest.json').read_text())
    result = json.loads((tmp_path / 'exploratory/pairs/p.json').read_text())
    assert status[0]['status'] == 'new_filing_unavailable'
    assert {item['opportunity'] for item in result['input']} == {'one', 'two'}


def test_outcomes_never_apply_fcf_to_banks_or_negative_capex(tmp_path):
    for name in ('visibility', 'exploratory', 'references', 'pool', 'outcomes/target2023/visibility',
                 'outcomes/target2023/exploratory', 'outcomes/target2023/references'):
        (tmp_path / name).mkdir(parents=True, exist_ok=True)
    ops = [dict(id='b', cik='1', fiscal_year=2021, target_year=2022),
           dict(id='g', cik='2', fiscal_year=2021, target_year=2022),
           dict(id='t', cik='2', fiscal_year=2022, target_year=2023, filing={'reportDate': '2022-12-31', 'accessionNumber': 'A'})]
    (tmp_path / 'visibility/opportunities-supplemented.json').write_text(json.dumps({'annual_opportunities': ops}))
    (tmp_path / 'pool/selected-provisional.json').write_text(json.dumps({'selected': [{'cik': '1', 'group': 'bank'}, {'cik': '2', 'group': 'retail'}]}))
    (tmp_path / 'outcomes/target2023/visibility/opportunities-supplemented.json').write_text(json.dumps({'annual_opportunities': []}))
    categories = ('cfo', 'capex', 'shares')
    refs = [dict(id='t', category=c, cross_path='match', original_value=v) for c, v in zip(categories, ('100', '-1', '10'))]
    items = [dict(category=c, state='source_extracted', start='2022-01-01', end='2022-12-31', unit=u) for c, u in zip(categories, ('USD', 'USD', 'shares'))]
    (tmp_path / 'references/cross-path.json').write_text(json.dumps(refs))
    (tmp_path / 'exploratory/excerpts.json').write_text(json.dumps([dict(id='t', items=items)]))
    for name in ('references/cross-path.json', 'exploratory/excerpts.json'):
        (tmp_path / 'outcomes/target2023' / name).write_text('[]')
    outcomes.build(tmp_path)
    result = {x['id']: x for x in json.loads((tmp_path / 'outcomes/next-year.json').read_text())}
    assert result['b']['status'] == 'bank_requires_earnings_tbv_and_capital_not_fcf'
    assert result['g']['status'] == 'invalid_denominator_or_value'
    assert result['g']['value'] is None
