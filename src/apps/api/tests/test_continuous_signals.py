from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from app.research_continuous_signals import DailyReturn, ReturnSeries, assess_portfolio_impact, evaluate_anomaly

START = datetime(2025, 1, 1, tzinfo=timezone.utc)
MARKET = [0.01, -0.02, 0.015, 0.005, -0.01, 0.02, -0.005, 0.012]
INDUSTRY = [0.005, -0.01, -0.005, 0.02, 0.01, -0.015, 0.015, -0.02]
NOISE = [0.001, -0.001, 0.002, -0.002, 0.0015, -0.0015, 0.0005, -0.0005]
STOCK = [0.001 + 0.7*m + 0.4*i + e for m, i, e in zip(MARKET, INDUSTRY, NOISE)]


def series(name, values, current, **kwargs):
    def point(i, value):
        start = START + timedelta(days=i)
        end = start + timedelta(hours=6)
        return DailyReturn(start, end, end, value)
    return ReturnSeries(name=name, currency=kwargs.get("currency", "USD"), session=kwargs.get("session", "regular-close"),
        adjustment_basis=kwargs.get("adjustment_basis", "adjusted"),
        corporate_actions_verified=kwargs.get("corporate_actions_verified", True), coverage_verified=kwargs.get("coverage_verified", True),
        history=tuple(point(i, v) for i, v in enumerate(values)), current=point(len(values), current))


def evaluate(s, m, i, **kwargs):
    return evaluate_anomaly(s, m, i, cutoff=kwargs.get("cutoff", START + timedelta(days=9)), min_history=8,
                            b_threshold=kwargs.get("b_threshold", 3), c_threshold=kwargs.get("c_threshold", 3))


def test_independent_b_c_and_merged_candidate():
    market = series("market", MARKET, 0.06)
    industry = series("industry", INDUSTRY, 0.06)
    stock = series("stock", STOCK, 0.067)
    broad = evaluate(stock, market, industry)
    assert broad.b.status == "triggered" and broad.c.status == "not_triggered"
    assert broad.c.expected_value == pytest.approx(stock.current.value, abs=0.002)
    relative = evaluate(series("stock", STOCK, 0.0), market, industry)
    assert relative.b.status == "not_triggered" and relative.c.status == "triggered" and relative.c.score < 0
    both = evaluate(series("stock", STOCK, -0.08), market, industry)
    assert both.b.status == both.c.status == "triggered" and both.candidate is True


def test_partial_benchmark_missing_coverage_and_mismatched_inputs():
    stock = series("stock", STOCK, 0.0)
    market = series("market", MARKET, 0.0)
    incomplete = evaluate(stock, market, None)
    assert incomplete.b.status == "not_triggered" and incomplete.c.status == "unavailable" and incomplete.candidate is None
    assert evaluate(series("stock", STOCK, -0.08), market, None).candidate is True
    for bad in (series("industry", INDUSTRY, 0.0, currency="EUR"), series("industry", INDUSTRY, 0.0, session="other"),
                series("industry", INDUSTRY, 0.0, adjustment_basis="unadjusted"),
                series("industry", INDUSTRY, 0.0, corporate_actions_verified=False),
                series("industry", INDUSTRY, 0.0, coverage_verified=False)):
        assert evaluate(stock, market, bad).c.status == "unavailable"
    assert evaluate(series("stock", STOCK, 0.0, corporate_actions_verified=False), market, None).candidate is None


def test_future_data_and_singular_benchmarks_are_unavailable():
    stock = series("stock", STOCK, 0.0)
    bad = list(stock.history)
    bad[-1] = replace(bad[-1], available_at=stock.current.end)
    assert evaluate(replace(stock, history=tuple(bad)), None, None).b.status == "unavailable"
    assert evaluate(stock, None, None, cutoff=stock.current.start).b.status == "unavailable"
    market = series("market", MARKET, 0.0)
    singular = evaluate(stock, market, series("industry", MARKET, 0.0))
    assert singular.c.status == "unavailable" and "singular" in singular.c.reason
    with pytest.raises(ValueError):
        evaluate(stock, market, market, b_threshold=0)


def test_holding_impact_requires_exposure_and_explicit_threshold():
    stock = series("stock", STOCK, -0.08)
    anomaly = evaluate(stock, None, None)
    args = dict(stock_return=-0.08, holding=True, weight=0.15, weight_as_of=stock.current.start,
                period_start=stock.current.start, simple_case_confirmed=True, contribution_threshold=0.01)
    impact = assess_portfolio_impact(anomaly, **args, portfolio_value=100000)
    assert impact.route == "threshold_met" and impact.contribution == pytest.approx(-0.012) and impact.amount == pytest.approx(-1200)
    assert assess_portfolio_impact(anomaly, **{**args, "stock_return": 0.08}).route == "unknown"
    rising = evaluate(series("stock", STOCK, 0.08), None, None)
    assert assess_portfolio_impact(rising, **{**args, "stock_return": 0.08}).route == "threshold_met"
    assert assess_portfolio_impact(anomaly, **{**args, "contribution_threshold": 0.02}).route == "summary"
    assert assess_portfolio_impact(anomaly, **{**args, "weight": None}).route == "unknown"
    assert assess_portfolio_impact(anomaly, **{**args, "weight_as_of": stock.current.end}).route == "unknown"
    assert assess_portfolio_impact(anomaly, **{**args, "simple_case_confirmed": False}).route == "unknown"
    assert assess_portfolio_impact(anomaly, **{**args, "holding": False}).route == "summary"
    with pytest.raises(ValueError):
        assess_portfolio_impact(anomaly, **{**args, "contribution_threshold": 0})


def test_boundary_uses_exact_decimal_fractions():
    stock = series("stock", STOCK, -0.1)
    anomaly = evaluate(stock, None, None)
    result = assess_portfolio_impact(anomaly, stock_return=-0.1, holding=True, weight=0.1,
        weight_as_of=stock.current.start, period_start=stock.current.start, simple_case_confirmed=True)
    assert result.route == "threshold_met" and result.contribution == -0.01
