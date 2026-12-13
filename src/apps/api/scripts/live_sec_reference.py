"""Offline, independent SEC companyfacts revenue TTM year-over-year reference."""
from datetime import date
from decimal import Decimal, InvalidOperation
import re

_TAGS = (
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "SalesRevenueNet",
    "Revenues",
    "RevenueFromContractWithCustomerIncludingAssessedTax",
)
_ACCESSION = re.compile(r"^\d{10}-\d{2}-\d{6}$")


def reference_yoy(facts: dict, accession: str) -> dict:
    """Return a source-traceable TTM comparison as known at a periodic filing.

    For an interim period, TTM = prior fiscal year + current YTD - prior YTD;
    its comparison uses the preceding fiscal year and prior two YTD periods.
    Annual reports compare fiscal years directly. Conflicting facts are unknown.
    """
    def unknown(reason, period_end=None):
        return {"value": None, "reason": reason, "period_end": period_end, "evidence": []}

    if not isinstance(accession, str) or not _ACCESSION.fullmatch(accession):
        return unknown("Invalid standard SEC accession.")
    gaap = facts.get("facts", {}).get("us-gaap", {}) if isinstance(facts, dict) else {}
    if not isinstance(gaap, dict):
        return unknown("Missing US-GAAP facts.")
    all_rows = []
    for tag in _TAGS:
        obj = gaap.get(tag, {})
        if isinstance(obj, dict):
            units = obj.get("units", {})
            if isinstance(units, dict) and isinstance(units.get("USD"), list):
                all_rows.extend(r for r in units["USD"] if isinstance(r, dict) and r.get("accn") == accession
                                and r.get("form") in ("10-Q", "10-K"))
    try:
        filed_dates = {date.fromisoformat(r["filed"]) for r in all_rows}
    except (KeyError, TypeError, ValueError):
        return unknown("Target filing has invalid filing dates.")
    if len(filed_dates) != 1:
        return unknown("Target filing date is missing or ambiguous.")
    cutoff = next(iter(filed_dates))
    try:
        ends = [date.fromisoformat(r["end"]) for r in all_rows if r.get("start")]
    except (KeyError, TypeError, ValueError):
        return unknown("Target filing has invalid period dates.")
    if not ends:
        return unknown("Target filing has no revenue duration facts.")
    end = max(ends)
    forms = {r.get("form") for r in all_rows if r.get("end") == end.isoformat()}
    if len(forms) != 1:
        return unknown("Target filing form is ambiguous.", end.isoformat())
    form = next(iter(forms))

    def close_year(a, b):
        return 350 <= (a - b).days <= 378

    def after(a, b):
        return 1 <= (a - b).days <= 8

    for tag in _TAGS:
        obj = gaap.get(tag, {})
        rows = obj.get("units", {}).get("USD", []) if isinstance(obj, dict) and isinstance(obj.get("units", {}), dict) else []
        parsed = []
        for r in rows if isinstance(rows, list) else []:
            if not isinstance(r, dict) or r.get("form") not in ("10-Q", "10-K", "10-Q/A", "10-K/A"):
                continue
            try:
                start, finish, filed = (date.fromisoformat(r[k]) for k in ("start", "end", "filed"))
                val = Decimal(str(r["val"]))
                acc = r["accn"]
                if not isinstance(acc, str) or not _ACCESSION.fullmatch(acc) or not val.is_finite():
                    continue
            except (KeyError, TypeError, ValueError, InvalidOperation):
                continue
            if filed > cutoff or (filed == cutoff and acc != accession) or finish > end or start > finish:
                continue
            parsed.append({"start": start, "end": finish, "filed": filed, "value": val, "accession": acc})

        def select(predicate):
            matches = [r for r in parsed if predicate(r)]
            if not matches:
                return None
            latest = max(r["filed"] for r in matches)
            matches = [r for r in matches if r["filed"] == latest]
            # A target filing's own comparative facts take precedence on its date.
            values = {(r["start"], r["end"], r["value"]) for r in matches}
            if len(values) != 1:
                return None
            return min(matches, key=lambda r: r["accession"])

        def annual(r):
            return 350 <= (r["end"] - r["start"]).days + 1 <= 378

        def interim(r):
            return 60 <= (r["end"] - r["start"]).days + 1 <= 315

        if form == "10-K":
            current = select(lambda r: r["end"] == end and r["accession"] == accession and annual(r))
            previous = select(lambda r: current is not None and annual(r) and close_year(end, r["end"]))
            if not current or not previous:
                continue
            used = [current, previous]
            ttm, prior = current["value"], previous["value"]
            formula = "current fiscal year / prior fiscal year - 1"
        else:
            fy = select(lambda r: annual(r) and 1 <= (end - r["end"]).days <= 315)
            if not fy:
                continue
            ytd = select(lambda r: r["end"] == end and r["accession"] == accession and interim(r) and after(r["start"], fy["end"]))
            prev_fy = select(lambda r: annual(r) and close_year(fy["end"], r["end"]))
            if not ytd or not prev_fy:
                continue
            prior_ytd = select(lambda r: interim(r) and after(r["start"], prev_fy["end"]) and close_year(ytd["end"], r["end"]) and abs((ytd["end"]-ytd["start"]).days-(r["end"]-r["start"]).days) <= 14)
            if not prior_ytd:
                continue
            older_ytd = select(lambda r: interim(r) and close_year(prior_ytd["start"], r["start"]) and close_year(prior_ytd["end"], r["end"]) and abs((prior_ytd["end"]-prior_ytd["start"]).days-(r["end"]-r["start"]).days) <= 14)
            if not older_ytd:
                continue
            used = [fy, ytd, prior_ytd, prev_fy, older_ytd]
            ttm = fy["value"] + ytd["value"] - prior_ytd["value"]
            prior = prev_fy["value"] + prior_ytd["value"] - older_ytd["value"]
            formula = "(prior FY + current YTD - prior YTD) / (preceding FY + prior YTD - preceding YTD) - 1"
        if prior <= 0 or ttm < 0:
            continue
        value = (ttm / prior - 1) * 100
        evidence = [{"tag": tag, "unit": "USD", "start": r["start"].isoformat(), "end": r["end"].isoformat(),
                     "filed": r["filed"].isoformat(), "accession": r["accession"], "value": str(r["value"])} for r in used]
        return {"value": str(value), "reason": None, "period_end": end.isoformat(), "formula": formula,
                "ttm_usd": str(ttm), "prior_ttm_usd": str(prior), "evidence": evidence}
    return unknown("Insufficient, conflicting, or non-comparable revenue periods available by the filing date.", end.isoformat())
