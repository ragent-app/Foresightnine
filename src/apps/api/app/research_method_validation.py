"""Offline synthetic decision experiment. This is not a production recommendation rule."""
from dataclasses import dataclass
from decimal import Decimal

from app.research_recommendation_rules import TierEvidence, classify_tier


@dataclass(frozen=True)
class Snapshot:
    industry: str = 'corporate'
    industry_verified: bool = True
    method_validated: bool = True
    prediction_supported: bool = True
    multiple_or_second_method_supported: bool = True
    capital_constraint_checked: bool = True
    evidence_checked: bool = True
    counterevidence_checked: bool = True
    comparison_basis_matched: bool = True
    peers_complete: bool = True
    cash_return: Decimal | None = Decimal('2')
    # Scenario keys are common shocks, not independent extremes.
    subject: tuple[tuple[str, Decimal], ...] = (('base', Decimal('20')), ('stress', Decimal('10')))
    alternative: tuple[tuple[str, Decimal], ...] = (('base', Decimal('5')), ('stress', Decimal('0')))
    uncertainty: Decimal | None = Decimal('4')
    minimum_advantage: Decimal | None = Decimal('2')
    downside_acceptable: bool = True
    condition_observable: bool = True
    # Whether the condition, deadline, recalculation and invalidation are all specified.
    condition_complete: bool = True


def baseline(s: Snapshot) -> str:
    subject, other = dict(s.subject), dict(s.alternative)
    delta = subject['base'] - other['base'] if 'base' in subject and 'base' in other else None
    return classify_tier(TierEvidence(s.method_validated, s.prediction_supported,
        s.downside_acceptable, s.counterevidence_checked, s.comparison_basis_matched,
        s.condition_observable, delta, s.uncertainty, s.minimum_advantage))


def candidate(s: Snapshot) -> tuple[str, list[str]]:
    """Conservative pre-registered candidate; flags are assertions, not verified evidence."""
    missing = []
    checks = {'industry': s.industry_verified and s.industry in ('corporate', 'bank'),
              'method': s.method_validated, 'forecast': s.prediction_supported,
              'multiple_or_second_method': s.multiple_or_second_method_supported,
              'capital_constraint': s.industry != 'bank' or s.capital_constraint_checked,
              'evidence': s.evidence_checked, 'counterevidence': s.counterevidence_checked,
              'comparable': s.comparison_basis_matched, 'complete_alternatives': s.peers_complete}
    missing.extend(k for k, ok in checks.items() if not ok)
    subject, alternative = dict(s.subject), dict(s.alternative)
    values = [*subject.values(), *alternative.values(), s.cash_return, s.uncertainty, s.minimum_advantage]
    valid_numbers = all(isinstance(x, Decimal) and x.is_finite() for x in values)
    if (not valid_numbers or s.uncertainty is None or s.minimum_advantage is None
            or s.uncertainty < 0 or s.minimum_advantage < 0):
        missing.append('numeric_inputs')
    if (len(subject) != len(s.subject) or len(alternative) != len(s.alternative)
            or set(subject) != set(alternative) or not {'base', 'stress'} <= set(subject)):
        missing.append('common_scenarios')
    if missing:
        return 'needs_verification', missing
    boundary = s.uncertainty + s.minimum_advantage
    differences = [subject[key] - alternative[key] for key in subject]
    # The stress labels must represent an adverse scenario for both, not reversed pressures.
    if subject['stress'] > subject['base'] or alternative['stress'] > alternative['base']:
        return 'needs_verification', ['stress_direction']
    if subject['base'] > s.cash_return and s.downside_acceptable and min(differences) > boundary:
        return 'prefer', []
    if subject['base'] < s.cash_return and max(differences) < -boundary:
        return 'low_appeal', []
    if s.condition_observable and s.condition_complete:
        return 'conditional', []
    return 'needs_verification', ['actionable_condition']
