"""Offline, evidence-bound single-hop supply-chain readthrough kernel.

The caller must independently resolve entities, classify relations and spending
purpose from filings. This module checks provenance and comparability; it does
not infer a relationship, purchasing share, profit or stock-price impact.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Context, Decimal, InvalidOperation, ROUND_HALF_EVEN, localcontext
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
class NamedCounterparty:
    """Name slot in the 10-K and its result from the as-of issuer directory.

    Offsets are relative to the same normalized filing text as Evidence. Each
    supplier in a list has its own span, even when they share an entire quote.
    """
    name: str
    cik: str
    start: int
    end: int
    known_at: datetime
    role: Literal['supplier', 'customer']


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
    named_counterparty: NamedCounterparty | None = None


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
    calendar_evidence: Evidence | None = None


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
    previous_period_start: date | None = None
    previous_period_end: date | None = None
    calendar_evidence: tuple[Evidence, ...] = ()
    original_relationship: Relationship | None = None


@dataclass(frozen=True)
class Result:
    readthrough: Readthrough | None
    gaps: tuple[str, ...]


def _key(ev: Evidence) -> tuple[datetime, str]:
    # Date-only materials become available at the end of the SEC local day.
    timestamp = ev.accepted_at.astimezone(timezone.utc) if ev.accepted_at else datetime.combine(ev.filed_date, datetime.max.time(), tzinfo=ZoneInfo('America/New_York')).astimezone(timezone.utc)
    return timestamp, ev.accession


# A calendar year is unambiguous in an amount statement. A fiscal label needs
# issuer evidence binding that label to dates. Never infer December from "FY".
_YEAR_LABEL = re.compile(r"\b(?P<basis>fiscal(?: year)?\s+|FY\s*|calendar year\s+)(?P<year>\d{4})\b", re.I)
_DATE_TEXT = r"(?:\d{4}-\d{2}-\d{2}|[A-Za-z]{3,9} \d{1,2}, \d{4})"
_RANGE = re.compile(
    rf"(?:Fiscal(?: year)?\s+|FY\s*)(?P<year>\d{{4}})\s+(?:runs|ran|extends) from "
    rf"(?P<start>{_DATE_TEXT}) (?:through|to) (?P<end>{_DATE_TEXT})\.?", re.I,
)
_ANNUAL_HEADER = re.compile(
    rf"Fiscal Year (?P<year>\d{{4}}) Summary Year(?:s)? Ended (?P<end>{_DATE_TEXT}) "
    rf"(?P<prior_end>{_DATE_TEXT})(?: Change)?", re.I,
)


def _calendar_date(text: str) -> date:
    if text[0].isdigit():
        return date.fromisoformat(text)
    for fmt in ("%B %d, %Y", "%b %d, %Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError("unrecognized fiscal date")


def _mapped_period(anchor: Evidence) -> tuple[int, date, date] | None:
    # Accept a complete issuer sentence or a complete annual heading. A
    # substring cut out of a third-party or hypothetical clause is insufficient.
    left = anchor.content[:anchor.start].rstrip(" \t")
    right = anchor.content[anchor.end:].lstrip(" \t")
    if left and left[-1] not in ".!?\n\r":
        return None
    if right and right[0] not in ".!?\n\r" and not anchor.quote.rstrip().endswith("."):
        return None
    text = " ".join(anchor.quote.split())
    match = _RANGE.fullmatch(text)
    if not match:
        # sec_deep renders EDGAR tables in Markdown. Keep the order of the
        # cells, removing only table delimiters before reading the period pair.
        heading = re.sub(r"(?<!\S):?-{3,}:?(?!\S)", " ", anchor.quote.replace("|", " "))
        match = _ANNUAL_HEADER.fullmatch(" ".join(heading.split()))
    if not match:
        return None
    try:
        start = (_calendar_date(match["start"]) if "start" in match.groupdict()
                 else _calendar_date(match["prior_end"]) + timedelta(days=1))
        return int(match["year"]), start, _calendar_date(match["end"])
    except (ValueError, OverflowError):
        return None


def _annual_basis(start: date, end: date) -> str | None:
    if type(start) is not date or type(end) is not date or start > end:
        return None
    length = (end - start).days + 1
    if length in (364, 371):
        return f"{length // 7}_weeks"
    if length not in (365, 366):
        return None
    # Calendar-based reporting years begin on the same month/day each year.
    # Comparing the period's first day with the next handles leap-day year ends.
    if end == date.max:
        return None
    next_start = end + timedelta(days=1)
    if (start.month, start.day) == (next_start.month, next_start.day):
        return "calendar_months"
    return None


def _period_check(
    source: Evidence, start: date, end: date, calendar: Evidence | None, as_of: datetime, kind: str
) -> tuple[int | None, str | None]:
    labels = list(_YEAR_LABEL.finditer(source.quote))
    if len(labels) != 1 or _annual_basis(start, end) is None:
        return None, "fiscal_period_unverified"
    label = labels[0]
    year = int(label["year"])
    if not start.year <= year <= end.year:
        return None, "fiscal_period_mismatch"
    public_day = _key(source)[0].astimezone(ZoneInfo("America/New_York")).date()
    if kind == "actual":
        if end > public_day:
            return None, "actual_period_not_ended_at_disclosure"
        if re.search(r"\b(?:guidance|expects?|forecasts?)\b", source.quote, re.I):
            return None, "capex_kind_mismatch"
    elif kind == "guidance":
        if end < public_day:
            return None, "guidance_after_period_end"
        if not re.search(r"\b(?:guidance|expects?|forecasts?)\b", source.quote, re.I):
            return None, "capex_kind_mismatch"
        if re.search(r"\b(?:prior|previous|former|withdrawn) guidance\b|\b(?:was|were|had been)\b",
                     source.quote, re.I):
            return None, "historical_guidance_reference"
    else:
        return None, "capex_kind_mismatch"
    if label["basis"].lower().startswith("calendar"):
        if calendar is not None or (start, end) != (date(year, 1, 1), date(year, 12, 31)):
            return None, "fiscal_period_mismatch"
        return year, None
    if not isinstance(calendar, Evidence):
        return None, "issuer_calendar_missing"
    error = calendar.check(as_of)
    if error:
        return None, error
    if _cik(calendar.cik) != _cik(source.cik) or calendar.form not in ("10-K", "10-K/A", "10-Q", "10-Q/A", "8-K", "8-K/A"):
        return None, "issuer_calendar_source_mismatch"
    same_accession = calendar.accession == source.accession
    if same_accession:
        if (calendar.filed_date, calendar.accepted_at) != (source.filed_date, source.accepted_at):
            return None, "issuer_calendar_source_mismatch"
        if calendar.source_url == source.source_url and calendar.content_sha256 != source.content_sha256:
            return None, "issuer_calendar_source_mismatch"
    if (_key(calendar)[0] > _key(source)[0]
            or (not same_accession and calendar.filed_date == source.filed_date
                and (calendar.accepted_at is None or source.accepted_at is None))):
        return None, "issuer_calendar_not_known_at_disclosure"
    if _mapped_period(calendar) != (year, start, end):
        return None, "fiscal_period_mismatch"
    return year, None


def _comparable_annual_periods(old_year: int, old_start: date, old_end: date,
                               new_year: int, new_start: date, new_end: date) -> bool:
    return (new_year == old_year + 1 and new_start - old_end == timedelta(days=1)
            and _annual_basis(old_start, old_end) == _annual_basis(new_start, new_end))


def _named_counterparty_gap(relation: Relationship, as_of: datetime) -> str | None:
    evidence = relation.evidence
    name = relation.named_counterparty
    if (name is None or not _aware(name.known_at) or name.known_at > as_of or not name.name.strip()
            or not (evidence.start <= name.start < name.end <= evidence.end)
            or evidence.content[name.start:name.end] != name.name or name.role not in ('customer', 'supplier')):
        return 'relation_counterparty_unverified'
    try:
        discloser, other = _cik(evidence.cik), _cik(name.cik)
        expected_pair = (other, discloser) if name.role == 'supplier' else (discloser, other)
        if (discloser == other or discloser != _cik(relation.discloser_cik)
                or (_cik(relation.supplier_cik), _cik(relation.customer_cik)) != expected_pair):
            return 'relation_identity_mismatch'
    except (TypeError, ValueError):
        return 'relation_identity_mismatch'
    return None


def readthrough_relationship_gap(
    signal: Readthrough, trusted_relation: Relationship | None, as_of: datetime,
) -> str | None:
    """Cross-check the original edge with the independently loaded issuer resolution.

    The trusted row comes from the as-of extraction/verified relation store,
    never from the candidate signal. The role of the submitting company and the
    exact span of its named counterparty determine both ends.
    """
    if trusted_relation is None or signal.original_relationship is None:
        return 'trusted_relation_missing'
    if trusted_relation != signal.original_relationship:
        return 'relation_record_mismatch'
    relation = trusted_relation
    evidence = relation.evidence
    if signal.relation_evidence != evidence or evidence.form not in ('10-K', '10-K/A'):
        return 'relation_source_mismatch'
    gap = evidence.check(as_of)
    if gap:
        return gap
    if relation.status != 'active' or relation.identity_resolved is not True or relation.relation_verified is not True:
        return 'relation_not_verified'
    gap = _named_counterparty_gap(relation, as_of)
    if gap:
        return gap
    if (_cik(relation.supplier_cik), _cik(relation.customer_cik)) != (signal.supplier_cik, signal.customer_cik):
        return 'relation_identity_mismatch'
    if (relation.product, relation.purpose) != (signal.product, signal.purpose):
        return 'relation_application_mismatch'
    return None


def _comparison_filing_gap(previous: Evidence, current: Evidence, kind: str) -> str | None:
    """One SEC accession identifies one filing and acceptance instant."""
    if previous.accession == current.accession:
        if (previous.filed_date, previous.accepted_at) != (current.filed_date, current.accepted_at):
            return 'capex_filing_version_conflict'
        # Evidence.check restricts the archive path to issuer/accession/filename;
        # an explicit default HTTPS port still denotes the same primary document.
        if (previous.source_url.rsplit('/', 1)[-1] == current.source_url.rsplit('/', 1)[-1]
                and previous.content_sha256 != current.content_sha256):
            return 'capex_filing_version_conflict'
    old_time, new_time = _key(previous)[0], _key(current)[0]
    if old_time > new_time or (kind == 'guidance' and old_time == new_time):
        return 'observation_order_invalid'
    return None


def readthrough_period_gap(signal: Readthrough, as_of: datetime) -> str | None:
    """Revalidate the fiscal dates and all calendar anchors before projection."""
    if signal.previous_period_start is None or signal.previous_period_end is None:
        return 'previous_fiscal_period_missing'
    if signal.kind not in ('actual', 'guidance'):
        return 'capex_kind_mismatch'
    calendars = signal.calendar_evidence
    if not isinstance(calendars, tuple) or len(calendars) > 2:
        return 'issuer_calendar_source_mismatch'
    for calendar in calendars:
        if not isinstance(calendar, Evidence):
            return 'issuer_calendar_source_mismatch'
        error = calendar.check(as_of)
        if error:
            return error
    gap = _comparison_filing_gap(signal.previous_evidence, signal.current_evidence, signal.kind)
    if gap:
        return gap
    used = set()
    years = []
    for source, start, end in (
        (signal.previous_evidence, signal.previous_period_start, signal.previous_period_end),
        (signal.current_evidence, signal.period_start, signal.period_end),
    ):
        error = source.check(as_of)
        if error:
            return error
        if _cik(source.cik) != _cik(signal.customer_cik):
            return 'capex_customer_mismatch'
        year, error = _period_check(source, start, end, None, as_of, signal.kind)
        if error == 'issuer_calendar_missing':
            for calendar in calendars:
                candidate, issue = _period_check(source, start, end, calendar, as_of, signal.kind)
                if issue is None:
                    year, error = candidate, None
                    used.add(calendar.evidence_id)
        if error:
            return error
        years.append(year)
    if used != {calendar.evidence_id for calendar in calendars}:
        return 'issuer_calendar_source_mismatch'
    if signal.kind == 'guidance':
        if (signal.previous_period_start, signal.previous_period_end, years[0]) != (
            signal.period_start, signal.period_end, years[1]
        ):
            return 'guidance_period_mismatch'
    elif not _comparable_annual_periods(years[0], signal.previous_period_start, signal.previous_period_end,
                                        years[1], signal.period_start, signal.period_end):
        return 'actual_period_not_comparable'
    return None


@dataclass(frozen=True)
class CapexStatement:
    """Values as printed, before scaling or currency conversion."""
    kind: Literal["guidance", "actual"]
    purpose: str
    currency: str
    unit: str
    amount: Decimal
    year: int
    named_subject: str | None


_PURPOSE = r"(?P<purpose>[A-Za-z][A-Za-z -]{1,95}?)"
_MONEY_YEAR = (
    r"(?P<currency>(?-i:[A-Z]{3})) (?P<amount>(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?) "
    r"(?P<unit>thousand|million|billion) (?:for|in) "
    r"(?:fiscal(?: year)?\s+|FY\s*|calendar year\s+)(?P<year>\d{4})\.?"
)
_ANNUAL_CAPEX = re.compile(
    r"capital expenditures?(?P<guidance> guidance)? for " + _PURPOSE
    + r" (?P<verb>is|are|was|were|totaled) " + _MONEY_YEAR, re.I | re.ASCII,
)
# Named issuers in independently resolved observations use this reporting style.
# Automatic projections use only issuer-voice statements.
_EXPECTED_CAPEX = re.compile(
    r"(?:we (?:now )?expect|the company (?:now )?expects|"
    r"(?P<named>(?-i:[A-Z][A-Za-z0-9&.-]*(?: [A-Z][A-Za-z0-9&.-]*){0,6}) "
    r"(?:Co\.?|Corp\.?|Inc\.?|Ltd\.?|Corporation)) (?:now )?expects) "
    + _PURPOSE + r" capital expenditures? of " + _MONEY_YEAR, re.I | re.ASCII,
)
_UNCERTAIN_CAPEX_PURPOSE = re.compile(
    r"\b(?:if|could|may|might|would|subject to|except|potential|historical|previously|"
    r"not|excluding|estimated|less than|more than|up to|at least|at most)\b", re.I,
)


def parse_annual_capex_statement(source: Evidence) -> CapexStatement | None:
    """Parse one complete, unconditional point-amount statement at its citation."""
    # A number inside a conditional/negated sentence cannot be made affirmative
    # by cropping the citation. A soft line break is not a sentence terminator.
    left = source.content[:source.start].rstrip()
    right = source.content[source.end:].lstrip()
    if left and left[-1] not in ".!?":
        return None
    text = " ".join(source.quote.split())
    if right and not text.endswith(".") and right[0] not in ".!?":
        return None
    match = _ANNUAL_CAPEX.fullmatch(text)
    named_subject = None
    if match:
        kind = "guidance" if match["guidance"] else "actual"
        verbs = ("is", "are") if kind == "guidance" else ("was", "were", "totaled")
        if match["verb"].lower() not in verbs:
            return None
    else:
        match = _EXPECTED_CAPEX.fullmatch(text)
        if not match:
            return None
        kind = "guidance"
        named_subject = match["named"]
    purpose = match["purpose"].strip()
    if _UNCERTAIN_CAPEX_PURPOSE.search(purpose):
        return None
    return CapexStatement(kind, purpose, match["currency"], match["unit"].lower(),
                          Decimal(match["amount"].replace(",", "")), int(match["year"]), named_subject)


def _capex_value_gap(source: Evidence, amount: Decimal, currency: str, unit: str,
                     purpose: str, kind: str, relation: Relationship | None = None) -> str | None:
    if source.form not in ('8-K', '8-K/A', '10-Q', '10-Q/A', '10-K', '10-K/A'):
        return 'capex_form_unsupported'
    terms = parse_annual_capex_statement(source)
    if terms is None:
        return 'capex_statement_unverified'
    if terms.named_subject is not None:
        # A third-person sentence may refer to a company other than the filer.
        # Use the independently resolved customer name, as known at disclosure.
        published_at = _key(source)[0]
        name = relation.named_counterparty if relation is not None else None
        if (name is None or name.role != 'customer' or relation.status != 'active'
                or relation.identity_resolved is not True or relation.relation_verified is not True
                or relation.evidence.form not in ('10-K', '10-K/A') or relation.evidence.check(published_at)
                or _named_counterparty_gap(relation, published_at)
                or _cik(name.cik) != _cik(source.cik)
                or name.name.casefold() != terms.named_subject.casefold()):
            return 'capex_issuer_unverified'
    if not isinstance(amount, Decimal) or not amount.is_finite() or terms.amount != amount:
        return 'capex_amount_mismatch'
    if (currency, unit) != (terms.currency, terms.unit):
        return 'capex_currency_or_unit_mismatch'
    if purpose != terms.purpose:
        return 'capex_purpose_mismatch'
    if kind != terms.kind:
        return 'capex_kind_mismatch'
    return None


def _capex_change(previous: Decimal, current: Decimal) -> tuple[Decimal, Decimal | None]:
    # Preserve all disclosed decimal places in subtraction, and use an explicit
    # precision for non-terminating percentages so projections replay identically.
    lowest_exponent = min(previous.as_tuple().exponent, current.as_tuple().exponent)
    precision = max(28, max(previous.adjusted(), current.adjusted()) - lowest_exponent + 2)
    with localcontext(Context(prec=precision, rounding=ROUND_HALF_EVEN)):
        difference = current - previous
    with localcontext(Context(prec=28, rounding=ROUND_HALF_EVEN)):
        percentage = difference / previous * 100 if previous else None
    return difference, percentage


def readthrough_capex_gap(signal: Readthrough, as_of: datetime, trusted_relation: Relationship | None = None) -> str | None:
    """Recheck every source amount and its derived change before projection."""
    gap = readthrough_period_gap(signal, as_of)
    if gap:
        return gap
    for source, amount in ((signal.previous_evidence, signal.previous_amount),
                           (signal.current_evidence, signal.current_amount)):
        gap = _capex_value_gap(source, amount, signal.currency, signal.unit, signal.purpose, signal.kind, trusted_relation)
        if gap:
            return gap
    change, percentage = _capex_change(signal.previous_amount, signal.current_amount)
    if change == 0:
        return 'capex_no_change'
    if not isinstance(signal.change, Decimal) or not signal.change.is_finite() or signal.change != change:
        return 'capex_change_mismatch'
    if percentage is None:
        if signal.change_percent is not None:
            return 'capex_change_percent_mismatch'
    elif (not isinstance(signal.change_percent, Decimal) or not signal.change_percent.is_finite()
          or signal.change_percent != percentage):
        return 'capex_change_percent_mismatch'
    return None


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
    if rel.named_counterparty is not None:
        gap = _named_counterparty_gap(rel, as_of)
        if gap:
            return Result(None, (gap,))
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
        if type(obs.period_start) is not date or type(obs.period_end) is not date or obs.period_start > obs.period_end:
            return Result(None, ('invalid_period',))
        if obs.purpose_verified is not True or not obs.purpose.strip() or obs.purpose != rel.purpose:
            return Result(None, ('purpose_not_matched',))
    if previous.kind not in ('guidance', 'actual') or previous.kind != current.kind:
        return Result(None, ('capex_kind_mismatch',))
    if not previous.currency.strip() or not previous.unit.strip() or previous.currency != current.currency or previous.unit != current.unit:
        return Result(None, ('currency_or_unit_mismatch',))
    gap = _comparison_filing_gap(previous.evidence, current.evidence, previous.kind)
    if gap:
        return Result(None, (gap,))
    if previous.kind == 'guidance':
        if (previous.period_start, previous.period_end) != (current.period_start, current.period_end):
            return Result(None, ('guidance_period_mismatch',))
    else:
        if any(obs.period_end > _key(obs.evidence)[0].astimezone(ZoneInfo('America/New_York')).date() for obs in (previous, current)):
            return Result(None, ('actual_period_not_ended_at_disclosure',))
    years = []
    for obs in (previous, current):
        year, error = _period_check(obs.evidence, obs.period_start, obs.period_end, obs.calendar_evidence, as_of, obs.kind)
        if error:
            return Result(None, (error,))
        value_gap = _capex_value_gap(obs.evidence, obs.amount, obs.currency, obs.unit, obs.purpose, obs.kind, rel)
        if value_gap:
            return Result(None, (value_gap,))
        years.append(year)
    if previous.kind == 'guidance' and years[0] != years[1]:
        return Result(None, ('guidance_period_mismatch',))
    if previous.kind == 'actual' and not _comparable_annual_periods(
        years[0], previous.period_start, previous.period_end, years[1], current.period_start, current.period_end
    ):
        return Result(None, ('actual_period_not_comparable',))
    delta, percentage = _capex_change(previous.amount, current.amount)
    if delta == 0:
        return Result(None, ('no_change',))
    signal_key = '|'.join((supplier, customer, product, rel.purpose, current.kind,
                           str(current.period_start), str(current.period_end)))
    signal_id = 'supply_' + sha256(signal_key.encode()).hexdigest()[:24]
    return Result(Readthrough(signal_id, supplier, customer, product, rel.purpose, current.kind,
                              current.period_start, current.period_end, previous.amount, current.amount, delta,
                              percentage,
                              current.currency, current.unit, rel.evidence, previous.evidence,
                              current.evidence, original_relationship=rel, previous_period_start=previous.period_start,
                              previous_period_end=previous.period_end,
                              calendar_evidence=tuple(dict.fromkeys(anchor for anchor in
                                  (previous.calendar_evidence, current.calendar_evidence) if anchor is not None))), ())
