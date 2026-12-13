"""Conservative, offline corroboration of news against an account's SEC disclosure."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal, InvalidOperation
import re
from urllib.parse import urlsplit

from .research_continuous import CandidateAssessment, CompanyFactBundleRef
from .research_sources import ResearchSource

# Deliberately small set with unambiguous units; other claims remain leads.
_METRICS = {
    "rotce_pct": r"(?:rotce|return on tangible common equity)",
    "cet1_pct": r"(?:cet1|common equity tier 1)(?:\s+(?:capital\s+)?ratio)?",
    "revenue_yoy_pct": r"revenue\s+(?:year.over.year|yoy)\s+(?:growth|change)",
    "operating_margin_pct": r"operating\s+margin",
    "roic_pct": r"(?:roic|return on invested capital)",
}


def _numbers(text: str, pattern: str, period: str) -> set[Decimal]:
    # Require the period in the same clause as the metric, never infer it from a heading.
    clauses = [clause for clause in re.split(r"[;\n]", text) if period in clause]
    values = re.findall(rf"\b{pattern}\b\s*(?:was|is|of|:|=)?\s*(-?\d+(?:\.\d+)?)\s*%", "\n".join(clauses), re.I)
    try:
        return {Decimal(value) for value in values}
    except InvalidOperation:
        return set()


def match_news_evidence(lead: ResearchSource, original: ResearchSource | None,
                     candidate: CandidateAssessment) -> tuple[dict[str, Decimal], str]:
    host = (urlsplit(str(lead.url)).hostname or "").lower() if lead.url else ""
    if host == "stlouisfed.org" or host.endswith(".stlouisfed.org"):
        return {}, "This source is not authorized for research use."
    if lead.is_simulated or not lead.permissions.store or not lead.permissions.display:
        return {}, "The lead is simulated or lacks storage or display permission."
    if original is None:
        return {}, "The original disclosure has not been supplied."
    if (original.is_simulated or not original.permissions.store or not original.permissions.display
            or original.retrieval_method != "sec_filing_html" or original.kind != "official" or not original.url
            or original.derived_from_source_id is not None
            or not re.fullmatch(r"[0-9a-f]{64}", original.response_sha256 or "")):
        return {}, "The supplied original is not a directly retrieved SEC filing with a response digest."
    if (lead.source_id == original.source_id or lead.content_sha256 == original.content_sha256
            or lead.derived_from_source_id == original.source_id or original.derived_from_source_id == lead.source_id
            or (lead.url and str(lead.url) == str(original.url))):
        return {}, "The lead and original are the same source or a direct reproduction, not independent reporting."
    url = str(original.url)
    parsed = urlsplit(url)
    match = re.fullmatch(r"/Archives/edgar/data/(\d+)/(\d{18})/[^/]+", parsed.path, re.I)
    if parsed.scheme != "https" or parsed.hostname != "www.sec.gov" or parsed.query or not match or not candidate.cik.isdigit() or int(match.group(1)) != int(candidate.cik):
        return {}, "The disclosure does not identify the candidate's SEC filing."
    if url not in lead.text or not re.search(rf"\b{re.escape(candidate.symbol)}\b", lead.text, re.I):
        return {}, "The lead does not identify both the company and the original disclosure."
    old = candidate.fact_bundle
    if old.period_end_date not in original.text or old.period_end_date not in lead.text:
        return {}, "The reporting period cannot be verified."
    matches = {}
    for key, pattern in _METRICS.items():
        reported = _numbers(original.text, pattern, old.period_end_date)
        corroborated = _numbers(lead.text, pattern, old.period_end_date)
        if len(reported) == len(corroborated) == 1 and reported == corroborated:
            matches[key] = next(iter(reported))
    if not matches:
        return {}, "No unambiguous premise matched in both texts."
    return matches, "The named premise and period match the original SEC disclosure."


def corroborate_news(lead: ResearchSource, original: ResearchSource | None,
                     candidate: CandidateAssessment, *, verified_published_at: datetime | None = None) -> tuple[CompanyFactBundleRef | None, str]:
    matches, reason = match_news_evidence(lead, original, candidate)
    if not matches or original is None:
        return None, reason
    if verified_published_at is None or verified_published_at.utcoffset() is None or verified_published_at > original.obtained_at:
        return None, "SEC acceptance time is unavailable or later than retrieval; the disclosure remains a lead."
    old = candidate.fact_bundle
    changes = {}
    for key, value in matches.items():
        try:
            previous = Decimal(getattr(old, key)) if getattr(old, key) is not None else None
        except InvalidOperation:
            continue
        if previous is not None and previous != value:
            changes[key] = str(value)
    if not changes:
        return None, "No unambiguous, matching changed premise was found in both texts."
    accession_raw = urlsplit(str(original.url)).path.split("/")[-2]
    accession = f"{accession_raw[:10]}-{accession_raw[10:12]}-{accession_raw[12:]}"
    bundle = old.model_copy(update={**changes, "accession": accession,
        "content_sha256": original.content_sha256, "disclosed_at": verified_published_at.isoformat(),
        "obtained_at": original.obtained_at.isoformat(),
        # The user-supplied revision time is not SEC evidence; first observed is
        # retained as obtained_at and the actual revision time remains unknown.
        "revised_at": None,
        "source_ids": list(dict.fromkeys([*old.source_ids, lead.source_id, original.source_id])),
        "metric_provenance": {**old.metric_provenance, **{key: {"source_id": original.source_id, "independence": "one_primary_disclosure", "lead_source_id": lead.source_id} for key in changes}},
        "operating_metrics": [metric for metric in old.operating_metrics if metric.name not in changes],
        "exportable": old.exportable and lead.permissions.export and original.permissions.export})
    return bundle, "The named premise and period match one SEC disclosure; the news report is not an independent primary source."
