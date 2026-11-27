"""Auditable, deterministic insurer ratios and explicit Gordon P/B scenarios.

Disclosure facts have already been scaled and signed by the extraction adapter.
No operating segment is inferred from an XBRL dimension or from an issuer name.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, localcontext
from typing import Any, Mapping
import re


def _date(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def _boundary(value: Any) -> date | None:
    if isinstance(value, datetime):
        return None
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        return None
    return _date(value)


def _decimal(value: Any) -> Decimal | None:
    try:
        result = Decimal(str(value))
        return result if result.is_finite() else None
    except (InvalidOperation, ValueError, TypeError):
        return None


def _text(value: Decimal) -> str:
    return format(value.normalize(), 'f') if value else '0'


def _unit(fact: Mapping[str, Any]) -> str:
    return str(fact.get('unit') or '').lower().split(':')[-1]


def _fact_error(fact: Any, as_of: date) -> str | None:
    if not isinstance(fact, Mapping):
        return 'missing_or_conflicting_fact'
    if _decimal(fact.get('value')) is None:
        return 'invalid_value'
    end, filed = _date(fact.get('period_end')), _date(fact.get('filed_at'))
    if end is None or filed is None:
        return 'missing_or_invalid_date'
    if end > as_of or filed > as_of:
        return 'future_fact'
    if fact.get('period_start') and (_date(fact['period_start']) is None or _date(fact['period_start']) > end):
        return 'invalid_period'
    if not fact.get('entity') or not _unit(fact):
        return 'missing_entity_or_unit'
    return None


def _ratio(facts: Mapping[str, Any], numerator: str, denominator: str, as_of: date,
           *, same_period: bool = True, allow_negative_numerator: bool = False) -> dict[str, Any]:
    inputs = {k: facts.get(k) for k in (numerator, denominator)}
    result: dict[str, Any] = {'status': 'unavailable', 'value': None, 'unit': 'percent',
                              'formula': f'{numerator} / {denominator} * 100', 'inputs': inputs}
    for key, fact in inputs.items():
        error = _fact_error(fact, as_of)
        if error:
            result['reason'] = f'{key}:{error}'
            return result
    a, b = inputs[numerator], inputs[denominator]
    if a['entity'] != b['entity'] or a.get('dimensions', []) != b.get('dimensions', []):
        result['reason'] = 'entity_or_dimensions_mismatch'
    elif _unit(a) != _unit(b):
        result['reason'] = 'currency_or_unit_mismatch'
    elif same_period and (not a.get('period_start') or not b.get('period_start') or
                          a.get('period_start') != b.get('period_start') or a['period_end'] != b['period_end']):
        result['reason'] = 'duration_mismatch'
    elif not same_period and (a.get('period_start') or b.get('period_start') or a['period_end'] != b['period_end']):
        result['reason'] = 'instant_mismatch'
    elif _decimal(b['value']) <= 0:
        result['reason'] = 'nonpositive_denominator'
    elif not allow_negative_numerator and _decimal(a['value']) < 0:
        result['reason'] = 'negative_numerator'
    else:
        with localcontext() as ctx:
            ctx.prec = 50
            result.update(status='computed', value=_text(_decimal(a['value']) / _decimal(b['value']) * 100), reason=None)
    return result


def evaluate_insurer_diagnostics(snapshot: Mapping[str, Any], *, as_of: date | str,
                                 insurer_type: str, reported_ratios: Mapping[str, Any] | None = None, segment_types: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Compute only economically comparable ratios; preserve all source facts and gaps.

    insurer_type is an explicit classification: pc, life, multiline, or unknown.
    A combined ratio requires a full underwriting expense fact, not DAC amortization.
    """
    effective = _boundary(as_of)
    if not effective:
        raise ValueError('invalid as_of')
    if insurer_type == 'property_casualty':
        insurer_type = 'pc'
    if insurer_type not in {'pc', 'life', 'multiline', 'unknown'}:
        raise ValueError('invalid insurer_type')
    facts = dict(snapshot.get('metrics') or {})
    income = facts.get('net_income_common')
    start = _date(income.get('period_start')) if isinstance(income, Mapping) else None
    if start and not facts.get('prior_common_equity'):
        candidates = [f for f in (snapshot.get('history') or {}).get('common_equity', [])
                      if _date(f.get('period_end')) == start - timedelta(days=1)]
        if len(candidates) == 1:
            facts['prior_common_equity'] = candidates[0]
    result: dict[str, Any] = {'as_of': effective.isoformat(), 'insurer_type': insurer_type,
        'metadata': snapshot.get('metadata', {}), 'metrics': {},
        'segment_facts': snapshot.get('segment_facts', {}),
        'data_gaps': list(snapshot.get('data_gaps') or []),
        'warnings': ['Segment dimensions are retained as disclosed; operating segment classification is not inferred.',
                     'Investment income is not a return on float.',
                     'Industrial gross margin, EBITDA and standard free cash flow are not insurer underwriting metrics.']}
    metrics = result['metrics']
    metrics['investment_income_to_revenue_pct'] = _ratio(facts, 'investment_income', 'total_revenue', effective, allow_negative_numerator=True)
    metrics['reserves_to_assets_pct'] = _ratio(facts, 'insurance_reserves', 'total_assets', effective, same_period=False)
    # The generic claims fact is not guaranteed to include loss adjustment expenses;
    # life benefits and consolidated multi-line values cannot stand in for P&C losses.
    pc_ids = ('loss_and_lae', 'underwriting_expenses', 'net_premiums_earned')
    if insurer_type == 'pc':
        metrics['loss_and_lae_ratio_pct'] = _ratio(facts, pc_ids[0], pc_ids[2], effective)
        metrics['underwriting_expense_ratio_pct'] = _ratio(facts, pc_ids[1], pc_ids[2], effective)
        loss, expense = metrics['loss_and_lae_ratio_pct'], metrics['underwriting_expense_ratio_pct']
        combined = {'status': 'unavailable', 'value': None, 'unit': 'percent',
                    'formula': '(loss_and_lae + underwriting_expenses) / net_premiums_earned * 100',
                    'inputs': {k: facts.get(k) for k in pc_ids}}
        lf, ef = facts.get('loss_and_lae') or {}, facts.get('underwriting_expenses') or {}
        compatible = (lf.get('basis') and lf.get('basis') == ef.get('basis')
                      and lf.get('full_loss_and_lae') is True and ef.get('full_underwriting_expenses') is True
                      and lf.get('no_additional_components') is True and ef.get('no_additional_components') is True)
        if loss['status'] == expense['status'] == 'computed' and compatible:
            with localcontext() as ctx:
                ctx.prec = 50
                combined.update(status='computed', value=_text(_decimal(loss['value']) + _decimal(expense['value'])), reason=None)
        else:
            combined['reason'] = 'requires_compatible_loss_including_lae_and_full_underwriting_expenses'
        metrics['combined_ratio_pct'] = combined
    else:
        for key in ('loss_and_lae_ratio_pct', 'underwriting_expense_ratio_pct', 'combined_ratio_pct'):
            metrics[key] = {'status': 'not_applicable' if insurer_type == 'life' else 'unavailable',
                            'value': None, 'reason': 'requires_explicit_pc_scope_and_compatible_facts'}
    if insurer_type == 'life':
        metrics['benefits_to_earned_premiums_pct'] = _ratio(facts, 'insurance_claims_and_benefits', 'net_premiums_earned', effective)
    else:
        metrics['benefits_to_earned_premiums_pct'] = {'status': 'not_applicable' if insurer_type == 'pc' else 'unavailable',
                                                       'value': None, 'reason': 'requires_explicit_life_scope'}
    metrics['realized_roe_pct'] = _realized_roe(facts, effective)
    metrics['net_premiums_earned_yoy_pct'] = _premium_growth(facts.get('net_premiums_earned'), (snapshot.get('history') or {}).get('net_premiums_earned', []), effective)
    metrics['prior_year_claims_development'] = _development(facts.get('prior_year_claims_development'), effective)
    metrics['general_account_investment_yield_pct'] = _investment_yield(facts, effective)
    metrics['general_account_spread_pp'] = _investment_spread(metrics['general_account_investment_yield_pct'], facts.get('general_account_credited_rate_pct'), effective)
    if reported_ratios and insurer_type == 'pc':
        reported = _reported_ratios(reported_ratios, effective, snapshot.get('metadata') or {})
        result['reported_underwriting_ratios'] = reported
        if reported['status'] == 'computed':
            for source_key, key in (
                ('loss_and_lae_ratio_pct', 'loss_and_lae_ratio_pct'),
                ('expense_ratio_pct', 'underwriting_expense_ratio_pct'),
                ('combined_ratio_pct', 'combined_ratio_pct'),
            ):
                if metrics[key]['status'] == 'unavailable':
                    fact = reported['inputs'][source_key]
                    metrics[key] = {'status': 'reported', 'value': fact['value'], 'unit': 'percent',
                                    'input': fact, 'calculation_gap': metrics[key]['reason']}
    result['segment_diagnostics'] = _segments(snapshot.get('segment_facts') or {}, effective, segment_types or {})
    return result


def _segments(segment_facts: Mapping[str, Any], as_of: date, segment_types: Mapping[str, str]) -> dict[str, Any]:
    # Keys are explicit axis=member pairs; no classification is inferred from labels.
    grouped: dict[str, dict[str, Any]] = {}
    for metric, facts in segment_facts.items():
        for fact in facts:
            dims = fact.get('dimensions') or []
            if len(dims) != 1 or dims[0].get('kind') != 'explicitmember':
                continue
            key = str(dims[0].get('axis')) + '=' + str(dims[0].get('member'))
            if key not in segment_types:
                continue
            group = grouped.setdefault(key, {})
            # Multiple candidates are ambiguous, never choose one silently.
            group[metric] = fact if metric not in group else None
    output = {}
    for key, facts in grouped.items():
        kind = segment_types[key]
        if kind in ('pc', 'property_casualty'):
            output[key] = {'insurer_type': kind, 'loss_and_lae_ratio_pct': _ratio(facts, 'loss_and_lae', 'net_premiums_earned', as_of),
                           'underwriting_expense_ratio_pct': _ratio(facts, 'underwriting_expenses', 'net_premiums_earned', as_of)}
        elif kind == 'life':
            output[key] = {'insurer_type': kind, 'benefits_to_earned_premiums_pct': _ratio(facts, 'insurance_claims_and_benefits', 'net_premiums_earned', as_of)}
    for key, facts in grouped.items():
        if key in output:
            output[key]['prior_year_claims_development'] = _development(facts.get('prior_year_claims_development'), as_of)
    return output


def _premium_growth(current: Any, history: list[Any], as_of: date) -> dict[str, Any]:
    out = {'status': 'unavailable', 'value': None, 'unit': 'percent', 'formula': '(current / prior - 1) * 100', 'inputs': {'current': current, 'prior': None}}
    if _fact_error(current, as_of) or not current.get('period_start'):
        out['reason'] = 'missing_or_invalid_current_duration'
        return out
    start, end = _date(current['period_start']), _date(current['period_end'])
    candidates = []
    for fact in history:
        if _fact_error(fact, as_of):
            continue
        prior_start, prior_end = _date(fact.get('period_start')), _date(fact['period_end'])
        if prior_start is None:
            continue
        comparable_dates = (
            350 <= (start - prior_start).days <= 380
            and 350 <= (end - prior_end).days <= 380
            and abs((end - start).days - (prior_end - prior_start).days) <= 7
        )
        if (comparable_dates and fact['entity'] == current['entity']
                and fact.get('dimensions', []) == current.get('dimensions', [])
                and _unit(fact) == _unit(current)):
            candidates.append(fact)
    if len(candidates) != 1 or _decimal(candidates[0]['value']) <= 0 or _decimal(current['value']) < 0:
        out['reason'] = 'missing_ambiguous_or_incompatible_prior_period'
        return out
    out['inputs']['prior'] = candidates[0]
    with localcontext() as ctx:
        ctx.prec = 50
        out.update(status='computed', value=_text((_decimal(current['value']) / _decimal(candidates[0]['value']) - 1) * 100), reason=None)
    return out


def _development(fact: Any, as_of: date) -> dict[str, Any]:
    out = {'status': 'unavailable', 'value': None, 'input': fact, 'basis': 'source expense sign: negative favorable, positive adverse; verify source convention'}
    error = _fact_error(fact, as_of)
    if error:
        out['reason'] = error
    elif not fact.get('period_start'):
        out['reason'] = 'requires_duration'
    else:
        out.update(status='computed', value=str(fact['value']), unit=fact['unit'], reason=None)
    return out


def _investment_yield(facts: Mapping[str, Any], as_of: date) -> dict[str, Any]:
    keys = ('general_account_net_investment_income', 'general_account_invested_assets_beginning', 'general_account_invested_assets_ending')
    values = {k: facts.get(k) for k in keys}
    out = {'status': 'unavailable', 'value': None, 'unit': 'percent', 'inputs': values, 'formula': 'annual general-account investment income / average general-account invested assets * 100'}
    if any(_fact_error(f, as_of) for f in values.values()):
        out['reason'] = 'requires_general_account_income_and_matching_average_assets'
        return out
    inc, beg, end = (values[k] for k in keys)
    start, finish = _date(inc.get('period_start')), _date(inc['period_end'])
    annual_period_matches = (
        start is not None and 350 <= (finish - start).days + 1 <= 380
        and not beg.get('period_start') and not end.get('period_start')
        and _date(beg['period_end']) == start - timedelta(days=1)
        and _date(end['period_end']) == finish
    )
    same_account = all(
        fact['entity'] == inc['entity'] and _unit(fact) == _unit(inc)
        and fact.get('dimensions', []) == inc.get('dimensions', [])
        for fact in (beg, end)
    )
    if (not annual_period_matches or not same_account
            or _decimal(beg['value']) <= 0 or _decimal(end['value']) <= 0):
        out['reason'] = 'general_account_period_scope_or_denominator_mismatch'
        return out
    with localcontext() as ctx:
        ctx.prec = 50
        out.update(status='computed', value=_text(_decimal(inc['value']) / ((_decimal(beg['value']) + _decimal(end['value'])) / 2) * 100), reason=None)
    return out


def _investment_spread(yield_result: Mapping[str, Any], credited: Any, as_of: date) -> dict[str, Any]:
    out = {'status': 'unavailable', 'value': None, 'unit': 'percentage_points',
           'formula': 'general-account investment yield - general-account credited rate',
           'inputs': {'yield': yield_result, 'credited_rate': credited}}
    if yield_result['status'] != 'computed' or _fact_error(credited, as_of):
        out['reason'] = 'requires_matching_general_account_yield_and_credited_rate'
        return out
    income = yield_result['inputs']['general_account_net_investment_income']
    if (_unit(credited) not in ('percent', 'pct') or credited.get('period_start') != income.get('period_start')
            or credited.get('period_end') != income.get('period_end') or credited.get('entity') != income.get('entity')
            or credited.get('dimensions', []) != income.get('dimensions', [])):
        out['reason'] = 'credited_rate_period_or_scope_mismatch'
        return out
    with localcontext() as ctx:
        ctx.prec = 50
        out.update(status='computed', value=_text(_decimal(yield_result['value']) - _decimal(credited['value'])), reason=None)
    return out


def _realized_roe(facts: Mapping[str, Any], as_of: date) -> dict[str, Any]:
    keys = ('net_income_common', 'prior_common_equity', 'common_equity')
    inputs = {key: facts.get(key) for key in keys}
    result = {'status': 'unavailable', 'value': None, 'unit': 'percent', 'inputs': inputs,
              'formula': 'annual common net income / average beginning and ending common equity * 100'}
    for key, fact in inputs.items():
        error = _fact_error(fact, as_of)
        if error:
            result['reason'] = f'{key}:{error}'
            return result
    income, beginning, ending = (inputs[k] for k in keys)
    start, end = _date(income.get('period_start')), _date(income['period_end'])
    if not start or not 350 <= (end - start).days + 1 <= 380:
        result['reason'] = 'requires_full_year_or_ttm_income'
    elif beginning.get('period_start') or ending.get('period_start') or _date(beginning['period_end']) != start - timedelta(days=1) or _date(ending['period_end']) != end:
        result['reason'] = 'equity_period_mismatch'
    elif any(x.get('dimensions') for x in (income, beginning, ending)) or len({x['entity'] for x in (income, beginning, ending)}) != 1:
        result['reason'] = 'entity_or_dimensions_mismatch'
    elif len({_unit(x) for x in (income, beginning, ending)}) != 1:
        result['reason'] = 'currency_or_unit_mismatch'
    elif _decimal(beginning['value']) <= 0 or _decimal(ending['value']) <= 0:
        result['reason'] = 'nonpositive_common_equity'
    else:
        with localcontext() as ctx:
            ctx.prec = 50
            average = (_decimal(beginning['value']) + _decimal(ending['value'])) / 2
            result.update(status='computed', value=_text(_decimal(income['value']) / average * 100), reason=None)
    return result


def _reported_ratios(ratios: Mapping[str, Any], as_of: date, metadata: Mapping[str, Any]) -> dict[str, Any]:
    keys = ('loss_and_lae_ratio_pct', 'expense_ratio_pct', 'combined_ratio_pct')
    inputs = {key: ratios.get(key) for key in keys}
    output: dict[str, Any] = {'status': 'unavailable', 'inputs': inputs,
                              'reported_combined_pct': None, 'component_sum_pct': None,
                              'reported_minus_components_pp': None, 'recalculated_combined_pct': None}
    for key, fact in inputs.items():
        if not isinstance(fact, Mapping) or _decimal(fact.get('value')) is None:
            output['reason'] = f'{key}:missing_or_invalid'
            return output
        if (fact.get('unit') != 'percent' or fact.get('scope') != 'consolidated'
                or not fact.get('source_id') or not fact.get('table_id') or not fact.get('basis') or not fact.get('entity')
                or not _date(fact.get('period_end')) or not _date(fact.get('filed_at'))
                or not (fact.get('period_start') or fact.get('period_kind') == 'annual')):
            output['reason'] = f'{key}:missing_provenance_or_scope'
            return output
        if not str(fact['source_id']).startswith(str(fact['table_id']) + ':row:'):
            output['reason'] = f'{key}:row_source_mismatch'
            return output
        start, end, filed = _date(fact.get('period_start')), _date(fact['period_end']), _date(fact['filed_at'])
        if (fact.get('period_start') and (not start or start > end)) or end > as_of or filed > as_of:
            output['reason'] = f'{key}:invalid_or_future_period'
            return output
    if any(len({str(inputs[k].get(field)) for k in keys}) != 1 for field in ('table_id', 'basis', 'entity', 'period_start', 'period_kind', 'period_end')):
        output['reason'] = 'reported_ratios_scope_or_period_mismatch'
        return output
    cik = str(metadata.get('cik') or '').lstrip('0')
    entity = str(inputs[keys[0]]['entity']).lstrip('0')
    report_date = metadata.get('reportDate') or metadata.get('report_date') or metadata.get('period_end') or metadata.get('period_end_date')
    if not cik or entity != cik or not report_date or str(inputs[keys[0]]['period_end']) != str(report_date):
        output['reason'] = 'issuer_or_report_date_mismatch'
        return output
    with localcontext() as ctx:
        ctx.prec = 50
        calculated = _decimal(inputs[keys[0]]['value']) + _decimal(inputs[keys[1]]['value'])
        output.update(status='computed', reported_combined_pct=str(inputs[keys[2]]['value']),
                      component_sum_pct=_text(calculated),
                      reported_minus_components_pp=_text(_decimal(inputs[keys[2]]['value']) - calculated), reason=None)
        if ratios.get('no_additional_components') is True:
            output['recalculated_combined_pct'] = _text(calculated)
    return output


def evaluate_insurer_valuation(snapshot: Mapping[str, Any], *, as_of: date | str,
        market_cap: str | None, market_cap_currency: str | None, market_cap_as_of: date | str | None,
        normalized_roe_pct: str | None, coe_pct: str | None, terminal_g_pct: str | None,
        market_cap_source: str | None = None, normalized_roe_basis: str | None = None) -> dict[str, Any]:
    """Explicit common-equity P/B and steady-state Gordon assumptions, never a price target."""
    effective = _boundary(as_of)
    if not effective:
        raise ValueError('invalid as_of')
    facts = snapshot.get('metrics') or {}
    equity = facts.get('common_equity')
    cap, roe, ke, growth = map(_decimal, (market_cap, normalized_roe_pct, coe_pct, terminal_g_pct))
    result: dict[str, Any] = {'as_of': effective.isoformat(), 'status': 'unavailable', 'p_to_b': None,
        'implied_roe_pct': None, 'justified_p_to_b': None, 'roe_spread_pp': None,
        'inputs': {'common_equity': equity, 'market_cap': market_cap, 'market_cap_currency': market_cap_currency,
                   'market_cap_as_of': str(market_cap_as_of) if market_cap_as_of else None,
                   'market_cap_source': market_cap_source, 'normalized_roe_pct': normalized_roe_pct,
                   'normalized_roe_basis': normalized_roe_basis, 'coe_pct': coe_pct, 'terminal_g_pct': terminal_g_pct},
        'formulas': {'p_to_b': 'common market capitalization / common equity',
                     'implied_roe_pct': 'g + P/B * (cost of equity - g)',
                     'justified_p_to_b': '(normalized ROE - g) / (cost of equity - g)'},
        'notes': ['Steady-state Gordon model assumes sustainable ROE and growth; it is a scenario, not a prediction.']}
    error = _fact_error(equity, effective)
    cap_date = _boundary(market_cap_as_of)
    if error:
        result['reason'] = f'common_equity:{error}'
    elif equity.get('dimensions'):
        result['reason'] = 'common_equity_not_consolidated'
    elif equity.get('period_start'):
        result['reason'] = 'common_equity_not_instant'
    elif cap is None or cap <= 0 or not cap_date or cap_date > effective or cap_date < _date(equity['period_end']):
        result['reason'] = 'invalid_market_cap_or_date'
    elif not isinstance(market_cap_source, str) or not market_cap_source.strip():
        result['reason'] = 'missing_common_market_cap_source'
    elif not market_cap_currency or market_cap_currency.lower().split(':')[-1] != _unit(equity):
        result['reason'] = 'currency_mismatch'
    elif _decimal(equity['value']) <= 0:
        result['reason'] = 'nonpositive_common_equity'
    else:
        with localcontext() as ctx:
            ctx.prec = 50
            pb = cap / _decimal(equity['value'])
            result.update(status='computed', p_to_b=_text(pb), reason=None)
            if ke is None or growth is None or ke <= growth:
                result['notes'].append('Implied ROE requires explicit cost of equity greater than growth.')
            else:
                implied = growth + pb * (ke - growth)
                result['implied_roe_pct'] = _text(implied)
                if roe is not None and isinstance(normalized_roe_basis, str) and normalized_roe_basis.strip():
                    result['justified_p_to_b'] = _text((roe - growth) / (ke - growth))
                    result['roe_spread_pp'] = _text(roe - implied)
                else:
                    result['notes'].append('Normalized ROE and its estimation basis are required for a comparison.')
    return result
