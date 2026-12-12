"""Observation state is independent of the last successful research version."""
from datetime import date, datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from .research_clock import exchange_session, last_completed_session


class SourceCheck(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    symbol: str
    kind: Literal["price", "disclosure"]
    provider: str
    status: Literal["ok", "missing", "stale", "failed", "blocked", "future"]
    checked_at: str
    price_date: str | None = None
    last_successful_at: str | None = None


def price_state(price_date: str | None, as_of: str, exchange: str, manual: bool) -> str:
    """Use the last completed, settled session, including holidays and early closes."""
    try:
        day = date.fromisoformat(price_date or "")
        cutoff = datetime.fromisoformat(as_of.replace("Z", "+00:00"))
    except ValueError:
        return "missing_close"
    if manual:
        return "current_close" if day == cutoff.date() else "stale_close"
    if cutoff.tzinfo is None:
        cutoff = cutoff.replace(tzinfo=timezone.utc)
    session = exchange_session(exchange) or exchange_session("NYSE")
    expected = last_completed_session(cutoff, session)
    if day > expected:
        return "future_close"
    return "stale_close" if day < expected else "current_close"


def checks(symbol: str, checked_at: str, unavailable: bool, price: Any, *,
           failed: bool = False, blocked: bool = False, needs_price: bool = True) -> list[dict]:
    error = "blocked" if blocked else "failed" if failed else "missing"
    result = [SourceCheck(symbol=symbol, kind="disclosure", provider="SEC", checked_at=checked_at,
                          status=error if unavailable else "ok")]
    if needs_price:
        status = {"stale_close": "stale", "future_close": "future"}.get(
            getattr(price, "status", None), "ok" if price and price.price_usd else error)
        result.append(SourceCheck(symbol=symbol, kind="price", checked_at=checked_at, status=status,
                                  provider=price.provider if price else "market",
                                  price_date=price.price_date if price else None))
    return [row.model_dump(mode="json") for row in result]


def merge_checks(meta: dict[str, Any], observations: list[dict], error: str | None) -> tuple[dict, str | None]:
    rows = {(row["symbol"], row["kind"]): row for row in meta.get("source_checks", [])}
    for row in observations:
        key = (row["symbol"], row["kind"])
        prior = rows.get(key, {})
        if prior.get("checked_at", "") > row["checked_at"]:
            continue
        last_ok = row["checked_at"] if row["status"] == "ok" else prior.get("last_successful_at")
        rows[key] = {**row, "last_successful_at": last_ok}
    labels = {"missing": "缺失", "failed": "失败", "stale": "过期", "blocked": "未授权或预算受限", "future": "晚于截止时间"}
    gaps = [f"{symbol} {'报价' if kind == 'price' else '披露'}{labels[r['status']]}"
            for (symbol, kind), r in rows.items() if r["status"] != "ok"]
    return {**meta, "source_checks": list(rows.values())}, "，".join(gaps) or error
