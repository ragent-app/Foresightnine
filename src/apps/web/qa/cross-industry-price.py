#!/usr/bin/env python3
"""Compare two hypothetical prices against a frozen cross-industry T0.

Example: python cross-industry-price.py --base http://127.0.0.1:19074 \
  --session /private/session.json --t0 /private/t0.json \
  --quote /private/next-session-msft.json --output-dir /private/price-run

Inputs and output can contain licensed quotes and credentials. Keep them private.
The quote JSON must contain symbol, price, as_of_date, exchange, source,
split_basis, currency, and exportable. Both prices are simulated; the fixed
peer's T0 price and the real research baseline are not updated.
"""
import argparse
import copy
from datetime import datetime, time
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
import os
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('base', 'session', 't0', 'quote', 'output-dir'):
        parser.add_argument('--' + name, required=True)
    args = parser.parse_args()
    base = urlsplit(args.base)
    if base.scheme != 'http' or base.hostname != '127.0.0.1' or base.username or base.password:
        parser.error('--base must point to the isolated loopback API')
    if Path(args.output_dir).resolve().is_relative_to(Path(__file__).resolve().parents[4]):
        parser.error('Store restricted responses outside the repository')
    session = json.loads(Path(args.session).read_text())
    raw_t0 = json.loads(Path(args.t0).read_text())
    t0 = raw_t0.get('snapshot', raw_t0)
    quote_bytes = Path(args.quote).read_bytes()
    quote = json.loads(quote_bytes)
    assert quote['currency'] == 'USD' and quote['exportable'] is False
    symbol = quote['symbol'].upper()
    assert symbol == 'MSFT' and t0['snapshot_id'] == session['snapshot_id']
    assert t0['ranking_order'] == ['JPM', 'MSFT']
    root = f"/v2/research/topics/{session['topic_id']}/continuous"
    headers = {'Authorization': 'Bearer ' + session['token'], 'Content-Type': 'application/json'}

    def request(path, data=None):
        req = Request(args.base.rstrip('/') + path,
                      data=json.dumps(data).encode() if data is not None else None,
                      headers=headers, method='POST' if data is not None else 'GET')
        with urlopen(req, timeout=60) as response:
            return json.load(response)

    def persist(name, obj):
        directory = Path(args.output_dir)
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = directory / name
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w') as output:
            json.dump(obj, output, indent=2)
        os.chmod(path, 0o600)

    old = request(root + '/snapshots/' + session['snapshot_id'])
    assert old == t0 and old['is_simulated'] is False
    if len(request(root + '/snapshots')['snapshots']) != 1:
        raise SystemExit('This topic already has follow-up snapshots. Reuse its saved results.')
    before_inbox = request('/v2/research/inbox')
    originals = {c['symbol']: c for c in old['candidates']}
    anchor = copy.deepcopy(originals[symbol]['reference_price'])
    day = datetime.fromisoformat(quote['as_of_date']).date()
    close = datetime.combine(day, time(16, 0), ZoneInfo('America/New_York')).isoformat()
    as_of = datetime.combine(day, time(16, 30), ZoneInfo('America/New_York')).isoformat()
    assert day.isoformat() > anchor['price_date']
    anchor.update(price_usd=quote['price'], price_date=day.isoformat(), session_close_at=close,
                  published_at=None, exchange=quote['exchange'], provider=quote['source'],
                  split_basis=quote['split_basis'], is_simulated=False, status='current_close',
                  source_ref='local:sha256:' + hashlib.sha256(quote_bytes).hexdigest(), exportable=False)
    reference = request(root + '/reprice', {
        'parent_snapshot_id': old['snapshot_id'], 'as_of': as_of,
        'is_simulated': True, 'prices': {symbol: anchor},
    })
    persist('price-reference-simulation.json', reference)
    assert reference['is_simulated'] and reference['trigger_kind'] == 'price_control_sim'
    assert reference['update_diff']['affected_symbols'] == [symbol]

    condition = next(c for c in old['flip_conditions'] if c['kind'] == 'price_threshold'
                     and c['target_symbol'] == symbol and c['operator'] == 'lte')
    sim_price = (Decimal(condition['threshold_value']) * Decimal('0.95')).quantize(Decimal('0.01'))
    assert 0 < sim_price < Decimal(condition['threshold_value'])
    sim_anchor = copy.deepcopy(anchor)
    sim_anchor.update(price_usd=str(sim_price), session_close_at=None, published_at=None,
                      provider='simulated_control', is_simulated=True, status='current_close',
                      source_ref='simulated:95_percent_of_t0_flip_threshold', exportable=True)
    sim = request(root + '/reprice', {'parent_snapshot_id': old['snapshot_id'], 'as_of': as_of,
                                     'is_simulated': True, 'prices': {symbol: sim_anchor}})
    persist('price-sim.json', sim)
    assert sim['is_simulated'] and sim['trigger_kind'] == 'price_control_sim'
    assert sim['ranking_order'] == ['MSFT', 'JPM'] and sim['update_diff']['ranking_changed']
    assert sim['update_diff']['affected_symbols'] == [symbol]

    assumption_fields = ('scenario_name', 'horizon_months', 'currency', 'starting_tbvps_usd',
                         'rotce_assumption_pct', 'coe_pct', 'terminal_g_pct',
                         'projected_ending_tbvps_usd', 'target_ptbv_multiple', 'valuation_basis',
                         'starting_metric_per_share_usd', 'projected_ending_metric_per_share_usd',
                         'growth_assumption_pct', 'target_multiple', 'ending_price_usd',
                         'period_cash_dividends_per_share_usd')
    for snapshot in (reference, sim):
        candidates = {c['symbol']: c for c in snapshot['candidates']}
        assert set(candidates) == set(originals)
        for sym, candidate in candidates.items():
            assert candidate['fact_bundle'] == originals[sym]['fact_bundle']
            def assumptions(c):
                return [{k: v for k, v in scenario.items() if k in assumption_fields}
                        for scenario in c['scenarios']]
            assert assumptions(candidate) == assumptions(originals[sym])
        assert candidates['JPM']['reference_price'] == originals['JPM']['reference_price']
        # Independently check ordering and the return arithmetic for each candidate.
        ordered = []
        for sym, candidate in candidates.items():
            scenario = next(x for x in candidate['scenarios'] if x['scenario_name'] == 'base')
            p = Decimal(candidate['reference_price']['price_usd'])
            proceeds = Decimal(scenario['ending_price_usd']) + Decimal(scenario['period_cash_dividends_per_share_usd'])
            calculated = ((proceeds / p - 1) * 100).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
            assert calculated == Decimal(scenario['total_return_pct'])
            ordered.append((-calculated, sym))
        assert snapshot['ranking_order'] == [sym for _, sym in sorted(ordered)]
        assert snapshot['update_diff']['explanation'] and snapshot['update_diff']['assumption_impacts']
    assert request(root + '/snapshots/' + old['snapshot_id']) == old
    assert request('/v2/research/inbox') == before_inbox  # Neither simulation creates an inbox event.
    history = request(root + '/snapshots')
    assert history['latest_snapshot_id'] == old['snapshot_id']
    summary = {'t0': old['snapshot_id'], 'reference_simulation': reference['snapshot_id'],
               'threshold_simulation': sim['snapshot_id'], 't0_ranking': old['ranking_order'],
               'reference_ranking': reference['ranking_order'], 'threshold_ranking': sim['ranking_order'],
               'reference_diff': reference['update_diff'], 'threshold_diff': sim['update_diff'],
               'simulated_price_ratio_to_threshold': '0.95', 't0_unchanged': True,
               'facts_and_assumptions_fixed': True, 'fixed_peer_price': 'JPM',
               'simulation_inbox_unchanged': True, 'latest_is_t0': True,
               'note': 'Both supplied prices are simulations; JPM retains the T0 quote.'}
    persist('price-summary.json', summary)
    print(json.dumps({k: summary[k] for k in ('t0', 'reference_simulation', 'threshold_simulation',
        't0_ranking', 'reference_ranking', 'threshold_ranking', 't0_unchanged',
        'facts_and_assumptions_fixed', 'latest_is_t0')}, indent=2))


if __name__ == '__main__':
    main()
