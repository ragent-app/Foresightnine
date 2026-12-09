"""Point-in-time selection of SEC periodic submissions, including archive pages."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Mapping

from .sec_edgar import cik10
from .sec_events.pacing import (
    RawSubmissionRow, SecPacingError, _extract_rows_from_columnar,
    _parse_date, _SAFE_SUBMISSIONS_FILE_RE, sec_get_json,
)


@dataclass(frozen=True)
class PeriodicSelection:
    row: RawSubmissionRow | None
    status: str
    gaps: tuple[str, ...] = ()
    pages_fetched: int = 0


def earnings_submission_rows(cik: str, submissions: Any, *, period_start: date, as_of: date | None,
                             user_agent: str | None = None, limiter: Any = None, policy: Any = None,
                             transport: Any = None, stream_transport: Any = None,
                             max_pages: int = 20) -> tuple[list[dict[str, Any]], list[str]]:
    """Collect 8-K candidates over the target window, including SEC archive pages.

    A failed potentially relevant page makes the selection incomplete. Known
    non-2.02 filings do not consume the earnings adapter's candidate limit.
    """
    cik = cik10(cik)
    gaps: list[str] = []
    if isinstance(submissions, Mapping):
        filings = submissions.get('filings') or {}
        recent = filings.get('recent') if isinstance(filings, Mapping) else None
        rows, _ = _extract_rows_from_columnar(cik, recent if isinstance(recent, Mapping) else {})
        files = filings.get('files') if isinstance(filings, Mapping) else None
        attempts = 0
        if isinstance(files, list):
            for entry in files:
                if not isinstance(entry, Mapping):
                    gaps.append('earnings_submissions_invalid_page_metadata')
                    continue
                start, end = _parse_date(entry.get('filingFrom')), _parse_date(entry.get('filingTo'))
                if (end and end < period_start) or (as_of and start and start > as_of):
                    continue
                name = entry.get('name')
                if not isinstance(name, str) or not _SAFE_SUBMISSIONS_FILE_RE.fullmatch(name):
                    gaps.append('earnings_submissions_invalid_page_name')
                    continue
                if attempts >= max_pages:
                    gaps.append('earnings_submissions_pagination_cap_reached')
                    break
                attempts += 1
                try:
                    page, _ = sec_get_json(f'https://data.sec.gov/submissions/{name}', category='filings',
                        user_agent=user_agent, limiter=limiter, policy=policy, transport=transport,
                        stream_transport=stream_transport, large=True)
                except SecPacingError as error:
                    gaps.append(f'earnings_submissions_page_failed:{name}:{error.reason}')
                    continue
                if not isinstance(page, Mapping) or not isinstance(page.get('accessionNumber'), list):
                    gaps.append(f'earnings_submissions_page_invalid:{name}')
                    continue
                page_rows, _ = _extract_rows_from_columnar(cik, page)
                rows.extend(page_rows)
    else:
        rows = list(getattr(submissions, 'rows', []) or [])
        gaps.extend(getattr(submissions, 'gaps', []) or [])
    selected = [r for r in rows if r.form.upper().removesuffix('/A') == '8-K'
                and r.filed_at >= period_start and (as_of is None or r.filed_at <= as_of)
                and (r.items is None or '2.02' in r.items)]
    return ([{'accession': r.accession, 'form': r.form, 'filed_at': r.filed_at,
              'accepted_at': r.accepted_at, 'period_of_report': r.period_of_report,
              'primary_document_url': r.primary_document_url, 'index_url': r.index_url,
              'description': r.description, 'items': r.items} for r in selected], gaps)


def select_periodic_rows(rows: list[RawSubmissionRow], *, as_of: date | datetime | None = None,
                         forms: tuple[str, ...] = ("10-Q", "10-K", "20-F")) -> RawSubmissionRow | None:
    cutoff_date = as_of.date() if isinstance(as_of, datetime) else as_of
    cutoff_time = as_of if isinstance(as_of, datetime) else None
    if cutoff_time is not None and cutoff_time.tzinfo is None:
        cutoff_time = cutoff_time.replace(tzinfo=timezone.utc)
    eligible = []
    for row in rows:
        if row.form.upper().removesuffix('/A') not in forms:
            continue
        if cutoff_date and row.filed_at > cutoff_date:
            continue
        if cutoff_time:
            if row.accepted_at is not None and row.accepted_at > cutoff_time:
                continue
            if row.filed_at == cutoff_date and row.accepted_at is None:
                continue
        eligible.append(row)
    return max(eligible, key=lambda r: (r.filed_at, r.accepted_at or datetime.min.replace(tzinfo=timezone.utc), r.accession), default=None)


def select_periodic_submissions(cik: str, submissions: Any, *, as_of: date | datetime | None = None,
                                forms: tuple[str, ...] = ("10-Q", "10-K", "20-F"),
                                user_agent: str | None = None, limiter: Any = None, policy: Any = None,
                                transport: Any = None, stream_transport: Any = None,
                                max_pages: int = 20) -> PeriodicSelection:
    """Read only archive pages capable of containing a newer eligible filing.

    Missing or failed relevant pages make the selection partial, never authoritative.
    """
    cik = cik10(cik)
    cutoff = as_of.date() if isinstance(as_of, datetime) else as_of
    if isinstance(submissions, Mapping):
        filings = submissions.get('filings') or {}
        recent = filings.get('recent') if isinstance(filings, Mapping) else None
        rows, _ = _extract_rows_from_columnar(cik, recent if isinstance(recent, Mapping) else {})
        files = filings.get('files') if isinstance(filings, Mapping) else None
        gaps: list[str] = []
    else:
        rows = list(getattr(submissions, 'rows', []) or [])
        files = None
        gaps = list(getattr(submissions, 'gaps', []) or [])
    selected = select_periodic_rows(rows, as_of=as_of, forms=forms)
    pages = attempts = 0
    if isinstance(files, list):
        entries = [e for e in files if isinstance(e, Mapping)]
        entries.sort(key=lambda e: _parse_date(e.get('filingTo')) or date.max, reverse=True)
        for entry in entries:
            start, end = _parse_date(entry.get('filingFrom')), _parse_date(entry.get('filingTo'))
            if cutoff and start and start > cutoff:
                continue
            if selected and end and end < selected.filed_at:
                continue
            name = entry.get('name')
            if not isinstance(name, str) or not _SAFE_SUBMISSIONS_FILE_RE.fullmatch(name):
                gaps.append('submissions_page_invalid_name')
                continue
            if attempts >= max_pages:
                gaps.append('submissions_pagination_cap_reached')
                break
            attempts += 1
            try:
                doc, _ = sec_get_json(f'https://data.sec.gov/submissions/{name}', category='filings',
                    user_agent=user_agent, limiter=limiter, policy=policy, transport=transport,
                    stream_transport=stream_transport, large=True)
                pages += 1
            except SecPacingError as error:
                gaps.append(f'submissions_page_failed:{name}:{error.reason}')
                continue
            if not isinstance(doc, Mapping) or not isinstance(doc.get('accessionNumber'), list):
                gaps.append(f'submissions_page_invalid:{name}')
                continue
            page_rows, _ = _extract_rows_from_columnar(cik, doc)
            rows.extend(page_rows)
            selected = select_periodic_rows(rows, as_of=as_of, forms=forms)
    return PeriodicSelection(selected, 'partial' if gaps else ('ok' if selected else 'no_periodic_filing'), tuple(gaps), pages)
