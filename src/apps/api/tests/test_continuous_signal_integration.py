from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

import app.main as api
from app.research_continuous_signal_replay import ReviewedSeries, TrustedSignalInputs, replay_position_signal
from app.research_continuous_signals import AnomalyResult, DailyReturn, ReturnSeries, SignalResult
from tests.test_continuous_research_v1 import env, _create_t0


def series(name, end, current=-.10):
    def point(start, value):
        stop = start + timedelta(hours=6)
        return DailyReturn(start, stop, stop, value)
    start = end - timedelta(hours=6)
    return ReturnSeries(name, 'USD', 'close', 'adjusted', True, True,
        tuple(point(start - timedelta(days=7-i), value) for i, value in enumerate([.01, -.01, .005, -.005, .015, -.02, .008])),
        point(start, current))


def test_unknown_weight_is_not_watchlist_and_c_does_not_become_b(monkeypatch):
    from app import research_continuous_signal_replay as replay
    end = datetime(2025, 11, 5, 21, tzinfo=timezone.utc)
    stock = ReviewedSeries(series('US:JPM', end), 'stock', True, True)
    pre = SimpleNamespace(version=1, recorded_at=end-timedelta(days=8), effective_at=end-timedelta(days=8),
        positions=[SimpleNamespace(security_id='US:JPM', weight_pct=None)])
    state = {'is_watchlist': False}
    monkeypatch.setattr(replay, 'load_account_portfolio_snapshots', lambda *a, **kw: ([pre], {'US:JPM': state}))
    args = dict(account_id='a', portfolio_repo=None, security_id='US:JPM', stock=stock,
        market=None, industry=None, cutoff=end+timedelta(hours=1), min_history=4,
        b_threshold=2, c_threshold=2, contribution_threshold=.01, simple_case_confirmed=True)
    assert replay_position_signal(**args)['portfolio_impact']['route'] == 'unknown'
    state['is_watchlist'] = True
    assert replay_position_signal(**args)['portfolio_impact']['route'] == 'summary'
    pre.positions[0].weight_pct = Decimal('15')
    state['is_watchlist'] = False
    def c_only(*a, **kw):
        return AnomalyResult(SignalResult('not_triggered'), SignalResult('triggered', score=3), True,
            stock.series.current.start, stock.series.current.value)
    monkeypatch.setattr(replay, 'evaluate_anomaly', c_only)
    result = replay_position_signal(**args)
    assert result['company_review']['status'] == 'triggered'
    assert result['portfolio_impact']['route'] == 'no_candidate'


def test_server_injected_signal_is_scoped_persisted_and_http_cannot_inject(env, monkeypatch):
    from app import research_continuous_signal_replay as replay
    base = _create_t0(env)
    cand = next(c for c in base['candidates'] if c['symbol'] == 'JPM')
    quote = api.ReferencePriceAnchor.model_validate(cand['reference_price'])
    end = datetime.fromisoformat(quote.price_date + 'T21:00:00+00:00')
    valid = lambda name, value: ReviewedSeries(series(name, end, value), 'fixture:' + name, True, True, True, True, True)
    pre = SimpleNamespace(version=1, recorded_at=end-timedelta(days=8), effective_at=end-timedelta(days=8),
        positions=[SimpleNamespace(security_id='US:JPM', weight_pct=Decimal('15'))])
    monkeypatch.setattr(replay, 'load_account_portfolio_snapshots', lambda *a, **kw: ([pre], {'US:JPM': {'is_watchlist': False}}))
    config = TrustedSignalInputs(account_id=env['account_id'], topic_id=env['topic_id'], symbol='JPM', security_id='US:JPM',
        stock=valid('US:JPM', -.1), market=valid('market', -.01), industry=valid('industry', -.02),
        min_history=4, b_threshold=2, c_threshold=2, contribution_threshold=.01,
        thresholds_independently_validated=True, validation_ref='offline-independent-validation', simple_case_confirmed=True)
    path = f"/v2/research/topics/{env['topic_id']}/continuous/updates"
    unauthorized = env['client'].post(path, headers=env['headers'], json={'as_of': base['as_of'], 'trusted_signal_inputs': {}})
    assert unauthorized.status_code == 422
    no_gate, payload = replay.evaluate_trusted_signal(config.__class__(**{**config.__dict__, 'thresholds_independently_validated': False}),
        account_id=env['account_id'], topic_id=env['topic_id'], symbol='JPM', cutoff=end+timedelta(hours=1), quote=quote,
        portfolio_repo=api.PORTFOLIO_SNAPSHOTS)
    assert no_gate['status'] == 'disabled' and payload is None
    other, _ = replay.evaluate_trusted_signal(config, account_id='wrong', topic_id=env['topic_id'], symbol='JPM',
        cutoff=end+timedelta(hours=1), quote=quote, portfolio_repo=api.PORTFOLIO_SNAPSHOTS)
    assert other['status'] == 'disabled'
    from dataclasses import replace
    for rejected, check_quote in [(replace(config, market=replace(config.market, authorized=False)), quote),
                                  (replace(config, industry=replace(config.industry, storage_allowed=False)), quote),
                                  (config, quote.model_copy(update={'is_simulated': True}))]:
        blocked, saved = replay.evaluate_trusted_signal(rejected, account_id=env['account_id'],
            topic_id=env['topic_id'], symbol='JPM', cutoff=end+timedelta(hours=1), quote=check_quote,
            portfolio_repo=api.PORTFOLIO_SNAPSHOTS)
        assert blocked['status'] == 'disabled' and saved is None
    result = api._publish_continuous_update(env['account_id'], env['topic_id'], as_of=base['as_of'],
        trigger_kind='price_update', event_symbol='JPM', updated_prices={'JPM': quote}, trusted_signal_inputs=config)
    diff = result.snapshot.update_diff
    assert diff.signal_assessment['status'] == 'evaluated'
    assert diff.signal_assessment['b']['status'] == 'triggered'
    assert diff.signal_assessment['portfolio_impact']['route'] == 'threshold_met'
    key = f"continuous_signal_replay:{env['account_id']}:{env['topic_id']}:{diff.signal_assessment['replay_id']}"
    record = api.CONTINUOUS_RESEARCH_EVENTS.get(key)
    assert record['snapshot_id'] == result.snapshot.snapshot_id
    assert record['payload']['stock']['source_ref'] == 'fixture:US:JPM'
    replayed = replay.replay_saved_signal(record, account_id=env['account_id'], topic_id=env['topic_id'], portfolio_repo=api.PORTFOLIO_SNAPSHOTS)
    assert replayed['b']['score'] == diff.signal_assessment['b']['score']
    assert result.inbox_item_id is None
    # Exercise the real background fan-out with an injected, pre-reviewed input.
    from dataclasses import replace
    endpoint = f"/v2/research/topics/{env['topic_id']}/continuous"
    assert env['client'].post(endpoint + '/tracking', headers=env['headers'], json={'enabled': True}).status_code == 200
    sub = next(s for s in api._account_subscriptions(env['account_id']) if s.symbol == 'JPM')
    parent_candidate = next(c for c in result.snapshot.candidates if c.symbol == 'JPM')
    monkeypatch.setattr(api, '_fetch_continuous_candidate_inputs', lambda *a, **kw: (parent_candidate.fact_bundle, quote))
    monkeypatch.setattr(api.lifecycle_clock, 'now', lambda: datetime.fromisoformat(base['as_of'].replace('Z', '+00:00')))
    next_config = replace(config, validation_ref='second-independent-validation')
    hooks = {'continuous_signal_inputs': {(env['account_id'], env['topic_id'], 'JPM'): next_config}}
    before = api._resolve_parent_continuous_snapshot(env['account_id'], env['topic_id'], None)
    assert api._refresh_continuous_topics_for_subscription(env['account_id'], sub, new_accessions=[], hook_dict=hooks) == []
    new_head = api._resolve_parent_continuous_snapshot(env['account_id'], env['topic_id'], None)
    assert new_head.snapshot_id != before.snapshot_id
    assert new_head.update_diff.signal_assessment['validation_ref'] == 'second-independent-validation'
    api._refresh_continuous_topics_for_subscription(env['account_id'], sub, new_accessions=[], hook_dict=hooks)
    assert api._resolve_parent_continuous_snapshot(env['account_id'], env['topic_id'], None).snapshot_id == new_head.snapshot_id


def test_disabled_by_default():
    from app.research_continuous import SnapshotDiff
    result = SnapshotDiff(trigger_kind='price_update').signal_assessment
    assert result['status'] == 'disabled' and result['reason']
