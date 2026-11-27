"""Read annual GAAP underwriting ratios from a dated SEC exhibit section.

The caller supplies a section from one filing with its caption and one full
table or an auditable subset of rows. An explicit consolidated column and
accounting heading are required. Other layouts remain unavailable.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256
from typing import Any, Mapping

from .sec_deep import strip_html_preserving_tables


_RATIO_ROWS = {
    "loss/lae ratio": "loss_and_lae_ratio_pct",
    "loss and loss adjustment expense ratio": "loss_and_lae_ratio_pct",
    "expense ratio": "expense_ratio_pct",
    "underwriting expense ratio": "expense_ratio_pct",
    "combined ratio": "combined_ratio_pct",
}
_GROUP_HEADERS = {"companywide", "company-wide", "consolidated", "total company"}
_ANNUAL_CAPTION = re.compile(
    r"\b(?:for the )?(?:fiscal )?year ended\s+([A-Za-z]+\s+\d{1,2},\s+\d{4})\b", re.I,
)


def extract_reported_underwriting_ratios(
    section_html: bytes, filing_metadata: Mapping[str, Any], *, as_of: date | str
) -> dict[str, Any]:
    """Return row-level reported percentages, or the concrete evidence gap.

    The date cutoff is inclusive of the filing day. A filing's 8-K event date
    is independent of the reporting period printed above its table.
    """
    if isinstance(as_of, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", as_of):
        as_of = date.fromisoformat(as_of)
    if not isinstance(as_of, date) or isinstance(as_of, datetime):
        raise ValueError("as_of must be a calendar date")

    def unavailable(reason: str) -> dict[str, Any]:
        return {"reported_ratios": {}, "data_gaps": [reason]}

    source_url = filing_metadata.get("source_url")
    accession = filing_metadata.get("accessionNumber")
    cik = str(filing_metadata.get("cik", ""))
    if (not source_url or not accession or not cik.isdigit() or not 0 < len(cik) <= 10
            or filing_metadata.get("form") not in {"8-K", "8-K/A"}):
        return unavailable("missing_or_unsupported_filing_identity")
    try:
        public_on = date.fromisoformat(filing_metadata["filingDate"])
    except (KeyError, TypeError, ValueError):
        return unavailable("missing_filing_date")
    if public_on > as_of:
        return unavailable("filing_unavailable_as_of")
    markup = section_html.decode("utf-8")
    table_start = re.search(r"<table\b", markup, re.I)
    if table_start is None:
        return unavailable("missing_table")
    heading, _ = strip_html_preserving_tables(markup[:table_start.start()])
    caption_dates = _ANNUAL_CAPTION.findall(" ".join(heading.split()))
    if len(caption_dates) != 1:
        return unavailable("ambiguous_annual_period")
    try:
        period_end = datetime.strptime(caption_dates[0], "%B %d, %Y").date()
    except ValueError:
        return unavailable("unrecognized_period_end")
    if period_end > public_on:
        return unavailable("future_reporting_period")

    _, tables = strip_html_preserving_tables(markup)
    if len(tables) != 1:
        return unavailable("ambiguous_table")
    table = tables[0]
    gaap_rows = [i for i, row in enumerate(table.rows) if row and row[0].strip().lower() == "gaap ratios"]
    if len(gaap_rows) != 1 or [c.strip().lower() for c in table.headers if c.strip()] != ["full year"]:
        return unavailable("missing_unambiguous_annual_gaap_heading")
    gaap_row = gaap_rows[0]
    col_indices = {
        j for row in table.rows[:gaap_row] for j, cell in enumerate(row)
        if cell.strip().lower() in _GROUP_HEADERS
    }
    if len(col_indices) != 1:
        return unavailable("ambiguous_consolidated_column")
    column = col_indices.pop()
    digest = sha256(section_html).hexdigest()
    table_id = f"{accession}:underwriting:{digest}"
    facts: dict[str, dict[str, Any]] = {}
    for row_index, row in enumerate(table.rows[gaap_row + 1:], start=gaap_row + 1):
        if not row or not row[0].strip():
            continue
        label = row[0].strip().lower()
        # A later section of the same table may use a different reporting basis.
        if not any(c.strip() for c in row[1:]):
            break
        key = _RATIO_ROWS.get(label)
        if key is None:
            continue
        if key in facts or column >= len(row):
            return unavailable("ambiguous_ratio_row")
        raw_value = row[column].strip()
        if not re.fullmatch(r"[+-]?\d+(?:\.\d+)?\s*%?", raw_value):
            return unavailable("unrecognized_ratio_value")
        facts[key] = {
            "value": str(Decimal(raw_value.rstrip("%").strip())), "raw_value": raw_value,
            "unit": "percent", "scope": "consolidated", "basis": "reported_gaap",
            "period_start": None, "period_end": period_end.isoformat(), "period_kind": "annual",
            "entity": cik.zfill(10), "filed_at": public_on.isoformat(),
            "accession": accession, "source_url": source_url,
            "source_id": f"{table_id}:row:{row_index}", "table_id": table_id,
            "row_label": row[0], "column_index": column, "section_sha256": digest,
        }
    missing = sorted(set(_RATIO_ROWS.values()).difference(facts))
    return {"reported_ratios": facts, "data_gaps": [f"missing:{k}" for k in missing]}
