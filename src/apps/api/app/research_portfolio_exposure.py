"""Pure, offline portfolio exposure calculations.

Weights are percentages of net asset value, not security quantities. Observations
are supplied by callers and are not evidence of a financial loss or return.
All timestamps are timezone-aware and represent when data was actually known.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation, localcontext
from typing import Literal, Sequence

Mode = Literal['real', 'simulation']
Scope = Literal['security', 'issuer']
ZERO = Decimal('0')
HUNDRED = Decimal('100')
# Decimal input budget per percentage, including scientific notation.
MAX_FRACTIONAL_PLACES = 100


def _time(value: datetime) -> None:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError('timestamps must be timezone-aware')


def _id(value: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError('identifiers must be nonempty strings')


def _mode(value: str) -> None:
    if value not in ('real', 'simulation'):
        raise ValueError('invalid portfolio mode')


def _weight(value: Decimal | str | int) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, str, int)):
        raise ValueError('weight must be an exact decimal')
    if isinstance(value, str) and len(value) > 256:
        raise ValueError('weight literal too long')
    if isinstance(value, int) and not 0 <= value <= 100:
        raise ValueError('weight must be between 0 and 100 percent')
    try:
        result = Decimal(value)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError('weight must be an exact decimal') from exc
    if not result.is_finite() or not ZERO <= result <= HUNDRED:
        raise ValueError('weight must be between 0 and 100 percent')
    if result.is_zero():
        return ZERO
    if result.as_tuple().exponent < -MAX_FRACTIONAL_PLACES:
        raise ValueError('weight exceeds 100 fractional decimal places')
    return result


@dataclass(frozen=True)
class Position:
    security_id: str
    issuer_id: str | None
    # None denotes a watchlist entry; Decimal('0') is an explicit position.
    weight_pct: Decimal | str | int | None

    def __post_init__(self) -> None:
        _id(self.security_id)
        if self.issuer_id is not None:
            _id(self.issuer_id)
        if self.weight_pct is not None:
            object.__setattr__(self, 'weight_pct', _weight(self.weight_pct))


def _precision(positions: Sequence[Position]) -> int:
    # A bounded count of finite additions with no loss of fractional digits.
    places = max((max(0, -p.weight_pct.as_tuple().exponent) for p in positions
                  if p.weight_pct is not None), default=0)
    return max(28, places + len(str(len(positions))) + 4)


@dataclass(frozen=True)
class PortfolioSnapshot:
    account_id: str
    mode: Mode
    version: int
    recorded_at: datetime
    effective_at: datetime
    positions: tuple[Position, ...]

    def __post_init__(self) -> None:
        _id(self.account_id)
        _mode(self.mode)
        _time(self.recorded_at)
        _time(self.effective_at)
        if isinstance(self.version, bool) or not isinstance(self.version, int) or self.version < 1:
            raise ValueError('version must be a positive integer')
        object.__setattr__(self, 'positions', tuple(self.positions))
        if len({p.security_id for p in self.positions}) != len(self.positions):
            raise ValueError('duplicate security in snapshot')
        with localcontext() as ctx:
            ctx.prec = _precision(self.positions)
            if sum((p.weight_pct for p in self.positions if p.weight_pct is not None), ZERO) > HUNDRED:
                raise ValueError('long-only weights exceed net assets')


@dataclass(frozen=True)
class Diagnostic:
    """A version of a diagnostic for a security or issuer.

    An unchecked/retracted diagnostic must not contain a red flag. Separate
    events may cover the same security and are deduplicated at aggregation.
    """
    event_id: str
    scope: Scope
    subject_id: str
    mode: Mode
    version: int
    known_at: datetime
    effective_at: datetime
    checked: bool
    red_flag: bool
    owner_account_id: str | None = None
    evidence_refs: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _observation(self)
        object.__setattr__(self, 'evidence_refs', tuple(self.evidence_refs))
        for ref in self.evidence_refs:
            _id(ref)
        if not isinstance(self.checked, bool) or not isinstance(self.red_flag, bool):
            raise ValueError('diagnostic flags must be booleans')
        if self.red_flag and not self.checked:
            raise ValueError('unchecked diagnostic cannot be red')


@dataclass(frozen=True)
class FactorLink:
    """Versioned link to an identified factor; inactive versions retract it."""
    event_id: str
    scope: Scope
    subject_id: str
    mode: Mode
    version: int
    known_at: datetime
    effective_at: datetime
    factor_id: str
    active: bool = True
    evidence_refs: tuple[str, ...] = ()
    owner_account_id: str | None = None

    def __post_init__(self) -> None:
        _observation(self)
        _id(self.factor_id)
        object.__setattr__(self, 'evidence_refs', tuple(self.evidence_refs))
        for ref in self.evidence_refs:
            _id(ref)
        if not isinstance(self.active, bool):
            raise ValueError('active must be boolean')


def _observation(item: Diagnostic | FactorLink) -> None:
    _id(item.event_id)
    _id(item.subject_id)
    if item.owner_account_id is not None:
        _id(item.owner_account_id)
    _mode(item.mode)
    if item.scope not in ('issuer', 'security'):
        raise ValueError('invalid subject scope')
    if isinstance(item.version, bool) or not isinstance(item.version, int) or item.version < 1:
        raise ValueError('version must be a positive integer')
    _time(item.known_at)
    _time(item.effective_at)


@dataclass(frozen=True)
class PositionExposure:
    position: Position
    checked: bool
    red: bool
    diagnostic_evidence: tuple[str, ...]
    factor_evidence: dict[str, tuple[str, ...]]


@dataclass(frozen=True)
class Exposure:
    account_id: str
    mode: Mode
    as_of: datetime
    portfolio_version: int
    input_weight_pct: Decimal
    checked_pct: Decimal
    unknown_pct: Decimal
    unallocated_pct: Decimal
    red_flag_pct: Decimal
    factor_pct: dict[str, Decimal]
    positions: tuple[Position, ...]
    position_exposures: tuple[PositionExposure, ...]


def _latest(items: Sequence[Diagnostic] | Sequence[FactorLink], account_id: str, mode: Mode, as_of: datetime):
    """Choose the highest known, effective version per event; reject conflicts."""
    latest = {}
    seen = {}
    for item in items:
        if (item.mode != mode or item.owner_account_id not in (None, account_id)
                or item.known_at > as_of or item.effective_at > as_of):
            continue
        key = (item.owner_account_id, item.event_id, item.version)
        if key in seen and seen[key] != item:
            raise ValueError('conflicting observation version')
        seen[key] = item
        event_key = (item.owner_account_id, item.event_id)
        previous = latest.get(event_key)
        if previous is None or item.version > previous.version:
            latest[event_key] = item
    return tuple(latest.values())


def _matches(item: Diagnostic | FactorLink, position: Position) -> bool:
    return item.subject_id == (position.security_id if item.scope == 'security' else position.issuer_id)


def calculate_exposure(
    account_id: str,
    mode: Mode,
    as_of: datetime,
    snapshots: Sequence[PortfolioSnapshot],
    diagnostics: Sequence[Diagnostic] = (),
    factor_links: Sequence[FactorLink] = (),
) -> Exposure:
    """Replay the latest eligible snapshot and known observations at ``as_of``.

    Each version is a complete snapshot. Caller must supply only observations it
    is authorized to use; private observations and snapshots are account scoped.
    Explicit future effective times and future recording/knowledge are excluded.
    """
    _id(account_id)
    _mode(mode)
    _time(as_of)
    eligible = [s for s in snapshots if s.account_id == account_id and s.mode == mode
                and s.recorded_at <= as_of and s.effective_at <= as_of]
    versions = {}
    for snapshot in eligible:
        previous = versions.get(snapshot.version)
        if previous is not None and previous != snapshot:
            raise ValueError('conflicting portfolio version')
        versions[snapshot.version] = snapshot
    if not versions:
        raise ValueError('no portfolio snapshot known and effective at as_of')
    snapshot = versions[max(versions)]
    diag = _latest(diagnostics, account_id, mode, as_of)
    links = _latest(factor_links, account_id, mode, as_of)
    with localcontext() as ctx:
        ctx.prec = _precision(snapshot.positions)
        total = checked = unknown = red = ZERO
        factors: dict[str, Decimal] = {}
        details = []
        for position in snapshot.positions:
            matched = [d for d in diag if _matches(d, position) and d.checked]
            has_red = any(d.red_flag for d in matched)
            diagnostic_refs = {ref for diagnostic in matched for ref in diagnostic.evidence_refs}
            factor_refs: dict[str, set[str]] = {}
            for link in links:
                if link.active and _matches(link, position):
                    factor_refs.setdefault(link.factor_id, set()).update(link.evidence_refs)
            details.append(PositionExposure(
                position, bool(matched), has_red, tuple(sorted(diagnostic_refs)),
                {factor: tuple(sorted(refs)) for factor, refs in sorted(factor_refs.items())},
            ))
            weight = position.weight_pct
            if weight is None:
                continue
            total += weight
            if matched:
                checked += weight
                if has_red:
                    red += weight
            else:
                unknown += weight
            for factor in factor_refs:
                factors[factor] = factors.get(factor, ZERO) + weight
        return Exposure(account_id, mode, as_of, snapshot.version, total, checked, unknown,
                        HUNDRED - total, red, dict(sorted(factors.items())), snapshot.positions,
                        tuple(details))
