"""Point-in-time, period-aligned inputs for continuous corporate research."""
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Mapping

from .fin_data.adapters.sec_edgar import STANDARD_LINES
from .research_dividends import trailing_declared_dps


def prior_day_snapshot(snap: Any, cutoff: date, period_end: date) -> Any:
    """Companyfacts contains filing dates, not publication times: fail closed on same-day rows."""
    facts = {}
    for line, tags in snap.facts_by_line.items():
        facts[line] = {}
        for tag, units in tags.items():
            facts[line][tag] = {}
            for unit, rows in units.items():
                facts[line][tag][unit] = [r for r in rows if isinstance(r, Mapping)
                    and isinstance(r.get('filed'), str) and r['filed'][:10] < cutoff.isoformat()
                    and isinstance(r.get('end'), str) and r['end'][:10] <= period_end.isoformat()
                    and isinstance(r.get('accn'), str) and r['accn']]
    return snap.model_copy(update={'facts_by_line': facts, 'dei_shares_outstanding': []})


def _ttm_amount(snap: Any, line: str, tag: str, unit: str, end: date, *, weighted: bool = False):
    """Use a complete FY or FY + current YTD - previous YTD, with aligned periods."""
    rows = (snap.facts_by_line.get(line, {}).get(tag, {}) or {}).get(unit, [])
    by_period = {}
    for r in rows:
        try:
            start, stop, filed = (date.fromisoformat(r[k][:10]) for k in ('start', 'end', 'filed'))
            value = Decimal(str(r['val']))
            acc = r['accn']
        except (KeyError, TypeError, ValueError, InvalidOperation):
            continue
        if not value.is_finite() or start > stop or stop > end or filed < stop or not acc:
            continue
        key = (start, stop)
        old = by_period.get(key)
        if key not in by_period or (old is not None and filed > old[0]):
            by_period[key] = (filed, value, acc)
        elif old is not None and filed == old[0] and value != old[1]:
            by_period[key] = None
    annuals = [(s, e, r) for (s, e), r in by_period.items() if r is not None and 340 <= (e-s).days <= 380 and e <= end]
    if not annuals:
        return None, []
    annuals.sort(key=lambda item: item[1], reverse=True)
    fy_start, fy_end, fy = annuals[0]
    if fy_end == end:
        return fy[1], [fy[2]]
    current = [(s, e, r) for (s, e), r in by_period.items() if r is not None and e == end
               and 1 <= (s-fy_end).days <= 7 and 60 <= (e-s).days <= 300]
    if len(current) != 1:
        return None, []
    start, _, cur = current[0]
    prior = [(s, e, r) for (s, e), r in by_period.items() if r is not None
             and abs((s-fy_start).days) <= 7 and 350 <= (end-e).days <= 380
             and abs((e-s).days - (end-start).days) <= 7]
    if len(prior) != 1:
        return None, []
    ps, pe, prev = prior[0]
    if weighted:
        fy_days, cur_days, prev_days = ((fy_end-fy_start).days+1, (end-start).days+1, (pe-ps).days+1)
        total_days = fy_days + cur_days - prev_days
        value = (fy[1]*fy_days + cur[1]*cur_days - prev[1]*prev_days) / total_days
    else:
        value = fy[1] + cur[1] - prev[1]
    return value, list(dict.fromkeys([fy[2], cur[2], prev[2]]))


def _four_quarters(snap: Any, line: str, tag: str, unit: str, end: date, *, weighted: bool = False):
    rows = (snap.facts_by_line.get(line, {}).get(tag, {}) or {}).get(unit, [])
    periods = {}
    for row in rows:
        try:
            start, stop, filed = (date.fromisoformat(row[k][:10]) for k in ('start', 'end', 'filed'))
            val, acc = Decimal(str(row['val'])), row['accn']
        except (KeyError, TypeError, ValueError, InvalidOperation):
            continue
        if not val.is_finite() or not acc or filed < stop or not 75 <= (stop-start).days <= 105 or stop > end:
            continue
        key = (start, stop)
        old = periods.get(key)
        if key not in periods or (old is not None and filed > old[0]):
            periods[key] = (filed, val, acc)
        elif old is not None and old[0] == filed and old[1] != val:
            periods[key] = None
    window = []
    for _ in range(4):
        matches = [(s, v) for (s, e), v in periods.items() if e == end]
        if len(matches) != 1 or matches[0][1] is None:
            return None, []
        start, value = matches[0]
        window.append((start, end, value))
        end = start - timedelta(days=1)
    if not 340 <= (window[0][1] - window[-1][0]).days <= 385:
        return None, []
    if weighted:
        days = [(e-s).days+1 for s, e, _ in window]
        result = sum((row[2][1] * n for row, n in zip(window, days)), Decimal(0)) / sum(days)
    else:
        result = sum((row[2][1] for row in window), Decimal(0))
    return result, list(dict.fromkeys(row[2][2] for row in window))


def _select_ttm(snap: Any, line: str, unit: str, end: date, *, weighted: bool = False, tag: str | None = None):
    for candidate in ((tag,) if tag else STANDARD_LINES[line].tags.get(snap.taxonomy, ())):
        value, accs = _ttm_amount(snap, line, candidate, unit, end, weighted=weighted)
        if value is None:
            value, accs = _four_quarters(snap, line, candidate, unit, end, weighted=weighted)
        if value is not None:
            return value, accs, candidate
    return None, [], None


def revenue_ttm_history(safe: Any, period_end: date, tag: str | None) -> tuple[list[dict], list[str]]:
    """Reconstruct same-quarter annual TTM observations without interpolating gaps.

    The input has already been filtered to filings strictly before the cutoff.
    A single accounting tag is retained, and a year is omitted when several
    period ends compete or the required FY/YTD or contiguous quarters are absent.
    """
    if not tag:
        return [], ["revenue_ttm_current_tag_unavailable"]
    rows = (safe.facts_by_line.get('revenue', {}).get(tag, {}) or {}).get('USD', [])
    by_year: dict[int, set[date]] = {}
    for row in rows:
        try:
            end = date.fromisoformat(row['end'][:10])
        except (KeyError, TypeError, ValueError):
            continue
        days = (period_end - end).days
        if days < 0:
            continue
        years = round(days / 365.2425)
        if abs(days - years * 365.2425) <= 15:
            by_year.setdefault(years, set()).add(end)
    by_year.setdefault(0, set()).add(period_end)
    history, gaps = [], []
    for year in range(max(by_year) + 1):
        ends = by_year.get(year, set())
        if len(ends) != 1:
            gaps.append(f"revenue_ttm_{year}y_" + ('ambiguous_period' if ends else 'missing_period'))
            continue
        end = next(iter(ends))
        value, accessions, _ = _select_ttm(safe, 'revenue', 'USD', end, tag=tag)
        if value is None or not accessions:
            gaps.append(f"revenue_ttm_{end.isoformat()}_incomplete")
            continue
        history.append({'period_end': end.isoformat(), 'value': str(value),
                        'tag': tag, 'accessions': accessions})
    return history, gaps


def corporate_metrics(snap: Any, cutoff: date, period_end: date):
    """Return comparable TTM metrics and SEC accessions; absent data remains absent."""
    safe = prior_day_snapshot(snap, cutoff, period_end)
    ocf, ocf_acc, _ = _select_ttm(safe, 'operating_cash_flow', 'USD', period_end)
    capex, capex_acc, _ = _select_ttm(safe, 'capex', 'USD', period_end)
    shares, shares_acc, _ = _select_ttm(safe, 'shares_diluted', 'shares', period_end, weighted=True)
    eps, eps_acc, _ = _select_ttm(safe, 'eps_diluted', 'USD/shares', period_end)
    dps, dps_acc, _ = trailing_declared_dps(safe, period_end, cutoff)
    fcf = None
    if ocf is not None and capex is not None and shares is not None and shares > 0:
        fcf = (ocf - abs(capex)) / shares
    rev, rev_acc, rev_tag = _select_ttm(safe, 'revenue', 'USD', period_end)
    dates = set()
    for r in (safe.facts_by_line.get('revenue', {}).get(rev_tag, {}) or {}).get('USD', []):
        try:
            end = date.fromisoformat(r['end'])
        except (ValueError, KeyError, TypeError):
            continue
        if 350 <= (period_end-end).days <= 380:
            dates.add(end)
    prior, prior_acc = (None, [])
    if len(dates) == 1:
        prior, prior_acc, _ = _select_ttm(safe, 'revenue', 'USD', next(iter(dates)), tag=rev_tag)
    history, history_gaps = revenue_ttm_history(safe, period_end, rev_tag)
    yoy = (rev-prior)*Decimal(100)/prior if rev is not None and prior is not None and prior > 0 else None
    operating, operating_acc, _ = _select_ttm(safe, 'operating_income', 'USD', period_end)
    margin = operating*Decimal(100)/rev if operating is not None and rev is not None and rev > 0 else None
    def formatted(value):
        return str(value.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)) if value is not None else None
    accessions = list(dict.fromkeys([*ocf_acc, *capex_acc, *shares_acc, *eps_acc, *dps_acc, *rev_acc, *prior_acc, *operating_acc, *(a for item in history for a in item['accessions'])]))
    def provenance(source_acc, formula, unit):
        return {'source': 'sec_companyfacts', 'period_end': period_end.isoformat(), 'unit': unit,
                'accessions': ','.join(dict.fromkeys(source_acc)), 'formula': formula}
    sources = {}
    if fcf is not None:
        sources['fcf_per_share_ttm_usd'] = provenance([*ocf_acc, *capex_acc, *shares_acc], 'TTM (operating cash flow - capex) / TTM time-weighted diluted shares', 'USD/share')
    if eps is not None:
        sources['eps_ttm_usd'] = provenance(eps_acc, 'FY, FY + current YTD - prior YTD, or four contiguous quarters of diluted EPS', 'USD/share')
    if dps is not None:
        sources['dividends_per_share_annual_usd'] = provenance(dps_acc, 'four contiguous quarters of declared common DPS', 'USD/share')
    if yoy is not None:
        sources['revenue_yoy_pct'] = provenance([*rev_acc, *prior_acc], '(current TTM revenue / prior TTM revenue - 1) * 100', 'percent')
    if margin is not None:
        sources['operating_margin_pct'] = provenance([*operating_acc, *rev_acc], 'TTM operating income / TTM revenue * 100', 'percent')
    return {'fcf': formatted(fcf), 'eps': formatted(eps), 'dps': formatted(dps), 'revenue_yoy': formatted(yoy),
            'operating_margin': formatted(margin), 'accessions': accessions, 'metric_provenance': sources,
            'revenue_ttm_history': history, 'revenue_ttm_gaps': history_gaps}
