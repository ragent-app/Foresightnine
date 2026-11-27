"""Offline REIT calculations on already normalized, source-located observations.

All values are decimal strings in base units. Percent values are percentage points.
No issuer qualification, source acquisition, or inference of missing definitions occurs here.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, datetime, time, timezone
from decimal import Decimal, InvalidOperation
from typing import Any


def _instant(value: Any, *, cutoff: bool = False) -> datetime:
    if not isinstance(value, str):
        raise ValueError('ISO date or timezone-aware datetime required')
    if len(value) == 10:
        return datetime.combine(date.fromisoformat(value), time.max if cutoff else time.min, timezone.utc)
    dt = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if dt.utcoffset() is None:
        raise ValueError('timezone required')
    return dt.astimezone(timezone.utc)


def _number(value: Any) -> Decimal:
    if not isinstance(value, str):
        raise ValueError('values must be normalized decimal strings')
    try:
        number = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError('invalid decimal') from exc
    if not number.is_finite():
        raise ValueError('finite decimal required')
    return number


def _rows(observations: Sequence[Mapping[str, Any]], as_of: str) -> tuple[list[dict], list[dict]]:
    cutoff = _instant(as_of, cutoff=True)
    rows, rejected = [], []
    for item in observations:
        row = dict(item)
        try:
            for field in ('metric_id', 'unit', 'period_end', 'published_at', 'accession', 'basis', 'scope', 'source_ref'):
                if not isinstance(row.get(field), str) or not row[field].strip():
                    raise ValueError('missing ' + field)
            if row['unit'] not in {'USD', 'USD_per_share', 'percent', 'shares', 'years'}:
                raise ValueError('unsupported unit')
            _number(row.get('value'))
            end = date.fromisoformat(row['period_end'])
            start = date.fromisoformat(row['period_start']) if row.get('period_start') else None
            pub = _instant(row['published_at'])
            if start and start > end or pub.date() < end:
                raise ValueError('invalid observation dates')
            if pub > cutoff or (len(row['published_at']) == 10 and len(as_of) > 10 and pub.date() == cutoff.date()):
                raise ValueError('not available at cutoff')
            rows.append(row)
        except (ValueError, TypeError) as exc:
            rejected.append({'source_ref': row.get('source_ref'), 'reason': str(exc)})
    return rows, rejected


def _result(value: Decimal | None, unit: str, kind: str, inputs: Sequence[Mapping[str, Any]], reason: str | None = None, **extra: Any) -> dict:
    return {'value': format(value, 'f') if value is not None else None, 'unit': unit,
            'kind': kind if value is not None else 'missing', 'inputs': [dict(x) for x in inputs],
            'reason': reason, **extra}


def _annual(row: Mapping[str, Any]) -> bool:
    if not row.get('period_start'):
        return False
    days = (date.fromisoformat(row['period_end']) - date.fromisoformat(row['period_start'])).days + 1
    return 360 <= days <= 371


def _latest_unique(rows: Sequence[Mapping[str, Any]]) -> tuple[Mapping[str, Any] | None, str | None]:
    if not rows:
        return None, 'missing compatible evidence'
    end = max(r['period_end'] for r in rows)
    rows = [r for r in rows if r['period_end'] == end]
    published = max(_instant(r['published_at']) for r in rows)
    rows = [r for r in rows if _instant(r['published_at']) == published]
    if len({_number(r['value']) for r in rows}) != 1:
        return None, 'conflicting evidence'
    return min(rows, key=lambda r: r['source_ref']), None


def evaluate_reit_diagnostics(observations: Sequence[Mapping[str, Any]], *, as_of: str) -> dict:
    """Return reported facts, conservative recomputations, and explicit missing inputs."""
    rows, rejected = _rows(observations, as_of)
    reported = [_result(_number(r['value']), r['unit'], 'reported', [r]) for r in rows]
    derived: dict[str, Any] = {}
    # A bridge is computed only when the preparer explicitly identifies the complete
    # signed reconciliation and confirms the same attribution/definition for each row.
    bridges = {r.get('bridge_id') for r in rows if r.get('bridge_id')}
    bridge_results = []
    for bridge in sorted(bridges):
        versions = [r for r in rows if r.get('bridge_id') == bridge]
        latest = max(_instant(r['published_at']) for r in versions)
        members = [r for r in versions if _instant(r['published_at']) == latest]
        components = [r for r in members if r.get('bridge_role') == 'component']
        declared = members[0].get('bridge_components')
        if (isinstance(declared, list) and declared and all(isinstance(x, str) for x in declared)
                and len(set(declared)) == len(declared)
                and sorted(r['metric_id'] for r in components) == sorted(declared)
                and all(r.get('bridge_complete') is True and r.get('adjustment_sign') == 'signed' and r.get('bridge_components') == declared for r in components)
                and len({(r.get('period_start'), r['period_end'], r['scope'], r['unit'], r.get('bridge_definition'), r['accession']) for r in components}) == 1
                and components[0]['unit'] == 'USD' and components[0].get('bridge_definition')):
            bridge_results.append(_result(sum((_number(r['value']) for r in components), Decimal(0)), 'USD', 'calculated', components, formula='sum of signed bridge components', bridge_id=bridge))
    derived['ffo_reconciliation'] = bridge_results or [_result(None, 'USD', 'missing', [], 'complete signed reconciliation and attribution required')]
    # Explicit cohort and definition plus matched durations are needed; revisions
    # in the same period are not a prior-year observation.
    same = [r for r in rows if r['metric_id'] == 'same_store_noi' and r['unit'] == 'USD' and r.get('cohort') and r.get('period_start') and r.get('definition')]
    groups: dict[tuple, list] = {}
    for r in same:
        key = (r['period_start'], r['period_end'], r['cohort'], r['definition'], r['basis'], r['scope'])
        groups.setdefault(key, []).append(r)
    same = [selected for group in groups.values() if (selected := _latest_unique(group)[0]) is not None]
    growth = []
    for current in same:
        for prior in same:
            cs, ce = date.fromisoformat(current['period_start']), date.fromisoformat(current['period_end'])
            ps, pe = date.fromisoformat(prior['period_start']), date.fromisoformat(prior['period_end'])
            if (current['cohort'], current['definition'], current['basis'], current['scope']) != (prior['cohort'], prior['definition'], prior['basis'], prior['scope']):
                continue
            if not (350 <= (ce - pe).days <= 380 and abs((ce-cs).days - (pe-ps).days) <= 3 and _number(prior['value']) > 0):
                continue
            growth.append(_result((_number(current['value']) / _number(prior['value']) - 1) * 100, 'percent', 'calculated', [current, prior], formula='(current / prior - 1) * 100'))
    derived['same_store_noi_growth'] = growth or [_result(None, 'percent', 'missing', [], 'matching cohort, definition, periods and positive prior required')]
    # Debt maturities and hedges remain separately reported; no inferred hedge.
    derived['debt_maturities'] = [r for r in reported if r['inputs'][0]['metric_id'] == 'debt_maturity']
    maturities = [r for r in rows if r['metric_id'] == 'debt_maturity' and r['unit'] == 'USD']
    if maturities:
        latest_end = max(r['period_end'] for r in maturities)
        maturities = [r for r in maturities if r['period_end'] == latest_end]
        latest_pub = max(_instant(r['published_at']) for r in maturities)
        maturities = [r for r in maturities if _instant(r['published_at']) == latest_pub]
    try:
        if maturities and all(r.get('debt_schedule_complete') is True and _number(r['value']) >= 0 and _number(r.get('maturity_years')) >= 0 for r in maturities) and len({(r['period_end'], r['scope'], r['basis'], r['accession']) for r in maturities}) == 1 and len({r.get('maturity_bucket') for r in maturities}) == len(maturities) and all(r.get('maturity_bucket') for r in maturities) and sum((_number(r['value']) for r in maturities), Decimal(0)) > 0:
            total = sum((_number(r['value']) for r in maturities), Decimal(0))
            derived['weighted_debt_maturity'] = _result(sum((_number(r['value']) * _number(r['maturity_years']) for r in maturities), Decimal(0)) / total, 'years', 'calculated', maturities, formula='sum(principal * years) / sum(principal)')
        else:
            raise ValueError
    except (ValueError, TypeError):
        derived['weighted_debt_maturity'] = _result(None, 'years', 'missing', [], 'complete comparable maturity schedule required')
    return {'as_of': as_of, 'reported': reported, 'derived': derived, 'rejected': rejected}


def evaluate_reit_valuation(observations: Sequence[Mapping[str, Any]], *, as_of: str, price: Mapping[str, Any] | None = None, scenarios: Sequence[Mapping[str, Any]] = ()) -> dict:
    """Value using a sourced price and matched annual/TTM per-share observations.

    Scenario mappings use type 'rate_shock' or 'nav'; every assumption requires a
    source_ref and explicitly defined inputs, and remains a scenario, not a fact.
    """
    rows, rejected = _rows(observations, as_of)
    price = dict(price) if isinstance(price, Mapping) else {}
    out: dict[str, Any] = {'as_of': as_of, 'rejected': rejected, 'multiples': {}, 'scenarios': []}
    try:
        p = _number(price.get('value'))
        pub = _instant(price.get('published_at'))
        price_day = date.fromisoformat(price['period_end'])
        cutoff = _instant(as_of, cutoff=True)
        if (price.get('unit') != 'USD_per_share' or p <= 0 or not price.get('source_ref')
                or not all(price.get(k) for k in ('share_class', 'share_basis', 'split_basis'))
                or pub > cutoff or price_day > cutoff.date() or pub.date() < price_day
                or (len(price['published_at']) == 10 and len(as_of) > 10 and pub.date() == cutoff.date())):
            raise ValueError('price date, currency, share basis or source invalid')
    except (ValueError, TypeError, KeyError):
        p = None
    for metric in ('ffo_per_share', 'affo_per_share', 'nav_per_share'):
        metric_rows = [r for r in rows if r['metric_id'] == metric]
        latest_end = max((r['period_end'] for r in metric_rows), default=None)
        candidates = [r for r in metric_rows if r['period_end'] == latest_end and r['unit'] == 'USD_per_share'
                      and all(r.get(k) and r.get(k) == price.get(k) for k in ('share_class', 'share_basis', 'split_basis'))
                      and r['scope'] == 'common' and (metric == 'nav_per_share' or _annual(r))
                      and (metric == 'nav_per_share' or r['basis'] == metric.removesuffix('_per_share'))]
        selected, reason = _latest_unique(candidates)
        if p is None:
            reason = 'valid sourced price and matching share basis required'
        elif selected and _number(selected['value']) <= 0:
            reason = 'denominator must be positive'
        if reason:
            out['multiples'][metric] = _result(None, 'percent' if metric == 'nav_per_share' else 'multiple', 'missing', [selected] if selected else [], reason)
        else:
            denominator = _number(selected['value'])
            value = (p / denominator - 1) * 100 if metric == 'nav_per_share' else p / denominator
            out['multiples'][metric] = _result(value, 'percent' if metric == 'nav_per_share' else 'multiple', 'calculated', [dict(price), selected], formula='(price / NAV per share - 1) * 100' if metric == 'nav_per_share' else 'price / annual or TTM per share')
    for scenario in scenarios:
        s = dict(scenario)
        try:
            if not s.get('source_ref'):
                raise ValueError('scenario assumption source required')
            if s.get('type') == 'rate_shock':
                principal, reason = _latest_unique([r for r in rows if r['metric_id'] == 'net_floating_debt' and r['unit'] == 'USD' and r.get('unhedged') is True])
                if reason or _number(principal['value']) < 0:
                    raise ValueError('sourced unhedged floating principal required')
                result = _result(_number(principal['value']) * _number(s.get('rate_change_percent')) / 100, 'USD', 'scenario', [principal, s], formula='unhedged principal * rate change / 100', refinancing_assumption=s.get('refinancing_assumption'))
            elif s.get('type') == 'nav':
                # All components and share basis are explicit, including genuine zero.
                noi, cap, debt, other, shares = (_number(s.get(k)) for k in ('stable_noi', 'cap_rate_percent', 'net_debt', 'other_equity_adjustments', 'shares'))
                if (noi < 0 or cap <= 0 or shares <= 0 or not all(s.get(k) for k in ('share_class', 'share_basis', 'split_basis'))
                        or not isinstance(s.get('component_sources'), Mapping)
                        or not all(s['component_sources'].get(k) for k in ('stable_noi', 'cap_rate_percent', 'net_debt', 'other_equity_adjustments', 'shares'))):
                    raise ValueError('complete sourced NAV assumptions required')
                result = _result((noi / (cap / 100) - debt + other) / shares, 'USD_per_share', 'scenario', [s], formula='(stable NOI / cap rate - net debt + other equity adjustments) / shares')
            else:
                raise ValueError('unknown scenario type')
        except (ValueError, TypeError, KeyError) as exc:
            result = _result(None, 'USD_per_share' if s.get('type') == 'nav' else 'USD', 'missing', [s], str(exc))
        out['scenarios'].append(result)
    return out
