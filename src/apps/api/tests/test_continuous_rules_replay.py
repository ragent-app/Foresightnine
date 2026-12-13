from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

from app.research_recommendation_rules import TierEvidence, classify_tier
from app.research_continuous_signal_replay import ReviewedSeries, replay_position_signal
from app.research_continuous_signals import DailyReturn, ReturnSeries


def test_recommendation_gate_and_explicit_uncertainty():
    values = dict(independently_validated=True, assumptions_supported=True, downside_checked=True,
        counterevidence_checked=True, comparable=True, condition_observable=True,
        uncertainty_pp=Decimal('2'), minimum_advantage_pp=Decimal('1'))
    assert classify_tier(TierEvidence(**{**values, 'independently_validated': False}, relative_advantage_pp=Decimal('10'))) == 'needs_verification'
    assert classify_tier(TierEvidence(**values, relative_advantage_pp=Decimal('4'))) == 'prefer'
    assert classify_tier(TierEvidence(**values, relative_advantage_pp=Decimal('-4'))) == 'low_appeal'
    assert classify_tier(TierEvidence(**values, relative_advantage_pp=Decimal('2'))) == 'conditional'
    assert classify_tier(TierEvidence(**{**values, 'minimum_advantage_pp': None}, relative_advantage_pp=Decimal('4'))) == 'needs_verification'


def test_offline_replay_uses_only_known_preperiod_weight(monkeypatch):
    from app import research_continuous_signal_replay as replay
    t = datetime(2026, 1, 1, tzinfo=timezone.utc)
    def point(i, value):
        start = t + timedelta(days=i)
        end = start + timedelta(hours=6)
        return DailyReturn(start, end, end, value)
    stock = ReturnSeries('US:ALP', 'USD', 'close', 'adjusted', True, True,
        tuple(point(i, v) for i, v in enumerate([.01, -.01, .005, -.005, .015])), point(5, -.1))
    reviewed = ReviewedSeries(stock, 'source:alp', True, True)
    pre = SimpleNamespace(version=1, recorded_at=t, effective_at=t,
        positions=[SimpleNamespace(security_id='US:ALP', weight_pct=Decimal('15'))])
    late = SimpleNamespace(version=2, recorded_at=t + timedelta(days=6), effective_at=t,
        positions=[SimpleNamespace(security_id='US:ALP', weight_pct=Decimal('90'))])
    monkeypatch.setattr(replay, 'load_account_portfolio_snapshots', lambda *a, **k: ([pre, late], {}))
    args = dict(account_id='a', portfolio_repo=None, security_id='US:ALP', stock=reviewed,
        market=None, industry=None, cutoff=t + timedelta(days=6), min_history=4,
        b_threshold=2, c_threshold=2, contribution_threshold=.01, simple_case_confirmed=True)
    out = replay_position_signal(**args)
    assert out['portfolio_version'] == 1 and out['portfolio_impact']['route'] == 'threshold_met'
    assert out['portfolio_impact']['contribution'] == -.015
    assert replay_position_signal(**{**args, 'simple_case_confirmed': False})['portfolio_impact']['route'] == 'unknown'
    assert replay_position_signal(**{**args, 'stock': ReviewedSeries(stock, 'source:alp', False, True)})['status'] == 'unavailable'
    assert replay_position_signal(**{**args, 'security_id': 'US:OTHER'})['status'] == 'unavailable'
