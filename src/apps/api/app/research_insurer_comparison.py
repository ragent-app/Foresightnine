"""Deterministic insurer peer comparisons and sourced call-number checks.

Call inputs are structured observations; the caller is responsible for extracting
and evidencing the stated metric, period, scope and accounting definition. Matching
checks those declarations and the quoted numeric expression; it does not infer a
metric's semantics from free text or prove that the speaker's statement is true.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from decimal import Decimal, InvalidOperation
import re
from statistics import median
from typing import Any, Mapping, Sequence

_UNKNOWN = {'', 'unknown', 'unspecified', 'none', 'n/a'}
_VALID_UNITS = {'USD', 'percent', 'pp', 'bps', 'shares'}


def _utc(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError('timezone-aware datetime required')
    return value.astimezone(timezone.utc)


def _as_of(value: date | str) -> datetime:
    if isinstance(value, datetime):
        raise ValueError('as_of must be a calendar date')
    if isinstance(value, str):
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
            raise ValueError('as_of must be YYYY-MM-DD')
        try:
            value = date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError('invalid as_of date') from exc
    if not isinstance(value, date):
        raise ValueError('as_of must be a calendar date')
    return datetime.combine(value, time.max, tzinfo=timezone.utc)


def _known(value: str) -> bool:
    return isinstance(value, str) and value.strip().lower() not in _UNKNOWN


@dataclass(frozen=True, slots=True)
class InsurerObservation:
    cik: str
    metric_id: str
    value: Decimal
    unit: str
    period_start: date | None
    period_end: date
    published_at: datetime
    source_ref: str
    basis: str
    scope: str
    insurer_type: str
    measure_basis: str
    definition: str
    kind: str = 'actual'
    evidence_text: str = ''

    def __post_init__(self) -> None:
        cik = str(self.cik)
        if not cik.isascii() or not cik.isdigit() or not 0 < int(cik) or len(cik) > 10:
            raise ValueError('invalid SEC issuer identity')
        object.__setattr__(self, 'cik', cik.zfill(10))
        if not isinstance(self.value, Decimal) or not self.value.is_finite():
            raise ValueError('value must be a finite Decimal')
        if isinstance(self.period_end, datetime) or not isinstance(self.period_end, date):
            raise ValueError('invalid end date')
        if self.period_start is not None and (isinstance(self.period_start, datetime) or not isinstance(self.period_start, date) or self.period_start > self.period_end):
            raise ValueError('invalid start date')
        if self.kind == 'actual' and _utc(self.published_at).date() < self.period_end:
            raise ValueError('actual publication precedes period end')
        if not all(_known(x) for x in (self.metric_id, self.source_ref)):
            raise ValueError('metric and source evidence required')
        if self.unit not in _VALID_UNITS:
            raise ValueError('unsupported unit')
        if self.insurer_type not in {'property_casualty', 'life', 'multiline', 'unknown'}:
            raise ValueError('unknown insurer type')
        if self.measure_basis not in {'gross', 'net', 'not_applicable', 'unknown'}:
            raise ValueError('unknown gross/net basis')
        if self.kind not in {'actual', 'forecast'}:
            raise ValueError('invalid observation kind')
        # Prevent percent, percentage point, basis point and money substitutions.
        expected = {'_pct': 'percent', '_pp': 'pp', '_bps': 'bps', '_usd': 'USD'}
        for suffix, unit in expected.items():
            if self.metric_id.endswith(suffix) and self.unit != unit:
                raise ValueError('metric and unit mismatch')


@dataclass(frozen=True, slots=True)
class InsurerPeerResult:
    primary: InsurerObservation
    included: tuple[InsurerObservation, ...]
    excluded: dict[str, str]
    median: Decimal | None
    primary_minus_median: Decimal | None


@dataclass(frozen=True, slots=True)
class InsurerCallMatch:
    status: str
    evidence: tuple[str, ...]
    reason: str


_KEYS = ('metric_id', 'period_start', 'period_end', 'unit', 'basis', 'scope', 'insurer_type', 'measure_basis', 'definition')


def _comparable(row: InsurerObservation) -> bool:
    return (row.kind == 'actual' and row.insurer_type != 'unknown'
            and row.measure_basis != 'unknown'
            and all(_known(getattr(row, k)) for k in ('basis', 'scope', 'definition')))


def compare_insurer_peers(primary: InsurerObservation, observations: Sequence[InsurerObservation], *,
                           as_of: date | str, minimum_peers: int = 2) -> InsurerPeerResult:
    """Compare like-for-like actuals; exclude subject and one conflicted issuer.

    The latest visible version for each peer/metric/period/scope is checked for
    compatibility before inclusion; an older compatible version is not substituted
    after a newer revision changes its definition or accounting basis.
    """
    cutoff = _as_of(as_of)
    if _utc(primary.published_at) > cutoff or not _comparable(primary) or isinstance(minimum_peers, bool) or minimum_peers < 2:
        raise ValueError('visible, fully specified actual and minimum of two peers required')
    groups: dict[str, list[InsurerObservation]] = defaultdict(list)
    for row in observations:
        if row.cik != primary.cik:
            groups[row.cik].append(row)
    included: list[InsurerObservation] = []
    excluded: dict[str, str] = {}
    for cik, rows in sorted(groups.items()):
        candidates = [x for x in rows if _utc(x.published_at) <= cutoff and x.kind == 'actual'
                      and x.metric_id == primary.metric_id and x.period_start == primary.period_start
                      and x.period_end == primary.period_end and x.scope == primary.scope]
        if not candidates:
            excluded[cik] = 'no_visible_matching_metric_period_and_scope'
            continue
        latest = max(_utc(x.published_at) for x in candidates)
        candidates = [x for x in candidates if _utc(x.published_at) == latest]
        signatures = {(x.value, *(getattr(x, k) for k in _KEYS)) for x in candidates}
        if len(signatures) != 1:
            excluded[cik] = 'conflicting_latest_observations'
            continue
        row = candidates[0]
        mismatch = next((k for k in _KEYS if getattr(row, k) != getattr(primary, k)), None)
        if mismatch or not _comparable(row):
            excluded[cik] = f'incompatible_{mismatch}' if mismatch else 'incomplete_definition'
            continue
        included.append(min(candidates, key=lambda x: x.source_ref))
    benchmark = median(x.value for x in included) if len(included) >= minimum_peers else None
    return InsurerPeerResult(primary, tuple(included), excluded, benchmark,
                             primary.value - benchmark if benchmark is not None else None)


# A short number phrase must carry the unit explicitly. We deliberately do not
# accept narrative containing several numbers, leaving interpretation to the caller.
_NUMBER = re.compile(r'(?<![\w.])(?P<currency>\$)?(?P<sign>-)?(?P<number>\d[\d,]*(?:\.\d+)?)\s*(?P<scale>million|billion|thousand)?\s*(?P<unit>%|percent|percentage points?|pp|basis points?|bps|shares)?(?!\w|\.\d)', re.I)
_ACTUAL = re.compile(r'\b(?:was|were|reported|earned|incurred|recorded|achieved|totaled|reached)\b', re.I)
_FORWARD = re.compile(r'\b(?:forecast|expect(?:ed|s|ing)?|guidance|project(?:ed|s|ion)?|anticipat(?:e|es|ed)|will|would|may|could|target(?:s|ed)?|estimate(?:s|d)?)\b', re.I)


_NONEXACT = re.compile(
    r"\b(?:not|never|no longer|at least|at most|over|under|above|below|more than|less than|"
    r"approximately|about|around|nearly|roughly|up to|between)\b|n['’]t\b|[<>≤≥~≈]", re.I,
)


def _quote_matches(claim: InsurerObservation) -> bool:
    text = claim.evidence_text
    if not _ACTUAL.search(text) or _FORWARD.search(text) or _NONEXACT.search(text):
        return False
    if re.search(r"\(\s*[$\d]|[−–]\s*[$\d]|-\s*\$", text):
        # Parenthesized amounts and unsupported signs must not reverse a claim.
        return False
    matches = list(_NUMBER.finditer(claim.evidence_text))
    if len(matches) != 1:
        return False
    match = matches[0]
    part = match.groupdict()
    try:
        amount = Decimal(part['number'].replace(',', ''))
    except InvalidOperation:
        return False
    if part['sign']:
        amount = -amount
    scale = (part['scale'] or '').lower()
    amount *= {'': Decimal(1), 'thousand': Decimal(1000), 'million': Decimal(1000000), 'billion': Decimal(1000000000)}[scale]
    word = (part['unit'] or '').lower()
    unit = ('USD' if part['currency'] and not word else
            'percent' if word in ('%', 'percent') and not part['currency'] else
            'pp' if word in ('pp', 'percentage point', 'percentage points') and not part['currency'] else
            'bps' if word in ('bps', 'basis point', 'basis points') and not part['currency'] else
            'shares' if word == 'shares' and not part['currency'] else None)
    return unit == claim.unit and amount == claim.value


def match_insurer_call(claim: InsurerObservation, ledger: Sequence[InsurerObservation], *, as_of: date | str) -> InsurerCallMatch:
    """Check a quoted actual against the initial independently sourced observation.

    The initial source must already have been public at the call. A later filing
    or a later revision cannot establish what was publicly known at that time.
    Exact values and units are required; no rounding tolerance is inferred.
    """
    cutoff = _as_of(as_of)
    if _utc(claim.published_at) > cutoff:
        raise ValueError('call not public by as_of')
    if not _comparable(claim) or not _quote_matches(claim):
        return InsurerCallMatch('unverified', (), 'claim_not_observed_specific_and_quoted')
    possible = [x for x in ledger if x.cik == claim.cik and x.metric_id == claim.metric_id
                and x.period_start == claim.period_start and x.period_end == claim.period_end
                and x.scope == claim.scope and x.kind == 'actual'
                and _utc(x.published_at) <= _utc(claim.published_at)
                and _utc(x.published_at) <= cutoff]
    if not possible:
        return InsurerCallMatch('unverified', (), 'no_independent_prior_public_fact')
    first_time = min(_utc(x.published_at) for x in possible)
    first = [x for x in possible if _utc(x.published_at) == first_time]
    if any(x.source_ref.partition('#')[0] == claim.source_ref.partition('#')[0] for x in first):
        return InsurerCallMatch('unverified', (), 'first_report_not_independent')
    evidence = tuple(sorted({x.source_ref for x in first}))
    signatures = {(x.value, *(getattr(x, key) for key in _KEYS)) for x in first}
    if len(signatures) != 1:
        return InsurerCallMatch('conflicting_sources', evidence, 'conflicting_first_reports')
    row = first[0]
    mismatch = next((k for k in _KEYS if getattr(row, k) != getattr(claim, k)), None)
    if mismatch or not _comparable(row):
        return InsurerCallMatch('unverified', evidence, f'incompatible_{mismatch}' if mismatch else 'incomplete_definition')
    return InsurerCallMatch('supported' if row.value == claim.value else 'contradicted', evidence, 'exact_comparison')


def observation_from_sec_fact(metric_id: str, fact: Mapping[str, Any], *, insurer_type: str,
                              basis: str, scope: str, measure_basis: str, definition: str) -> InsurerObservation:
    """Adapt an extracted SEC fact using acceptance time or the filing day cutoff.

    Scope and definition must be supplied by the caller from verified classification
    and fact semantics. The adapter never promotes a dimensional fact to group scope.
    """
    dimensions = fact.get('dimensions') or []
    if dimensions:
        if len(dimensions) != 1 or dimensions[0].get('kind') != 'explicitmember':
            raise ValueError('one explicit segment dimension required')
        expected_scope = f'{dimensions[0].get("axis")}={dimensions[0].get("member")}'
        if scope != expected_scope:
            raise ValueError('scope does not match disclosed segment')
    elif scope != 'consolidated':
        raise ValueError('consolidated fact requires consolidated scope')
    if not all(fact.get(key) for key in ('source_url', 'accession', 'context_ref', 'filed_at', 'period_end', 'entity', 'unit')):
        raise ValueError('incomplete source fact')
    unit = {'iso4217:usd': 'USD', 'xbrli:shares': 'shares'}.get(str(fact['unit']).lower())
    if not unit:
        raise ValueError('unsupported fact unit')
    try:
        filed = date.fromisoformat(str(fact['filed_at']))
        end = date.fromisoformat(str(fact['period_end']))
        start = date.fromisoformat(str(fact['period_start'])) if fact.get('period_start') else None
        value = Decimal(str(fact['value']))
    except (ValueError, TypeError, KeyError, InvalidOperation) as exc:
        raise ValueError('invalid source fact') from exc
    published = datetime.combine(filed, time.max, tzinfo=timezone.utc)
    if fact.get('accepted_at'):
        try:
            accepted = datetime.fromisoformat(str(fact['accepted_at']).replace('Z', '+00:00'))
            published = _utc(accepted)
        except ValueError as exc:
            raise ValueError('invalid SEC acceptance timestamp') from exc
    source = f'{fact["source_url"]}#{fact["accession"]}/{fact["context_ref"]}/{fact.get("concept", "unknown")}'
    return InsurerObservation(str(fact['entity']), metric_id, value, unit, start, end,
                              published, source,
                              basis, scope, insurer_type, measure_basis, definition)
