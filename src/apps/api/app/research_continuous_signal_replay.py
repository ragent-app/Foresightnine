"""Offline, point-in-time B/C replay against an account's persisted portfolio.

The caller supplies authorized, independently checked series and explicit research
thresholds. This path neither fetches data nor creates notifications or trades.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

from .research_continuous_signals import ReturnSeries, assess_portfolio_impact, evaluate_anomaly
from .research_portfolio_service import load_account_portfolio_snapshots


@dataclass(frozen=True)
class ReviewedSeries:
    series: ReturnSeries
    source_ref: str
    authorized: bool
    independently_checked: bool
    storage_allowed: bool = False
    display_allowed: bool = False
    export_allowed: bool = False


@dataclass(frozen=True)
class TrustedSignalInputs:
    """Server-only injection; never deserialize this from an HTTP request."""
    account_id: str
    topic_id: str
    symbol: str
    security_id: str
    stock: ReviewedSeries
    market: ReviewedSeries
    industry: ReviewedSeries
    min_history: int
    b_threshold: float
    c_threshold: float
    contribution_threshold: float
    thresholds_independently_validated: bool
    validation_ref: str
    simple_case_confirmed: bool


def replay_position_signal(*, account_id: str, portfolio_repo: Any, security_id: str,
    stock: ReviewedSeries, market: ReviewedSeries | None, industry: ReviewedSeries | None,
    cutoff: datetime, min_history: int, b_threshold: float, c_threshold: float,
    contribution_threshold: float, simple_case_confirmed: bool,
    portfolio_value: float | None = None) -> dict[str, Any]:
    """Run a bounded replay using only weights recorded and effective before the return.

    Authorization and validation attestations are established by the trusted caller,
    never inferred from prices or a user-provided source name.
    """
    if not account_id or not security_id:
        raise ValueError('account and security identity are required')
    if stock.series.name != security_id:
        return {'status': 'unavailable', 'reason': 'stock series security identity mismatch'}
    supplied = [v for v in (stock, market, industry) if v is not None]
    if any(not v.source_ref or not v.authorized or not v.independently_checked for v in supplied):
        return {'status': 'unavailable', 'reason': 'source authorization or independent verification missing'}
    anomaly = evaluate_anomaly(stock.series, market.series if market else None,
        industry.series if industry else None, cutoff=cutoff, min_history=min_history,
        b_threshold=b_threshold, c_threshold=c_threshold)
    output: dict[str, Any] = {'status': 'evaluated', 'anomaly': asdict(anomaly),
        'b': asdict(anomaly.b), 'c': asdict(anomaly.c),
        'company_review': {'status': anomaly.c.status, 'reason': anomaly.c.reason},
        'sources': [v.source_ref for v in supplied], 'thresholds': {'min_history': min_history,
        'b': b_threshold, 'c': c_threshold, 'contribution': contribution_threshold}}
    start = anomaly.interval_start
    if start is None or anomaly.stock_return is None:
        output['portfolio_impact'] = {'route': 'unknown', 'reason': 'return interval unavailable'}
        return output
    snapshots, _ = load_account_portfolio_snapshots(portfolio_repo, account_id, 'real', metadata_as_of=start)
    eligible = [s for s in snapshots if s.recorded_at <= start and s.effective_at <= start]
    if not eligible:
        output['portfolio_impact'] = {'route': 'unknown', 'reason': 'no portfolio version known at interval start'}
        return output
    latest = max(eligible, key=lambda s: (s.effective_at, s.recorded_at, s.version))
    positions = [p for p in latest.positions if p.security_id == security_id]
    if len(positions) != 1:
        output['portfolio_impact'] = {'route': 'unknown', 'reason': 'security identity absent or ambiguous in portfolio'}
        return output
    position = positions[0]
    _, metadata = load_account_portfolio_snapshots(portfolio_repo, account_id, 'real', metadata_version=latest.version)
    position_meta = metadata.get(security_id, {})
    watchlist = position_meta.get('is_watchlist')
    if position.weight_pct is None and watchlist is not True:
        output['portfolio_version'] = latest.version
        output['portfolio_impact'] = {'route': 'unknown', 'reason': 'holding weight or watchlist classification unavailable'}
        return output
    if position.weight_pct is not None and watchlist is True:
        output['portfolio_version'] = latest.version
        output['portfolio_impact'] = {'route': 'unknown', 'reason': 'position and watchlist classification conflict'}
        return output
    weight = float(position.weight_pct / 100) if position.weight_pct is not None else None
    # B represents own-history shock. C remains a separate company-review route.
    from .research_continuous_signals import AnomalyResult
    b_candidate = True if anomaly.b.status == 'triggered' else False if anomaly.b.status == 'not_triggered' else None
    b_only = AnomalyResult(anomaly.b, anomaly.c, b_candidate, anomaly.interval_start, anomaly.stock_return)
    impact = assess_portfolio_impact(b_only, stock_return=anomaly.stock_return,
        holding=watchlist is not True, weight=weight, weight_as_of=max(latest.recorded_at, latest.effective_at),
        period_start=start, simple_case_confirmed=simple_case_confirmed,
        contribution_threshold=contribution_threshold, portfolio_value=portfolio_value)
    output['portfolio_version'] = latest.version
    output['portfolio_impact'] = asdict(impact)
    return output


def evaluate_trusted_signal(inputs: TrustedSignalInputs, *, account_id: str, topic_id: str,
    symbol: str, cutoff: datetime, quote: Any, portfolio_repo: Any) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Evaluate only a scoped, server-injected and independently validated input."""
    import hashlib
    import json
    from zoneinfo import ZoneInfo

    disabled = lambda reason: ({'status': 'disabled', 'reason': reason}, None)
    if not isinstance(inputs, TrustedSignalInputs):
        return disabled('No trusted server-side signal input was supplied.')
    if (inputs.account_id != account_id or inputs.topic_id != topic_id or inputs.symbol.upper() != symbol.upper()
            or inputs.security_id.partition(':')[2].upper() != symbol.upper()):
        return disabled('Signal input account, topic or security identity does not match.')
    if inputs.thresholds_independently_validated is not True or not isinstance(inputs.validation_ref, str) or not inputs.validation_ref.strip():
        return disabled('Detection thresholds have not been independently validated.')
    reviewed = (inputs.stock, inputs.market, inputs.industry)
    if any(not isinstance(item, ReviewedSeries) or not isinstance(item.series, ReturnSeries) for item in reviewed):
        return disabled('Stock, market and industry reviewed series are required.')
    if type(inputs.min_history) is not int:
        return disabled('The explicit minimum history must be an integer.')
    if any(item.authorized is not True or item.independently_checked is not True or item.storage_allowed is not True or item.display_allowed is not True or not item.source_ref for item in reviewed):
        return disabled('Source authorization, verification, storage or display permission is missing.')
    if (not quote or quote.is_simulated or quote.provider.lower() in {'manual', 'manual_input', 'simulated_control'}
            or not quote.price_usd or not quote.price_date or not inputs.stock.series.current):
        return disabled('A real quote and an aligned verified return interval are required.')
    end = inputs.stock.series.current.end
    if end.utcoffset() is None or end.astimezone(ZoneInfo('America/New_York')).date().isoformat() != quote.price_date:
        return disabled('The verified return interval does not match the quote session.')
    if inputs.stock.series.currency != 'USD':
        return disabled('The return series and research quote currency do not match.')
    try:
        result = replay_position_signal(account_id=account_id, portfolio_repo=portfolio_repo,
            security_id=inputs.security_id, stock=inputs.stock, market=inputs.market, industry=inputs.industry,
            cutoff=cutoff, min_history=inputs.min_history, b_threshold=inputs.b_threshold,
            c_threshold=inputs.c_threshold, contribution_threshold=inputs.contribution_threshold,
            simple_case_confirmed=inputs.simple_case_confirmed)
    except (TypeError, ValueError, ArithmeticError):
        return disabled('Signal inputs or explicit thresholds are invalid.')
    if result.get('status') != 'evaluated':
        return disabled(result.get('reason', 'Signal evaluation is unavailable.'))
    # Unknown methods remain visible but do not count as an effective detection.
    result['status'] = 'evaluated' if any(result[key]['status'] != 'unavailable' for key in ('b', 'c')) else 'unavailable'
    payload = json.loads(json.dumps(asdict(inputs), default=lambda obj: obj.isoformat() if isinstance(obj, datetime) else str(obj)))
    payload['cutoff'] = cutoff.isoformat()
    payload['portfolio_version'] = result.get('portfolio_version')
    payload['result'] = json.loads(json.dumps(result, default=lambda obj: obj.isoformat() if isinstance(obj, datetime) else str(obj)))
    identity = {'inputs': asdict(inputs), 'portfolio_version': result.get('portfolio_version')}
    digest = hashlib.sha256(json.dumps(identity, sort_keys=True, separators=(',', ':'),
        default=lambda obj: obj.isoformat() if isinstance(obj, datetime) else str(obj)).encode()).hexdigest()
    result = payload['result']
    result.update({'security_id': inputs.security_id, 'validation_ref': inputs.validation_ref, 'replay_id': digest,
                   'exportable': all(item.export_allowed is True for item in reviewed)})
    return result, payload


def replay_saved_signal(record: dict[str, Any], *, account_id: str, topic_id: str,
                        portfolio_repo: Any) -> dict[str, Any]:
    """Recompute a persisted internal record using its original data and cutoff."""
    from .research_continuous_signals import DailyReturn
    if record.get('account_id') != account_id or record.get('topic_id') != topic_id:
        raise ValueError('signal replay does not belong to this account and topic')
    payload = record.get('payload')
    if not isinstance(payload, dict) or payload.get('account_id') != account_id or payload.get('topic_id') != topic_id:
        raise ValueError('signal replay payload scope is invalid')
    if payload.get('thresholds_independently_validated') is not True or not payload.get('validation_ref'):
        raise ValueError('signal replay threshold validation is unavailable')
    import hashlib
    import json
    input_keys = TrustedSignalInputs.__dataclass_fields__.keys()
    identity = {'inputs': {key: payload[key] for key in input_keys}, 'portfolio_version': payload.get('portfolio_version')}
    digest = hashlib.sha256(json.dumps(identity, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    if digest != record.get('replay_id'):
        raise ValueError('signal replay input integrity check failed')
    def restore(value: dict[str, Any]) -> ReviewedSeries:
        if any(value.get(key) is not True for key in ('authorized', 'independently_checked', 'storage_allowed', 'display_allowed')):
            raise ValueError('signal replay source authorization is unavailable')
        def point(raw: dict[str, Any]) -> DailyReturn:
            return DailyReturn(start=datetime.fromisoformat(raw['start']), end=datetime.fromisoformat(raw['end']),
                available_at=datetime.fromisoformat(raw['available_at']), value=raw['value'])
        raw = value['series']
        series = ReturnSeries(name=raw['name'], currency=raw['currency'], session=raw['session'],
            adjustment_basis=raw['adjustment_basis'], corporate_actions_verified=raw['corporate_actions_verified'],
            coverage_verified=raw['coverage_verified'], history=tuple(point(p) for p in raw['history']),
            current=point(raw['current']) if raw['current'] else None)
        return ReviewedSeries(series=series, source_ref=value['source_ref'], authorized=value['authorized'],
            independently_checked=value['independently_checked'], storage_allowed=value['storage_allowed'],
            display_allowed=value['display_allowed'], export_allowed=value['export_allowed'])
    result = replay_position_signal(account_id=account_id, portfolio_repo=portfolio_repo,
        security_id=payload['security_id'], stock=restore(payload['stock']), market=restore(payload['market']),
        industry=restore(payload['industry']), cutoff=datetime.fromisoformat(payload['cutoff']),
        min_history=payload['min_history'], b_threshold=payload['b_threshold'], c_threshold=payload['c_threshold'],
        contribution_threshold=payload['contribution_threshold'], simple_case_confirmed=payload['simple_case_confirmed'])
    if result.get('portfolio_version') != payload.get('portfolio_version'):
        return {'status': 'unavailable', 'reason': 'The original portfolio version is unavailable for replay.'}
    return result
