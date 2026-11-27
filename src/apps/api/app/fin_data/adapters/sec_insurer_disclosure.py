"""Offline extraction of consolidated and dimensional SEC inline-XBRL facts.

This module never fetches documents. It accepts a 10-K and its independently
obtained filing metadata, and deliberately leaves conflicting facts unresolved.
Amounts are as reported, not estimates of underwriting performance.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
import re
from typing import Any, Mapping

# Concepts grouped only when they describe the same accounting quantity.
# Ordered alternatives preserve the specific definition of the returned fact.
_CONCEPTS = {
    "net_premiums_earned": ("PremiumsEarnedNet",),
    "net_premiums_written": ("PremiumsWrittenNet",),
    "pc_written_premiums_schedule": ("SupplementalInformationForPropertyCasualtyInsuranceUnderwritersPremiumsWritten",),
    "insurance_claims_and_benefits": ("PolicyholderBenefitsAndClaimsIncurredNet",),
    "policy_acquisition_expense": ("DeferredPolicyAcquisitionCostAmortizationExpense",),
    "investment_income": ("NetInvestmentIncome",),
    "total_revenue": ("Revenues",),
    "customer_contract_revenue": ("RevenueFromContractWithCustomerExcludingAssessedTax",),
    "net_income": ("NetIncomeLoss",),
    "net_income_common": ("NetIncomeLossAvailableToCommonStockholdersBasic",),
    "total_assets": ("Assets",),
    "total_equity": ("StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",),
    # StockholdersEquity includes preferred stock; it is not common equity.
    "parent_equity": ("StockholdersEquity",),
    "preferred_stock_carrying": ("PreferredStockValueOutstanding",),
    "common_equity": (),  # Cannot equate total equity with common equity.
    "insurance_reserves": (),  # No total inferred from component reserves.
    "common_shares_outstanding": ("CommonStockSharesOutstanding",),
    "pc_loss_reserves": ("LiabilityForClaimsAndClaimsAdjustmentExpense",),
    "future_policy_benefits": ("LiabilityForFuturePolicyBenefits",),
    "prior_year_claims_development": ("SupplementalInformationForPropertyCasualtyInsuranceUnderwritersPriorYearClaimsAndClaimsAdjustmentExpense",),
}
_INSTANT = {"total_assets", "total_equity", "common_shares_outstanding", "pc_loss_reserves", "future_policy_benefits", "parent_equity", "preferred_stock_carrying", "common_equity"}
_CONCEPT_TO_METRIC = {name.lower(): metric for metric, names in _CONCEPTS.items() for name in names}


def _date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


class _InlineParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.us_gaap_namespaces: set[str] = set()
        self.contexts: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self.units: dict[str, list[str]] = defaultdict(list)
        self.facts: list[dict[str, Any]] = []
        self.context: dict[str, Any] | None = None
        self.unit: dict[str, Any] | None = None
        self.fact: dict[str, Any] | None = None
        self.capture: tuple[str, dict[str, str], list[str]] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrs_dict = {k.lower(): v or "" for k, v in attrs}
        tag = tag.lower()
        if "xmlns:us-gaap" in attrs_dict:
            self.us_gaap_namespaces.add(attrs_dict["xmlns:us-gaap"])
        if tag in ("xbrli:context", "context"):
            self.context = {"id": attrs_dict.get("id"), "dimensions": [], "entity": None, "entity_scheme": None,
                            "period_start": None, "period_end": None, "instant": None}
        elif tag in ("xbrli:unit", "unit"):
            self.unit = {"id": attrs_dict.get("id"), "measures": [], "complex": False}
        elif tag == "ix:nonfraction":
            name = attrs_dict.get("name", "")
            prefix, sep, local = name.partition(":")
            if sep and prefix.lower() == "us-gaap" and local.lower() in _CONCEPT_TO_METRIC:
                self.fact = {"attrs": attrs_dict, "text": []}
        if self.unit is not None and tag in ("xbrli:divide", "divide"):
            self.unit["complex"] = True
        if (self.context is not None and tag.split(":")[-1] in
                ("identifier", "startdate", "enddate", "instant", "explicitmember", "typedmember")) or (
                self.unit is not None and tag.split(":")[-1] == "measure"):
            self.capture = (tag.split(":")[-1], attrs_dict, [])

    def handle_data(self, data: str) -> None:
        if self.capture is not None:
            self.capture[2].append(data)
        if self.fact is not None:
            self.fact["text"].append(data)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        local = tag.split(":")[-1]
        if self.capture is not None and self.capture[0] == local:
            kind, attrs, chunks = self.capture
            value = "".join(chunks).strip()
            if self.context is not None:
                if kind == "identifier":
                    self.context["entity"] = value
                    self.context["entity_scheme"] = attrs.get("scheme")
                elif kind in ("startdate", "enddate", "instant"):
                    self.context[{"startdate": "period_start", "enddate": "period_end", "instant": "instant"}[kind]] = value
                elif kind in ("explicitmember", "typedmember"):
                    self.context["dimensions"].append({"axis": attrs.get("dimension", ""), "member": value, "kind": kind})
            if self.unit is not None and kind == "measure":
                self.unit["measures"].append(value)
            self.capture = None
        if tag in ("xbrli:context", "context") and self.context is not None:
            self.contexts[self.context["id"]].append(self.context)
            self.context = None
        elif tag in ("xbrli:unit", "unit") and self.unit is not None:
            self.units[self.unit["id"]].append("complex" if self.unit["complex"] else "|".join(self.unit["measures"]))
            self.unit = None
        elif tag == "ix:nonfraction" and self.fact is not None:
            self.facts.append(self.fact)
            self.fact = None


def _number(text: str, attrs: Mapping[str, str]) -> Decimal | None:
    if attrs.get("nil", attrs.get("xsi:nil", "")).lower() in ("true", "1"):
        return None
    fmt = attrs.get("format", "").lower().split(":")[-1]
    # Only supported SEC numeric transformations. Do not guess comma-decimal formats.
    if fmt and fmt not in ("num-dot-decimal", "numdotdecimal", "numcommadot", "num-dot-decimal-in", "zerodash"):
        return None
    cleaned = text.strip().replace(",", "").replace("\u00a0", "").replace(" ", "")
    if fmt == "zerodash" and cleaned in ("-", "—", "–"):
        cleaned = "0"
    if cleaned.startswith("(") and cleaned.endswith(")"):
        cleaned = "-" + cleaned[1:-1]
    try:
        value = Decimal(cleaned)
        scale = int(attrs.get("scale", "0"))
        if not value.is_finite() or abs(scale) > 30 or attrs.get("sign", "") not in ("", "-"):
            return None
        value *= Decimal(10) ** scale
        if attrs.get("sign") == "-":
            value = -abs(value)
        return value
    except (InvalidOperation, ValueError):
        return None


def extract_insurer_disclosure(html: bytes, filing_metadata: Mapping[str, Any], as_of: date | str) -> dict[str, Any]:
    """Extract current annual facts, refusing future filings and ambiguous contexts.

    Required metadata: cik, form, filingDate, reportDate, accessionNumber and
    source_url (snake_case aliases also accepted). Dates are calendar dates.
    Dimensional values remain separate from consolidated facts. The as_of cutoff
    is the end of the specified calendar day; intraday cutoffs are not accepted.
    """
    def meta(*keys: str) -> Any:
        return next((filing_metadata[k] for k in keys if filing_metadata.get(k) is not None), None)

    filed = _date(meta("filingDate", "filed_at", "filed"))
    report = _date(meta("reportDate", "period_end", "period_end_date"))
    if isinstance(as_of, datetime) or not (isinstance(as_of, date) or (isinstance(as_of, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", as_of))):
        raise ValueError("as_of must be a date or YYYY-MM-DD string")
    cutoff = _date(as_of)
    cik = str(meta("cik") or "").strip()
    accession = meta("accessionNumber", "accession")
    url = meta("source_url", "url")
    form = str(meta("form") or "").upper()
    if not all((filed, report, cutoff, cik.isdigit(), accession, url)) or form != "10-K":
        raise ValueError("10-K metadata must include valid cik, filing date, report date, accession, source URL and as_of")
    result: dict[str, Any] = {"metadata": dict(filing_metadata), "metrics": {m: None for m in _CONCEPTS},
                              "segment_facts": {m: [] for m in _CONCEPTS}, "history": {m: [] for m in _CONCEPTS},
                              "as_of_precision": "date", "data_gaps": []}
    if filed > cutoff or report > cutoff:
        result["data_gaps"].append("filing_after_as_of")
        return result
    parser = _InlineParser()
    parser.feed(html.decode("utf-8", errors="replace"))
    if not parser.us_gaap_namespaces or any(not n.startswith("http://fasb.org/us-gaap/") for n in parser.us_gaap_namespaces):
        result["data_gaps"].append("invalid_us_gaap_namespace")
        return result
    consolidated: dict[str, list[dict[str, Any]]] = defaultdict(list)
    dimensional: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for raw in parser.facts:
        a = raw["attrs"]
        concept = a["name"].split(":", 1)[1]
        metric = _CONCEPT_TO_METRIC[concept.lower()]
        contexts = parser.contexts.get(a.get("contextref", ""), [])
        units = parser.units.get(a.get("unitref", ""), [])
        if len(contexts) != 1 or len(units) != 1:
            continue
        ctx = contexts[0]
        entity = str(ctx["entity"] or "")
        if not entity.isdigit() or int(entity) != int(cik) or str(ctx["entity_scheme"] or "").rstrip("/").lower() != "http://www.sec.gov/cik":
            continue
        end = _date(ctx["instant"] or ctx["period_end"])
        start = _date(ctx["period_start"])
        if end is None or end > report:
            continue
        if metric in _INSTANT:
            if not ctx["instant"] or start or ctx["period_end"]:
                continue
        elif ctx["instant"] or not start or not (340 <= (end - start).days <= 380):
            continue
        unit = units[0].lower()
        expected = "shares" if metric == "common_shares_outstanding" else "usd"
        if unit != ("xbrli:shares" if expected == "shares" else "iso4217:usd"):
            continue
        value = _number("".join(raw["text"]), a)
        if value is None:
            continue
        fact = {"value": str(value), "concept": a["name"], "context_ref": a.get("contextref"),
                "entity": entity, "entity_scheme": ctx["entity_scheme"], "dimensions": ctx["dimensions"],
                "period_start": start.isoformat() if start else None, "period_end": end.isoformat(),
                "unit": units[0], "scale": a.get("scale", "0"), "sign": a.get("sign", ""),
                "source_url": url, "accession": accession, "filed_at": filed.isoformat(),
                "accepted_at": meta("acceptanceDateTime", "accepted_at"),
                "retrieved_at": meta("retrieved_at"), "raw_text": "".join(raw["text"]).strip()}
        if not ctx["dimensions"]:
            consolidated[metric].append(fact)
        elif end == report:
            dimensional[metric].append(fact)
    for metric, choices in _CONCEPTS.items():
        periods = sorted({f["period_end"] for f in consolidated[metric]}, reverse=True)
        for period in periods:
            for concept in choices:
                candidates = [f for f in consolidated[metric] if f["period_end"] == period and f["concept"].split(":", 1)[1].lower() == concept.lower()]
                if candidates:
                    # Annual durations must also have the same start; otherwise
                    # values cannot safely be treated as the same fact.
                    if len({(Decimal(f["value"]), f["period_start"]) for f in candidates}) == 1:
                        if period == report.isoformat():
                            result["metrics"][metric] = candidates[0]
                        else:
                            result["history"][metric].append(candidates[0])
                    else:
                        result["data_gaps"].append(f"ambiguous:{metric}" if period == report.isoformat() else f"ambiguous:{metric}:{period}")
                    break
        # Retain dimensioned facts, deduplicated only when value and context match.
        unique: dict[tuple[str, str, str], dict[str, Any]] = {}
        for fact in dimensional[metric]:
            key = (fact["concept"].lower(), fact["context_ref"], fact["value"])
            unique.setdefault(key, fact)
        result["segment_facts"][metric] = list(unique.values())
        if result["metrics"][metric] is None and f"ambiguous:{metric}" not in result["data_gaps"]:
            result["data_gaps"].append(f"missing:{metric}")
    # Parent equity less carrying value of preferred stock, same date/currency.
    for parent in ([result["metrics"]["parent_equity"]] if result["metrics"]["parent_equity"] else []) + result["history"]["parent_equity"]:
        preferred_facts = ([result["metrics"]["preferred_stock_carrying"]] if result["metrics"]["preferred_stock_carrying"] else []) + result["history"]["preferred_stock_carrying"]
        matches = [f for f in preferred_facts if f["period_end"] == parent["period_end"] and f["unit"].lower() == parent["unit"].lower()]
        if len(matches) != 1:
            continue
        preferred = matches[0]
        derived = dict(parent)
        derived.update(value=str(Decimal(parent["value"]) - Decimal(preferred["value"])),
                       concept="derived:parent_equity_less_preferred_stock_carrying", raw_text=None,
                       input_refs=[parent, preferred])
        if parent["period_end"] == report.isoformat():
            result["metrics"]["common_equity"] = derived
            if "missing:common_equity" in result["data_gaps"]:
                result["data_gaps"].remove("missing:common_equity")
        else:
            result["history"]["common_equity"].append(derived)
    return result


def qualify_insurer(sic: str | int | None, disclosure: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Classify underwriters by SIC, with current balance-sheet evidence for multiline.

    A broker is never admitted on the strength of incidental insurance facts.
    A life company is not reclassified from prior-year loss development alone.
    """
    code = str(sic or "").strip()
    result = {"is_insurer": False, "subtype": "not_applicable", "sic": code,
              "reason": "SIC does not establish insurance underwriting", "status": "unverified",
              "segment_types": {}, "classification_gaps": []}
    if code == "6411":
        result["reason"] = "insurance broker or agent, not underwriter"
        result["status"] = "excluded"
        return result
    if code not in ("6311", "6331", "6399"):
        return result
    if not disclosure or "filing_after_as_of" in disclosure.get("data_gaps", []) or "invalid_us_gaap_namespace" in disclosure.get("data_gaps", []):
        result["reason"] = "current filing evidence unavailable"
        return result
    declared_sic = str(disclosure.get("metadata", {}).get("sic", "")).strip()
    if declared_sic and declared_sic != code:
        result["reason"] = "SIC conflicts with filing metadata"
        return result
    # Only product-axis earned premiums directly establish product lines.
    premium_facts = (disclosure or {}).get("segment_facts", {}).get("net_premiums_earned", [])
    recognized = {
        "us-gaap:propertyliabilityandcasualtyinsurancesegmentmember": "property_casualty",
        "us-gaap:lifeinsurancesegmentmember": "life",
        "us-gaap:lifeandannuityinsuranceproductlinemember": "life",
    }
    values: dict[str, set[Decimal]] = defaultdict(set)
    dimension_values: dict[str, set[Decimal]] = defaultdict(set)
    dimension_lines: dict[str, str] = {}
    for fact in premium_facts:
        dims = fact.get("dimensions", [])
        if len(dims) != 1 or str(dims[0].get("axis", "")).lower() != "srt:productorserviceaxis":
            continue
        if dims[0].get("kind") != "explicitmember":
            continue
        line = recognized.get(str(dims[0].get("member", "")).lower())
        if line:
            try:
                value = Decimal(fact["value"])
                if not value.is_finite():
                    continue
                values[line].add(value)
                dimension_key = f'{dims[0]["axis"]}={dims[0]["member"]}'
                dimension_values[dimension_key].add(value)
                dimension_lines[dimension_key] = line
            except (KeyError, InvalidOperation, TypeError):
                continue
    lines = sorted(line for line, amounts in values.items() if len(amounts) == 1 and next(iter(amounts)) > 0)
    ambiguous = sorted(line for line, amounts in values.items() if len(amounts) > 1)
    segment_types = {key: dimension_lines[key] for key, amounts in dimension_values.items()
                     if len(amounts) == 1 and next(iter(amounts)) > 0}
    result["segment_types"] = segment_types
    result["classification_gaps"] = [f"ambiguous_product_line:{line}" for line in ambiguous]
    dominant = None
    if not ambiguous and len(lines) == 2:
        pc_value = next(iter(values["property_casualty"]))
        life_value = next(iter(values["life"]))
        if pc_value != life_value:
            dominant = "property_casualty" if pc_value > life_value else "life"
    metrics = disclosure.get("metrics", {})
    corroborated = metrics.get("net_premiums_earned") is not None and any(
        metrics.get(k) is not None for k in ("pc_loss_reserves", "future_policy_benefits", "insurance_claims_and_benefits")
    )
    if not lines and not corroborated:
        result["reason"] = "underwriting evidence unavailable or ambiguous"
        return result
    if ambiguous:
        result.update(reason="conflicting product-line evidence", disclosed_lines=lines,
                      ambiguous_lines=ambiguous, group_combined_ratio_applicable=False)
        return result
    sic_line = {"6311": "life", "6331": "property_casualty"}.get(code)
    if len(lines) == 1 and sic_line and lines[0] != sic_line:
        result.update(status="conflict", reason="SIC conflicts with the only verified product line",
                      disclosed_lines=lines, ambiguous_lines=[],
                      classification_gaps=["sic_product_line_conflict"], group_combined_ratio_applicable=False)
        return result
    # Some filers report the statutory P&C schedule along the affiliation axis.
    # It can corroborate group scope when its total matches net written premiums.
    if not lines and code == "6331" and metrics.get("net_premiums_written") and metrics.get("pc_loss_reserves"):
        written = metrics["net_premiums_written"]
        group_dimension = [{
            "axis": "srt:SupplementalInformationForPropertyCasualtyInsuranceUnderwritersByAffiliationWithRegistrantAxis",
            "member": "srt:ConsolidatedPropertyAndCasualtyInsuranceEntityMember", "kind": "explicitmember",
        }]
        schedule = [fact for fact in disclosure.get("segment_facts", {}).get("pc_written_premiums_schedule", ())
                    if fact["dimensions"] == group_dimension and all(
                        fact[k] == written[k] for k in ("entity", "period_start", "period_end", "unit")
                    )]
        amounts = {Decimal(fact["value"]) for fact in schedule}
        if Decimal(written["value"]) > 0 and amounts == {Decimal(written["value"])}:
            lines = ["property_casualty"]
            result["classification_basis"] = "pc_schedule_matches_consolidated_written_premiums"
    subtype = "multiline" if len(lines) == 2 else (lines[0] if lines else "insurance_unspecified")
    result.update(is_insurer=True, subtype=subtype, reason="underwriting SIC and filing evidence", status="qualified", disclosed_lines=lines,
                  dominant_disclosed_line=dominant, ambiguous_lines=ambiguous,
                  group_combined_ratio_applicable=False if "life" in lines or code == "6311" else None)
    return result
