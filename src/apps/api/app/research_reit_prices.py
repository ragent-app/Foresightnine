"""Select an observable US-equity closing quote from supplied price records."""

from collections.abc import Mapping, Sequence
from typing import Any

from .research_equity_prices import price_disclosure_order, select_equity_close


def select_reit_close(
    prices: Mapping[str, Any] | Sequence[Mapping[str, Any]] | None,
    as_of: str,
) -> tuple[dict, dict]:
    """Return the selected quote plus its eligibility for current valuation.

    A history represents one security. Its share units may change after a split. Revisions are
    ordered by publication time. A visible stale/halted/historical quote is
    returned for inspection only. Future prices are never exposed.
    """
    quote, ref = select_equity_close(prices, as_of, allow_simulated=False)
    ref.pop("is_simulated", None)
    return quote, ref


__all__ = ["select_reit_close", "price_disclosure_order"]
