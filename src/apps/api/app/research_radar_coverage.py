"""Plan SEC work per enabled capability and retain evidence of incomplete scans."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING

from .fin_data.adapters.sec_events.scale_anchor import missing_scale_metrics, required_scale_metrics
from .research_continuous_coverage import SourceCheck, SourceKind, SourceStatus, instant, record_check
from .research_signals import SecEventScanResult

if TYPE_CHECKING:
    from .research_radar_scheduler import FilingWatchSubscription


# Match the subscription model's maximum lookback. This is the active event
# window, independent of any historical context the parser loads for baselines.
MAX_BACKFILL_DAYS = 365


def _resume_from(row: SourceCheck) -> str | None:
    if row.kind == "scale" or row.status == "disabled":
        return None  # Scale is point-in-time, not a stream of missed events.
    # After a capped backfill the older gap stays visible. Continue checking
    # the recent tail without requesting another full year on every sweep.
    return row.last_successful_at if row.gap_until else row.gap_since or row.covered_through


def enabled_sources(sub: FilingWatchSubscription) -> set[str]:
    active = {"directory"}
    if "v1_events" in sub.watched_channels:
        active.update(("filing", "insider", "ownership", "scale"))
    if "earnings_delta" in sub.watched_channels:
        active.add("filing")
    return active


def due(prior: SourceCheck | None, now: datetime) -> bool:
    return not prior or not prior.next_retry_at or instant(prior.next_retry_at) <= now


def scan_options(sub: FilingWatchSubscription, now: datetime, as_of: date | None) -> dict:
    enabled = enabled_sources(sub)
    checks = {row.kind: row for row in sub.source_checks}
    ready = {kind for kind in enabled if due(checks.get(kind), now)}
    categories = []
    if "filing" in ready:
        # Both 8-K and 6-K can be routed to the earnings engine.
        categories.extend(("material_8k", "foreign_6k"))
    if "insider" in ready:
        categories.append("insider_trade")
    if "ownership" in ready:
        categories.append("ownership_13dg")

    # An outage can outlive the normal lookback. Re-read the unverified interval,
    # keeping channel-specific seen sets to suppress previously delivered events.
    lookback = sub.lookback_days
    pending = set()
    for row in sub.source_checks:
        if row.kind in ready:
            resume = _resume_from(row)
            if resume:
                lookback = max(lookback, ((as_of or now.date()) - instant(resume).date()).days)
            pending.update(row.pending_accessions)
    lookback = min(lookback, MAX_BACKFILL_DAYS)
    scale = checks.get("scale")
    return dict(lookback_days=lookback, categories=categories,
                enable_13dg_efts_backfill="ownership" in ready,
                include_scale_anchor="scale" in ready,
                anchor_on_demand=not (scale and scale.gap_since),
                retry_accessions=sorted(pending))


def _kind(form: str) -> SourceKind:
    if form.upper() in ("4", "4/A"):
        return "insider"
    if "13D" in form.upper() or "13G" in form.upper():
        return "ownership"
    return "filing"


def _status(reason: str) -> SourceStatus:
    reason = reason.lower()
    if any(k in reason for k in ("rate_limit", "429", "throttl")):
        return "throttled"
    if any(k in reason for k in ("forbidden", "denied", "policy", "unconfigured", "blocked")):
        return "blocked"
    if any(k in reason for k in ("not_found", "missing", "overflow", "incomplete", "cap_reached")):
        return "missing"
    return "failed"


def _scale_reason(cause: str, needed: set[str]) -> str:
    # The event can be marked seen independently of this source. Retain the
    # unresolved metric names on its check so an empty retry still checks them.
    return cause + ("|needs=" + ",".join(sorted(needed)) if needed else "")


def scan_checks(sub: FilingWatchSubscription, now: datetime, result: SecEventScanResult | None,
                *, error: str | None = None) -> list[SourceCheck]:
    """Missing historic XML affects its own capability, never the filings directory."""
    prior = {r.kind: r for r in sub.source_checks}
    rows = dict(prior)
    active = enabled_sources(sub)
    enabled = {kind for kind in active if due(prior.get(kind), now)}
    if "directory" not in enabled:
        return list(rows.values())
    failures: dict[str, list[str]] = {}
    pending: dict[str, set[str]] = {}
    needed: set[str] = set()
    if error:
        failures["directory"] = [error]
    if result:
        for gap in result.open_gaps:
            if gap.startswith("submissions_"):
                failures.setdefault("directory", []).append(gap)
            elif gap.startswith("efts_"):
                failures.setdefault("ownership", []).append(gap)
            elif gap.startswith(("overflow_deferred:", "unfetched_after_")):
                parts = gap.split(":")
                if len(parts) >= 3:
                    kind = _kind(parts[2])
                    failures.setdefault(kind, []).append(parts[0])
                    pending.setdefault(kind, set()).add(parts[1])
        for fail in result.failed_accessions:
            kind = _kind(fail.form)
            failures.setdefault(kind, []).append(fail.error_reason)
            pending.setdefault(kind, set()).add(fail.accession)
        if "scale" in active:
            needed = required_scale_metrics(result.target_candidates)
            scale = prior.get("scale")
            if scale and scale.gap_since and scale.reason:
                cause, _, previous = scale.reason.partition("|needs=")
                if previous:
                    needed.update(previous.split(","))
                if "scale" not in enabled:
                    rows["scale"] = scale.model_copy(update={"reason": _scale_reason(cause, needed)})
        if result.scale_anchor:
            for gap in result.scale_anchor.scale_anchor_gaps:
                if gap.startswith("xbrl_fetch_failed:") or (
                    not needed and not result.target_candidates and gap == "missing_us_gaap_and_ifrs_scale_facts"
                ):
                    failures.setdefault("scale", []).append(gap)
            needed = missing_scale_metrics(result.scale_anchor, needed)
        # A provider-wide abort can skip the anchor after some events were
        # already parsed. Keep those events' needs even with no anchor response.
        if needed and "directory" not in failures:
            failures.setdefault("scale", []).append("missing_scale_metrics")
    directory_failed = "directory" in failures
    for kind in ("directory", "filing", "insider", "ownership", "scale"):
        old = prior.get(kind)
        if kind not in active:
            if old:
                rows[kind] = old.model_copy(update={"status": "disabled", "next_retry_at": None})
            else:
                rows[kind] = SourceCheck(symbol=sub.symbol or sub.cik, provider="SEC",
                                         kind=kind, checked_at=now.isoformat(), status="disabled")
            continue
        if kind not in enabled or (directory_failed and kind not in failures):
            # A failed directory read cannot attest to dependent streams.
            continue
        if kind == "scale" and not needed and (result is None or result.scale_anchor is None):
            continue  # No event needed a scale estimate. No attempt to report.
        missing = pending.get(kind, set())
        if old and result:
            missing.update(set(old.pending_accessions) - result.processed_accessions.keys())
        reasons = failures.get(kind, [])
        if missing and not reasons:
            reasons = ["incomplete_backfill"]
        # Prefer an actionable failure if several tags or documents failed at once.
        reason = next((r for r in reasons if _status(r) in ("throttled", "blocked")), None)
        reason = reason or next(iter(reasons), None)
        if kind == "scale" and reason:
            reason = _scale_reason(reason, needed)
        row = SourceCheck(symbol=sub.symbol or sub.cik, kind=kind, provider="SEC",
                          status=_status(reason) if reason else "ok",
                          checked_at=now.isoformat(), reason=reason, pending_accessions=sorted(missing))
        start = (now - timedelta(days=sub.lookback_days)).isoformat()
        checked = record_check(row, old, interval_minutes=sub.check_interval_minutes, gap_start=start)
        if old and result and checked.status == "ok" and checked.checked_at == row.checked_at:
            resume = _resume_from(old)
            first_day = (result.as_of or now.date()) - timedelta(days=min(result.lookback_days, MAX_BACKFILL_DAYS))
            gap_end = old.gap_until
            if resume and instant(resume).date() < first_day:
                gap_end = datetime.combine(first_day, datetime.min.time(), tzinfo=now.tzinfo).isoformat()
            if gap_end:
                # The recent slice succeeded. Its first day is the exclusive end
                # of the older gap, which only separate historical evidence can close.
                checked = checked.model_copy(update={
                    "status": "missing", "reason": "history_window_incomplete",
                    "covered_through": old.covered_through, "gap_since": old.gap_since or resume,
                    "gap_until": gap_end,
                })
        rows[kind] = checked
    return list(rows.values())


def source_alert(rows: list[SourceCheck]) -> tuple[str, str | None]:
    failures = [row for row in rows if row.status not in ("ok", "disabled")]
    if not failures:
        return "healthy", None
    health = "error" if any(r.kind == "directory" and r.reason != "history_window_incomplete"
                            for r in failures) else "degraded"
    message = ", ".join(f"{row.kind}:{row.status}" for row in failures)
    return health, message
