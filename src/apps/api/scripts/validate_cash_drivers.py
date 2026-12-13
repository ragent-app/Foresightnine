#!/usr/bin/env python3
"""Run the frozen, offline cash driver diagnostic against the ADP/PAYX SEC capture."""
import argparse
from collections import Counter
from datetime import date
from decimal import Decimal as D, ROUND_HALF_UP
import hashlib
import json
from pathlib import Path
from recalculate_continuous_timeline import select
from eval_independent_adp_payx import verify_capture

ENDS = {'ADP': (9, 30), 'PAYX': (8, 31)}
CIKS = {'ADP': 8670, 'PAYX': 723531}
FIELDS = ('revenue', 'ocf', 'capex', 'shares')


def q(x):
    return x.quantize(D('.01'), rounding=ROUND_HALF_UP)


def clip(x, lo, hi):
    return max(lo, min(hi, x))


def snapshot(doc, symbol, year, cutoff):
    end = date(year, *ENDS[symbol])
    items = {key: select(doc, key, end, cutoff) for key in FIELDS}
    wanted = {acc for _, accessions, _ in items.values() for acc in accessions}
    filing_dates = {}
    for fact in doc.get('facts', {}).get('us-gaap', {}).values():
        for rows in fact.get('units', {}).values():
            for row in rows:
                if row.get('accn') in wanted:
                    filing_dates.setdefault(row['accn'], set()).add(row.get('filed'))
    return {'period_end': end.isoformat(), 'filed_before': cutoff.isoformat(),
            'filing_dates': {k: sorted(v) for k,v in filing_dates.items()},
            'fields': {k: {'value': str(v) if v is not None else None,
                           'accessions': sorted(a), 'tag': tag} for k, (v, a, tag) in items.items()}}


def calculate(prior, start, finish):
    snapshots = (prior, start, finish)
    vals = [{k: D(v['value']) if v['value'] is not None else None for k,v in s['fields'].items()} for s in snapshots]
    a,b,c = vals
    if any(v is None for d in vals for v in d.values()):
        return {'missing': 'incomplete_fields'}
    if any(len({s['fields'][k]['tag'] for s in snapshots}) != 1 or not start['fields'][k]['tag'] for k in FIELDS):
        return {'missing': 'changed_tag'}
    if any(d['revenue'] <= 0 or d['shares'] <= 0 for d in vals):
        return {'missing': 'nonpositive_revenue_or_shares'}
    fcf = (b['ocf'] - abs(b['capex'])) / b['shares']
    if fcf <= 0:
        return {'missing': 'nonpositive_start_fcf'}
    actual = q((c['ocf']-abs(c['capex']))/c['shares'])
    growth = clip(b['revenue']/a['revenue']-1, D('-.05'), D('.20'))
    pg = clip(q((b['revenue']/a['revenue']-1)*100), D(-5), D(20))/100
    future_shares = b['shares']*b['shares']/a['shares']
    if future_shares <= 0:
        return {'missing': 'nonpositive_forecast_shares'}
    m0 = (a['ocf']-abs(a['capex']))/a['revenue']
    m1 = (b['ocf']-abs(b['capex']))/b['revenue']
    def legacy(g):
        return q(max(D('.01'), q(fcf)*(1+g)))
    def model(g, margin, shares):
        return q(b['revenue']*(1+g)*margin/shares)
    forecasts = {'production': legacy(pg), 'flat': legacy(D(0)), 'fixed6': legacy(D('.06')),
                 'driver': model(growth,(m0+m1)/2,future_shares),
                 'no_share_trend': model(growth,(m0+m1)/2,b['shares']),
                 'no_margin_smoothing': model(growth,m1,future_shares),
                 'no_drivers': model(growth,m1,b['shares'])}
    low = model(max(D('-.10'),growth-D('.06')),min(m0,m1),max(b['shares'],future_shares))
    high = model(min(D('.25'),growth+D('.04')),max(m0,m1),min(b['shares'],future_shares))
    intervals = {'production': [legacy(max(D('-.10'),pg-D('.06'))),legacy(min(D('.25'),pg+D('.04')))],
                 'driver': [low,high] if low <= high else None}
    errors = {k:abs(v-actual) for k,v in forecasts.items()}
    coverage = {}
    for k, bounds in intervals.items():
        if bounds is None:
            coverage[k] = {'status':'inapplicable_inverted_interval'}
            continue
        lo,hi = bounds
        status = 'below' if actual < lo else 'above' if actual > hi else 'within'
        miss = lo-actual if actual < lo else actual-hi if actual > hi else D(0)
        coverage[k] = {'status':status, 'miss_usd':str(miss)}
    return {'actual':str(actual), 'forecast':{k:str(v) for k,v in forecasts.items()},
            'absolute_error':{k:str(v) for k,v in errors.items()},
            'driver_minus_error':{k:str(errors['driver']-v) for k,v in errors.items() if k != 'driver'},
            'interval':{k:[str(v) for v in pair] if pair else None for k,pair in intervals.items()},
            'interval_observation':coverage}


def run(root):
    digests = verify_capture(root)
    output = {'method':'driver-preregistration-v1', 'companies':{}}
    for symbol in ENDS:
        raw = (root / (symbol+'-companyfacts.json')).read_bytes()
        doc = json.loads(raw)
        if int(doc['cik']) != CIKS[symbol]:
            raise ValueError('Issuer mismatch: '+symbol)
        rows = {}
        for year in (2023,2024,2025):
            cutoff = date(year,12,11)
            prior = snapshot(doc,symbol,year-1,cutoff)
            start = snapshot(doc,symbol,year,cutoff)
            finish = snapshot(doc,symbol,year+1,date(year+1,12,11))
            rows[str(year)] = {'prior':prior, 'start':start, 'finish':finish,
                               'result':calculate(prior,start,finish)}
        output['companies'][symbol] = {'source_sha256':digests[(symbol,'companyfacts')], 'rows':rows}
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('sec_dir',type=Path)
    parser.add_argument('output',type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise SystemExit('Output already exists')
    args.output.write_text(json.dumps(run(args.sec_dir),indent=2)+'\n')
