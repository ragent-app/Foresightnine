from datetime import datetime, timezone
from decimal import Decimal

import pytest
from app.research_insurer_watch import evaluate_insurer_watch, evaluate_insurer_peer_watch, observation_from_diagnostics
from app.research_insurer_diagnostics import evaluate_insurer_diagnostics


def obs(value, *, end='2025-12-31', start='2025-01-01', metric='combined_ratio_pct', cik='123', scope='consolidated', unit='percent', source='f1'):
    return {'cik': cik, 'metric_id': metric, 'value': value, 'unit': unit, 'period_start': start,
            'period_end': end, 'published_at': '2026-02-01T00:00:00Z', 'source_ref': source,
            'basis': 'gaap', 'scope': scope, 'insurer_type': 'property_casualty',
            'measure_basis': 'net', 'definition': 'same definition', 'kind': 'actual'}


def decision(current, prior, **kwargs):
    return evaluate_insurer_watch(current, prior, as_of='2026-03-01', threshold='3', recovery_threshold='1', worsening_step='2', **kwargs)


def test_hysteresis_accepted_and_resume_deduplicates():
    old = obs('90', start='2024-01-01', end='2024-12-31', source='old')
    current = obs('94')
    first = decision(current, old)
    assert first['status'] == 'triggered' and first['emit'] and first['adverse_change'] == '4'
    running = decision(current, old, state=first['next_state'], accepted=True)
    assert running['status'] == 'ongoing' and not running['emit'] and running['next_state']['accepted']
    between = decision(obs('92', source='new2'), old, state=running['next_state'])
    assert between['status'] == 'ongoing' and not between['emit']
    recovered = decision(obs('91', source='new3'), old, state=between['next_state'])
    assert recovered['status'] == 'recovered' and recovered['emit']
    assert decision(obs('91', source='new3'), old, state=recovered['next_state'])['status'] == 'normal'
    assert decision(current, old, state=recovered['next_state'])['status'] == 'triggered'


def test_scope_period_forecast_and_evidence_negative_controls():
    prior = obs('90', start='2024-01-01', end='2024-12-31')
    current = obs('94')
    for changed, expected in [({'scope': 'segment:life'}, 'scope_mismatch'), ({'basis': 'other'}, 'basis_mismatch'),
                              ({'unit': 'x'}, 'unit_mismatch'), ({'kind': 'forecast'}, 'forecast_not_comparable'),
                              ({'source_ref': None}, 'missing_provenance_or_scope'), ({'published_at': '2026-03-02T00:00:00Z'}, 'future_evidence'),
                              ({'period_start': '2025-10-01'}, 'period_duration_or_overlap_mismatch')]:
        assert decision(dict(current, **changed), prior)['reason'] == expected
    assert decision(dict(current, value=None), prior)['reason'] == 'missing_or_invalid_value'
    assert decision(dict(current, status='not_applicable'), prior)['reason'] == 'metric_not_computed'
    with pytest.raises(ValueError):
        evaluate_insurer_watch(current, prior, as_of='2026-03-01', threshold='0', recovery_threshold='1', worsening_step='2')
    with pytest.raises(ValueError):
        evaluate_insurer_watch(current, prior, as_of=datetime.now(timezone.utc), threshold='3', recovery_threshold='1', worsening_step='2')


def test_direction_peer_median_and_state_identity():
    current = obs('8', metric='realized_roe_pct')
    peer1 = obs('12', metric='realized_roe_pct', cik='456', source='peer1')
    peer2 = obs('14', metric='realized_roe_pct', cik='789', source='peer2')
    group = {'primary': current, 'included': [peer1, peer2], 'median': Decimal('13'), 'excluded': {}}
    result = evaluate_insurer_peer_watch(group, as_of='2026-03-01', threshold='3', recovery_threshold='1', worsening_step='2')
    assert result['adverse_change'] == '5' and result['status'] == 'triggered' and len(result['peer_evidence']) == 2
    assert decision(current, dict(peer1, period_end='2024-12-31'), comparison='peer')['status'] == 'unavailable'
    assert decision(dict(current, scope='segment:life'), dict(peer1, scope='segment:life'), comparison='peer', state=result['next_state'])['reason'] == 'watch_state_mismatch'
    assert evaluate_insurer_peer_watch(dict(group, median=Decimal('12')), as_of='2026-03-01', threshold='3', recovery_threshold='1', worsening_step='2')['reason'] == 'peer_median_mismatch'


def test_c2_missing_fact_remains_unavailable():
    c2 = evaluate_insurer_diagnostics({'metadata': {}, 'metrics': {}, 'segment_facts': {}, 'data_gaps': ['missing']}, as_of='2026-03-01', insurer_type='pc')
    current = observation_from_diagnostics(c2, 'combined_ratio_pct', context=obs('90'))
    assert current['value'] is None and decision(current, obs('90', start='2024-01-01', end='2024-12-31'))['status'] == 'unavailable'


def test_accepted_further_worsening_requires_new_evidence_and_no_out_of_order():
    old = obs('90', start='2024-01-01', end='2024-12-31', source='old')
    first = decision(obs('94', source='a'), old)
    accepted = decision(obs('94', source='a'), old, state=first['next_state'], accepted=True)
    # Do not repeatedly alert on a changed number attached to the same source.
    duplicate = decision(obs('97', source='a'), old, state=accepted['next_state'])
    assert duplicate['reason'] == 'evidence_value_conflict' and not duplicate['emit']
    revised = dict(obs('97', source='b'), published_at='2026-02-02T00:00:00Z')
    worsening = decision(revised, old, state=duplicate['next_state'])
    assert worsening['status'] == 'worsened' and worsening['emit']
    assert decision(revised, old, state=worsening['next_state'])['status'] == 'ongoing'
    assert decision(obs('94', source='a'), old, state=worsening['next_state'])['reason'] == 'out_of_order_observation'


def test_real_insurer_fact_and_comparison_dataclasses():
    import json
    from pathlib import Path
    from datetime import date
    from app.fin_data.adapters.sec_insurer_disclosure import extract_insurer_disclosure
    from app.research_insurer_comparison import InsurerObservation, compare_insurer_peers
    root = Path(__file__).parent / 'fixtures' / 'v4c_insurer'
    meta = json.loads((root / 'manifest.json').read_text())['ALL']['source']
    data = extract_insurer_disclosure((root / 'ALL.html').read_bytes(), meta, meta['filingDate'])
    report = evaluate_insurer_diagnostics(data, as_of=meta['filingDate'], insurer_type='property_casualty')
    value = report['metrics']['prior_year_claims_development']
    assert Decimal(value['value']) == Decimal('-1809000000')
    source = value['input']
    context = obs('0', metric='prior_year_claims_development', unit=source['unit'], cik=str(meta['cik']), source=source['source_url'])
    context.update(period_start=source['period_start'], period_end=source['period_end'], published_at=meta['acceptanceDateTime'])
    actual = observation_from_diagnostics(report, 'prior_year_claims_development', context=context)
    previous = dict(actual, value='-2000000000', period_start='2024-01-01', period_end='2024-12-31', source_ref='synthetic:prior')
    watched = evaluate_insurer_watch(actual, previous, as_of=meta['filingDate'], threshold='100000000', recovery_threshold='0', worsening_step='10000000')
    assert watched['status'] == 'triggered' and watched['adverse_change'] == '191000000'
    def record(cik, value):
        return InsurerObservation(cik=cik, metric_id='realized_roe_pct', value=Decimal(value), unit='percent', period_start=date(2025,1,1), period_end=date(2025,12,31), published_at=datetime(2026,2,1,tzinfo=timezone.utc), source_ref='filing:'+cik, basis='gaap', scope='consolidated', insurer_type='life', measure_basis='not_applicable', definition='annual common ROE')
    primary, p1, p2 = record('123', '8'), record('456', '12'), record('789', '14')
    comparison = compare_insurer_peers(primary, [p1, p2], as_of='2026-03-01')
    assert evaluate_insurer_peer_watch(comparison, as_of='2026-03-01', threshold='3', recovery_threshold='1', worsening_step='2')['status'] == 'triggered'


def test_identity_unknown_and_period_gap_rejections():
    current = obs('94')
    assert decision(current, obs('90', cik='0000000123'), comparison='peer')['reason'] == 'peer_identity_or_period_mismatch'
    assert decision(dict(current, basis='unknown'), dict(obs('90', start='2024-01-01', end='2024-12-31'), basis='unknown'))['reason'] == 'unknown_definition_or_scope'
    assert decision(current, obs('90', start='2020-01-01', end='2020-12-31'))['reason'] == 'period_duration_or_overlap_mismatch'


def test_real_reported_ratio_uses_validated_row_evidence():
    import json
    from pathlib import Path
    from app.fin_data.adapters.sec_insurer_disclosure import extract_insurer_disclosure, qualify_insurer
    from app.fin_data.adapters.sec_insurer_supplement import extract_reported_underwriting_ratios
    root = Path(__file__).parent / 'fixtures' / 'v4c_insurer'
    manifest = json.loads((root / 'manifest.json').read_text())
    meta, exhibit = manifest['PGR']['source'], manifest['PGR-EX-99.1']['source']
    disclosure = extract_insurer_disclosure((root / 'PGR.html').read_bytes(), meta, meta['filingDate'])
    ratios = extract_reported_underwriting_ratios((root / 'PGR-EX-99.1.html').read_bytes(), exhibit, as_of=meta['filingDate'])['reported_ratios']
    result = evaluate_insurer_diagnostics(disclosure, as_of=meta['filingDate'], insurer_type=qualify_insurer(meta['sic'], disclosure)['subtype'], reported_ratios=ratios)
    assert result['metrics']['combined_ratio_pct']['status'] == 'reported'
    fact = ratios['combined_ratio_pct']
    context = obs('0', cik=str(meta['cik']))
    context.update(period_start=None, period_end=fact['period_end'], published_at=exhibit['acceptanceDateTime'], basis=fact['basis'], scope=fact['scope'])
    actual = observation_from_diagnostics(result, 'combined_ratio_pct', context=context)
    assert actual['value'] == '87.4' and actual['source_ref'] == fact['source_id']
    assert observation_from_diagnostics(result, 'combined_ratio_pct', context=dict(context, cik='999'))['status'] == 'unavailable'
