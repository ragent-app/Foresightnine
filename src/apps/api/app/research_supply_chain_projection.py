"""Offline projections from SEC text to named suppliers and portfolio factor links."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, time
from typing import Sequence
from zoneinfo import ZoneInfo

from .fin_data.adapters.sec_deep import FilingSectionsBundle
from .fin_data.adapters.sec_edgar import cik10
from .research_portfolio_exposure import FactorLink, PortfolioEvidence, RuleEvaluation
from .research_signals import deterministic_signal_id
from .research_supply_chain import (
    parse_annual_capex_statement,
    CapexObservation, Evidence, NamedCounterparty, Readthrough, Relationship, _period_check,
    readthrough_capex_gap, readthrough_relationship_gap,
)


@dataclass(frozen=True)
class IssuerAlias:
    """An exact name from the caller's point-in-time issuer directory."""

    name: str
    cik: str
    known_at: datetime


@dataclass(frozen=True)
class SupplierExtraction:
    relationships: tuple[Relationship, ...]
    gaps: tuple[str, ...]


# Capture a purchasing issuer's own, affirmative present-tense disclosure.
# Comma-delimited explanatory clauses and conditional text are deliberately excluded.
_SUPPLIERS = re.compile(
    r"(?:^|(?<=[.!?])\s+|(?:\n[ \t]*){2,})We (?:use|utilize) (?:suppliers|contract manufacturers)"
    r"(?:, such as| such as| including) (?P<names>[^,;:\n]{2,300}),? to "
    r"(?:produce|manufacture|make|provide) (?:our )?(?P<product>[\w -]{2,100})\.(?=\s|$)",
    re.IGNORECASE,
)
_JOIN = re.compile(r"\s+and\s+", re.IGNORECASE)
_UNCERTAIN = re.compile(r"\b(?:if|could|may|might|would|subject to|except|potential|historical|previously|hypothetical|assuming|suppose|scenario)\b", re.I)


def _known_at(evidence: Evidence) -> datetime:
    if evidence.accepted_at is not None:
        return evidence.accepted_at
    next_day = evidence.filed_date + timedelta(days=1)
    return datetime.combine(next_day, time.min, ZoneInfo("America/New_York"))


def extract_named_suppliers(
    filing: FilingSectionsBundle,
    *,
    customer_cik: str,
    accession: str,
    filed_date: date,
    accepted_at: datetime | None,
    source_url: str,
    research_allowed: bool,
    display_allowed: bool,
    is_simulated: bool,
    directory: Sequence[IssuerAlias],
    as_of: datetime,
) -> SupplierExtraction:
    """Resolve complete grammatical name slots against a verified as-of directory.

    The product phrase is also the literal purpose. Derived taxonomies, aliases for
    subsidiaries, and group-wide CapEx require separate evidence.
    """
    if as_of.utcoffset() is None:
        raise ValueError("as_of requires a timezone")
    if filing.form not in ("10-K", "10-K/A"):
        return SupplierExtraction((), ("annual_filing_required",))
    if is_simulated:
        return SupplierExtraction((), ("simulated_source",))
    if not research_allowed or not display_allowed:
        return SupplierExtraction((), ("source_permission_missing",))
    customer = cik10(customer_cik)
    section = filing.sections.get("item_1_business")
    if section is None:
        return SupplierExtraction((), ("business_section_missing",))
    directory_by_name: dict[str, dict[str, datetime]] = {}
    for entry in directory:
        if entry.known_at.utcoffset() is None:
            raise ValueError("issuer alias known_at requires a timezone")
        if entry.known_at <= as_of:
            by_cik = directory_by_name.setdefault(entry.name.casefold().strip(), {})
            issuer = cik10(entry.cik)
            by_cik[issuer] = min(entry.known_at, by_cik.get(issuer, entry.known_at))
    relations: list[Relationship] = []
    gaps: list[str] = []
    for match in _SUPPLIERS.finditer(filing.clean_text, section.char_start, section.char_end):
        start = match.start() + len(match.group()) - len(match.group().lstrip())
        quote = filing.clean_text[start:match.end()]
        # A line break, including an HTML paragraph split after a comma or
        # colon, can continue a conditional setup for the apparent assertion.
        before = filing.clean_text[section.char_start:start].rstrip()
        continued_condition = (before and before[-1] not in ".!?"
                               and _UNCERTAIN.search(before.rsplit("\n", 1)[-1]))
        if before.endswith((",", ":", ";", "—", "(")) or continued_condition or _UNCERTAIN.search(quote):
            gaps.append("relationship_requires_review")
            continue
        evidence = Evidence(
            cik=customer, accession=accession, filed_date=filed_date, accepted_at=accepted_at,
            source_url=source_url, content=filing.clean_text, content_sha256=filing.content_sha256,
            start=start, end=match.end(), quote=quote, research_allowed=research_allowed,
            display_allowed=display_allowed, form=filing.form, is_simulated=is_simulated,
        )
        error = evidence.check(as_of)
        if error:
            return SupplierExtraction((), (error,))
        product = match["product"].strip()
        # The phrase matched above is a single list of suppliers. No partial-name
        # matching: e.g. an unrelated parent sharing a substring stays unresolved.
        cursor = match.start("names")
        for raw_name in _JOIN.split(match["names"]):
            name = raw_name.strip()
            name_start = filing.clean_text.index(name, cursor, match.end("names"))
            cursor = name_start + len(name)
            ids = directory_by_name.get(name.casefold(), {})
            if len(ids) != 1 or customer in ids:
                gaps.append("supplier_identity_unresolved")
                continue
            supplier, mapped_at = next(iter(ids.items()))
            relations.append(Relationship(
                supplier_cik=supplier, customer_cik=customer, discloser_cik=customer,
                product=product, purpose=product, status="active", evidence=evidence,
                identity_resolved=True, relation_verified=True,
                named_counterparty=NamedCounterparty(name, supplier, name_start, cursor, mapped_at, "supplier"),
            ))
    if not relations and not gaps:
        gaps.append("named_supplier_clause_missing")
    return SupplierExtraction(tuple(relations), tuple(dict.fromkeys(gaps)))


def capex_from_annual_statement(
    evidence: Evidence, *, fiscal_year: int, period_start: date, period_end: date, reporting_currency: str,
    as_of: datetime, calendar_evidence: Evidence | None = None,
) -> CapexObservation | None:
    """Read an explicitly named use, amount and fiscal year from a grounded quote.

    A fiscal-year label requires an issuer calendar excerpt available at disclosure. Skip ranges, aggregates lacking a
    stated purpose, forecasts phrased as historical results, and ungrounded text.
    """
    if evidence.check(as_of) or evidence.form not in ("10-K", "10-K/A", "10-Q", "10-Q/A", "8-K", "8-K/A"):
        return None
    terms = parse_annual_capex_statement(evidence)
    if terms is None or terms.named_subject or terms.year != fiscal_year or terms.currency != reporting_currency:
        return None
    kind = terms.kind
    _, error = _period_check(evidence, period_start, period_end, calendar_evidence, as_of, kind)
    if error:
        return None
    return CapexObservation(
        customer_cik=cik10(evidence.cik), kind=kind,
        period_start=period_start, period_end=period_end, purpose=terms.purpose,
        currency=terms.currency, unit=terms.unit, amount=terms.amount, evidence=evidence, purpose_verified=True,
        calendar_evidence=calendar_evidence,
    )


def portfolio_factor_from_readthrough(
    signal: Readthrough, *, version: int, recorded_at: datetime, trusted_relation: Relationship | None = None,
) -> RuleEvaluation:
    """Supply a factor link and the independently located SEC inputs used by its rule.

    Load trusted_relation from the issuer-resolved relation store or original extraction,
    independently of the submitted signal. A missing or mismatched edge is rejected.
    The caller stores the link and keeps this evaluation with the checked evidence.
    Replaying the link without a trusted evaluation leaves the factor unverified.
    """
    if recorded_at.utcoffset() is None:
        raise ValueError("recorded_at requires a timezone")
    capex_gap = readthrough_capex_gap(signal, recorded_at, trusted_relation)
    if capex_gap:
        raise ValueError(capex_gap)
    relation_gap = readthrough_relationship_gap(signal, trusted_relation, recorded_at)
    if relation_gap:
        raise ValueError(relation_gap)
    counterparty = trusted_relation.named_counterparty
    anchors = (signal.relation_evidence, signal.previous_evidence, signal.current_evidence,
               *signal.calendar_evidence)
    evidence: dict[str, PortfolioEvidence] = {}
    for item in anchors:
        reason = item.check(recorded_at)
        if reason:
            raise ValueError(reason)
        location = f"{item.accession} sha256={item.content_sha256} chars={item.start}:{item.end}"
        if item == signal.relation_evidence:
            location += (f" {counterparty.role} CIK={cik10(counterparty.cik)}"
                         f" name_chars={counterparty.start}:{counterparty.end}")
        record = PortfolioEvidence(
            ref_id=item.evidence_id, source_id=item.source_url, location=location,
            public_at=_known_at(item), known_at=recorded_at, mode="real", verified=True,
            research_allowed=item.research_allowed, display_allowed=item.display_allowed,
        )
        if record.ref_id in evidence and evidence[record.ref_id] != record:
            raise ValueError("conflicting_source_version")
        evidence[record.ref_id] = record
    effective_at = max(counterparty.known_at, *(record.public_at for record in evidence.values()))
    factor_id = deterministic_signal_id("customer_capex", signal.customer_cik, signal.purpose, signal.kind)
    link = FactorLink(
        event_id=deterministic_signal_id("supply_chain", signal.supplier_cik, signal.product, factor_id),
        scope="issuer", subject_id=signal.supplier_cik, mode="real", version=version,
        known_at=recorded_at, effective_at=effective_at, factor_id=factor_id,
        evidence_refs=tuple(evidence),
    )
    return RuleEvaluation(
        link, "sec_customer_capex_readthrough", "2",
        "An active supplier relationship and a comparable change in customer CapEx "
        "for the same purpose link the supplier to the customer-spending factor.",
        tuple(evidence.values()),
    )
