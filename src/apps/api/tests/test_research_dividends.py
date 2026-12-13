from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.research_dividends import trailing_declared_dps
from app.research_peer_compare import project_companyfacts_to_snapshot


def fact(start, end, value, filed, acc, form="10-Q"):
    return {"start": start, "end": end, "val": value, "filed": filed, "accn": acc, "form": form}


@pytest.mark.parametrize(("symbol", "rows", "expected"), [
    ("JPM", [
        fact("2024-01-01", "2024-09-30", "3.55", "2024-10-30", "q3"),
        fact("2024-01-01", "2024-12-31", "4.80", "2025-02-14", "fy", "10-K"),
        fact("2025-01-01", "2025-03-31", "1.40", "2025-05-01", "q1"),
        fact("2025-04-01", "2025-06-30", "1.40", "2025-08-05", "q2"),
        fact("2025-07-01", "2025-09-30", "1.50", "2025-11-04", "q3new"),
    ], "5.55"),
    ("BAC", [
        fact("2024-10-01", "2024-12-31", "0.26", "2025-02-25", "fy", "10-K"),
        fact("2025-01-01", "2025-03-31", "0.26", "2025-04-30", "q1"),
        fact("2025-04-01", "2025-06-30", "0.26", "2025-07-31", "q2"),
        fact("2025-07-01", "2025-09-30", "0.28", "2025-10-31", "q3"),
    ], "1.06"),
])
def test_projected_declared_dps_four_quarters(symbol, rows, expected):
    doc = {"facts": {"us-gaap": {"CommonStockDividendsPerShareDeclared": {"units": {"USD/shares": rows}}}}}
    snap = project_companyfacts_to_snapshot(cik="1", symbol=symbol, company_name=symbol, sic=None,
        sic_description=None, latest_periodic_accession=None, latest_periodic_filed_at=None, companyfacts_doc=doc)
    dps, accessions, last_filed = trailing_declared_dps(snap, date(2025, 9, 30), date(2025, 11, 5))
    assert dps == Decimal(expected)
    assert accessions and last_filed < date(2025, 11, 5)


def test_missing_same_day_wrong_unit_and_conflicting_quarter_are_not_filled():
    rows = [fact("2024-10-01", "2024-12-31", "0.26", "2025-02-25", "fy"),
            fact("2025-01-01", "2025-03-31", "0.26", "2025-04-30", "q1"),
            fact("2025-04-01", "2025-06-30", "0.26", "2025-07-31", "q2"),
            fact("2025-07-01", "2025-09-30", "0.28", "2025-11-05", "q3")]
    def snap(unit, facts):
        return SimpleNamespace(facts_by_line={"common_dividends_per_share_declared": {
            "CommonStockDividendsPerShareDeclared": {unit: facts}}})
    target, cutoff = date(2025, 9, 30), date(2025, 11, 5)
    assert trailing_declared_dps(snap("USD/shares", rows), target, cutoff)[0] is None
    rows[-1]["filed"] = "2025-10-31"
    assert trailing_declared_dps(snap("EUR/shares", rows), target, cutoff)[0] is None
    conflict = rows + [fact("2025-07-01", "2025-09-30", "0.30", "2025-10-31", "other")]
    assert trailing_declared_dps(snap("USD/shares", conflict), target, cutoff)[0] is None
    assert trailing_declared_dps(snap("USD/shares", rows[:-2] + rows[-1:]), target, cutoff)[0] is None


def weekly_rows(weeks):
    start = date(2023, 1, 1)
    q3 = start + timedelta(weeks=36, days=-1)
    year = start + timedelta(weeks=weeks, days=-1)
    rows = [
        fact(start, q3, "3.125", q3 + timedelta(weeks=4), "prior_q3"),
        fact(start, year, "4.50", year + timedelta(weeks=6), "fy", "10-K"),
    ]
    end = year
    for i in range(3):
        begin = end + timedelta(days=1)
        end += timedelta(weeks=12)
        rows.append(fact(begin, end, "1.425", end + timedelta(weeks=4), f"q{i+1}"))
    return rows, end, end + timedelta(weeks=4, days=1)


def declared(rows):
    return SimpleNamespace(facts_by_line={"common_dividends_per_share_declared": {
        "CommonStockDividendsPerShareDeclared": {"USD/shares": rows}}})


@pytest.mark.parametrize("year_weeks", [52, 53])
def test_exact_weekly_fiscal_bridge_preserves_source_and_precision(year_weeks):
    rows, end, cutoff = weekly_rows(year_weeks)
    assert trailing_declared_dps(declared(rows), end, cutoff) == (
        Decimal("5.650"), ["q3", "q2", "q1", "fy", "prior_q3"], rows[-1]["filed"])
    assert trailing_declared_dps(declared(rows), end, rows[-1]["filed"])[0] is None


@pytest.mark.parametrize("defect", ["shifted", "short", "wrong_form", "negative", "conflict", "paid", "gap"])
def test_extended_quarter_requires_consistent_disclosures(defect):
    rows, end, cutoff = weekly_rows(52)
    prior, annual = rows[:2]
    if defect == "shifted":
        prior["end"] -= timedelta(days=1)
    elif defect == "short":
        prior["start"] += timedelta(days=1)
        annual["start"] += timedelta(days=1)
    elif defect == "wrong_form":
        annual["form"] = "10-Q"
    elif defect == "negative":
        annual["val"] = "3"
    elif defect == "conflict":
        rows.append(fact(prior["end"] + timedelta(days=1), annual["end"], "1.40",
                         annual["filed"], "reported", "10-K"))
    elif defect == "gap":
        rows[2]["start"] += timedelta(days=1)
    snap = declared(rows)
    if defect == "paid":
        snap.facts_by_line["common_dividends_per_share_declared"] = {
            "CommonStockDividendsPerShareCashPaid": {"USD/shares": rows}}
    assert trailing_declared_dps(snap, end, cutoff) == (None, [], None)
