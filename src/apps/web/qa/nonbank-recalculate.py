"""Check the recorded MSFT/AAPL historical inputs and 12-month scenario arithmetic.

Usage: python3 apps/web/qa/nonbank-recalculate.py /private/responses.json /private/checks.json
Reads captured API outputs without importing application calculation code. Filing
identities and per-share controls come from the December 9 SEC reconciliation.
Local outputs can contain licensed market prices and must not be checked in or exported.
"""
import json
import sys
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

CENT = Decimal('0.01')
HUNDRED = Decimal('100')

# accession, period end, TTM FCF per diluted share, diluted EPS, declared dividends
# Independent financial-statement reconciliation and primary sources are in
# continuous-research-background-and-nonbank-2026-12-09.md.
APPLE_FY25 = ('0000320193-25-000079', '2025-09-27', '6.58', '7.46', '1.02')
FILING_INPUTS = {
    '/continuous/launch': {
        'MSFT': ('0001193125-25-256321', '2025-09-30', '10.45', '14.06', '3.40'),
        'AAPL': APPLE_FY25,
    },
    '/continuous/check-now': {
        'MSFT': ('0001193125-26-027207', '2025-12-31', '10.37', '15.98', '3.48'),
        'AAPL': APPLE_FY25,
    },
}
FILING_FIELDS = ('accession', 'period_end_date', 'fcf_per_share_ttm_usd',
                 'eps_ttm_usd', 'dividends_per_share_annual_usd')


def q(value):
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def num(value):
    return None if value is None or value == '' else Decimal(str(value))


def main():
    if len(sys.argv) != 3:
        raise SystemExit('Supply response JSON and local output JSON')
    source, destination = map(Path, sys.argv[1:])
    repo = Path(__file__).resolve().parents[4]
    if destination.resolve().is_relative_to(repo):
        raise SystemExit('Output must remain outside the repository')
    records = json.loads(source.read_text())
    snapshots = [(record['path'], record['data'].get('snapshot')) for record in records]
    checks = []
    structural_errors = []
    source_errors = []
    for suffix, filings in FILING_INPUTS.items():
        selected = [snapshot for path, snapshot in snapshots if path.endswith(suffix) and snapshot]
        if len(selected) != 1:
            structural_errors.append(f'{suffix}: expected exactly one snapshot, got {len(selected)}')
            continue
        candidates = selected[0].get('candidates') or []
        for symbol, expected_inputs in filings.items():
            matching = [candidate for candidate in candidates if candidate.get('symbol') == symbol]
            if len(matching) != 1:
                structural_errors.append(f'{suffix}: expected one {symbol} candidate, got {len(matching)}')
                continue
            bundle = matching[0].get('fact_bundle') or {}
            for field, expected in zip(FILING_FIELDS, expected_inputs):
                if bundle.get(field) != expected:
                    source_errors.append(f'{suffix} {symbol}: {field} disagrees with the SEC reconciliation')
            scenarios = matching[0].get('scenarios') or []
            for scenario in scenarios:
                inputs = (scenario.get('valuation_basis'), scenario.get('starting_metric_per_share_usd'),
                          scenario.get('period_cash_dividends_per_share_usd'))
                if inputs != ('fcf_per_share_ttm', expected_inputs[2], expected_inputs[4]):
                    source_errors.append(f'{suffix} {symbol}: {scenario.get("scenario_name")} financial inputs disagree')
            names = [scenario.get('scenario_name') for scenario in scenarios]
            if sorted(names) != ['base', 'downside', 'upside']:
                structural_errors.append(f'{suffix}: {symbol} must have exactly three distinct scenarios')
    for path, snapshot in snapshots:
        if not snapshot:
            continue
        for candidate in snapshot['candidates']:
            anchor = candidate.get('reference_price') or {}
            price = num(anchor.get('price_usd'))
            scenarios = candidate.get('scenarios') or []
            if not scenarios:
                checks.append({'path': path, 'symbol': candidate['symbol'], 'status': 'no_scenarios',
                               'price_present': price is not None, 'missing_inputs': candidate.get('missing_inputs', [])})
                continue
            for scenario in scenarios:
                if scenario.get('formula_version') != 'corp_fcf_total_return_v1' or scenario['horizon_months'] != 12:
                    checks.append({'path': path, 'symbol': candidate['symbol'], 'status': 'unsupported_formula_or_horizon'})
                    continue
                if price is None or price <= 0:
                    checks.append({'path': path, 'symbol': candidate['symbol'], 'status': 'scenario_without_valid_price'})
                    continue
                start = num(scenario['starting_metric_per_share_usd'])
                growth = num(scenario['growth_assumption_pct'])
                multiple = num(scenario['target_multiple'])
                cash = num(scenario['period_cash_dividends_per_share_usd'])
                # 12 months only: no fractional-power rounding ambiguity.
                ending_metric = q(start * (Decimal('1') + growth / HUNDRED))
                ending_price = q(ending_metric * multiple)
                total_return = q((ending_price - price + cash) / price * HUNDRED)
                expected = {'projected_ending_metric_per_share_usd': ending_metric,
                            'ending_price_usd': ending_price, 'total_return_pct': total_return}
                comparisons = {key: {'calculated': str(value), 'reported': str(scenario.get(key)),
                                     'matches': value == num(scenario.get(key))}
                               for key, value in expected.items()}
                checks.append({'path': path, 'snapshot_id': snapshot['snapshot_id'], 'symbol': candidate['symbol'],
                               'scenario': scenario['scenario_name'], 'status': 'checked', 'comparisons': comparisons})
    destination.write_text(json.dumps({'checks': checks, 'structural_errors': structural_errors,
                                       'source_errors': source_errors}, indent=2, ensure_ascii=False) + '\n')
    bad = [entry for entry in checks if entry['status'] in ('scenario_without_valid_price', 'unsupported_formula_or_horizon', 'no_scenarios')
           or (entry['status'] == 'checked' and any(not c['matches'] for c in entry['comparisons'].values()))]
    print(json.dumps({'records': len(checks), 'scenario_mismatches': len(bad), 'structural_errors': structural_errors,
                      'source_errors': source_errors,
                      'missing_scenarios': sum(entry['status'] == 'no_scenarios' for entry in checks)}))
    return bool(bad or structural_errors or source_errors)


if __name__ == '__main__':
    sys.exit(main())
