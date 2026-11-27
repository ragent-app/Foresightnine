"""Deterministic peer, call and watch callbacks for already qualified REIT issuers."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from statistics import median


@dataclass(frozen=True, slots=True)
class ReitObservation:
    cik: str
    metric_id: str
    value: Decimal
    unit: str
    start: date
    end: date
    published: datetime
    source_ref: str
    basis: str
    scope: str
    cohort: str = ""
    property_type: str = ""
    # A common definition must be separately verified, especially for issuer-defined AFFO.
    peer_definition: str = ""
    kind: str = "actual"

    def __post_init__(self) -> None:
        if not (self.cik.isascii() and self.cik.isdigit() and len(self.cik) <= 10 and int(self.cik)):
            raise ValueError("CIK must identify an SEC issuer")
        object.__setattr__(self, "cik", self.cik.zfill(10))
        if (self.published.utcoffset() is None or self.end < self.start
                or self.published.astimezone(timezone.utc).date() < self.end):
            raise ValueError("period or public time is invalid")
        if not (self.value.is_finite() and all(s.strip() for s in (
            self.metric_id, self.unit, self.basis, self.scope, self.source_ref,
        ))):
            raise ValueError("a finite observation and its evidenced definition are required")


@dataclass(frozen=True, slots=True)
class ReitPeerResult:
    primary: ReitObservation
    included: tuple[ReitObservation, ...]
    excluded: dict[str, str]
    median: Decimal | None
    primary_minus_median: Decimal | None


def _latest(rows: Sequence[ReitObservation]) -> tuple[ReitObservation | None, str]:
    if not rows:
        return None, "no_comparable_evidence"
    published = max(row.published for row in rows)
    current = [row for row in rows if row.published == published]
    if len({row.value for row in current}) != 1:
        return None, "conflicting_values"
    return min(current, key=lambda row: row.source_ref), ""


def compare_reit_peers(primary: ReitObservation, observations: Sequence[ReitObservation], *,
                       as_of: datetime, minimum_peers: int = 2) -> ReitPeerResult:
    """Exclude the subject from its benchmark; retain exclusions and effective sample."""
    if as_of.utcoffset() is None or primary.published > as_of or minimum_peers < 2:
        raise ValueError("visible primary and at least two peers required")
    if primary.kind != "actual":
        raise ValueError("primary must be a reported actual")
    by_cik: dict[str, list[ReitObservation]] = {}
    for row in observations:
        if row.cik != primary.cik:
            by_cik.setdefault(row.cik, []).append(row)
    included, excluded = [], {}
    for cik, candidates in sorted(by_cik.items()):
        reason = "unpublished"
        visible = [r for r in candidates if r.published <= as_of]
        for key in ("kind", "metric_id", "start", "end", "property_type", "unit", "scope", "basis", "peer_definition"):
            # Choose the latest disclosure for the matching property segment.
            # A revision can change the measurement basis within that segment.
            if visible and key == "unit":
                latest = max(row.published for row in visible)
                visible = [row for row in visible if row.published == latest]
            if not visible:
                break
            wanted = getattr(primary, key)
            known = wanted not in ("", "unknown", "unspecified")
            visible = [r for r in visible if known and getattr(r, key) == wanted]
            reason = f"incompatible_{key}"
        if visible:
            row, reason = _latest(visible)
            if row is not None:
                included.append(row)
                continue
        excluded[cik] = reason
    benchmark = median(r.value for r in included) if len(included) >= minimum_peers else None
    return ReitPeerResult(primary, tuple(included), excluded, benchmark,
                          primary.value - benchmark if benchmark is not None else None)


@dataclass(frozen=True, slots=True)
class ReitCallMatch:
    status: str
    evidence: tuple[str, ...]


def match_reit_call(claim: ReitObservation, ledger: Sequence[ReitObservation], *,
                    as_of: datetime, absolute_tolerance: Decimal = Decimal(0)) -> ReitCallMatch:
    """Match a reported actual only against separately sourced, contemporaneous ledger facts."""
    if (as_of.utcoffset() is None or not absolute_tolerance.is_finite()
            or absolute_tolerance < 0 or claim.published > as_of):
        raise ValueError("invalid as_of or tolerance")
    if (claim.kind != "actual" or claim.scope in {"unknown", "unspecified"}
            or claim.basis in {"unknown", "unspecified"}
            or (claim.metric_id.startswith("same_store_") and (
                not claim.cohort or claim.peer_definition in {"", "unknown", "unspecified"}
            ))):
        return ReitCallMatch("unverified", ())
    keys = ("kind", "cik", "metric_id", "start", "end", "unit", "scope", "basis", "cohort",
            "property_type", "peer_definition")
    eligible = [
        r for r in ledger
        if r.published <= as_of
        and r.source_ref.partition("#")[0] != claim.source_ref.partition("#")[0]
        and all(getattr(r, key) == getattr(claim, key) for key in keys)
    ]
    if not eligible:
        return ReitCallMatch("unverified", ())
    # The caller provides the initial-filing ledger. Later versions cannot verify an older call.
    initial = min(row.published for row in eligible)
    first = [row for row in eligible if row.published == initial]
    row, _ = _latest(first)
    refs = tuple(sorted({row.source_ref for row in first}))
    if row is None:
        return ReitCallMatch("conflicting_sources", refs)
    status = "supported" if abs(row.value - claim.value) <= absolute_tolerance else "contradicted"
    return ReitCallMatch(status, refs)


def reit_peer_watch(result: ReitPeerResult, *, floor_pp: Decimal,
                    last_alerted_spread_pp: Decimal | None = None,
                    hysteresis_pp: Decimal) -> str:
    """Watch percentage-point underperformance within the caller's same-period watch thread."""
    if not floor_pp.is_finite() or not hysteresis_pp.is_finite() or hysteresis_pp <= 0:
        raise ValueError("a finite floor and positive hysteresis are required")
    if last_alerted_spread_pp is not None and not last_alerted_spread_pp.is_finite():
        raise ValueError("previous spread must be finite")
    if (result.primary.metric_id != "same_store_noi_growth_pct" or result.primary.unit != "percent"
            or result.primary_minus_median is None):
        return "insufficient_evidence"
    spread = result.primary_minus_median
    if spread >= floor_pp:
        return "in_range"
    if last_alerted_spread_pp is None or spread <= last_alerted_spread_pp - hysteresis_pp:
        return "alert"
    return "unchanged"
