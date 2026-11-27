"""Select the latest reported or reconstructible FFO/AFFO denominator, retaining its evidence."""
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import date, timedelta, timezone
from decimal import Decimal
from typing import Any

from .research_clock import us_equity_instant

Fact = Mapping[str, Any]
Period = tuple[date, date]


def _public_time(value: str):
    return us_equity_instant(value).astimezone(timezone.utc)


def _filing_available(row: Fact) -> bool:
    original = row.get('filing_published_at')
    if not original:
        return True
    try:
        return _public_time(original) <= _public_time(row['published_at'])
    except (ValueError, TypeError):
        return False


def valuation_issuer_rows(rows: Sequence[Fact], price: Fact) -> list[Fact]:
    """Use one evidenced issuer across earnings, NAV and debt inputs."""
    def issuer(value: Any) -> str | None:
        token = str(value)
        return token.zfill(10) if token.isascii() and token.isdigit() and len(token) <= 10 and int(token) else None

    rows = [r for r in rows if _filing_available(r)]
    quoted = price.get('cik')
    identified = {issuer(r['cik']) for r in rows if r.get('cik') is not None}
    if quoted is not None:
        target = issuer(quoted)
    elif len(identified) == 1:
        target = identified.pop()
    elif identified:
        return []
    else:
        # Some normalized, single-company callers supply neither a quote nor facts with a CIK.
        return list(rows)
    if not target:
        return []
    return [r for r in rows if issuer(r.get('cik')) == target]


def _series_key(row: Fact) -> tuple:
    return (
        str(row.get('cik', '')).zfill(10), row['scope'], row.get('share_class'),
        row.get('share_basis'), row.get('split_basis'), row.get('split_epoch'), row.get('definition') or row['basis'],
    )


def _latest_matching(rows: Sequence[Fact], metric: str, price: Fact) -> tuple[Fact | None, str]:
    if not rows:
        return None, 'missing compatible evidence'
    latest = max(_public_time(row.get('filing_published_at') or row['published_at']) for row in rows)
    rows = [r for r in rows if _public_time(r.get('filing_published_at') or r['published_at']) == latest]
    amount_id = metric.removesuffix('_per_share')
    unit = {'weighted_average_shares': 'shares', metric: 'USD_per_share', amount_id: 'USD'}
    matches = [
        r for r in rows
        if r['unit'] == unit[r['metric_id']]
        and (r['basis'] == amount_id or
             (r['metric_id'] == 'weighted_average_shares' and isinstance(r.get('applies_to'), (list, tuple)) and amount_id in r['applies_to']))
        and r['scope'] == 'common' and r.get('share_basis') in ('basic', 'diluted')
        and all(isinstance(r.get(k), str) and r[k].strip() for k in ('share_class', 'split_basis'))
        and all(r.get(k) is None or isinstance(r[k], str) for k in ('definition', 'split_epoch'))
        and (not price.get('split_epoch') or r.get('split_epoch') == price['split_epoch'])
        and all(not price.get(k) or r[k] == price[k] for k in ('share_class', 'share_basis', 'split_basis'))
    ]
    if not matches:
        return None, 'missing compatible evidence'
    if len({(_series_key(r), r['period_start'], Decimal(r['value'])) for r in matches}) != 1:
        return None, 'conflicting evidence'
    return min(matches, key=lambda r: r['source_ref']), ''


def _summary(value: Decimal, basis: str, formula: str, rows: Sequence[Fact]) -> dict:
    return {
        'value': format(value, 'f'), 'unit': 'USD_per_share', 'basis': basis, 'formula': formula,
        'period_start': min(r['period_start'] for r in rows),
        'period_end': max(r['period_end'] for r in rows),
        'published_at': max((r['published_at'] for r in rows), key=_public_time),
        'inputs': list(rows),
    }


def _cross_period_splits_match(row: Fact, price: Fact) -> bool:
    # "As traded" alone may name different unit sizes before/after a corporate
    # action. A named common denominator or an explicit shared split epoch is required.
    generic_bases = {'as_traded', 'as_reported', 'as_presented', 'reported', 'raw', 'unadjusted',
                     'adjusted', 'split_adjusted'}
    if row['split_basis'].strip().lower().replace('-', '_').replace(' ', '_') not in generic_bases:
        return True
    epoch = row.get('split_epoch')
    return bool(epoch and (not price or epoch == price.get('split_epoch')))


def reit_ttm_denominator(rows: Sequence[Fact], metric: str, price: Fact) -> tuple[dict | None, dict | None, str]:
    """Rows are already cutoff-filtered. An annual or quarterly period must end at the latest financial date."""
    amount_id = metric.removesuffix('_per_share')
    funds = [r for r in rows if r['metric_id'] in (metric, amount_id)]
    if not funds:
        return None, None, 'missing compatible evidence'
    latest_end = max(r['period_end'] for r in funds)
    shares = [r for r in rows if r['metric_id'] == 'weighted_average_shares'
              and (r['basis'] == amount_id or (isinstance(r.get('applies_to'), (list, tuple)) and amount_id in r['applies_to']))]
    groups: dict[tuple[str, Period], list[Fact]] = defaultdict(list)
    windows: dict[date, set[Period]] = defaultdict(set)
    annual = []
    for r in funds + shares:
        if not r.get('period_start'):
            continue
        start, end = date.fromisoformat(r['period_start']), date.fromisoformat(r['period_end'])
        days = (end - start).days + 1
        period_kind = r.get('period_kind')
        if r['metric_id'] == metric and r['period_end'] == latest_end and 360 <= days <= 371 and period_kind in (None, 'year', 'annual', 'ttm'):
            annual.append(r)
        if 77 <= days <= 98 and period_kind in (None, 'quarter'):
            groups[r['metric_id'], (start, end)].append(r)
            if r['metric_id'] != 'weighted_average_shares':
                windows[end].add((start, end))
    reported, reason = _latest_matching(annual, metric, price)
    if reported:
        return _summary(Decimal(reported['value']), 'reported_annual_or_ttm', 'reported per share', [reported]), None, ''
    if annual and reason == 'conflicting evidence':
        return None, None, reason

    backwards = []
    end = date.fromisoformat(latest_end)
    for _ in range(4):
        matches = windows.get(end, set())
        if len(matches) != 1:
            return None, None, 'four contiguous nonoverlapping standalone quarters required'
        period = next(iter(matches))
        backwards.append(period)
        end = period[0] - timedelta(days=1)
    periods = list(reversed(backwards))
    days = [(end - start).days + 1 for start, end in periods]
    if not 360 <= sum(days) <= 371:
        return None, None, 'quarterly coverage does not span a fiscal year'

    def series(metric_id: str) -> tuple[list[Fact], str]:
        selected = []
        for period in periods:
            point, reason = _latest_matching(groups[metric_id, period], metric, price)
            if point is None:
                return [], f'{metric_id} {period[1]}: {reason}'
            selected.append(point)
        if amount_id == 'affo' and any(not r.get('definition') for r in selected):
            return [], 'a comparable issuer AFFO definition is required across all four quarters'
        if not _cross_period_splits_match(selected[0], price):
            return [], 'as-traded share units require a verified common split epoch across quarters and quote'
        if len({_series_key(r) for r in selected}) != 1:
            return [], 'quarterly issuer, share basis or fund definitions differ'
        return selected, ''

    per_share, per_share_reason = series(metric)
    sums = None
    if per_share:
        sums = _summary(sum(Decimal(r['value']) for r in per_share), 'sum_reported_quarterly_per_share',
                        'sum of four reported quarterly per-share figures', per_share)
    amounts, amount_reason = series(amount_id)
    if not per_share and not amounts:
        return None, None, f'{per_share_reason}; {amount_reason}'
    counts, share_count_reason = series('weighted_average_shares')
    if not counts or any(Decimal(c['value']) <= 0 for c in counts):
        return None, sums, share_count_reason or 'verified positive quarterly weighted-average shares required for strict TTM'
    for financials, use_amount in ((amounts, True), (per_share, False)):
        if not financials or _series_key(financials[0]) != _series_key(counts[0]):
            continue
        if any(r['accession'] != c['accession'] for r, c in zip(financials, counts)):
            continue
        if use_amount:
            weighted = sum(Decimal(r['value']) * n for r, n in zip(counts, days)) / sum(days)
            result = sum(Decimal(r['value']) for r in financials) / weighted
            return _summary(result, 'ttm_amounts_weighted_shares',
                            'sum(quarterly funds) / (sum(quarterly weighted-average shares * days) / total days)',
                            financials + counts), sums, ''
        if len({Decimal(r['value']) for r in counts}) == 1 and all(r.get('scale', 1) == 1 for r in counts):
            return _summary(Decimal(sums['value']), 'ttm_constant_weighted_shares',
                            'sum(quarterly per share), supported by unchanged reported weighted-average shares',
                            financials + counts), sums, ''
    return None, sums, 'compatible quarterly funds and share counts or a constant share denominator required'
