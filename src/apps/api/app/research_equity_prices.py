"""Point-in-time US equity close selector shared by vertical and continuous research engines."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from .fin_data.models import is_real_source, normalize_exchange
from .research_clock import (
    EXCHANGES,
    holidays_modelled,
    is_trading_day,
    last_completed_session,
    session_close_at,
    us_equity_instant,
)


def select_equity_close(
    prices: Mapping[str, Any] | Sequence[Mapping[str, Any]] | None,
    as_of: str,
    *,
    allow_simulated: bool = False,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return the selected US-equity quote plus its eligibility for current valuation.

    Future quotes (published after ``as_of`` or closing after ``as_of``) are never exposed.
    When ``allow_simulated=False`` (default), simulated quotes are rejected with
    ``status='simulated_source'``. When ``allow_simulated=True``, explicitly simulated
    quotes carry ``is_simulated=True`` in the returned reference dict so callers never
    conflate controlled price scenarios with real market observations.
    """
    failures: set[str] = set()
    unavailable: dict[str, Any] = {"as_of": as_of}
    candidates = [prices] if isinstance(prices, Mapping) else prices or ()
    cutoff = us_equity_instant(as_of)
    visible: list[tuple[date, Any, tuple[Any, ...], Decimal, dict[str, Any], dict[str, Any]]] = []
    for item in candidates:
        if not isinstance(item, Mapping):
            continue
        is_sim = not is_real_source(item)
        if is_sim and not allow_simulated:
            failures.add("simulated_source")
            continue
        raw_exchange = item.get("exchange")
        exchange = normalize_exchange(raw_exchange) if isinstance(raw_exchange, str) else None
        if exchange not in ("NYSE", "NASDAQ"):
            failures.add("exchange_calendar_unavailable")
            continue
        session = EXCHANGES[exchange]
        local_day = cutoff.date()
        if not holidays_modelled(session, local_day.year):
            failures.add("exchange_calendar_unavailable")
            continue
        expected = last_completed_session(cutoff, session, settle_minutes=0)
        if not holidays_modelled(session, expected.year):
            failures.add("exchange_calendar_unavailable")
            continue
        unavailable["expected_session"] = expected.isoformat()
        try:
            day = date.fromisoformat(item["period_end"])
            published = us_equity_instant(item["published_at"])
            value = Decimal(item["value"]) if isinstance(item["value"], str) else None
        except (KeyError, TypeError, ValueError, InvalidOperation, AttributeError):
            failures.add("invalid_close")
            continue
        if published > cutoff:
            failures.add("publication_unconfirmed")
            continue
        close = session_close_at(day, session) if holidays_modelled(session, day.year) else None
        if (
            day > cutoff.date()
            or published.date() < day
            or (close is not None and (not is_trading_day(day, session) or published < close or close > cutoff))
            or item.get("is_final", True) is not True
            or item.get("unit") != "USD_per_share"
            or item.get("session", "regular") != "regular"
            or value is None
            or not value.is_finite()
            or value <= 0
            or not all(
                isinstance(item.get(k), str) and item[k].strip()
                for k in ("source_ref", "share_class", "share_basis", "split_basis")
            )
        ):
            failures.add("invalid_close")
            continue
        quote = dict(item)
        ref: dict[str, Any] = {
            "status": "current_close",
            "as_of": as_of,
            "exchange": exchange,
            "price_date": day.isoformat(),
            "expected_session": expected.isoformat(),
            "session_close_at": close.astimezone(timezone.utc).isoformat() if close else None,
            "published_at": item["published_at"],
            "source_ref": item["source_ref"],
            "value": item["value"],
            "is_simulated": is_sim,
        }
        if item.get("trading_status") == "halted":
            ref["status"] = "halted_reference"
        elif item.get("reference_type", "close") == "historical":
            ref["status"] = "historical_reference"
        elif (
            item.get("reference_type", "close") != "close"
            or item.get("trading_status", "trading") not in ("trading", "regular")
        ):
            ref["status"] = "unconfirmed_close"
        elif day != expected:
            ref["status"] = "stale_close"
        if (
            any(item.get(k) is not None and not isinstance(item.get(k), (str, int)) for k in ("security_id", "cik"))
            or (item.get("split_epoch") is not None and not isinstance(item.get("split_epoch"), str))
        ):
            failures.add("invalid_close")
            continue
        cik = str(item["cik"]).zfill(10) if item.get("cik") is not None else None
        identity = (exchange, item.get("security_id"), cik, item["share_class"], item["share_basis"])
        visible.append((day, published, identity, value, quote, ref))
    if not visible:
        for reason in ("invalid_close", "publication_unconfirmed", "exchange_calendar_unavailable", "simulated_source"):
            if reason in failures:
                return {}, {**unavailable, "status": reason}
        return {}, {**unavailable, "status": "missing_close"}
    if len({row[2] for row in visible}) != 1:
        return {}, {"status": "mixed_quote_identity", "as_of": as_of}
    latest = max((row[0], row[1]) for row in visible)
    finalists = [row for row in visible if row[:2] == latest]
    if len({(row[3], row[5]["status"], row[4]["split_basis"], row[4].get("split_epoch")) for row in finalists}) != 1:
        return {}, {"status": "conflicting_closes", "as_of": as_of}
    _, _, _, _, quote, ref = min(finalists, key=lambda row: row[4]["source_ref"])
    return quote, ref


def price_disclosure_order(reference: Mapping[str, Any], published_at: str) -> str:
    close = us_equity_instant(reference["session_close_at"])
    publication = us_equity_instant(published_at)
    if len(published_at) == 10 and publication.date() == close.date():
        return "disclosure_order_unknown"
    if close == publication:
        return "close_at_disclosure"
    return "close_before_disclosure" if close < publication else "close_after_disclosure"
