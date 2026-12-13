"""Strict trailing declared common DPS from point-in-time SEC facts."""
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping, NamedTuple


class DeclaredFact(NamedTuple):
    filed: date
    value: Decimal
    accession: str
    form: str


type DeclaredPeriods = dict[tuple[date, date], DeclaredFact | None]


def declared_periods(snap: Any, period_end: date, cutoff: date) -> DeclaredPeriods:
    """Companyfacts only gives filing dates. Same-day rows are not yet eligible."""
    buckets = (getattr(snap, "facts_by_line", None) or {}).get("common_dividends_per_share_declared", {})
    rows = (buckets.get("CommonStockDividendsPerShareDeclared") or {}).get("USD/shares", [])
    periods: DeclaredPeriods = {}
    latest = {}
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
        if key not in latest or filed > latest[key]:
            periods[key] = DeclaredFact(filed, value, acc, row["form"])
            latest[key] = filed
        elif filed == latest[key] and periods[key] is not None and value != periods[key].value:
            periods[key] = None
    return periods


def is_q4_bridge(start: date, q3_end: date, end: date, annual_form: str, interim_form: str) -> bool:
    """Recognize ordinary fiscal years or 36 + 16/17 week years."""
    days = (end - q3_end).days
    if not (330 <= (end - start).days <= 380):
        return False
    if 250 <= (q3_end - start).days <= 290 and 75 <= days <= 105:
        return True
    return (annual_form in ("10-K", "10-K/A") and interim_form in ("10-Q", "10-Q/A")
            and (q3_end - start).days + 1 == 36 * 7 and days in (16 * 7, 17 * 7))


class Quarter(NamedTuple):
    start: date
    amount: Decimal
    accessions: list[str]
    filed: date


def declared_quarter(periods: DeclaredPeriods, end: date) -> Quarter | None:
    """A conflicting or ambiguous period must not be treated as an absent tag."""
    direct = [(start, value) for (start, stop), value in periods.items()
              if stop == end and 75 <= (stop - start).days <= 105]
    if direct:
        if len(direct) != 1 or direct[0][1] is None:
            raise ValueError("conflicting_declared_quarter")
        start, fact = direct[0]
        return Quarter(start, fact.value, [fact.accession], fact.filed)

    # A 10-K may report an annual amount but omit a separate fourth quarter.
    choices = []
    for (start, stop), annual in periods.items():
        if stop != end or not 330 <= (end - start).days <= 380:
            continue
        for (s9, e9), nine in periods.items():
            if s9 != start or not is_q4_bridge(start, e9, end, annual.form if annual else "", nine.form if nine else ""):
                continue
            if not annual or not nine or annual.value < nine.value:
                raise ValueError("inconsistent_declared_totals")
            choices.append(Quarter(e9 + timedelta(days=1), annual.value - nine.value,
                                   [annual.accession, nine.accession], max(annual.filed, nine.filed)))
    if not choices:
        return None
    if len(choices) != 1:
        raise ValueError("ambiguous_declared_totals")
    result = choices[0]
    if (result.start, end) in periods:
        reported = periods[(result.start, end)]
        if reported is None or reported.value != result.amount:
            raise ValueError("conflicting_declared_quarter")
    return result


def trailing_declared_dps(snap: Any, period_end: date, cutoff: date) -> tuple[Decimal | None, list[str], date | None]:
    """Return four contiguous quarters and their SEC accessions, or no value."""
    periods = declared_periods(snap, period_end, cutoff)
    quarters = []
    extended_year = False
    end = period_end
    for _ in range(4):
        try:
            quarter = declared_quarter(periods, end)
        except ValueError:
            return None, [], None
        if not quarter:
            return None, [], None
        quarters.append(quarter)
        extended_year |= (end - quarter.start).days + 1 in (16 * 7, 17 * 7)
        end = quarter.start - timedelta(days=1)
    if extended_year and (period_end - end).days not in (52 * 7, 53 * 7):
        return None, [], None
    return (sum((q.amount for q in quarters), Decimal(0)),
            list(dict.fromkeys(a for q in quarters for a in q.accessions)),
            max(q.filed for q in quarters))
