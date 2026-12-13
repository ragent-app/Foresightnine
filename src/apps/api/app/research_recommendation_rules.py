"""Offline recommendation rule experiment; production never enables the gate implicitly."""
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

Tier = Literal['prefer', 'conditional', 'low_appeal', 'needs_verification']


@dataclass(frozen=True)
class TierEvidence:
    independently_validated: bool = False
    assumptions_supported: bool = False
    downside_checked: bool = False
    counterevidence_checked: bool = False
    comparable: bool = False
    condition_observable: bool = False
    relative_advantage_pp: Decimal | None = None
    uncertainty_pp: Decimal | None = None
    minimum_advantage_pp: Decimal | None = None


def classify_tier(evidence: TierEvidence) -> Tier:
    """The caller must explicitly supply a validation gate and experimental margin.

    No relative comparison, threshold, evidence, or validation result is inferred.
    """
    if not all((evidence.independently_validated, evidence.assumptions_supported,
                evidence.downside_checked, evidence.counterevidence_checked, evidence.comparable)):
        return 'needs_verification'
    advantage, uncertainty, margin = evidence.relative_advantage_pp, evidence.uncertainty_pp, evidence.minimum_advantage_pp
    if (advantage is None or uncertainty is None or margin is None or
            not all(value.is_finite() for value in (advantage, uncertainty, margin)) or uncertainty < 0 or margin < 0):
        return 'needs_verification'
    boundary = margin + uncertainty
    if advantage > boundary:
        return 'prefer'
    if advantage < -boundary:
        return 'low_appeal'
    return 'conditional' if evidence.condition_observable else 'needs_verification'
