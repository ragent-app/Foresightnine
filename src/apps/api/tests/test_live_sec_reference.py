import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("live_sec_reference", Path(__file__).parents[1] / "scripts/live_sec_reference.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
reference_yoy = module.reference_yoy

TARGET = "0000000001-26-000001"
OLD = "0000000001-25-000001"
EARLY = "0000000001-24-000001"
FUTURE = "0000000001-26-000002"
TAG = "RevenueFromContractWithCustomerExcludingAssessedTax"


def row(start, end, value, acc, filed, form="10-Q"):
    return dict(start=start, end=end, val=value, accn=acc, filed=filed, form=form)


def data(rows):
    return {"facts": {"us-gaap": {TAG: {"units": {"USD": rows}}}}}


def quarterly():
    return [
        row("2024-09-01", "2025-08-30", 1000, OLD, "2025-10-01", "10-K"),
        row("2023-09-03", "2024-08-31", 900, EARLY, "2024-10-01", "10-K"),
        row("2025-08-31", "2025-11-29", 300, TARGET, "2026-01-10"),
        row("2024-09-01", "2024-11-30", 250, TARGET, "2026-01-10"),
        row("2023-09-03", "2023-12-02", 225, EARLY, "2024-01-10"),
        row("2024-09-01", "2025-08-30", 9000, FUTURE, "2026-02-01", "10-K/A"),
    ]


def test_interim_52_week_formula_and_future_revision_excluded():
    result = reference_yoy(data(quarterly()), TARGET)
    assert result["period_end"] == "2025-11-29"
    assert result["ttm_usd"] == "1050" and result["prior_ttm_usd"] == "925"
    assert result["value"].startswith("13.513513")
    assert FUTURE not in {item["accession"] for item in result["evidence"]}
    assert len(result["evidence"]) == 5


def test_annual_comparison():
    rows = [row("2024-09-01", "2025-08-30", 1100, TARGET, "2025-10-01", "10-K"),
            row("2023-09-03", "2024-08-31", 1000, TARGET, "2025-10-01", "10-K")]
    result = reference_yoy(data(rows), TARGET)
    assert result["value"] == "10.0"
    assert len(result["evidence"]) == 2


def test_missing_and_conflicting_periods_are_unknown():
    rows = quarterly()
    assert reference_yoy(data(rows[:4]), TARGET)["value"] is None
    rows.append(row("2024-09-01", "2024-11-30", 251, TARGET, "2026-01-10"))
    assert reference_yoy(data(rows), TARGET)["value"] is None


def test_invalid_accession_and_nonpositive_comparison():
    assert reference_yoy(data(quarterly()), "not-an-accession")["value"] is None
    rows = [row("2024-01-01", "2024-12-31", 100, TARGET, "2025-02-01", "10-K"),
            row("2023-01-01", "2023-12-31", 0, TARGET, "2025-02-01", "10-K")]
    assert reference_yoy(data(rows), TARGET)["value"] is None
