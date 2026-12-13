"""Build a new-period bank bundle only from verifiable earnings-release table cells."""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
import re
from typing import Any, Callable

from .fin_data.adapters.sec_deep import EarningsReleasePeriod
from .research_continuous import CompanyFactBundleRef, MetricDatum
from .research_bank_versions import BANK_DISCLOSURE_VERSION

_DATE = re.compile(r"\b(?:[A-Za-z]{3,9}\.?\s+\d{1,2},?\s+\d{4}|\d{4}-\d{1,2}-\d{1,2}|\d{1,2}/\d{1,2}/\d{4})\b")
_FIELDS = {'tbvps_usd': ('tbvps_reported_usd', 'USD/share'), 'rotce_q_pct': ('rotce_pct', '%'),
           'cet1_std_pct': ('cet1_pct', '%'), 'dividends_per_share_annual_usd': ('dividends_per_share_annual_usd', 'USD/share')}


def verified_existing_bank_metric_provenance(disclosure: Any, tbvps: str | None, rotce: str | None) -> dict[str, dict[str, str]]:
    """Attach evidence only to the verified reported values actually selected."""
    if disclosure.schema_version != BANK_DISCLOSURE_VERSION:
        return {}
    bridge = disclosure.tbvps_bridge
    candidates = (
        ('tbvps_reported_usd', tbvps, getattr(bridge, 'tbvps_reported_usd', None),
         getattr(bridge, 'tbvps_reported_verified', False), getattr(bridge, 'tbvps_reported_provenance', {}), 'USD/share'),
        ('rotce_pct', rotce, getattr(disclosure, 'rotce_q_reported_pct', None),
         getattr(disclosure, 'rotce_q_verified', False), getattr(disclosure, 'rotce_q_provenance', {}), 'percent'),
    )
    accession = getattr(disclosure, 'earnings_8k_accession', None)
    cik = str(disclosure.cik)
    if not accession or not cik.isdecimal():
        return {}
    prefix = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/"
    result = {}
    for field, selected, reported, verified, evidence, unit in candidates:
        try:
            matches = selected is not None and reported is not None and Decimal(selected) == Decimal(reported)
        except (InvalidOperation, TypeError, ValueError):
            matches = False
        if (not verified or not matches or not isinstance(evidence, dict)
            or evidence.get('source') != '8k_supplement' or evidence.get('accession') != accession
            or evidence.get('period_end') != disclosure.period_end_date or evidence.get('unit') != unit
            or not str(evidence.get('url', '')).startswith(prefix)
            or not all(evidence.get(k) for k in ('exhibit', 'row', 'column', 'raw_value', 'unit_evidence'))
            or (unit == 'USD/share' and not evidence.get('scale_evidence'))):
            continue
        result[field] = {str(k): str(v) for k, v in evidence.items()}
    return result


def _date_token(value: str) -> date | None:
    value = re.sub(r'(?i)^sept(?=\s)', 'Sep', value.replace(',', '').replace('.', ''))
    for fmt in ('%B %d %Y', '%b %d %Y', '%Y-%m-%d', '%m/%d/%Y'):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            pass
    return None


def extract_verified_new_release(period: EarningsReleasePeriod | None, cik: str, old_period_end: str,
                                 extractor: Callable[[EarningsReleasePeriod, date], dict[str, Any]]) -> dict[str, Any] | None:
    """Extract only explicit later dates, then require the existing cell-level verifier."""
    if period is None or not cik.isdecimal() or not re.fullmatch(r'\d{10}-\d{2}-\d{6}', period.accession):
        return None
    try:
        old_end = date.fromisoformat(old_period_end)
    except ValueError:
        return None
    dates: set[date] = set()
    for ex in (period.ex99_1, period.ex99_2, period.ex99_3):
        if not ex or ex.is_image_deck:
            continue
        for table in ex.tables:
            # Only column headers or a leading date row tied to a nearby
            # multi-period header can establish the reporting period. Dates
            # in narrative/metric rows (e.g. dividend record dates) cannot.
            rows = [table.headers, *table.header_rows]
            for index, row in enumerate(table.rows[:8]):
                following = table.rows[index + 1:index + 5]
                has_period_columns = any(
                    sum(bool(re.fullmatch(r"(?i)(?:[a-z]{3,9}\.?)\s+\d{1,2},?\s*(?:\d{4})?|(?:q[1-4]|[1-4]q)\s*['’]?\d{2,4}", cell.strip())) for cell in later) >= 2
                    for later in following
                )
                nonempty = [cell.strip() for cell in row if cell.strip()]
                explicit_date_columns = len(nonempty) >= 2 and all(_DATE.fullmatch(cell) for cell in nonempty)
                if explicit_date_columns or (has_period_columns and len(nonempty) == 1 and _DATE.fullmatch(nonempty[0])):
                    rows.append(row)
            for row in rows:
                for cell in row:
                    for match in [_DATE.fullmatch(cell.strip())]:
                        if not match:
                            continue
                        found = _date_token(match.group())
                        if found and old_end < found <= period.filed_at:
                            dates.add(found)
    prefix = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{period.accession.replace('-', '')}/"
    exhibit_hashes = {ex.url: ex.content_sha256 for ex in (period.ex99_1, period.ex99_2, period.ex99_3) if ex}
    for end in sorted(dates, reverse=True):
        metrics = extractor(period, end)
        verified = {}
        for key, (_, unit) in _FIELDS.items():
            evidence = metrics.get(key + '_provenance')
            value = metrics.get(key)
            if (value is None or not isinstance(evidence, dict) or evidence.get('accession') != period.accession
                or evidence.get('period_end') != end.isoformat() or not str(evidence.get('url', '')).startswith(prefix)
                or evidence.get('url') not in exhibit_hashes
                or not all(evidence.get(k) for k in ('exhibit', 'row', 'column', 'raw_value', 'unit_evidence'))
                or evidence.get('unit') != ('USD/share' if unit == 'USD/share' else 'percent')
                or (unit == 'USD/share' and not evidence.get('scale_evidence'))):
                continue
            if key == 'dividends_per_share_annual_usd':
                try:
                    start = date.fromisoformat(evidence['period_start'])
                except (KeyError, ValueError, TypeError):
                    continue
                if evidence.get('dividend_basis') != 'declared' or not 364 <= (end - start).days <= 365:
                    continue
            verified[key] = {'value': str(value), 'provenance': {**evidence, 'exhibit_content_sha256': exhibit_hashes[evidence['url']]}}
        if verified:
            return {'accession': period.accession, 'filed_at': period.filed_at.isoformat(),
                    'accepted_at': period.accepted_at.isoformat() if period.accepted_at else None,
                    'period_end': end.isoformat(), 'metrics': verified}
    return None


def bundle_from_verified_release(base: CompanyFactBundleRef, release: dict[str, Any] | None, as_of: str) -> CompanyFactBundleRef | None:
    """Do not carry older-period metrics into the newer reporting period."""
    if not release:
        return None
    try:
        cutoff = datetime.fromisoformat(as_of.replace('Z', '+00:00'))
        if cutoff.tzinfo is None:
            cutoff = cutoff.replace(tzinfo=timezone.utc)
        filed = date.fromisoformat(release['filed_at'])
        accepted = datetime.fromisoformat(release['accepted_at']) if release.get('accepted_at') else None
        if accepted and accepted.tzinfo is None:
            accepted = accepted.replace(tzinfo=timezone.utc)
        if (accepted and accepted > cutoff) or (not accepted and filed >= cutoff.date()):
            return None
        metrics = release['metrics']
        accession = release['accession']
        end = release['period_end']
        source_id = f'sec:{base.cik}:{accession}'
        entries = []
        values = {}
        metric_provenance = {}
        for key, (field, unit) in _FIELDS.items():
            if key not in metrics:
                continue
            entry = metrics[key]
            provenance = entry['provenance']
            values[field] = entry['value']
            metric_provenance[field] = {str(k): str(v) for k, v in provenance.items()}
            entries.append(MetricDatum(name=field, value=entry['value'], unit=unit, currency='USD' if unit == 'USD/share' else None,
                period_label=end, definition=f"{provenance['row']} — {provenance['column']}"[:240], source_id=source_id,
                quotation=str(provenance['raw_value'])[:1000], location=f"{provenance['url']} ({provenance['exhibit']})"[:240]))
        if not entries:
            return None
    except (KeyError, TypeError, ValueError):
        return None
    digest = sha256(json.dumps(release, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return CompanyFactBundleRef(entity_id=base.entity_id, cik=base.cik, symbol=base.symbol, company_name=base.company_name,
        sector_plugin=base.sector_plugin, accession=accession, form_type='8-K', period_end_date=end, period_label=end,
        disclosed_at=release.get('accepted_at') or release['filed_at'], obtained_at=base.obtained_at,
        source_cached_at=base.source_cached_at, historical_reconstruction=base.historical_reconstruction, source_ids=[source_id],
        content_sha256=digest, operating_metrics=entries, metric_provenance=metric_provenance, valuation_model='bank_total_return_v1',
        tbvps_reported_basis='reported_market_convention' if 'tbvps_reported_usd' in values else None,
        open_gaps=[f'{field}_unavailable' for field in ('tbvps_reported_usd', 'rotce_pct', 'cet1_pct') if field not in values]
                  + ([] if 'dividends_per_share_annual_usd' in values else ['dividends_per_share_annual_unavailable'])
                  + ['cet1_reg_min_pct_unavailable', 'nii_q_usd_unavailable'],
        **values)
