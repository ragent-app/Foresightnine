"""Offline REIT calculations on already normalized, source-located observations.

All values are decimal strings in base units. Percent values are percentage points.
No issuer qualification, source acquisition, or inference of missing definitions occurs here.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from .fin_data.models import is_real_source
from .research_clock import us_equity_instant
from .research_reit_prices import price_disclosure_order, select_reit_close
from .research_reit_ttm import (comparable_split_units, earnings_period_coverage, financial_period_coverage,
                                reit_ttm_denominator, valuation_issuer_rows)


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
    cutoff = us_equity_instant(as_of)
    rows, rejected = [], []
    for item in observations:
        row = dict(item)
        try:
            if not is_real_source(row):
                raise ValueError('simulated_source')
            if row.get('kind', 'reported') not in ('actual', 'reported'):
                raise ValueError('reported observation required')
            for field in ('metric_id', 'unit', 'period_end', 'published_at', 'accession', 'basis', 'scope', 'source_ref'):
                if not isinstance(row.get(field), str) or not row[field].strip():
                    raise ValueError('missing ' + field)
            if row['unit'] not in {'USD', 'USD_per_share', 'percent', 'shares', 'years'}:
                raise ValueError('unsupported unit')
            _number(row.get('value'))
            end = date.fromisoformat(row['period_end'])
            start = date.fromisoformat(row['period_start']) if row.get('period_start') else None
            pub = us_equity_instant(row['published_at'])
            if start and start > end or pub.date() < end:
                raise ValueError('invalid observation dates')
            if pub > cutoff:
                raise ValueError('not available at cutoff')
            for field in ('filing_published_at', 'currency_published_at', 'share_evidence_published_at'):
                support_time = row.get(field)
                if support_time is not None and us_equity_instant(support_time) > pub:
                    raise ValueError(field + ' later than observation availability')
            rows.append(row)
        except (ValueError, TypeError) as exc:
            rejected.append({'source_ref': row.get('source_ref'), 'reason': str(exc)})
    return rows, rejected


def _result(value: Decimal | None, unit: str, kind: str, inputs: Sequence[Mapping[str, Any]], reason: str | None = None, **extra: Any) -> dict:
    return {'value': format(value, 'f') if value is not None else None, 'unit': unit,
            'kind': kind if value is not None else 'missing', 'inputs': [dict(x) for x in inputs],
            'reason': reason, **extra}


def _latest_unique(rows: Sequence[Mapping[str, Any]]) -> tuple[Mapping[str, Any] | None, str | None]:
    if not rows:
        return None, 'missing compatible evidence'
    end = max(r['period_end'] for r in rows)
    rows = [r for r in rows if r['period_end'] == end]
    published = max(us_equity_instant(r['published_at']) for r in rows)
    rows = [r for r in rows if us_equity_instant(r['published_at']) == published]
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
        latest = max(us_equity_instant(r['published_at']) for r in versions)
        members = [r for r in versions if us_equity_instant(r['published_at']) == latest]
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
        latest_pub = max(us_equity_instant(r['published_at']) for r in maturities)
        maturities = [r for r in maturities if us_equity_instant(r['published_at']) == latest_pub]
    try:
        if maturities and all(r.get('debt_schedule_complete') is True and _number(r['value']) >= 0 and _number(r.get('maturity_years')) >= 0 for r in maturities) and len({(r['period_end'], r['scope'], r['basis'], r['accession']) for r in maturities}) == 1 and len({r.get('maturity_bucket') for r in maturities}) == len(maturities) and all(r.get('maturity_bucket') for r in maturities) and sum((_number(r['value']) for r in maturities), Decimal(0)) > 0:
            total = sum((_number(r['value']) for r in maturities), Decimal(0))
            derived['weighted_debt_maturity'] = _result(sum((_number(r['value']) * _number(r['maturity_years']) for r in maturities), Decimal(0)) / total, 'years', 'calculated', maturities, formula='sum(principal * years) / sum(principal)')
        else:
            raise ValueError
    except (ValueError, TypeError):
        derived['weighted_debt_maturity'] = _result(None, 'years', 'missing', [], 'complete comparable maturity schedule required')
    return {'as_of': as_of, 'reported': reported, 'derived': derived, 'rejected': rejected}


def _unhedged_principal(rows: Sequence[Mapping[str, Any]]) -> Mapping[str, Any]:
    """Use the latest reported net balance, including an expressly reported zero."""
    def version(row):
        return row['period_end'], us_equity_instant(row.get('filing_published_at') or row['published_at'])

    balances = [r for r in rows if r['metric_id'] == 'net_floating_debt']
    latest_version = max(map(version, balances), default=None)
    latest = [r for r in balances if version(r) == latest_version]
    if not latest or len({(_number(r['value']), r['unit'], r['scope'], r['basis']) for r in latest}) != 1:
        raise ValueError('missing or conflicting net floating principal')
    principal = min(latest, key=lambda r: r['source_ref'])
    amount = _number(principal['value'])
    if principal['unit'] != 'USD' or amount < 0 or (amount > 0 and any(r.get('unhedged') is not True for r in latest)):
        raise ValueError('sourced unhedged floating principal required')
    return principal


def evaluate_reit_valuation(
    observations: Sequence[Mapping[str, Any]], *, as_of: str,
    price: Mapping[str, Any] | Sequence[Mapping[str, Any]] | None = None,
    scenarios: Sequence[Mapping[str, Any]] = (),
    historical_observations: Sequence[Mapping[str, Any]] | None = None,
) -> dict:
    """Value using a sourced price and matched annual/TTM per-share observations.

    Historical observations may be extracted separately from filings using the close as
    cutoff, preserving share and currency evidence versions available on that date.
    Scenario mappings use type 'rate_shock' or 'nav'; every assumption requires a
    source_ref and explicitly defined inputs, and remains a scenario, not a fact.
    """
    rows, rejected = _rows(observations, as_of)
    price, reference = select_reit_close(price, as_of)
    price_status = reference['status']
    is_current_price = price_status == 'current_close'
    reference_only = price_status in ('halted_reference', 'historical_reference')
    out: dict[str, Any] = {'as_of': as_of, 'price_reference': reference, 'rejected': rejected,
                           'multiples': {}, 'scenarios': []}
    # Historical valuation requires a second cutoff before selecting revisions, quarters or NAV.
    # Keep scenarios on the requested research cutoff, separate from the historical price view.
    metric_rows = rows
    evaluation_date = us_equity_instant(as_of).date()
    if reference_only:
        close_at = reference.get('session_close_at')
        if close_at:
            close = us_equity_instant(close_at)
            evaluation_date = close.date()
            if historical_observations is None:
                metric_rows = [r for r in rows if us_equity_instant(r['published_at']) <= close]
            else:
                metric_rows, _ = _rows(historical_observations, close_at)
        else:
            metric_rows = []
    rows = valuation_issuer_rows(rows, price)
    metric_rows = valuation_issuer_rows(metric_rows, price) if reference_only else rows
    for metric in ('ffo_per_share', 'affo_per_share', 'nav_per_share'):
        quarterly_sum = None
        if metric == 'nav_per_share':
            nav = [r for r in metric_rows if r['metric_id'] == metric and
                   (not price.get('security_id') or not r.get('security_id') or price['security_id'] == r['security_id'])]
            latest_end = max((r['period_end'] for r in nav), default=None)
            latest_period_nav = [r for r in nav if r['period_end'] == latest_end]
            latest_filing = max((us_equity_instant(r.get('filing_published_at') or r['published_at']) for r in latest_period_nav), default=None)
            candidates = [r for r in latest_period_nav if us_equity_instant(r.get('filing_published_at') or r['published_at']) == latest_filing
                          and r['unit'] == 'USD_per_share' and r['scope'] == 'common'
                          and comparable_split_units(r, price)
                          and all(r.get(k) and r[k] == price.get(k) for k in ('share_class', 'share_basis', 'split_basis'))]
            selected, reason = _latest_unique(candidates)
            denominator = None if not selected else {
                'value': selected['value'], 'basis': 'reported_nav_per_share',
                'period_end': selected['period_end'], 'published_at': selected['published_at'], 'inputs': [selected],
            }
        else:
            denominator, quarterly_sum, reason = reit_ttm_denominator(metric_rows, metric, price)
        coverage = None
        financial_period = denominator or quarterly_sum
        if financial_period:
            if metric == 'nav_per_share':
                # A subsequent earnings release alone does not remeasure these assets.
                coverage = financial_period_coverage(financial_period['period_end'], evaluation_date)
            else:
                coverage = earnings_period_coverage(financial_period['period_end'], evaluation_date, metric_rows, price)
            if coverage['status'] != 'covered':
                reason = 'insufficient_financial_period_coverage'
        timing = None
        if denominator and reference.get('session_close_at'):
            timing = price_disclosure_order(reference, denominator['published_at'])
        if denominator and _number(denominator['value']) <= 0:
            reason = 'denominator must be positive'
        inputs = denominator['inputs'] if denominator else []
        unit = 'percent' if metric == 'nav_per_share' else 'multiple'
        result = _result(None, unit, 'missing', inputs, reason if is_current_price else price_status)
        if not reason and (is_current_price or (reference_only and timing in ('close_after_disclosure', 'close_at_disclosure'))):
            ratio = _number(price['value']) / _number(denominator['value'])
            value = (ratio - 1) * 100 if metric == 'nav_per_share' else ratio
            formula = '(price / NAV per share - 1) * 100' if metric == 'nav_per_share' else 'price / annual or TTM per share'
            calculated = _result(value, unit, 'calculated', [dict(price), *inputs], formula=formula)
            if is_current_price:
                result = calculated
            else:
                out.setdefault('reference_multiples', {})[metric] = {
                    **calculated, 'price_basis': price_status, 'price_date': reference['price_date'],
                    'denominator': denominator, 'price_timing': timing, 'financial_as_of': close_at,
                    'financial_period_coverage': coverage, 'quarterly_per_share_sum': quarterly_sum,
                }
        if timing:
            result['price_timing'] = timing
        result.update(denominator=denominator, quarterly_per_share_sum=quarterly_sum,
                      financial_as_of=reference.get('session_close_at') if reference_only else as_of)
        if coverage:
            result['financial_period_coverage'] = coverage
        out['multiples'][metric] = result
    for scenario in scenarios:
        s = dict(scenario)
        try:
            if not s.get('source_ref'):
                raise ValueError('scenario assumption source required')
            if s.get('type') == 'rate_shock':
                principal = _unhedged_principal(rows)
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
