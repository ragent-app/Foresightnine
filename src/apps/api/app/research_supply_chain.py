"""Offline, evidence-bound single-hop supply-chain readthrough kernel.

The caller must independently resolve entities, classify relations and spending
purpose from filings. This module checks provenance and comparability; it does
not infer a relationship, purchasing share, profit or stock-price impact.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from typing import Literal
import re
from urllib.parse import urlsplit
from .fin_data.adapters.sec_edgar import cik10
from zoneinfo import ZoneInfo


def _cik(value: str) -> str:
    return cik10(value)


def _aware(value: datetime) -> bool:
    return value.tzinfo is not None and value.utcoffset() is not None


@dataclass(frozen=True)
class Evidence:
    cik: str
    accession: str
    filed_date: date
    accepted_at: datetime | None
    source_url: str
    content: str
    content_sha256: str
    start: int
    end: int
    quote: str
    # Permissions apply to the intended use; neither defaults to granted.
    research_allowed: bool = False
    display_allowed: bool = False
    form: str | None = None
    is_simulated: bool = False

    @property
    def evidence_id(self) -> str:
        identity = f'{self.cik}|{self.accession}|{self.content_sha256}|{self.start}|{self.end}'
        return 'ev_' + sha256(identity.encode()).hexdigest()[:24]

    def check(self, as_of: datetime) -> str | None:
        if not _aware(as_of):
            return 'as_of_timezone_required'
        if self.accepted_at is not None:
            if not _aware(self.accepted_at):
                return 'acceptance_timezone_required'
            if self.accepted_at > as_of:
                return 'future_disclosure'
        elif self.filed_date >= as_of.astimezone(ZoneInfo('America/New_York')).date():
            return 'disclosure_time_unknown'
        try:
            issuer = _cik(self.cik)
        except ValueError:
            return 'invalid_cik'
        try:
            url = urlsplit(self.source_url)
            port = url.port
        except (ValueError, TypeError):
            return 'missing_source_identity'
        prefix = f"/Archives/edgar/data/{int(issuer)}/{self.accession.replace('-', '')}"
        if (not re.fullmatch(r'\d{10}-\d{2}-\d{6}', self.accession)
                or url.scheme != 'https' or url.hostname != 'www.sec.gov'
                or not re.fullmatch(re.escape(prefix) + r'/[A-Za-z0-9_-][A-Za-z0-9._-]*', url.path)
                or url.username or url.password
                or port not in (None, 443) or url.query or url.fragment):
            return 'missing_source_identity'
        if self.is_simulated:
            return 'simulated_source'
        if self.research_allowed is not True or self.display_allowed is not True:
            return 'source_permission_missing'
        if sha256(self.content.encode('utf-8')).hexdigest() != self.content_sha256:
            return 'content_hash_mismatch'
        if not (0 <= self.start < self.end <= len(self.content)) or not self.quote.strip() or self.content[self.start:self.end] != self.quote:
            return 'quote_location_mismatch'
        return None


@dataclass(frozen=True)
class Relationship:
    supplier_cik: str
    customer_cik: str | None
    discloser_cik: str
    product: str
    purpose: str
    status: Literal['active', 'terminated']
    evidence: Evidence
    # Identity and relation must be independently checked from disclosure.
    identity_resolved: bool = False
    relation_verified: bool = False
    concentration: Decimal | None = None
    concentration_denominator: str | None = None


@dataclass(frozen=True)
class FilingCoverage:
    """A later supplier filing, examined for this relationship's product.

    Set examined only after examining the relevant disclosure; omission is not
    evidence of termination. A new relation version is supplied separately.
    """
    evidence: Evidence
    product: str
    examined: bool
    mentions_relationship: bool


@dataclass(frozen=True)
class CapexObservation:
    customer_cik: str
    kind: Literal['guidance', 'actual']
    period_start: date
    period_end: date
    purpose: str
    currency: str
    unit: str
    amount: Decimal
    evidence: Evidence
    purpose_verified: bool = False


@dataclass(frozen=True)
class Readthrough:
    signal_id: str
    supplier_cik: str
    customer_cik: str
    product: str
    purpose: str
    kind: str
    period_start: date
    period_end: date
    previous_amount: Decimal
    current_amount: Decimal
    change: Decimal
    change_percent: Decimal | None
    currency: str
    unit: str
    relation_evidence: Evidence
    previous_evidence: Evidence
    current_evidence: Evidence
    limitations: tuple[str, ...] = ('purchase_share_unknown', 'profit_impact_unknown', 'price_impact_unknown')


@dataclass(frozen=True)
class Result:
    readthrough: Readthrough | None
    gaps: tuple[str, ...]


def _key(ev: Evidence) -> tuple[datetime, str]:
    # Date-only materials become available at the end of the SEC local day.
    timestamp = ev.accepted_at.astimezone(timezone.utc) if ev.accepted_at else datetime.combine(ev.filed_date, datetime.max.time(), tzinfo=ZoneInfo('America/New_York')).astimezone(timezone.utc)
    return timestamp, ev.accession


def evaluate_readthrough(*, supplier_cik: str, customer_cik: str, product: str,
                         relations: list[Relationship], coverage: list[FilingCoverage],
                         previous: CapexObservation, current: CapexObservation,
                         as_of: datetime) -> Result:
    """Return a publishable observation only when all three sources qualify.

    All relation versions and examined later filings known to the caller must be
    supplied; the function cannot detect omitted documents or resolve identities.
    """
    if not _aware(as_of):
        return Result(None, ('as_of_timezone_required',))
    try:
        supplier, customer = _cik(supplier_cik), _cik(customer_cik)
    except ValueError:
        return Result(None, ('invalid_cik',))
    if supplier == customer or not product.strip():
        return Result(None, ('invalid_relation_target',))
    eligible = []
    errors = []
    for rel in relations:
        try:
            matches = _cik(rel.supplier_cik) == supplier and rel.customer_cik is not None and _cik(rel.customer_cik) == customer and rel.product == product
            discloser_matches = _cik(rel.discloser_cik) == _cik(rel.evidence.cik) and _cik(rel.discloser_cik) in (supplier, customer)
        except ValueError:
            errors.append('invalid_cik')
            continue
        if not matches:
            continue
        issue = rel.evidence.check(as_of)
        if issue:
            if issue not in ('future_disclosure', 'disclosure_time_unknown'):
                errors.append(issue)
        elif not discloser_matches:
            errors.append('relation_discloser_mismatch')
        elif rel.evidence.form not in ('10-K', '10-K/A'):
            errors.append('relation_form_unsupported')
        else:
            eligible.append(rel)
    if errors:
        return Result(None, tuple(dict.fromkeys(errors)))
    if not eligible:
        return Result(None, ('named_relation_missing',))
    eligible.sort(key=lambda r: _key(r.evidence), reverse=True)
    rel = eligible[0]
    if any(_key(other.evidence) == _key(rel.evidence) and other != rel for other in eligible[1:]):
        return Result(None, ('conflicting_relation_versions',))
    if rel.identity_resolved is not True or rel.relation_verified is not True:
        return Result(None, ('relationship_unverified',))
    if rel.status != 'active':
        return Result(None, ('relationship_terminated',))
    if not rel.purpose.strip():
        return Result(None, ('relationship_purpose_unknown',))
    if rel.concentration is not None:
        if not rel.concentration.is_finite() or not Decimal(0) <= rel.concentration <= Decimal(1) or not (rel.concentration_denominator or '').strip():
            return Result(None, ('invalid_concentration',))
    for filing in coverage:
        try:
            relevant = _cik(filing.evidence.cik) == _cik(rel.discloser_cik) and filing.product == product
        except ValueError:
            return Result(None, ('invalid_cik',))
        if not relevant or _key(filing.evidence) <= _key(rel.evidence):
            continue
        issue = filing.evidence.check(as_of)
        if issue in ('future_disclosure', 'disclosure_time_unknown'):
            continue
        if issue:
            return Result(None, (issue,))
        if not filing.examined or not filing.mentions_relationship:
            return Result(None, ('later_filing_requires_review',))
    for obs in (previous, current):
        issue = obs.evidence.check(as_of)
        if issue:
            return Result(None, (issue,))
        if obs.evidence.form not in ('8-K', '8-K/A', '10-Q', '10-Q/A', '10-K', '10-K/A'):
            return Result(None, ('capex_form_unsupported',))
        try:
            if _cik(obs.customer_cik) != customer or _cik(obs.evidence.cik) != customer:
                return Result(None, ('capex_customer_mismatch',))
            if not isinstance(obs.amount, Decimal) or not obs.amount.is_finite() or obs.amount < 0:
                return Result(None, ('invalid_capex_amount',))
        except (ValueError, InvalidOperation):
            return Result(None, ('invalid_capex_amount',))
        if obs.period_start > obs.period_end:
            return Result(None, ('invalid_period',))
        if obs.purpose_verified is not True or not obs.purpose.strip() or obs.purpose != rel.purpose:
            return Result(None, ('purpose_not_matched',))
    if previous.kind not in ('guidance', 'actual') or previous.kind != current.kind:
        return Result(None, ('capex_kind_mismatch',))
    if not previous.currency.strip() or not previous.unit.strip() or previous.currency != current.currency or previous.unit != current.unit:
        return Result(None, ('currency_or_unit_mismatch',))
    if (_key(previous.evidence)[0] > _key(current.evidence)[0]
            or (previous.kind == 'guidance' and _key(previous.evidence)[0] == _key(current.evidence)[0])):
        return Result(None, ('observation_order_invalid',))
    if previous.kind == 'guidance':
        if (previous.period_start, previous.period_end) != (current.period_start, current.period_end):
            return Result(None, ('guidance_period_mismatch',))
    else:
        if any(obs.period_end > obs.evidence.filed_date for obs in (previous, current)):
            return Result(None, ('actual_period_not_ended_at_disclosure',))
        # Require equivalent, non-overlapping periods one calendar year apart.
        if not (previous.period_start.month == current.period_start.month and previous.period_start.day == current.period_start.day and previous.period_end.month == current.period_end.month and previous.period_end.day == current.period_end.day and current.period_start.year == previous.period_start.year + 1 and current.period_end.year == previous.period_end.year + 1 and previous.period_end < current.period_start):
            return Result(None, ('actual_period_not_comparable',))
    delta = current.amount - previous.amount
    if delta == 0:
        return Result(None, ('no_change',))
    signal_key = '|'.join((supplier, customer, product, rel.purpose, current.kind,
                           str(current.period_start), str(current.period_end)))
    signal_id = 'supply_' + sha256(signal_key.encode()).hexdigest()[:24]
    return Result(Readthrough(signal_id, supplier, customer, product, rel.purpose, current.kind,
                              current.period_start, current.period_end, previous.amount, current.amount, delta,
                              delta / previous.amount * 100 if previous.amount else None,
                              current.currency, current.unit, rel.evidence, previous.evidence,
                              current.evidence), ())
