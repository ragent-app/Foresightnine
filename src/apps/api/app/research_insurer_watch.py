"""Pure insurer watch decisions; callers own persistence, scheduling and delivery.

All thresholds are supplied by the caller. Values and threshold changes use
percentage points for percent ratios. A state may be saved and passed back to
suppress repeated events; it never asserts delivery or user acceptance.
"""
from __future__ import annotations

from datetime import date, datetime, time, timezone
from decimal import Decimal, InvalidOperation, localcontext
import hashlib
import json
from typing import Any, Mapping

# Direction describes deterioration in the measured indicator, not a trading signal.
WATCH_METRICS = {
    'combined_ratio_pct': ('percent', 'higher'),
    'loss_and_lae_ratio_pct': ('percent', 'higher'),
    'underwriting_expense_ratio_pct': ('percent', 'higher'),
    'benefits_to_earned_premiums_pct': ('percent', 'higher'),
    'net_premiums_earned_yoy_pct': ('percent', 'lower'),
    'realized_roe_pct': ('percent', 'lower'),
    'general_account_investment_yield_pct': ('percent', 'lower'),
    'general_account_spread_pp': ('pp', 'lower'),
    'prior_year_claims_development': ('currency', 'higher'),
}


def _decimal(value: Any) -> Decimal | None:
    try:
        v = Decimal(str(value))
        return v if v.is_finite() else None
    except (InvalidOperation, TypeError, ValueError):
        return None


def _get(obj: Any, key: str) -> Any:
    return obj.get(key) if isinstance(obj, Mapping) else getattr(obj, key, None)


def _day(value: Any) -> date | None:
    if isinstance(value, datetime):
        return None
    if isinstance(value, date):
        return value
    try:
        if not isinstance(value, str) or len(value) != 10:
            return None
        parsed = date.fromisoformat(value)
        return parsed if parsed.isoformat() == value else None
    except ValueError:
        return None


def _published(value: Any) -> datetime | None:
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace('Z', '+00:00'))
        except ValueError:
            return None
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        return None
    return value.astimezone(timezone.utc)


def _hash(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), default=str).encode()).hexdigest()


def _unavailable(reason: str, state: Mapping[str, Any] | None) -> dict[str, Any]:
    return {'status': 'unavailable', 'reason': reason, 'emit': False, 'event_id': None,
            'next_state': dict(state) if state else None}


def observation_from_diagnostics(diagnostics: Mapping[str, Any], metric_id: str, *,
                                 context: Mapping[str, Any]) -> dict[str, Any]:
    """Wrap a C2 value in caller-supplied scope and provenance; no context is guessed.

    For segment values, pass that segment's metric dictionary as diagnostics['metrics'].
    The caller must provide CIK, period, definition, basis, scope, source and publication.
    """
    metric = (diagnostics.get('metrics') or {}).get(metric_id)
    result = dict(context)
    result['metric_id'] = metric_id
    if not isinstance(metric, Mapping) or metric.get('status') not in ('computed', 'reported') or metric.get('value') is None:
        result.update(value=None, status=(metric or {}).get('status', 'unavailable'),
                      unavailable_reason=(metric or {}).get('reason', 'metric_unavailable'))
    else:
        if metric.get('status') == 'reported':
            fact = metric.get('input')
            if not isinstance(fact, Mapping) or not fact.get('source_id') or str(context.get('period_end')) != str(fact.get('period_end')) or str(context.get('cik', '')).lstrip('0') != str(fact.get('entity', '')).lstrip('0') or context.get('basis') != fact.get('basis') or context.get('scope') != fact.get('scope') or not _published(context.get('published_at')) or not _day(fact.get('filed_at')) or _published(context.get('published_at')).date() < _day(fact.get('filed_at')):
                result.update(value=None, status='unavailable', unavailable_reason='reported_fact_context_mismatch')
                return result
            result['source_ref'] = fact['source_id']
            result['period_kind'] = fact.get('period_kind')
        result.update(value=metric['value'], status='computed', unit=('pp' if metric.get('unit') == 'percentage_points' else metric.get('unit')), evidence=metric.get('inputs') or metric.get('input'))
    return result


def evaluate_insurer_watch(current: Any, baseline: Any, *, as_of: date | str,
        threshold: str, recovery_threshold: str, worsening_step: str, state: Mapping[str, Any] | None = None,
        accepted: bool = False, comparison: str = 'previous') -> dict[str, Any]:
    """Evaluate adverse change or peer gap against explicit trigger and recovery levels.

    ``previous`` compares sequential periods of equal duration for one issuer;
    ``peer`` compares two separately identified issuers at the same period. The
    adverse delta is current minus baseline for higher-is-worse, reversed otherwise.
    Recovery must be strictly less than the trigger. Preserve next_state between runs.
    """
    today = _day(as_of)
    if not today:
        raise ValueError('as_of must be a date or YYYY-MM-DD')
    if comparison not in ('previous', 'peer'):
        raise ValueError('invalid comparison')
    trigger, recovery, step = _decimal(threshold), _decimal(recovery_threshold), _decimal(worsening_step)
    if trigger is None or recovery is None or step is None or step <= 0 or trigger <= 0 or recovery >= trigger:
        raise ValueError('explicit positive threshold and lower recovery_threshold required')
    metric_id = _get(current, 'metric_id')
    if metric_id not in WATCH_METRICS:
        return _unavailable('unsupported_metric', state)
    expected_unit, direction = WATCH_METRICS[metric_id]
    if _get(current, 'status') not in (None, 'computed') or _get(baseline, 'status') not in (None, 'computed'):
        return _unavailable('metric_not_computed', state)
    for obs in (current, baseline):
        if _decimal(_get(obs, 'value')) is None:
            return _unavailable('missing_or_invalid_value', state)
        if not all(_get(obs, k) for k in ('cik', 'metric_id', 'source_ref', 'basis', 'scope', 'insurer_type', 'measure_basis', 'definition', 'kind')):
            return _unavailable('missing_provenance_or_scope', state)
        if any(str(_get(obs, k)).strip().lower() in ('unknown', 'unspecified', 'none', 'n/a') for k in ('basis', 'scope', 'insurer_type', 'measure_basis', 'definition')):
            return _unavailable('unknown_definition_or_scope', state)
        if _get(obs, 'insurer_type') not in ('property_casualty', 'life', 'multiline') or _get(obs, 'measure_basis') not in ('gross', 'net', 'not_applicable'):
            return _unavailable('unknown_definition_or_scope', state)
        if _get(obs, 'kind') != 'actual':
            return _unavailable('forecast_not_comparable', state)
        if not _day(_get(obs, 'period_end')) or not _published(_get(obs, 'published_at')):
            return _unavailable('invalid_period_or_publication', state)
        if _published(_get(obs, 'published_at')).date() < _day(_get(obs, 'period_end')):
            return _unavailable('publication_before_period', state)
        if _day(_get(obs, 'period_end')) > today or _published(_get(obs, 'published_at')) > datetime.combine(today, time.max, timezone.utc):
            return _unavailable('future_evidence', state)
        start = _get(obs, 'period_start')
        if start is not None and (not _day(start) or _day(start) > _day(_get(obs, 'period_end'))):
            return _unavailable('invalid_period', state)
    for field in ('metric_id', 'unit', 'basis', 'scope', 'insurer_type', 'measure_basis', 'definition'):
        if _get(current, field) != _get(baseline, field):
            return _unavailable(f'{field}_mismatch', state)
    unit = str(_get(current, 'unit') or '')
    if (expected_unit != 'currency' and unit != expected_unit) or (expected_unit == 'currency' and not (unit.lower().startswith('iso4217:') or unit == 'USD')):
        return _unavailable('unit_mismatch', state)
    start, end = _day(_get(current, 'period_start')), _day(_get(current, 'period_end'))
    previous_start, previous_end = _day(_get(baseline, 'period_start')), _day(_get(baseline, 'period_end'))
    current_kind, baseline_kind = _get(current, 'period_kind'), _get(baseline, 'period_kind')
    if current_kind != baseline_kind:
        return _unavailable('period_kind_mismatch', state)
    if comparison == 'peer':
        current_cik, baseline_cik = str(_get(current, 'cik')), str(_get(baseline, 'cik'))
        if (current_cik.isdigit() and baseline_cik.isdigit() and int(current_cik) == int(baseline_cik)) or current_cik == baseline_cik or (start, end) != (previous_start, previous_end):
            return _unavailable('peer_identity_or_period_mismatch', state)
    else:
        if _get(current, 'cik') != _get(baseline, 'cik') or end <= previous_end:
            return _unavailable('issuer_or_period_mismatch', state)
        if (start is None) != (previous_start is None):
            return _unavailable('period_kind_mismatch', state)
        if start is not None and (not 1 <= (start - previous_end).days <= 10 or abs((end-start).days - (previous_end-previous_start).days) > 7):
            return _unavailable('period_duration_or_overlap_mismatch', state)
        if start is None and current_kind == 'annual' and not 350 <= (end - previous_end).days <= 380:
            return _unavailable('period_gap', state)
        if start is None and (end - previous_end).days > 380:
            return _unavailable('period_gap', state)
    identity = {'metric_id': metric_id, 'cik': _get(current, 'cik'), 'comparison': comparison,
                'peer_cik': _get(baseline, 'cik') if comparison == 'peer' else None,
                'scope': _get(current, 'scope'), 'unit': unit, 'basis': _get(current, 'basis'),
                'insurer_type': _get(current, 'insurer_type'), 'measure_basis': _get(current, 'measure_basis'),
                'definition': _get(current, 'definition'), 'threshold': str(trigger), 'recovery_threshold': str(recovery), 'worsening_step': str(step)}
    key = _hash(identity)
    if state and state.get('key') != key:
        return _unavailable('watch_state_mismatch', state)
    if state and (today.isoformat() < str(state.get('as_of', '')) or end.isoformat() < str(state.get('period_end', ''))):
        return _unavailable('out_of_order_observation', state)
    if state and end.isoformat() == state.get('period_end') and _get(current, 'source_ref') == state.get('current_source_ref') and _decimal(_get(current, 'value')) != _decimal(state.get('current_value')):
        return _unavailable('evidence_value_conflict', state)
    if state and end.isoformat() == state.get('period_end') and state.get('published_at') and _published(_get(current, 'published_at')) < _published(state['published_at']):
        return _unavailable('out_of_order_observation', state)
    with localcontext() as ctx:
        ctx.prec = 50
        change = _decimal(_get(current, 'value')) - _decimal(_get(baseline, 'value'))
        adverse = change if direction == 'higher' else -change
    active_before = bool(state and state.get('active'))
    active = adverse > recovery if active_before else adverse >= trigger
    transition = 'triggered' if active and not active_before else 'recovered' if active_before and not active else 'ongoing' if active else 'normal'
    event_evidence = _hash([_get(current, 'source_ref'), _get(baseline, 'source_ref'), end.isoformat()])
    anchor = _decimal((state or {}).get('alert_adverse'))
    if active and active_before and (state or {}).get('accepted') and anchor is not None and adverse >= anchor + step and event_evidence != state.get('alert_evidence'):
        transition = 'worsened'
    event_id = _hash({'key': key, 'transition': transition, 'source_ref': _get(current, 'source_ref'),
                      'baseline_source_ref': _get(baseline, 'source_ref'), 'period_end': end.isoformat()}) if transition in ('triggered', 'recovered', 'worsened') else None
    next_state = {'key': key, 'active': active, 'accepted': (bool(state and state.get('accepted')) or accepted) if active else False,
                  'last_event_id': event_id or (state or {}).get('last_event_id'),
                  'alert_adverse': str(adverse) if transition in ('triggered', 'worsened') else (state or {}).get('alert_adverse'),
                  'alert_evidence': event_evidence if transition in ('triggered', 'worsened') else (state or {}).get('alert_evidence'),
                  'period_end': end.isoformat(), 'as_of': today.isoformat(), 'published_at': _published(_get(current, 'published_at')).isoformat(),
                  'current_source_ref': _get(current, 'source_ref'), 'current_value': str(_get(current, 'value'))}
    return {'status': transition, 'reason': None, 'emit': event_id is not None, 'event_id': event_id,
            'metric_id': metric_id, 'direction': direction, 'adverse_change': format(adverse, 'f'),
            'change_unit': 'percentage_points' if unit == 'percent' else unit,
            'threshold': str(trigger), 'recovery_threshold': str(recovery), 'comparison': comparison,
            'current_source_ref': _get(current, 'source_ref'), 'baseline_source_ref': _get(baseline, 'source_ref'),
            'next_state': next_state}


def evaluate_insurer_peer_watch(peer_result: Any, *, as_of: date | str, threshold: str,
                                recovery_threshold: str, worsening_step: str, state: Mapping[str, Any] | None = None,
                                accepted: bool = False) -> dict[str, Any]:
    """Evaluate a C3 peer median, retaining each comparable peer as evidence."""
    primary = _get(peer_result, 'primary')
    peers = _get(peer_result, 'included') or ()
    reported_median = _decimal(_get(peer_result, 'median'))
    if primary is None or len(peers) < 2 or reported_median is None:
        return _unavailable('insufficient_comparable_peers', state)
    values = []
    for peer in peers:
        check = evaluate_insurer_watch(primary, peer, as_of=as_of, threshold=threshold,
                                       recovery_threshold=recovery_threshold, worsening_step=worsening_step, comparison='peer')
        if check['status'] == 'unavailable':
            return _unavailable('incompatible_peer:' + check['reason'], state)
        values.append(_decimal(_get(peer, 'value')))
    ids = [str(int(str(_get(peer, 'cik')))) if str(_get(peer, 'cik')).isdigit() else str(_get(peer, 'cik')) for peer in peers]
    if len(set(ids)) != len(ids):
        return _unavailable('duplicate_peer', state)
    values.sort()
    n = len(values)
    with localcontext() as ctx:
        ctx.prec = 50
        median = values[n // 2] if n % 2 else (values[n // 2 - 1] + values[n // 2]) / 2
    if median != reported_median:
        return _unavailable('peer_median_mismatch', state)
    fields = ('metric_id', 'unit', 'period_start', 'period_end', 'period_kind', 'published_at', 'basis', 'scope',
              'insurer_type', 'measure_basis', 'definition', 'kind')
    synthetic = {field: _get(primary, field) for field in fields}
    synthetic.update(cik='peer-group:' + _hash(sorted(ids)), value=str(median),
                     source_ref='peer-group:' + _hash(sorted(str(_get(p, 'source_ref')) for p in peers)))
    result = evaluate_insurer_watch(primary, synthetic, as_of=as_of, threshold=threshold,
                                    recovery_threshold=recovery_threshold, worsening_step=worsening_step, comparison='peer', state=state, accepted=accepted)
    result['peer_evidence'] = [{'cik': _get(p, 'cik'), 'source_ref': _get(p, 'source_ref'),
                                'value': str(_get(p, 'value')), 'published_at': str(_get(p, 'published_at'))} for p in peers]
    result['median'] = str(median)
    result['excluded'] = _get(peer_result, 'excluded')
    return result
