from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal as D

import pytest

from app.research_portfolio_exposure import (
    Diagnostic, FactorLink, PortfolioEvidence, PortfolioSnapshot, Position, RuleEvaluation,
    calculate_exposure, diagnostic_from_flag,
)


def t(day):
    return datetime(2026, 1, day, tzinfo=timezone.utc)


def snapshot(*positions, account='a', mode='real', version=1, recorded=1, effective=1):
    return PortfolioSnapshot(account, mode, version, t(recorded), t(effective), positions)


def diagnostic(event, subject, red=False, **kwargs):
    kwargs.setdefault('evidence_refs', ('fact:' + event,))
    return Diagnostic(event, kwargs.pop('scope', 'security'), subject,
                      kwargs.pop('mode', 'real'), kwargs.pop('version', 1),
                      t(kwargs.pop('known', 1)), t(kwargs.pop('effective', 1)),
                      kwargs.pop('checked', True), red, **kwargs)


def link(event, subject, factor='customer:X', **kwargs):
    kwargs.setdefault('evidence_refs', ('quote:' + event,))
    return FactorLink(event, kwargs.pop('scope', 'issuer'), subject,
                      kwargs.pop('mode', 'real'), kwargs.pop('version', 1),
                      t(kwargs.pop('known', 1)), t(kwargs.pop('effective', 1)),
                      factor, **kwargs)



def evidence_for(item):
    records = tuple(PortfolioEvidence(
        ref, 'filing-' + ref, 'section 1', t(1), t(1), item.mode,
        owner_account_id=item.owner_account_id, verified=True, research_allowed=True, display_allowed=True,
    ) for ref in item.evidence_refs)
    return RuleEvaluation(item, 'test-rule', '2026-01', 'Fixture threshold', records)


def with_fixture_evidence(account, mode, as_of, snapshots, diagnostics=(), factor_links=()):
    batch = [evidence_for(item) for item in (*diagnostics, *factor_links)]
    return calculate_exposure(account, mode, as_of, snapshots, diagnostics, factor_links, trusted_evaluations=batch)


def test_sample_coverage_and_deduplication():
    portfolio = snapshot(Position('A', 'issuer-a', '30'), Position('B', 'issuer-b', '15'),
                         Position('C', 'issuer-c', '20'), Position('D', 'issuer-d', None),
                         Position('E', 'issuer-e', '0'))
    ds = [diagnostic('a1', 'A', True), diagnostic('a2', 'A', True), diagnostic('b', 'B')]
    links = [link('a1', 'issuer-a'), link('a2', 'issuer-a'), link('b', 'issuer-b'),
             link('a3', 'issuer-a', 'customer:Y'), link('d', 'issuer-d')]
    result = with_fixture_evidence('a', 'real', t(2), [portfolio], ds, links)
    assert (result.input_weight_pct, result.red_flag_pct, result.checked_pct,
            result.unknown_pct, result.unallocated_pct) == tuple(map(D, ['65', '30', '45', '20', '35']))
    assert result.factor_pct == {'customer:X': D('45'), 'customer:Y': D('30')}
    assert result.positions[3].weight_pct is None
    assert result.positions[4].weight_pct == D('0')


def test_account_mode_time_versions_and_retraction():
    old = snapshot(Position('S', 'I', '10'))
    new = snapshot(Position('S', 'I', '25'), version=2, recorded=3, effective=2)
    future = snapshot(Position('S', 'I', '90'), version=3, recorded=2, effective=5)
    other = snapshot(Position('S', 'I', '80'), account='b', version=100)
    simulated = snapshot(Position('S', 'I', '70'), mode='simulation', version=100)
    links = [link('event', 'I', owner_account_id='a', evidence_refs=('filing:line',)),
             link('event', 'I', version=2, known=4, active=False, owner_account_id='a'),
             link('private', 'I', 'private', owner_account_id='b'),
             link('sim', 'I', 'simulated', mode='simulation')]
    diag = [diagnostic('risk', 'S', True), diagnostic('risk', 'S', version=2, known=4, checked=False)]
    at2 = with_fixture_evidence('a', 'real', t(2), [old, new, future, other, simulated], diag, links)
    assert (at2.portfolio_version, at2.red_flag_pct, at2.factor_pct) == (1, D('10'), {'customer:X': D('10')})
    at4 = with_fixture_evidence('a', 'real', t(4), [old, new, future, other, simulated], diag, links)
    assert (at4.portfolio_version, at4.unknown_pct, at4.red_flag_pct, at4.factor_pct) == (2, D('25'), D('0'), {})
    sim = with_fixture_evidence('a', 'simulation', t(4), [simulated], diag, links)
    assert sim.factor_pct == {'simulated': D('70')}
    assert sim.unknown_pct == D('70')
    with pytest.raises(ValueError, match='no portfolio'):
        with_fixture_evidence('c', 'real', t(4), [old])


def test_issuer_and_security_are_distinct_and_same_issuer_securities_count_individually():
    p = snapshot(Position('share-1', 'issuer', '10.1'), Position('share-2', 'issuer', '20.2'))
    ds = [diagnostic('issuer-risk', 'issuer', True, scope='issuer')]
    links = [link('issuer-link', 'issuer'), link('security-link', 'share-1', scope='security'),
             link('wrong-kind', 'issuer', 'wrong', scope='security')]
    result = with_fixture_evidence('a', 'real', t(2), [p], ds, links)
    assert result.red_flag_pct == D('30.3')
    assert result.factor_pct == {'customer:X': D('30.3')}
    assert result.unallocated_pct == D('69.7')


def test_reject_invalid_or_ambiguous_inputs():
    for value in [float('nan'), 0.1, '-1', '100.1', 'NaN', 'Infinity', True]:
        with pytest.raises(ValueError):
            Position('s', 'i', value)
    with pytest.raises(ValueError, match='duplicate'):
        snapshot(Position('s', 'i', '1'), Position('s', 'i', '2'))
    with pytest.raises(ValueError, match='exceed'):
        snapshot(Position('s', 'i', '60'), Position('t', 'j', '41'))
    with pytest.raises(ValueError, match='timezone'):
        replace(snapshot(), recorded_at=datetime(2026, 1, 1))
    with pytest.raises(ValueError, match='unchecked'):
        diagnostic('x', 's', True, checked=False)
    p = snapshot(Position('s', 'i', '1'))
    with pytest.raises(ValueError, match='conflicting portfolio'):
        with_fixture_evidence('a', 'real', t(2), [p, replace(p, positions=())])
    with pytest.raises(ValueError, match='conflicting observation'):
        with_fixture_evidence('a', 'real', t(2), [p], [diagnostic('x', 's'), diagnostic('x', 's', True)])


def test_exact_precision_and_public_private_event_namespaces():
    small = '0.00000000000000000000000000001'
    p = snapshot(Position('one', 'i', '1'), Position('two', 'i', small))
    links = [link('same', 'i'), link('same', 'i', version=2, active=False, owner_account_id='a')]
    result = with_fixture_evidence('a', 'real', t(2), [p], [], links)
    assert result.factor_pct['customer:X'] == D('1.00000000000000000000000000001')
    assert result.unallocated_pct == D('98.99999999999999999999999999999')


def test_review_watchlist_evidence_and_unresolved_issuer():
    p = snapshot(Position('unresolved', None, '10'), Position('watch', 'I', None))
    result = with_fixture_evidence(
        'a', 'real', t(3), [p],
        [diagnostic('w', 'watch', True, evidence_refs=('flag:1',))],
        [link('l', 'I', evidence_refs=('filing:1', 'filing:2'))],
    )
    assert result.unknown_pct == D(10) and result.red_flag_pct == D(0)
    assert result.factor_pct == {}
    unresolved, watch = result.position_exposures
    assert not unresolved.checked
    assert watch.red and watch.diagnostic_evidence == ('flag:1',)
    assert watch.factor_evidence == {'customer:X': ('filing:1', 'filing:2')}


def test_weight_exponent_and_literal_are_bounded_before_arithmetic():
    for outlier in ('1E-999999999', '1' * 300):
        with pytest.raises(ValueError):
            Position('a', None, outlier)
    assert Position('a', None, '0E-999999999').weight_pct == D(0)


@pytest.mark.parametrize("refs", [(), ("invented-evidence",)])
def test_unresolved_or_missing_refs_cannot_create_a_checked_observation_or_factor(refs):
    p = snapshot(Position('s', 'i', '40'))
    result = calculate_exposure(
        'a', 'real', t(2), [p], [diagnostic('r', 's', True, evidence_refs=refs)],
        [link('f', 'i', evidence_refs=refs)],
    )
    assert (result.red_flag_pct, result.checked_pct, result.unknown_pct) == (0, 0, 40)
    assert result.factor_pct == {}
    assert not result.position_exposures[0].factor_evidence


@pytest.mark.parametrize('record_changes', [
    {'verified': False}, {'research_allowed': False}, {'display_allowed': False},
    {'invalidated_at': t(2)}, {'public_at': t(3)}, {'known_at': t(3)},
    {'owner_account_id': 'other'}, {'mode': 'simulation'}, {'ref_id': 'unrelated'},
])
def test_complete_usable_evidence_required_per_rule_for_red_green_and_factor(record_changes):
    p = snapshot(Position('s', 'i', '40'))
    red = diagnostic('red', 's', True, evidence_refs=('a', 'b'))
    green = diagnostic('checked', 's', evidence_refs=('a', 'b'))
    common = link('link', 'i', evidence_refs=('a', 'b'))
    batch = []
    for item in (red, green, common):
        proof = evidence_for(item)
        a, b = proof.sources
        batch.append(replace(proof, sources=(a, replace(b, **record_changes))))
    result = calculate_exposure('a', 'real', t(2), [p], [red, green], [common], trusted_evaluations=batch)
    assert (result.checked_pct, result.red_flag_pct, result.unknown_pct, result.factor_pct) == (0, 0, 40, {})
    detail = result.position_exposures[0]
    assert detail.evaluations == () and detail.diagnostic_evidence == () and not detail.factor_evidence
    assert detail.evidence_gaps == ('checked', 'link', 'red')


def test_older_different_or_fabricated_conclusion_cannot_borrow_a_valid_proof():
    p = snapshot(Position('s', 'i', '40'))
    green = diagnostic('risk', 's')
    proof = evidence_for(green)
    for other in (replace(green, red_flag=True), replace(green, version=2), replace(green, subject_id='other')):
        result = calculate_exposure('a', 'real', t(2), [p], [other], trusted_evaluations=[proof])
        assert result.checked_pct == 0
    invalid_latest = replace(green, red_flag=True, version=2)
    result = calculate_exposure('a', 'real', t(2), [p], [green, invalid_latest], trusted_evaluations=[proof])
    assert result.unknown_pct == 40


def test_earnings_flag_adapter_preserves_rule_version_and_source_locator():
    from app.research_earnings_diagnostics import DiagnosticFlag

    flag = DiagnosticFlag(flag_id='margin-pressure', group='margin_bridge', severity='red',
                          metric_name='gross_margin_delta', observed_value=D('-4'), unit='pp',
                          threshold_rule='gross margin decline exceeds 3 pp', summary='margin down',
                          investigation_prompt='Inspect segment contribution.', input_ids=['rev-q1', 'rev-q2'])
    fields = dict(scope='issuer', subject_id='i', mode='real', version=2,
                  known_at=t(2), effective_at=t(1), rule_version='thresholds-4')
    sources = {ref: PortfolioEvidence(ref, 'filing-123', 'financials:' + ref, t(1), t(2), 'real',
                                       verified=True, display_allowed=True, research_allowed=True)
               for ref in flag.input_ids}
    batch = diagnostic_from_flag(flag, facts=sources, **fields)
    result = calculate_exposure('a', 'real', t(2), [snapshot(Position('s', 'i', '40'))],
                                [batch.observation], trusted_evaluations=[batch])
    assert result.red_flag_pct == 40
    audit, = result.position_exposures[0].evaluations
    assert (audit.rule_id, audit.rule_version, audit.rule) == ('margin-pressure', 'thresholds-4', flag.threshold_rule)
    assert audit.sources[1].location == 'financials:rev-q2'
    missing = diagnostic_from_flag(flag, facts={'rev-q1': sources['rev-q1']}, **fields)
    failed = calculate_exposure('a', 'real', t(2), [snapshot(Position('s', 'i', '40'))],
                                [missing.observation], trusted_evaluations=[missing])
    assert failed.unknown_pct == 40


def test_rule_and_source_revisions_do_not_count_twice_or_survive_expiry():
    p = snapshot(Position('s', 'i', '40'))
    d = diagnostic('risk', 's', True)
    proof = evidence_for(d)
    expiring = replace(proof, sources=(replace(proof.sources[0], invalidated_at=t(3)),))
    before = calculate_exposure('a', 'real', t(2), [p], [d], trusted_evaluations=[expiring, expiring])
    after = calculate_exposure('a', 'real', t(3), [p], [d], trusted_evaluations=[expiring])
    assert before.red_flag_pct == 40 and len(before.position_exposures[0].evaluations) == 1
    assert after.unknown_pct == 40
    conflict = replace(expiring, rule='Different formula')
    ambiguous = calculate_exposure('a', 'real', t(2), [p], [d], trusted_evaluations=[expiring, conflict])
    assert ambiguous.unknown_pct == 40
    with pytest.raises(ValueError):
        replace(expiring, rule_version=' ')


def test_one_proven_green_cannot_hide_an_unresolved_direct_check():
    p = snapshot(Position('s', 'i', '40'))
    green, unsupported = diagnostic('green', 's'), diagnostic('red', 's', True)
    result = calculate_exposure('a', 'real', t(2), [p], [green, unsupported],
                                trusted_evaluations=[evidence_for(green)])
    assert (result.unknown_pct, result.checked_pct, result.red_flag_pct) == (40, 0, 0)
    row, = result.position_exposures
    assert row.evidence_gaps == ('red',) and row.diagnostic_evidence == ('fact:green',)
