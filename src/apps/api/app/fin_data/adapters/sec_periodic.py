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


def _periodic_evidence_key(cik: str) -> str:
    return f"periodic-selection:{cik10(cik)}"


def store_verified_periodic_selection(cache: Any, cik: str, cutoff: datetime, selection: PeriodicSelection, *, source_sha256: str) -> None:
    """Persist only a complete selection with a known SEC acceptance instant."""
    row = selection.row
    if cache is None or not source_sha256 or selection.status != 'ok' or selection.gaps or row is None or row.accepted_at is None or row.period_of_report is None:
        return
    if cutoff.tzinfo is None:
        cutoff = cutoff.replace(tzinfo=timezone.utc)
    if row.accepted_at > cutoff:
        return
    receipt = {
        'schema': 'sec-periodic-selection-v1', 'cik': cik10(cik),
        'cutoff': cutoff.astimezone(timezone.utc).isoformat(), 'status': 'ok',
        'source': f'https://data.sec.gov/submissions/CIK{cik10(cik)}.json', 'source_sha256': source_sha256,
        'accession': row.accession, 'form': row.form,
        'filed_at': row.filed_at.isoformat(), 'accepted_at': row.accepted_at.isoformat(),
        'period_of_report': row.period_of_report.isoformat(),
    }
    key = _periodic_evidence_key(cik)
    existing = cache.get(key)
    receipts = list(existing.get('receipts', [])) if isinstance(existing, Mapping) else []
    matching = [r for r in receipts if isinstance(r, Mapping) and r.get('accession') == row.accession]
    if matching and max(str(r.get('cutoff') or '') for r in matching) >= receipt['cutoff']:
        return
    receipts = [r for r in receipts if isinstance(r, Mapping) and r.get('accession') != row.accession]
    receipts.append(receipt)
    receipts.sort(key=lambda r: str(r.get('cutoff') or ''), reverse=True)
    cache.put(key, {'schema': 'sec-periodic-coverage-v1', 'receipts': receipts[:32]})


def load_verified_periodic_selection(cache: Any, cik: str, cutoff: datetime) -> RawSubmissionRow | None:
    """Reuse a selection only between its acceptance and verified coverage end."""
    if cache is None:
        return None
    if cutoff.tzinfo is None:
        cutoff = cutoff.replace(tzinfo=timezone.utc)
    stored = cache.get(_periodic_evidence_key(cik))
    if not isinstance(stored, Mapping) or stored.get('schema') != 'sec-periodic-coverage-v1':
        return None
    rows = stored.get('receipts')
    if not isinstance(rows, list):
        return None
    instant = cutoff.astimezone(timezone.utc)
    candidates = []
    for candidate in rows:
        try:
            accepted = datetime.fromisoformat(candidate['accepted_at'])
            covered = datetime.fromisoformat(candidate['cutoff'])
            if accepted.tzinfo and covered.tzinfo and accepted <= instant <= covered:
                candidates.append((covered, candidate))
        except (TypeError, KeyError, ValueError):
            continue
    if not candidates:
        return None
    row = min(candidates, key=lambda item: item[0])[1]
    if (not isinstance(row, Mapping) or row.get('schema') != 'sec-periodic-selection-v1'
            or row.get('status') != 'ok' or not row.get('source_sha256')):
        return None
    try:
        accepted = datetime.fromisoformat(row['accepted_at'])
        filed = date.fromisoformat(row['filed_at'])
        period = date.fromisoformat(row['period_of_report'])
        accession = row['accession']
        form = row['form']
        if (row.get('cik') != cik10(cik)
                or accepted.tzinfo is None or accepted > cutoff or filed > cutoff.date()
                or not isinstance(accession, str) or not accession or form not in ('10-Q', '10-K', '10-Q/A', '10-K/A')):
            return None
        return RawSubmissionRow(cik=cik10(cik), accession=accession, nodash=accession.replace('-', ''),
                                form=form, filed_at=filed, accepted_at=accepted, period_of_report=period)
    except (KeyError, TypeError, ValueError):
        return None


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
    if isinstance(as_of, datetime) and any(
        r.form.upper().removesuffix('/A') in forms and r.filed_at == cutoff and r.accepted_at is None
        for r in rows
    ):
        gaps.append('periodic_acceptance_unknown_at_cutoff')
    if selected is not None and any(
        r.form.upper().removesuffix('/A') in forms and r.filed_at == selected.filed_at
        and r.accession != selected.accession and r.accepted_at is None
        for r in rows
    ):
        gaps.append('periodic_acceptance_unknown_on_selected_day')
    return PeriodicSelection(selected, 'partial' if gaps else ('ok' if selected else 'no_periodic_filing'), tuple(gaps), pages)
