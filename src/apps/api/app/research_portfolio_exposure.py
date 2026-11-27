"""Pure, offline portfolio exposure calculations.

Weights are percentages of net asset value, not security quantities. Observations
are supplied by callers and are not evidence of a financial loss or return.
All timestamps are timezone-aware and represent when data was actually known.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation, localcontext
from typing import TYPE_CHECKING, Literal, Mapping, Sequence
from urllib.parse import urlsplit
import re

from .fin_data.adapters.sec_edgar import cik10
from .fin_data.models import EntityRef, normalize_exchange

if TYPE_CHECKING:
    from .research_earnings_diagnostics import EarningsQualityDiagnosticsResult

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
class PortfolioEvidence:
    """A located fact, loaded by a trusted source repository for this replay.

    ref_id can be a financial fact ID or a quote ID. source_id and location
    identify the underlying material in that repository. known_at is the time
    it became available to the service; public_at is the source disclosure.
    A private source must supply its owner. Permissions default to denied.
    """
    ref_id: str
    source_id: str
    location: str
    public_at: datetime
    known_at: datetime
    mode: Mode
    owner_account_id: str | None = None
    research_allowed: bool = False
    display_allowed: bool = False
    verified: bool = False
    invalidated_at: datetime | None = None
    # Owner of the financial fact, distinct from the account owning its access.
    # Verified source repositories use cik:########## or EXCHANGE:SYMBOL.
    subject_entity_id: str | None = None

    def __post_init__(self) -> None:
        for value in (self.ref_id, self.source_id, self.location):
            _id(value)
        _time(self.public_at)
        _time(self.known_at)
        _mode(self.mode)
        if self.owner_account_id is not None:
            _id(self.owner_account_id)
        if self.invalidated_at is not None:
            _time(self.invalidated_at)

    def in_replay_scope(self, account_id: str, mode: Mode, as_of: datetime) -> bool:
        return (self.owner_account_id in (None, account_id) and self.mode == mode
                and self.public_at <= as_of and self.known_at <= as_of)

    def usable(self, account_id: str, mode: Mode, as_of: datetime) -> bool:
        return (self.in_replay_scope(account_id, mode, as_of) and self.verified is True
                and self.research_allowed is True and self.display_allowed is True
                and (self.invalidated_at is None or as_of < self.invalidated_at))


@dataclass(frozen=True)
class RuleEvaluation:
    """Trusted evaluator output. Never deserialize this batch from portfolio requests.

    Binding the exact observation includes its owner, conclusion, subject,
    version and input refs. A valid citation for a different flag cannot certify
    an arbitrary caller-supplied red flag. The batch loader supplies source
    permissions and invalidations effective for the requested historical view.
    """
    observation: Diagnostic | FactorLink
    rule_id: str
    rule_version: str
    rule: str
    sources: tuple[PortfolioEvidence, ...]

    def __post_init__(self) -> None:
        for value in (self.rule_id, self.rule_version, self.rule):
            _id(value)
        object.__setattr__(self, 'sources', tuple(self.sources))


def _earnings_subject(entity_id: str | None) -> tuple[Scope, str] | None:
    """Issuer vs listed-security identity from the authoritative result's entity ID."""
    if not isinstance(entity_id, str):
        return None
    prefix, _, value = entity_id.partition(':')
    if prefix.lower() == 'cik':
        if not re.fullmatch(r'[0-9]{1,10}', value) or int(value) == 0:
            return None
        return 'issuer', cik10(value)
    exchange = normalize_exchange(prefix)
    if exchange and re.fullmatch(r'[^:\s]+', value):
        return 'security', f'{exchange}:{value}'
    return None


def _fact_belongs_to(
    fact: PortfolioEvidence, subject: tuple[Scope, str], issuer: tuple[Scope, str] | None,
) -> bool:
    declared = _earnings_subject(fact.subject_entity_id)
    owners = {subject, issuer} - {None}
    if fact.subject_entity_id is not None and declared not in owners:
        return False
    # A filing's canonical URL attests the submitting issuer independently of
    # the label on the input fact. A listing requires an as-of directory match.
    try:
        url = urlsplit(fact.source_id)
        port = url.port
    except ValueError:
        return False
    if url.hostname == 'www.sec.gov' and url.path.startswith('/Archives/edgar/data/'):
        if url.scheme != 'https' or url.username or url.password or port not in (None, 443):
            return False
        cik = url.path.split('/')[4]
        return issuer is not None and _earnings_subject('cik:' + cik) == issuer
    return declared in owners


def diagnostic_from_flag(
    result: EarningsQualityDiagnosticsResult, flag_id: str, *, mode: Mode, version: int,
    known_at: datetime, effective_at: datetime, rule_version: str,
    facts: Mapping[str, PortfolioEvidence], owner_account_id: str | None = None,
    resolved_listing: EntityRef | None = None,
) -> RuleEvaluation:
    """Resolve a rule and its subject from a trusted earnings result and its input facts.

    The caller loads the result and fact records from the research repository.
    Missing, cross-issuer or wrong-scope facts leave the proof incomplete.
    A ticker without a resolved issuer or listing is insufficient for projection.
    """
    subject = _earnings_subject(result.entity_id)
    if subject is None:
        raise ValueError('unresolved_earnings_subject')
    # The repository supplies the independently resolved listing as of known_at.
    # A listing result remains listing-scoped even if the company has multiple classes.
    issuer = subject if subject[0] == 'issuer' else None
    if resolved_listing is not None:
        if (_earnings_subject(resolved_listing.entity_id) != subject or subject[0] != 'security'
                or (resolved_listing.listing_date and resolved_listing.listing_date > known_at.date())):
            raise ValueError('earnings_listing_mismatch')
        issuer = _earnings_subject('cik:' + resolved_listing.identifiers.get('cik', ''))
    matched = [flag for flag in result.flags if flag.flag_id == flag_id]
    if len(matched) != 1:
        raise ValueError('unresolved_earnings_flag')
    flag = matched[0]
    refs = tuple(dict.fromkeys(flag.input_ids))
    scope, subject_id = subject
    observation = Diagnostic(
        event_id=flag.flag_id, scope=scope, subject_id=subject_id, mode=mode, version=version,
        known_at=known_at, effective_at=effective_at, checked=True, red_flag=flag.severity == 'red',
        owner_account_id=owner_account_id, evidence_refs=refs,
    )
    return RuleEvaluation(
        observation, flag.flag_id, rule_version, flag.threshold_rule,
        tuple(facts[ref] for ref in refs if ref in facts and facts[ref].ref_id == ref
              and _fact_belongs_to(facts[ref], subject, issuer)),
    )


def _resolve_evaluations(
    trusted_batch: Sequence[RuleEvaluation], account_id: str, mode: Mode, as_of: datetime,
) -> dict[Diagnostic | FactorLink, RuleEvaluation]:
    resolved = {}
    seen = {}
    ambiguous = set()
    for evaluation in trusted_batch:
        item = evaluation.observation
        if (item.owner_account_id not in (None, account_id) or item.mode != mode
                or item.known_at > as_of or item.effective_at > as_of):
            continue
        if not all(s.in_replay_scope(account_id, mode, as_of) for s in evaluation.sources):
            continue
        # A known revocation or invalidation must still conflict with an old usable copy.
        if item in seen and seen[item] != evaluation:
            ambiguous.add(item)
        seen[item] = evaluation
        required = set(item.evidence_refs)
        if not required or required != {s.ref_id for s in evaluation.sources}:
            continue
        if len(evaluation.sources) != len(required):
            continue
        if all(s.usable(account_id, mode, as_of) for s in evaluation.sources):
            resolved[item] = evaluation
    for item in ambiguous:
        resolved.pop(item, None)
    return resolved


@dataclass(frozen=True)
class PositionExposure:
    position: Position
    checked: bool
    red: bool
    diagnostic_evidence: tuple[str, ...]
    factor_evidence: dict[str, tuple[str, ...]]
    evaluations: tuple[RuleEvaluation, ...]
    evidence_gaps: tuple[str, ...]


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
        key = (item.owner_account_id, item.scope, item.subject_id, item.event_id, item.version)
        if key in seen and seen[key] != item:
            raise ValueError('conflicting observation version')
        seen[key] = item
        event_key = (item.owner_account_id, item.scope, item.subject_id, item.event_id)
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
    *, trusted_evaluations: Sequence[RuleEvaluation] = (),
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
    evaluations = _resolve_evaluations(trusted_evaluations, account_id, mode, as_of)
    with localcontext() as ctx:
        ctx.prec = _precision(snapshot.positions)
        total = checked = unknown = red = ZERO
        factors: dict[str, Decimal] = {}
        details = []
        for position in snapshot.positions:
            candidates = [d for d in diag if _matches(d, position) and d.checked]
            candidate_links = [link for link in links if link.active and _matches(link, position)]
            matched = [d for d in candidates if d in evaluations]
            relevant = [*candidates, *candidate_links]
            has_red = any(d.red_flag for d in matched)
            # One proven red determines the status. A non-red verdict also
            # requires resolution of every applicable direct check in this batch.
            checked_direct = has_red or (bool(matched) and len(matched) == len(candidates))
            diagnostic_refs = {ref for diagnostic in matched for ref in diagnostic.evidence_refs}
            factor_refs: dict[str, set[str]] = {}
            for link in candidate_links:
                if link in evaluations:
                    factor_refs.setdefault(link.factor_id, set()).update(link.evidence_refs)
            details.append(PositionExposure(
                position, checked_direct, has_red, tuple(sorted(diagnostic_refs)),
                {factor: tuple(sorted(refs)) for factor, refs in sorted(factor_refs.items())},
                tuple(evaluations[item] for item in relevant if item in evaluations),
                tuple(sorted({item.event_id for item in relevant if item not in evaluations})),
            ))
            weight = position.weight_pct
            if weight is None:
                continue
            total += weight
            if checked_direct:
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
