"""Conservative, offline corroboration of news against an account's SEC disclosure."""
from __future__ import annotations

from dataclasses import dataclass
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

# Only complete, unqualified statements qualify for automatic review.
# They are review leads, not conclusions about materiality to an investment thesis.
_QUALITATIVE = {
    "customer_loss": (r"lost a major customer", "The company lost a major customer"),
    "guidance_withdrawn": (r"withdrew its guidance", "The company withdrew its guidance"),
    "material_weakness": (r"identified a material weakness in its internal control over financial reporting",
                          "The company identified a material weakness in its internal control over financial reporting"),
}


def _qualitative(text: str, candidate: CandidateAssessment, *, original: bool) -> set[str]:
    """Recognize only explicit, current-period, company-attributed sentences.

    A whole line must match; qualifications, negation, hypotheses and additional
    subjects cannot be silently discarded. The filing's issuer is already
    checked against the candidate before this function is called.
    """
    period = re.escape(candidate.fact_bundle.period_end_date)
    names = [candidate.symbol, candidate.company_name]
    if original:
        names.append("the company")
    subject = "(?:" + "|".join(re.escape(name) for name in names if name.strip()) + ")"
    found = set()
    for key, (event, _) in _QUALITATIVE.items():
        sentence = re.compile(rf"\s*For\s+{period},\s+{subject}\s+{event}\.\s*", re.I)
        # Conflicting or repeated discussions of the same subject require human
        # interpretation, even when one line happens to match a template.
        topic = {"customer_loss": r"\bcustomers?\b", "guidance_withdrawn": r"\bguidance\b",
                 "material_weakness": r"\bmaterial weakness(?:es)?\b"}[key]
        if len(re.findall(topic, text, re.I)) == 1 and any(sentence.fullmatch(line) for line in text.splitlines()):
            found.add(key)
    return found


def _numbers(text: str, pattern: str, period: str) -> set[Decimal]:
    # Require the period in the same clause as the metric, never infer it from a heading.
    clauses = [clause for clause in re.split(r"[;\n]", text) if period in clause]
    values = re.findall(rf"\b{pattern}\b\s*(?:was|is|of|:|=)?\s*(-?\d+(?:\.\d+)?)\s*%", "\n".join(clauses), re.I)
    try:
        return {Decimal(value) for value in values}
    except InvalidOperation:
        return set()


@dataclass(frozen=True)
class NewsEvidence:
    metrics: dict[str, Decimal]
    qualitative: set[str]


def match_news_evidence(lead: ResearchSource, original: ResearchSource | None,
                     candidate: CandidateAssessment) -> tuple[NewsEvidence | None, str]:
    host = (urlsplit(str(lead.url)).hostname or "").lower() if lead.url else ""
    if host == "stlouisfed.org" or host.endswith(".stlouisfed.org"):
        return None, "This source is not authorized for research use."
    if lead.is_simulated or not lead.permissions.store or not lead.permissions.display:
        return None, "The lead is simulated or lacks storage or display permission."
    if original is None:
        return None, "The original disclosure has not been supplied."
    if (lead.owner_id != original.owner_id or original.is_simulated or not original.permissions.store or not original.permissions.display
            or original.retrieval_method != "sec_filing_html" or original.kind != "official" or not original.url
            or original.derived_from_source_id is not None
            or not re.fullmatch(r"[0-9a-f]{64}", original.response_sha256 or "")):
        return None, "The supplied original is not a directly retrieved SEC filing with a response digest."
    if (lead.source_id == original.source_id or lead.content_sha256 == original.content_sha256
            or lead.derived_from_source_id == original.source_id or original.derived_from_source_id == lead.source_id
            or (lead.url and str(lead.url) == str(original.url))):
        return None, "The lead and original are the same source or a direct reproduction, not independent reporting."
    url = str(original.url)
    parsed = urlsplit(url)
    match = re.fullmatch(r"/Archives/edgar/data/(\d+)/(\d{18})/[^/]+", parsed.path, re.I)
    if parsed.scheme != "https" or parsed.hostname != "www.sec.gov" or parsed.query or not match or not candidate.cik.isdigit() or int(match.group(1)) != int(candidate.cik):
        return None, "The disclosure does not identify the candidate's SEC filing."
    if url not in lead.text or not re.search(rf"\b{re.escape(candidate.symbol)}\b", lead.text, re.I):
        return None, "The lead does not identify both the company and the original disclosure."
    old = candidate.fact_bundle
    if old.period_end_date not in original.text or old.period_end_date not in lead.text:
        return None, "The reporting period cannot be verified."
    matches = {}
    for key, pattern in _METRICS.items():
        reported = _numbers(original.text, pattern, old.period_end_date)
        corroborated = _numbers(lead.text, pattern, old.period_end_date)
        if len(reported) == len(corroborated) == 1 and reported == corroborated:
            matches[key] = next(iter(reported))
    qualitative = _qualitative(original.text, candidate, original=True) & _qualitative(lead.text, candidate, original=False)
    if not matches and not qualitative:
        return None, "No unambiguous premise matched in both texts."
    return NewsEvidence(matches, qualitative), "The named premise and period match the original SEC disclosure."


def corroborate_news(lead: ResearchSource, original: ResearchSource | None,
                     candidate: CandidateAssessment, *, verified_published_at: datetime | None = None) -> tuple[CompanyFactBundleRef | None, str]:
    matches, reason = match_news_evidence(lead, original, candidate)
    if not matches or original is None:
        return None, reason
    if verified_published_at is None or verified_published_at.utcoffset() is None or verified_published_at > original.obtained_at:
        return None, "SEC acceptance time is unavailable or later than retrieval; the disclosure remains a lead."
    old = candidate.fact_bundle
    changes = {}
    for key, value in matches.metrics.items():
        try:
            previous = Decimal(getattr(old, key)) if getattr(old, key) is not None else None
        except InvalidOperation:
            continue
        if previous is not None and previous != value:
            changes[key] = str(value)
    qualitative = sorted(matches.qualitative)
    additions = [f"{_QUALITATIVE[key][1]} for {old.period_end_date}. SEC source: {original.source_id}; news lead: {lead.source_id}. Review the implications; this does not change a user judgment." for key in qualitative]
    additions = [item for item in additions if item not in old.counter_evidence]
    if not changes and not additions:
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
        "counter_evidence": [*old.counter_evidence, *additions],
        "metric_provenance": {**old.metric_provenance, **{key: {"source_id": original.source_id, "independence": "one_primary_disclosure", "lead_source_id": lead.source_id} for key in changes}},
        "operating_metrics": [metric for metric in old.operating_metrics if metric.name not in changes],
        "exportable": old.exportable and lead.permissions.export and original.permissions.export})
    return bundle, "The named premise and period match one SEC disclosure; review implications without automatically changing user judgments. The news report is not an independent primary source."
