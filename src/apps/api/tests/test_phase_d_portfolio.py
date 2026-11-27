from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal as D

import pytest

from app.research_portfolio_exposure import (
    Diagnostic, FactorLink, PortfolioSnapshot, Position, calculate_exposure,
)


def t(day):
    return datetime(2026, 1, day, tzinfo=timezone.utc)


def snapshot(*positions, account='a', mode='real', version=1, recorded=1, effective=1):
    return PortfolioSnapshot(account, mode, version, t(recorded), t(effective), positions)


def diagnostic(event, subject, red=False, **kwargs):
    return Diagnostic(event, kwargs.pop('scope', 'security'), subject,
                      kwargs.pop('mode', 'real'), kwargs.pop('version', 1),
                      t(kwargs.pop('known', 1)), t(kwargs.pop('effective', 1)),
                      kwargs.pop('checked', True), red, **kwargs)


def link(event, subject, factor='customer:X', **kwargs):
    return FactorLink(event, kwargs.pop('scope', 'issuer'), subject,
                      kwargs.pop('mode', 'real'), kwargs.pop('version', 1),
                      t(kwargs.pop('known', 1)), t(kwargs.pop('effective', 1)),
                      factor, **kwargs)


def test_sample_coverage_and_deduplication():
    portfolio = snapshot(Position('A', 'issuer-a', '30'), Position('B', 'issuer-b', '15'),
                         Position('C', 'issuer-c', '20'), Position('D', 'issuer-d', None),
                         Position('E', 'issuer-e', '0'))
    ds = [diagnostic('a1', 'A', True), diagnostic('a2', 'A', True), diagnostic('b', 'B')]
    links = [link('a1', 'issuer-a'), link('a2', 'issuer-a'), link('b', 'issuer-b'),
             link('a3', 'issuer-a', 'customer:Y'), link('d', 'issuer-d')]
    result = calculate_exposure('a', 'real', t(2), [portfolio], ds, links)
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
    at2 = calculate_exposure('a', 'real', t(2), [old, new, future, other, simulated], diag, links)
    assert (at2.portfolio_version, at2.red_flag_pct, at2.factor_pct) == (1, D('10'), {'customer:X': D('10')})
    at4 = calculate_exposure('a', 'real', t(4), [old, new, future, other, simulated], diag, links)
    assert (at4.portfolio_version, at4.unknown_pct, at4.red_flag_pct, at4.factor_pct) == (2, D('25'), D('0'), {})
    sim = calculate_exposure('a', 'simulation', t(4), [simulated], diag, links)
    assert sim.factor_pct == {'simulated': D('70')}
    assert sim.unknown_pct == D('70')
    with pytest.raises(ValueError, match='no portfolio'):
        calculate_exposure('c', 'real', t(4), [old])


def test_issuer_and_security_are_distinct_and_same_issuer_securities_count_individually():
    p = snapshot(Position('share-1', 'issuer', '10.1'), Position('share-2', 'issuer', '20.2'))
    ds = [diagnostic('issuer-risk', 'issuer', True, scope='issuer')]
    links = [link('issuer-link', 'issuer'), link('security-link', 'share-1', scope='security'),
             link('wrong-kind', 'issuer', 'wrong', scope='security')]
    result = calculate_exposure('a', 'real', t(2), [p], ds, links)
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
        calculate_exposure('a', 'real', t(2), [p, replace(p, positions=())])
    with pytest.raises(ValueError, match='conflicting observation'):
        calculate_exposure('a', 'real', t(2), [p], [diagnostic('x', 's'), diagnostic('x', 's', True)])


def test_exact_precision_and_public_private_event_namespaces():
    small = '0.00000000000000000000000000001'
    p = snapshot(Position('one', 'i', '1'), Position('two', 'i', small))
    links = [link('same', 'i'), link('same', 'i', version=2, active=False, owner_account_id='a')]
    result = calculate_exposure('a', 'real', t(2), [p], [], links)
    assert result.factor_pct['customer:X'] == D('1.00000000000000000000000000001')
    assert result.unallocated_pct == D('98.99999999999999999999999999999')


def test_review_watchlist_evidence_and_unresolved_issuer():
    p = snapshot(Position('unresolved', None, '10'), Position('watch', 'I', None))
    result = calculate_exposure(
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
