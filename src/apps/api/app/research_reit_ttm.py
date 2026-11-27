"""Select the latest reported or reconstructible FFO/AFFO denominator, retaining its evidence."""
from calendar import monthrange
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
    # The normalized fact's effective publication must cover every supporting
    # document. Later currency or share evidence cannot be backdated to the filing.
    try:
        effective = _public_time(row['published_at'])
        return all(_public_time(row[field]) <= effective
                   for field in ('filing_published_at', 'currency_published_at', 'share_evidence_published_at')
                   if row.get(field))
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


def _comparable_operating_fact(row: Fact, price: Fact) -> bool:
    """Common-holder operating results can establish a newer issuer fiscal period."""
    metric = row['metric_id']
    amount = metric.removesuffix('_per_share')
    if amount not in ('ffo', 'affo', 'net_income') or row['scope'] != 'common' or not row.get('period_start'):
        return False
    expected_basis = 'gaap' if amount == 'net_income' else amount
    expected_unit = 'USD_per_share' if metric.endswith('_per_share') else 'USD'
    if row['basis'] != expected_basis or row['unit'] != expected_unit or row.get('kind') not in (None, 'actual', 'reported'):
        return False
    if any(price.get(k) and row.get(k) and price[k] != row[k] for k in ('security_id', 'share_class', 'share_basis')):
        return False
    start = date.fromisoformat(row['period_start'])
    end = date.fromisoformat(row['period_end'])
    days = (end - start).days + 1
    return any(lo <= days <= hi for lo, hi in ((77, 98), (165, 196), (255, 287), (360, 371)))


def financial_period_coverage(period_end: str, evaluation_date: date) -> dict:
    """Six calendar months from the underlying measurement date, inclusive."""
    end = date.fromisoformat(period_end)
    year, month0 = divmod(end.year * 12 + end.month - 1 + 6, 12)
    month = month0 + 1
    through = date(year, month, min(end.day, monthrange(year, month)[1]))
    return {'status': 'outside_six_calendar_month_window' if evaluation_date > through else 'covered',
            'period_end': period_end, 'evaluation_date': evaluation_date.isoformat(),
            'current_through': through.isoformat()}


def earnings_period_coverage(period_end: str, evaluation_date: date, rows: Sequence[Fact], price: Fact) -> dict:
    """For US quarterly reporters allow a quarter's progression plus a further quarter of filing lag.

    This six-calendar-month outer bound is a coverage convention. Later publication of
    a restatement does not renew the economic period. Earlier observable operating
    results for a newer comparable period supersede the old endpoint immediately.
    """
    coverage = financial_period_coverage(period_end, evaluation_date)
    latest = max((r['period_end'] for r in rows if _comparable_operating_fact(r, price)), default=period_end)
    if latest > period_end:
        coverage['status'] = 'newer_comparable_operating_period'
    return {**coverage, 'latest_comparable_period_end': latest}


def _series_key(row: Fact) -> tuple:
    return (
        str(row.get('cik', '')).zfill(10), row.get('security_id'), row['scope'], row.get('share_class'),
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
        if (not price.get('security_id') or not r.get('security_id') or r['security_id'] == price['security_id'])
        and (r.get('security_id') is None or isinstance(r['security_id'], (str, int)))
        and r['unit'] == unit[r['metric_id']]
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


def comparable_split_units(row: Fact, price: Fact) -> bool:
    # "As traded" alone may name different unit sizes before/after a corporate
    # action. A named common denominator or an explicit shared split epoch is required.
    generic_bases = {'as_traded', 'as_reported', 'as_presented', 'reported', 'raw', 'unadjusted',
                     'adjusted', 'split_adjusted'}
    basis = row.get('split_basis')
    if not isinstance(basis, str) or not basis.strip() or (price and price.get('split_basis') != basis):
        return False
    epoch, quoted_epoch = row.get('split_epoch'), price.get('split_epoch')
    if quoted_epoch and epoch != quoted_epoch:
        return False
    if basis.strip().lower().replace('-', '_').replace(' ', '_') in generic_bases:
        return bool(isinstance(epoch, str) and epoch.strip() and (not price or epoch == quoted_epoch))
    return True


def reit_ttm_denominator(rows: Sequence[Fact], metric: str, price: Fact) -> tuple[dict | None, dict | None, str]:
    """Rows are already cutoff-filtered. An annual or quarterly period must end at the latest financial date."""
    amount_id = metric.removesuffix('_per_share')
    # Revisions of another security do not supersede filings for the quoted one.
    # Scope before building either disclosure versions or possible fiscal windows.
    if price.get('security_id'):
        rows = [r for r in rows if not r.get('security_id') or r['security_id'] == price['security_id']]
    funds = [r for r in rows if r['metric_id'] in (metric, amount_id)]
    if not funds:
        return None, None, 'missing compatible evidence'
    period_ends = sorted({r['period_end'] for r in funds if _comparable_operating_fact(r, price)}, reverse=True)
    if not period_ends:
        return None, None, 'missing compatible evidence'
    shares = [r for r in rows if r['metric_id'] == 'weighted_average_shares'
              and (r['basis'] == amount_id or (isinstance(r.get('applies_to'), (list, tuple)) and amount_id in r['applies_to']))]
    groups: dict[tuple[str, Period], list[Fact]] = defaultdict(list)
    windows: dict[date, set[Period]] = defaultdict(set)
    annual_by_end: dict[str, list[Fact]] = defaultdict(list)
    for r in funds + shares:
        if not r.get('period_start'):
            continue
        start, end = date.fromisoformat(r['period_start']), date.fromisoformat(r['period_end'])
        days = (end - start).days + 1
        period_kind = r.get('period_kind')
        if r['metric_id'] == metric and 360 <= days <= 371 and period_kind in (None, 'year', 'annual', 'ttm'):
            annual_by_end[r['period_end']].append(r)
        if 77 <= days <= 98 and period_kind in (None, 'quarter'):
            groups[r['metric_id'], (start, end)].append(r)
            if r['metric_id'] != 'weighted_average_shares':
                windows[end].add((start, end))
    latest_sum, latest_reason = None, ''
    for end in period_ends:
        denominator, period_sum, reason = _denominator_at_period(
            end, metric, price, annual_by_end[end], groups, windows,
        )
        if end == period_ends[0]:
            latest_sum, latest_reason = period_sum, reason
            if denominator:
                return denominator, period_sum, reason
        elif denominator:
            # A prior valid denominator remains inspectable while the latest period is incomplete.
            return {**denominator, 'latest_period_gap': latest_reason}, latest_sum, 'insufficient_financial_period_coverage'
    return None, latest_sum, latest_reason


def _denominator_at_period(
    latest_end: str, metric: str, price: Fact, annual: Sequence[Fact],
    groups: Mapping[tuple[str, Period], list[Fact]], windows: Mapping[date, set[Period]],
) -> tuple[dict | None, dict | None, str]:
    amount_id = metric.removesuffix('_per_share')
    reported, reason = _latest_matching(annual, metric, price)
    if reported and price and not comparable_split_units(reported, price):
        return None, None, 'reported per-share and price require comparable split units'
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
            point, reason = _latest_matching(groups.get((metric_id, period), ()), metric, price)
            if point is None:
                return [], f'{metric_id} {period[1]}: {reason}'
            selected.append(point)
        if amount_id == 'affo' and any(not r.get('definition') for r in selected):
            return [], 'a comparable issuer AFFO definition is required across all four quarters'
        if not comparable_split_units(selected[0], price):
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
