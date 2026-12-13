"""Point-in-time fallback for quarterly common dividends in authorized filings.

The application supplies a trusted, server-side capture. The document body is
untrusted data: it cannot grant permissions, select an issuer, or trigger I/O.
No on-demand search, price estimation or annualization takes place here.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
from typing import Any, Mapping
from urllib.parse import urlsplit

from .research_dividends import declared_periods, declared_quarter, is_q4_bridge

_FIELD = "dividends_per_share_annual_usd"
_DAY = timedelta(days=1)
_FORMS = {"10-K", "10-K/A", "10-Q", "10-Q/A"}
_MONTH = (r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
          r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?")
_DATE = rf"(?:{_MONTH} \d{{1,2}}(?:,? \d{{4}})?|\d{{4}}-\d{{2}}-\d{{2}})"
_AMOUNT = r"(?:(?:US\s*)?\$\s*\d+(?:\.\d+)?|USD\s+\d+(?:\.\d+)?|\d+(?:\.\d+)?\s+cents?)"
_PER_SHARE = r"(?:per|a|for each) (?:common )?share\b(?: of (?:its |the company['’]s )?common stock)?"
_DIRECT = re.compile(
    r"\b(?:declared|declares|approved|approves) (?:an? |the |its |the company['’]s )?"
    r"(?P<basis>(?:(?:regular|ordinary|special|quarterly|cash|common stock|common) ){1,5})"
    rf"dividend (?:of |in the amount of |at a rate of )?(?P<amount>{_AMOUNT}) {_PER_SHARE}", re.I)
_RAISE = re.compile(
    r"\bapproved [^.;]{0,85}?dividend increase,? (?:raising|increasing) (?:its |the )?quarterly (?:cash )?"
    rf"dividend [^;]{{0,55}}?\bfrom {_AMOUNT} to (?P<amount>{_AMOUNT}) {_PER_SHARE}", re.I)
_FORBIDDEN_CONTEXT = re.compile(
    r"\b(?:not|never|might|may|will|would|could|expect(?:ed|s)?|propos(?:e|al|ed)|if|hypothetical|"
    r"preferred|class [A-Z]|CAD|AUD|NZD|CNY|EUR|GBP|Canadian|Australian|Hong Kong|Singapore)\b", re.I)
_DATE_LABELS = {
    "payable_on": r"(?:payable|will be paid)(?: on)? ",
    "record_on": r"(?:of record|record date)(?: (?:as of|on|at|of|is|the|company|close|business)){0,12} ",
    "ex_dividend_on": r"ex[- ]dividend (?:date )?(?:(?:of|is|on) )?",
}


class _VisibleText(HTMLParser):
    def __init__(self, strict_blocks: bool):
        super().__init__()
        self.strict_blocks = strict_blocks
        self.hidden: list[str] = []
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "template", "noscript", "head", "title", "nav", "footer", "ix:hidden"}:
            self.hidden.append(tag)
        elif tag in {"p", "li", "br", "div", "tr", "td", "hr", "h1", "h2", "h3", "section"}:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if self.hidden and self.hidden[-1] == tag:
            self.hidden.pop()
        if tag in {"p", "li", "div", "tr", "td", "h1", "h2", "h3", "section"}:
            self.parts.append("; " if self.strict_blocks else " ")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def _visible(text: str, *, strict_blocks: bool) -> str:
    parser = _VisibleText(strict_blocks)
    parser.feed(text)
    parser.close()
    return " ".join("".join(parser.parts).split())


def _date(text: str, reference: date, *, preceding: bool = False) -> date:
    if text[:1].isdigit():
        return date.fromisoformat(text)
    parts = text.replace(",", "").split()
    month = "jan feb mar apr may jun jul aug sep oct nov dec".split().index(parts[0][:3].lower()) + 1
    day = int(parts[1])
    if len(parts) > 2:
        return date(int(parts[2]), month, day)
    result = date(reference.year, month, day)
    if preceding and result > reference:
        return result.replace(year=result.year - 1)
    if not preceding and result < reference:
        return result.replace(year=result.year + 1)
    return result


def _visible_day(published_at: str, as_of: datetime) -> date | None:
    if len(published_at) == 10:
        day = date.fromisoformat(published_at)
        return day if day < as_of.date() else None
    published = datetime.fromisoformat(published_at.replace("Z", "+00:00"))
    if published.tzinfo is None or as_of.tzinfo is None:
        raise ValueError("missing_timezone")
    return published.date() if published <= as_of else None


def _validate_origin(doc: Mapping, issuer: Mapping) -> None:
    url = urlsplit(doc["url"])
    if (url.scheme != "https" or not url.hostname or url.username is not None or url.password is not None
            or url.port not in (None, 443) or url.query or url.fragment or "\\" in url.path or ".." in url.path):
        raise ValueError("invalid_source")
    if doc["kind"] == "issuer_release":
        hosts = issuer.get("allowed_hosts")
        if not isinstance(hosts, list) or url.hostname not in hosts:
            raise ValueError("issuer_host")
    elif doc["kind"] in {"sec_filing", "sec_exhibit"}:
        acc = doc["accession"]
        if not re.fullmatch(r"\d{10}-\d{2}-\d{6}", acc):
            raise ValueError("invalid_accession")
        prefix = f"/Archives/edgar/data/{int(issuer['cik'])}/{acc.replace('-', '')}/"
        if (url.hostname not in {"www.sec.gov", "sec.gov"} or not url.path.startswith(prefix)
                or not re.fullmatch(r"[A-Za-z0-9_.-]+", url.path[len(prefix):])):
            raise ValueError("sec_origin")
    else:
        raise ValueError("unknown_source")
    for record in (issuer, doc):
        if (record.get("currency", "USD") != "USD" or record.get("share_class", "common") != "common"
                or record.get("split_basis", issuer.get("split_basis")) != "unadjusted"):
            raise ValueError("basis_mismatch")


def _validate(doc: Mapping, issuer: Mapping) -> None:
    _validate_origin(doc, issuer)
    if not doc["text"] or sha256(doc["text"].encode()).hexdigest() != doc["sha256"]:
        raise ValueError("digest")


def _declaration_day(doc: Mapping, prefix: str, day: date) -> date:
    # A periodic filing may describe an earlier declaration. Never substitute
    # its filing date or the fiscal period end for a missing declaration date.
    dated = re.search(
        rf"(?:^|[,;:] )on ({_DATE}),? (?:the |our |its )?(?:board(?: of directors)?|company|directors) $",
        prefix, re.I)
    if dated:
        return _date(dated[1], day, preceding=True)
    if re.search(rf"\bon {_DATE}\b", prefix, re.I):
        raise ValueError("ambiguous_declaration_date")
    if doc["kind"] == "issuer_release":
        return day
    raise ValueError("missing_declaration_date")


def _extract(doc: Mapping, issuer: Mapping, day: date) -> list[dict]:
    text = _visible(doc["text"], strict_blocks=doc["kind"] != "issuer_release")
    events = []
    for pattern in (_DIRECT, _RAISE):
        for match in pattern.finditer(text):
            prefix = re.split(r"[!?;] |\.(?! \d) ", text[:match.start()][-165:])[-1]
            suffix = text[match.end():match.end() + 345]
            if (_FORBIDDEN_CONTEXT.search(re.sub(r"\bMay (?=\d)", "", prefix, flags=re.I))
                    or re.match(r" (?:of (?:its )?)?(?:preferred|class [a-z])\b", suffix, re.I)):
                continue
            basis = match.groupdict().get("basis", "quarterly").lower()
            special = "special" in basis
            if not special and "quarterly" not in basis:
                continue
            try:
                declared = _declaration_day(doc, prefix, day)
            except ValueError:
                # SEC filings can describe several events. Never borrow
                # another section's publication date for an undated mention.
                continue
            if declared > day:
                raise ValueError("future_declaration")
            raw = match["amount"]
            value = Decimal(re.search(r"\d+(?:\.\d+)?", raw)[0])
            if "cent" in raw.lower():
                value /= 100
            # Stop at a following declaration rather than borrowing its dates.
            tail = re.split(r"\b(?:declared|declares|approved|approves)\b", suffix, maxsplit=1, flags=re.I)[0]
            dates = {}
            for name, label in _DATE_LABELS.items():
                found = re.search(rf"\b{label}({_DATE})\b", tail, re.I)
                parsed = _date(found[1], declared) if found else None
                dates[name] = parsed.isoformat() if parsed else None
            if (dates["payable_on"] and (dates["payable_on"] < declared.isoformat()
                    or (dates["record_on"] and dates["record_on"] > dates["payable_on"]))):
                raise ValueError("inconsistent_dates")
            events.append({
                "symbol": issuer["symbol"], "cik": str(issuer["cik"]).zfill(10),
                "kind": doc["kind"], "source_id": "declaration:" + doc["sha256"],
                "sha256": doc["sha256"], "url": doc["url"], "accession": doc.get("accession"),
                "published_at": doc["published_at"], "declared_on": declared.isoformat(),
                "amount": str(value), "currency": "USD", "share_class": "common",
                "dividend_type": "special" if special else "regular", "split_basis": "unadjusted",
                "location": f"normalized_text:{match.start()}-{match.end()}",
                "supersedes_sha256": doc.get("supersedes_sha256"), **dates,
            })
    return events


def _window(snap: Any, end: date, cutoff: date) -> list[tuple[date, date]]:
    """Infer fiscal boundaries from operating statements, not calendar months."""
    starts: dict[date, set[date]] = {}
    annuals, interim = set(), set()
    for line in ("revenue", "eps_diluted", "shares_diluted", "operating_income", "common_dividends_per_share_declared"):
        for tag in snap.facts_by_line.get(line, {}).values():
            for rows in tag.values():
                for row in rows:
                    try:
                        first, last, filed = (date.fromisoformat(row[k]) for k in ("start", "end", "filed"))
                        form = row["form"]
                    except (ValueError, KeyError, TypeError):
                        continue
                    if form not in _FORMS or not row.get("accn") or not last <= end or not last <= filed < cutoff:
                        continue
                    length = (last - first).days
                    if 75 <= length <= 105:
                        starts.setdefault(last, set()).add(first)
                    elif 330 <= length <= 380 and form.startswith("10-K"):
                        annuals.add((first, last, form))
                    elif 250 <= length <= 290 and form.startswith("10-Q"):
                        interim.add((first, last, form))
    for first, last, form in annuals:
        for qstart, qend, qform in interim:
            if first == qstart and is_q4_bridge(first, qend, last, form, qform):
                starts.setdefault(last, set()).add(qend + _DAY)
    cursor, window = end, []
    for _ in range(4):
        options = starts.get(cursor)
        if not options or len(options) != 1:
            raise ValueError("unverified_fiscal_calendar")
        start = next(iter(options))
        window.append((start, cursor))
        cursor = start - _DAY
    if not 340 <= (end - cursor).days <= 380:
        raise ValueError("invalid_fiscal_span")
    return window[::-1]


def _quarter_events(events: list[dict]) -> tuple[Decimal | None, Decimal]:
    """A source revision replaces only the matching original event."""
    index = {r["sha256"]: r for r in events}
    for row in events:
        previous = row["supersedes_sha256"]
        if previous is None:
            continue
        prior = index.get(previous)
        if (not prior or row["declared_on"] != prior["declared_on"]
                or row["dividend_type"] != prior["dividend_type"]
                or row["published_at"][:10] <= prior["published_at"][:10]):
            raise ValueError("ambiguous_revision")
        prior["status"] = "superseded"
    amounts = {}
    for row in events:
        if row.get("status") == "superseded":
            continue
        key = row["dividend_type"]
        old = amounts.get(key)
        if old:
            if (Decimal(row["amount"]) != Decimal(old["amount"]) or row["declared_on"] != old["declared_on"]
                    or any(row[k] and old[k] and row[k] != old[k] for k in _DATE_LABELS)):
                raise ValueError("contradictory_declarations")
            row["status"] = "duplicate"
        else:
            amounts[key] = row
            row["status"] = "included" if key == "regular" else "special"
    regular = Decimal(amounts["regular"]["amount"]) if "regular" in amounts else None
    special = Decimal(amounts["special"]["amount"]) if "special" in amounts else Decimal(0)
    return regular, special


def _permitted(permissions) -> bool:
    return isinstance(permissions, dict) and all(permissions.get(k) is True for k in ("use", "store", "display"))


def _resolve(values: dict, snap: Any, end: date, as_of: datetime, issuer: Mapping) -> dict:
    if not _permitted(issuer.get("permissions")):
        return {**values, "declaration_gaps": ["declaration_source_blocked"]}
    events = []
    blocked = False
    export = issuer["permissions"].get("export") is True
    for doc in issuer["documents"]:
        permissions = doc.get("permissions", issuer["permissions"])
        if not _permitted(permissions):
            blocked = True
            continue
        day = _visible_day(doc["published_at"], as_of)
        if day is None:
            continue
        _validate(doc, issuer)
        found = _extract(doc, issuer, day)
        if found:
            events.extend(found)
            export &= permissions.get("export") is True
    if not events:
        reason = "declaration_source_blocked" if blocked else "no_verified_declarations"
        return values if values["dps"] is not None else {**values, "declaration_gaps": [reason]}
    window = _window(snap, end, as_of.date())
    events = [r for r in events if r["declared_on"] >= window[0][0].isoformat()]
    events.sort(key=lambda r: (r["declared_on"], r["published_at"], r["sha256"]))
    for event in events:
        if event["declared_on"] > end.isoformat():
            event["status"] = "post_period"

    periods = declared_periods(snap, end, as_of.date())
    total, accessions, gaps = Decimal(0), [], []
    for start, stop in window:
        selected = [r for r in events if start.isoformat() <= r["declared_on"] <= stop.isoformat()]
        for row in selected:
            row["period_end"] = stop.isoformat()
        try:
            regular, special = _quarter_events(selected)
            quarter = declared_quarter(periods, stop)
            if quarter:
                if quarter.start != start:
                    raise ValueError("inconsistent_periods")
                if regular is not None and quarter.amount not in (regular, regular + special):
                    raise ValueError("inconsistent_sources")
                if special and regular is None:
                    raise ValueError("unclear_special_dividend")
                if regular is None:
                    regular = quarter.amount
                accessions.extend(quarter.accessions)
                for event in selected:
                    if event["status"] == "included" and not special:
                        event["status"] = "corroborated"
            if regular is None:
                raise ValueError("missing")
            total += regular
        except ValueError as exc:
            gaps.append(f"declaration_{exc}:{stop.isoformat()}")
            for event in selected:
                event["status"] = "unverified"
    sources = dict(values["metric_provenance"])
    ids = list(dict.fromkeys(accessions))
    record = {"source": "declared_dividend_evidence", "accessions": ",".join(ids),
              "unit": "USD/share", "period_end": end.isoformat(),
              "formula": "four contiguous fiscal quarters of regular declared common DPS",
              "events_json": json.dumps(events, sort_keys=True, separators=(",", ":"))}
    if gaps:
        sources.pop(_FIELD, None)
        sources["dividend_evidence_pending"] = record
    else:
        sources[_FIELD] = {**record, "unrounded_usd": str(total)}
    return {
        **values, "metric_provenance": sources, "accessions": list(dict.fromkeys([*values["accessions"], *ids])),
        "dps": None if gaps else str(total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
        "declaration_source_ids": list(dict.fromkeys(e["source_id"] for e in events)),
        "declaration_gaps": [*gaps, "declaration_source_blocked"] if blocked and gaps else gaps,
        "declaration_exportable": export,
    }


def _sec_only(values: dict, snap: Any, end: date, as_of: datetime) -> dict:
    """Explain a missing four-quarter total even when no release package is available."""
    if values.get("dps") is not None or "dividend_evidence_pending" in values.get("metric_provenance", {}):
        return values
    gaps = list(values.get("declaration_gaps", []))
    try:
        window = _window(snap, end, as_of.date())
        periods = declared_periods(snap, end, as_of.date())
        for first, last in window:
            try:
                quarter = declared_quarter(periods, last)
                if not quarter:
                    gaps.append(f"declaration_missing:{last}")
                elif quarter.start != first:
                    gaps.append(f"declaration_inconsistent_periods:{last}")
            except ValueError:
                gaps.append(f"declaration_conflicting_declared_quarter:{last}")
    except (ValueError, TypeError, KeyError, AttributeError, ArithmeticError):
        gaps.append("declaration_fiscal_calendar_unverified")
    return {**values, "declaration_gaps": gaps}


def supplement_declared_dividends(values: dict, snap: Any, period_end: date, cutoff: datetime,
                                 *, account_id: str, evidence: dict | None = None) -> dict:
    """Merge a configured evidence package into the selected company's metrics.

    This entry point receives a server-controlled package or local manifest,
    never a path, a host allowlist, or a permission claim from user input.
    Missing configuration preserves the original SEC-only result.
    """
    try:
        if evidence is None:
            path = os.getenv("FORESIGHTNINE_DIVIDEND_EVIDENCE_FILE")
            if not path:
                return _sec_only(values, snap, period_end, cutoff)
            evidence = json.loads(Path(path).read_bytes())
        issuers = [issuer for issuer in evidence["issuers"]
                   if ("account_id" not in issuer or issuer["account_id"] == account_id)
                   and str(issuer["cik"]).zfill(10) == str(snap.cik).zfill(10)
                   and issuer["symbol"] == snap.symbol]
        if not issuers:
            return _sec_only(values, snap, period_end, cutoff)
        if len(issuers) != 1:
            raise ValueError("ambiguous_issuer")
        resolved = _resolve(values, snap, period_end, cutoff, issuers[0])
        return _sec_only(resolved, snap, period_end, cutoff)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, ArithmeticError, IndexError):
        # Malformed/unauthorized fallback material cannot overwrite SEC facts.
        return _sec_only({**values, "declaration_gaps": ["declaration_evidence_unverified"]}, snap, period_end, cutoff)
