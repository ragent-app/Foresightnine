"""Read-only, post-hoc audit of saved annual results. Does not run the forecaster."""
from collections import Counter
from decimal import Decimal as D, ROUND_HALF_UP
from hashlib import sha256
import json
from pathlib import Path
from statistics import mean

ROOT = Path(__file__).resolve().parents[3] / 'docs/product/financial-research-quality-evidence/judgment-methods-v1'


def check(condition, field):
    if not condition:
        raise ValueError(f'Inconsistent annual result: {field}')


def audit(data):
    report = data['summary']
    base, driver = 'production_proxy', 'conversion_and_shares'
    metrics = {name: {} for name in report['models']}
    counts = Counter()
    flags = Counter()
    for company in data['companies']:
        issuer = company['issuer']
        years = company['cases']
        check(sorted(row['origin_year'] for row in years) == [2022, 2023, 2024], issuer)
        for row in years:
            counts['opportunities'] += 1
            if 'forecasts' not in row:
                check('gap' in row, 'missing forecast reason')
                continue
            group = 'flagged' if row['counter_flag'] else 'retained'
            counts['predictions'] += 1
            counts[group] += 1
            if 'actual' not in row:
                check('gap' in row, 'missing outcome reason')
                counts[group + '_unscored'] += 1
                continue
            counts['scored'] += 1
            values = {k: D(v['value']) for k, v in row['target']['facts'].items()}
            actual = ((values['ocf'] - abs(values['capex'])) / values['shares']).quantize(
                D('0.01'), rounding=ROUND_HALF_UP)
            check(actual == D(row['actual']), 'target')
            losses = {k: abs(D(v) - actual) for k, v in row['forecasts'].items()}
            check(losses == {k: D(v) for k, v in row['errors'].items()}, 'absolute error')
            for k, loss in losses.items():
                metrics[k].setdefault(issuer, []).append(loss / D(row['origin_fcf']))
            delta = losses[driver] - losses[base]
            flags[group, 'better' if delta < 0 else 'worse' if delta > 0 else 'equal'] += 1
    check(counts['opportunities'] == report['total'] == 36, 'coverage')
    for field in ('predictions', 'scored'):
        check(counts[field] == report[field], field)
    for group in ('flagged', 'retained'):
        check({k: v for (g, k), v in flags.items() if g == group} == report[group], group)
    for k, by_company in metrics.items():
        value = mean(mean(v) for v in by_company.values())
        check(abs(value - D(report['models'][k]['mean_scaled_error'])) < D('1e-20'), k)
    differences = {i: (mean(metrics[driver][i]) - mean(v)) * 100 for i, v in metrics[base].items()}
    check(len(differences) == report['issuers'], 'issuer count')
    return {
        'analysis': 'post hoc descriptive sensitivity, not a new score or confidence interval',
        'coverage': counts,
        'driver_minus_proxy_scaled_pp': str(mean(differences.values())),
        'leave_one_issuer_out_pp': {
            i: str(mean(v for j, v in differences.items() if j != i)) for i in differences
        },
    }


if __name__ == '__main__':
    frozen = (ROOT / 'annual-result.json').read_bytes()
    print(json.dumps(dict(annual_sha256=sha256(frozen).hexdigest(), **audit(json.loads(frozen))), indent=2))
