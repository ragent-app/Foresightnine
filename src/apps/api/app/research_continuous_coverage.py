"""Observation state is independent of the last successful research version."""
from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .research_clock import exchange_session, last_completed_session


SourceKind = Literal["price", "disclosure", "dividend", "directory", "filing", "insider", "ownership", "scale"]
SourceStatus = Literal["ok", "missing", "stale", "failed", "blocked", "future", "throttled", "disabled"]


class SourceCheck(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    symbol: str
    kind: SourceKind
    provider: str
    status: SourceStatus
    checked_at: str
    price_date: str | None = None
    last_successful_at: str | None = None
    covered_through: str | None = None
    gap_since: str | None = None
    gap_until: str | None = None
    next_retry_at: str | None = None
    consecutive_failures: int = 0
    reason: str | None = None
    pending_accessions: list[str] = Field(default_factory=list)


def instant(value: str) -> datetime:
    timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return timestamp if timestamp.tzinfo else timestamp.replace(tzinfo=timezone.utc)


def record_check(row: SourceCheck, prior: SourceCheck | None, *,
                 interval_minutes: int | None = None, gap_start: str | None = None) -> SourceCheck:
    """Do not advance coverage on a failed, partial or out-of-order attempt."""
    if prior and instant(prior.checked_at) > instant(row.checked_at):
        return prior
    if row.status == "ok":
        return row.model_copy(update={"last_successful_at": row.checked_at, "covered_through": row.checked_at})
    failures = (prior.consecutive_failures if prior else 0) + 1
    retry = None
    if interval_minutes and row.status != "disabled":
        # Back off only this channel. Keep the main company subscription on its usual schedule.
        minutes = min(1440, interval_minutes * 2 ** min(failures, 8))
        retry = (instant(row.checked_at) + timedelta(minutes=minutes)).isoformat()
    return row.model_copy(update={
        "last_successful_at": prior.last_successful_at if prior else None,
        "covered_through": prior.covered_through if prior else None,
        "gap_until": prior.gap_until if prior else None,
        "gap_since": (prior.gap_since or prior.covered_through if prior else None) or gap_start or row.checked_at,
        "consecutive_failures": failures, "next_retry_at": retry,
    })


def price_state(price_date: str | None, as_of: str, exchange: str, manual: bool) -> str:
    """Use the last completed, settled session, including holidays and early closes."""
    try:
        day = date.fromisoformat(price_date or "")
        cutoff = instant(as_of)
    except ValueError:
        return "missing_close"
    if manual:
        return "current_close" if day == cutoff.date() else "stale_close"
    session = exchange_session(exchange) or exchange_session("NYSE")
    expected = last_completed_session(cutoff, session)
    if day > expected:
        return "future_close"
    return "stale_close" if day < expected else "current_close"


def checks(symbol: str, checked_at: str, unavailable: bool, price: Any, *,
           failed: bool = False, blocked: bool = False, needs_price: bool = True,
           bundle: Any = None) -> list[dict]:
    error = "blocked" if blocked else "failed" if failed else "missing"
    result = [SourceCheck(symbol=symbol, kind="disclosure", provider="SEC", checked_at=checked_at,
                          status=error if unavailable else "ok")]
    if needs_price:
        status = {"stale_close": "stale", "future_close": "future"}.get(
            getattr(price, "status", None), "ok" if price and price.price_usd else error)
        result.append(SourceCheck(symbol=symbol, kind="price", checked_at=checked_at, status=status,
                                  provider=price.provider if price else "market",
                                  price_date=price.price_date if price else None))
    if bundle is not None:
        dividend = getattr(bundle, "dividends_per_share_annual_usd", None)
        sources = getattr(bundle, "metric_provenance", None) or {}
        provenance = sources.get("dividends_per_share_annual_usd") or sources.get("dividend_evidence_pending") or {}
        restricted = "declaration_source_blocked" in (getattr(bundle, "open_gaps", None) or [])
        status = "ok" if dividend not in (None, "") else "blocked" if restricted else "missing"
        result.append(SourceCheck(symbol=symbol, kind="dividend", checked_at=checked_at,
                                  provider=provenance.get("source") or ("declared_dividend_evidence" if restricted else "SEC"),
                                  status=error if unavailable else status,
                                  reason="declared_dps_unavailable" if dividend in (None, "") else None))
    return [row.model_dump(mode="json") for row in result]


def merge_checks(meta: dict[str, Any], observations: list[dict], error: str | None) -> tuple[dict, str | None]:
    rows = {(row["symbol"], row["kind"]): SourceCheck.model_validate(row) for row in meta.get("source_checks", [])}
    for raw in observations:
        row = SourceCheck.model_validate(raw)
        key = (row.symbol, row.kind)
        rows[key] = record_check(row, rows.get(key))
    labels = {"missing": "缺失", "failed": "失败", "stale": "过期", "blocked": "未授权或预算受限",
              "future": "晚于截止时间", "throttled": "限流", "disabled": "停用"}
    # A missing dividend blocks total-return comparisons, not the disclosure refresh.
    gaps = [f"{symbol} {'报价' if kind == 'price' else '披露'}{labels[r.status]}"
            for (symbol, kind), r in rows.items() if r.status != "ok" and kind in ("price", "disclosure")]
    return {**meta, "source_checks": [r.model_dump(mode="json") for r in rows.values()]}, "，".join(gaps) or error
