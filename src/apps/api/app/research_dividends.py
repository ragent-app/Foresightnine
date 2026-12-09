"""Strict trailing declared common DPS from point-in-time SEC facts."""
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping


def trailing_declared_dps(snap: Any, period_end: date, cutoff: date) -> tuple[Decimal | None, list[str], date | None]:
    """Return four contiguous quarters and their SEC accessions, or no value.

    Companyfacts only gives filing dates. Exclude filings on the cutoff date,
    where publication before the requested instant cannot be established.
    """
    buckets = (getattr(snap, "facts_by_line", None) or {}).get("common_dividends_per_share_declared", {})
    rows = (buckets.get("CommonStockDividendsPerShareDeclared") or {}).get("USD/shares", [])
    periods: dict[tuple[date, date], tuple[date, Decimal, str] | None] = {}
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        try:
            start, end, filed = (date.fromisoformat(str(row[k])) for k in ("start", "end", "filed"))
            value = Decimal(str(row["val"]))
        except (KeyError, TypeError, ValueError, InvalidOperation):
            continue
        acc = row.get("accn")
        if (not isinstance(acc, str) or not acc or row.get("form") not in ("10-Q", "10-K", "10-Q/A", "10-K/A")
                or filed >= cutoff or end > period_end or filed < end or start > end
                or not value.is_finite() or value < 0):
            continue
        key = (start, end)
        prev = periods.get(key)
        if key not in periods or (prev is not None and filed > prev[0]):
            periods[key] = (filed, value, acc)
        elif prev is not None and filed == prev[0] and value != prev[1]:
            periods[key] = None

    quarters: list[tuple[Decimal, list[str], date]] = []
    end = period_end
    for _ in range(4):
        direct = [(start, value) for (start, e), value in periods.items()
                  if e == end and 75 <= (e - start).days <= 105]
        if len(direct) == 1:
            start, value = direct[0]
            if value is None:
                return None, [], None
            quarters.append((value[1], [value[2]], value[0]))
        elif not direct:
            # A 10-K may report annual and nine-month amounts but omit Q4.
            choices = []
            for (start, e), annual in periods.items():
                if e != end or annual is None or not 330 <= (e - start).days <= 380:
                    continue
                for (s9, e9), nine in periods.items():
                    if (s9 == start and nine is not None and 250 <= (e9 - s9).days <= 290
                            and 75 <= (e - e9).days <= 105 and annual[1] >= nine[1]):
                        choices.append((e9 + timedelta(days=1), annual, nine))
            if len(choices) != 1:
                return None, [], None
            start, annual, nine = choices[0]
            quarters.append((annual[1] - nine[1], [annual[2], nine[2]], max(annual[0], nine[0])))
        else:
            return None, [], None
        end = start - timedelta(days=1)
    return (sum((q[0] for q in quarters), Decimal(0)),
            list(dict.fromkeys(a for _, accs, _ in quarters for a in accs)),
            max(q[2] for q in quarters))
