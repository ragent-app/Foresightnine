"""Offline B/C research calculations. No data fetching, persistence, alerts or trading.

Returns are decimal fractions, e.g. -0.08 is -8%. The caller supplies reviewed
thresholds and data-quality attestations; this module does not validate licenses.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from math import isfinite, sqrt
from statistics import mean, stdev
from typing import Literal


@dataclass(frozen=True)
class DailyReturn:
    start: datetime
    end: datetime
    available_at: datetime
    value: float


@dataclass(frozen=True)
class ReturnSeries:
    name: str
    currency: str
    session: str  # Identifies the exact daily session/window, not just the exchange.
    adjustment_basis: str
    corporate_actions_verified: bool
    coverage_verified: bool
    history: tuple[DailyReturn, ...]
    current: DailyReturn | None


@dataclass(frozen=True)
class SignalResult:
    status: Literal["triggered", "not_triggered", "unavailable"]
    score: float | None = None
    current_value: float | None = None
    expected_value: float | None = None
    historical_std: float | None = None
    sample_count: int = 0
    reason: str | None = None


@dataclass(frozen=True)
class AnomalyResult:
    b: SignalResult
    c: SignalResult
    # One combined candidate, even when both methods fire. None means the
    # observable methods did not fire but at least one method is unavailable.
    candidate: bool | None
    interval_start: datetime | None = None
    stock_return: float | None = None


@dataclass(frozen=True)
class PortfolioImpact:
    route: Literal["no_candidate", "unknown", "summary", "threshold_met"]
    contribution: float | None = None  # fraction of total portfolio, not pp
    amount: float | None = None
    reason: str | None = None


def _aware(value: datetime) -> bool:
    return value.tzinfo is not None and value.utcoffset() is not None


def _validate(series: ReturnSeries, cutoff: datetime, minimum: int) -> str | None:
    if not series.name or not series.currency or not series.session or not series.adjustment_basis:
        return "series identity, currency, session and adjustment basis are required"
    if not series.corporate_actions_verified or not series.coverage_verified:
        return "corporate actions or coverage not verified"
    if series.current is None:
        return "current return missing"
    all_points = (*series.history, series.current)
    for point in all_points:
        if not all(_aware(t) for t in (point.start, point.end, point.available_at)):
            return "timestamps must include a timezone"
        if point.start >= point.end or point.end - point.start > timedelta(days=1) or point.available_at < point.end or point.available_at > cutoff:
            return "invalid timing or data not yet available at cutoff"
        if not isfinite(point.value) or point.value < -1:
            return "invalid return"
    if series.current.end > cutoff:
        return "current return ends after cutoff"
    keys = [(p.start, p.end) for p in series.history]
    if len(set(keys)) != len(keys) or any(p.end > series.current.start or p.available_at > series.current.start for p in series.history):
        return "history must be unique and available before the current interval"
    ordered = sorted(series.history, key=lambda p: p.start)
    if any(left.end > right.start for left, right in zip(ordered, ordered[1:])):
        return "historical intervals overlap"
    if len(series.history) < minimum:
        return "insufficient historical coverage"
    return None


def _solve_three(matrix: list[list[float]], rhs: list[float]) -> list[float] | None:
    """Pivoted elimination for the three-parameter intercept/market/industry fit."""
    a = [row[:] + [rhs[i]] for i, row in enumerate(matrix)]
    scale = max(abs(v) for row in matrix for v in row)
    if scale == 0:
        return None
    for col in range(3):
        pivot = max(range(col, 3), key=lambda i: abs(a[i][col]))
        if abs(a[pivot][col]) <= scale * 1e-12:
            return None
        a[col], a[pivot] = a[pivot], a[col]
        divisor = a[col][col]
        a[col] = [v / divisor for v in a[col]]
        for row in range(3):
            if row != col:
                factor = a[row][col]
                a[row] = [a[row][j] - factor * a[col][j] for j in range(4)]
    return [row[3] for row in a]


def evaluate_anomaly(stock: ReturnSeries, market: ReturnSeries | None, industry: ReturnSeries | None, *,
                     cutoff: datetime, min_history: int, b_threshold: float, c_threshold: float) -> AnomalyResult:
    """Compute B and C separately from pre-interval history and explicit thresholds.

    B is (stock return - historical mean) / sample standard deviation. C fits
    OLS with intercept, market and industry returns, then divides the current
    residual by historical residual standard error sqrt(SSE/(n-3)). This is a
    specified research baseline, not a validated anomaly probability or alert rule.
    All three series must contain exactly the same historical intervals for C.
    """
    if not _aware(cutoff) or min_history < 4:
        raise ValueError("a timezone-aware cutoff and min_history >= 4 are required")
    if not all(isfinite(x) and x > 0 for x in (b_threshold, c_threshold)):
        raise ValueError("explicit positive finite B and C thresholds are required")
    missing = _validate(stock, cutoff, min_history)
    if missing:
        unavailable = SignalResult("unavailable", reason=f"{stock.name}: {missing}")
        return AnomalyResult(unavailable, unavailable, None)
    stock_history = sorted(stock.history, key=lambda p: p.start)
    values = [p.value for p in stock_history]
    std = stdev(values)
    current = stock.current.value
    if std <= 0:
        b = SignalResult("unavailable", sample_count=len(values), reason="stock historical standard deviation is zero")
    else:
        b_score = (current - mean(values)) / std
        b = SignalResult("triggered" if abs(b_score) >= b_threshold else "not_triggered", b_score, current, mean(values), std, len(values))
    c: SignalResult
    if market is None or industry is None:
        c = SignalResult("unavailable", reason="market and industry benchmarks are both required")
    else:
        issue = next((f"{s.name}: {err}" for s in (market, industry) if (err := _validate(s, cutoff, min_history))), None)
        if not issue and any((s.currency, s.session, s.adjustment_basis) != (stock.currency, stock.session, stock.adjustment_basis) for s in (market, industry)):
            issue = "benchmark currency, session or adjustment basis differs"
        stock_keys = [(p.start, p.end) for p in stock_history]
        histories = [sorted(s.history, key=lambda p: p.start) for s in (market, industry)]
        if not issue and (any([(p.start, p.end) for p in h] != stock_keys for h in histories)
                          or any((s.current.start, s.current.end) != (stock.current.start, stock.current.end) for s in (market, industry))):
            issue = "benchmark intervals do not match stock intervals"
        if issue:
            c = SignalResult("unavailable", reason=issue)
        else:
            rows = [[1.0, m.value, i.value] for m, i in zip(*histories)]
            gram = [[sum(r[j] * r[k] for r in rows) for k in range(3)] for j in range(3)]
            rhs = [sum(r[j] * y for r, y in zip(rows, values)) for j in range(3)]
            beta = _solve_three(gram, rhs)
            if beta is None:
                c = SignalResult("unavailable", sample_count=len(values), reason="benchmark regression is singular or ill-conditioned")
            else:
                residuals = [y - sum(x * p for x, p in zip(row, beta)) for row, y in zip(rows, values)]
                residual_std = sqrt(sum(r * r for r in residuals) / (len(values) - 3))
                expected = beta[0] + beta[1] * market.current.value + beta[2] * industry.current.value
                if residual_std <= 1e-12:
                    c = SignalResult("unavailable", sample_count=len(values), reason="historical residual dispersion is zero")
                else:
                    score = (current - expected) / residual_std
                    c = SignalResult("triggered" if abs(score) >= c_threshold else "not_triggered", score, current, expected, residual_std, len(values))
    candidate = True if "triggered" in (b.status, c.status) else None if "unavailable" in (b.status, c.status) else False
    return AnomalyResult(b, c, candidate, stock.current.start, current)


def assess_portfolio_impact(anomaly: AnomalyResult, *, stock_return: float, holding: bool,
                            weight: float | None, weight_as_of: datetime | None,
                            period_start: datetime, simple_case_confirmed: bool,
                            contribution_threshold: float = 0.01, portfolio_value: float | None = None) -> PortfolioImpact:
    """Classify a candidate; result is advisory and never sends a notification.

    Fractional units: weight=.15, return=-.08, threshold=.01 means -1.2 pp.
    Caller must confirm no intra-period transactions, FX changes or double-counting.
    """
    if not isfinite(contribution_threshold) or contribution_threshold <= 0:
        raise ValueError("an explicit positive finite contribution threshold is required")
    if anomaly.candidate is False:
        return PortfolioImpact("no_candidate")
    if anomaly.candidate is None:
        return PortfolioImpact("unknown", reason="anomaly detection incomplete")
    if not holding:
        return PortfolioImpact("summary", reason="watchlist-only position")
    if (not isfinite(stock_return) or stock_return < -1 or anomaly.stock_return is None
            or stock_return != anomaly.stock_return or period_start != anomaly.interval_start):
        return PortfolioImpact("unknown", reason="stock return and period must match the detected anomaly")
    if (weight is None or not isfinite(weight) or weight < 0 or weight > 1 or weight_as_of is None
            or not _aware(weight_as_of) or not _aware(period_start) or weight_as_of > period_start or not simple_case_confirmed):
        return PortfolioImpact("unknown", reason="valid pre-period exposure and verified simple-case assumptions required")
    if portfolio_value is not None and (not isfinite(portfolio_value) or portfolio_value < 0):
        return PortfolioImpact("unknown", reason="invalid portfolio value")
    exact_contribution = Decimal(str(weight)) * Decimal(str(stock_return))
    contribution = float(exact_contribution)
    return PortfolioImpact("threshold_met" if abs(exact_contribution) >= Decimal(str(contribution_threshold)) else "summary", contribution,
                           contribution * portfolio_value if portfolio_value is not None else None,
                           None if portfolio_value is not None else "portfolio value unavailable; amount not calculated")
