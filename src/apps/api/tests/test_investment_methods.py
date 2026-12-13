from dataclasses import replace
from decimal import Decimal as D

from app.research_method_validation import Snapshot, baseline, candidate


def test_weak_group_and_missing_cash_cannot_create_preference():
    s = replace(Snapshot(), subject=(('base',D('-10')),('stress',D('-20'))),
                alternative=(('base',D('-30')),('stress',D('-40'))), condition_observable=False)
    assert baseline(s) == 'prefer'
    assert candidate(s)[0] == 'needs_verification'
    assert candidate(replace(Snapshot(), cash_return=None))[0] == 'needs_verification'


def test_common_stress_difference_and_exact_boundary():
    s = replace(Snapshot(), subject=(('base',D('20')),('stress',D('6'))))
    assert candidate(s)[0] == 'conditional'
    assert candidate(replace(s, subject=(('base',D('20')),('stress',D('6.01')))))[0] == 'prefer'


def test_bank_and_peer_admission_are_independent():
    s = replace(Snapshot(), industry='bank', capital_constraint_checked=False)
    assert candidate(s) == ('needs_verification', ['capital_constraint'])
    assert candidate(replace(s, capital_constraint_checked=True, peers_complete=False)) == ('needs_verification', ['complete_alternatives'])


def test_order_of_scenario_entries_has_no_effect():
    s = Snapshot()
    assert candidate(s) == candidate(replace(s, subject=tuple(reversed(s.subject)), alternative=tuple(reversed(s.alternative))))
