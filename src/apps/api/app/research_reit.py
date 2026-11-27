"""Assemble a point-in-time REIT dossier from previously acquired SEC documents."""

from collections.abc import Mapping, Sequence
from typing import Any

from .fin_data.adapters.sec_reit_disclosure import classify_reit, extract_reit_disclosures
from .research_reit_diagnostics import evaluate_reit_diagnostics, evaluate_reit_valuation
from .research_reit_prices import select_reit_close


def analyze_reit_documents(*, cik: str, sic: str | None, as_of: str,
                           documents: Sequence[Mapping[str, Any]],
                           price: Mapping[str, Any] | Sequence[Mapping[str, Any]] | None = None,
                           scenarios: Sequence[Mapping[str, Any]] = ()) -> dict[str, Any]:
    """Qualify the issuer and isolate its cutoff-matched evidence before calculation."""
    qualification = classify_reit(sic=sic, issuer_cik=cik, documents=documents, as_of=as_of)
    report: dict[str, Any] = {
        "cik": cik, "sic": sic, "as_of": as_of, "qualification": qualification,
        "active_sector_plugin": None, "method_pack_id": None,
        "observations": [], "diagnostics": None, "valuation": None,
    }
    if not qualification["eligible"]:
        return report
    rows = extract_reit_disclosures(issuer_cik=cik, documents=documents, as_of=as_of)
    quotes = [price] if isinstance(price, Mapping) else price or ()
    price = [quote for quote in quotes if isinstance(quote, Mapping)
             and str(quote.get("cik", "")).zfill(10) == str(cik).zfill(10)]
    _, reference = select_reit_close(price, as_of)
    historical_rows = None
    if reference['status'] in ('historical_reference', 'halted_reference') and reference.get('session_close_at'):
        # Later documentation may revise the share/split basis for the very same filing cell.
        # Recover the version actually visible at this close from its original sources.
        historical_rows = extract_reit_disclosures(issuer_cik=cik, documents=documents, as_of=reference['session_close_at'])
    report.update(
        active_sector_plugin="us_reit_v4b", method_pack_id="kpi_us_reits",
        observations=rows, diagnostics=evaluate_reit_diagnostics(rows, as_of=as_of),
        valuation=evaluate_reit_valuation(rows, as_of=as_of, price=price, scenarios=scenarios,
                                          historical_observations=historical_rows),
    )
    return report
