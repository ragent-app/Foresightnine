"""Issuer-level archival forecast check. No external requests, prices or product ratings."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date, datetime, timezone
from decimal import Decimal as D, ROUND_HALF_UP
import gzip
from hashlib import sha256
import json
from pathlib import Path

if __package__:
    from .recalculate_continuous_timeline import TAGS
else:
    from recalculate_continuous_timeline import TAGS

ROOT = Path(__file__).resolve().parents[3] / 'docs/product/financial-research-quality-evidence'
PACK = ROOT / 'judgment-holdout-v1'
OUT = ROOT / 'judgment-methods-v1'
FIELDS = ('revenue', 'ocf', 'capex', 'shares')
YEARS = (2022, 2023, 2024)
MODELS = ('production_proxy', 'flat', 'fixed6', 'conversion_only', 'conversion_and_shares')


class Gap(Exception):
    """Predeclared data or scope exclusion, counted in the denominator."""


def cents(x):
    return x.quantize(D('0.01'), rounding=ROUND_HALF_UP)


def data_files():
    def read(name):
        return json.loads((PACK / 'sec-metadata' / (name + '.json')).read_text())
    wanted = {int(row['issuer_cik']) for row in read('fact-cases')}
    priors = {int(r['cik']): r for r in read('index')}
    companies = [(int(r['cik']), priors[int(r['cik'])], r) for r in read('facts-index') if int(r['cik']) in wanted]
    companies.extend((int(r['cik']), r['sources']['submissions'], r['sources']['facts'])
                     for r in read('additional-index'))
    if len(companies) != 12 or len(set(c for c, _, _ in companies)) != 12:
        raise ValueError("Unexpected issuer set")
    return companies


def archived(entry, cik):
    raw = gzip.decompress((PACK / entry['raw_file']).read_bytes())
    if sha256(raw).hexdigest() != entry['raw_sha256']:
        raise ValueError("Archive hash mismatch")
    doc = json.loads(raw)
    if int(doc['cik']) != cik:
        raise ValueError("Issuer mismatch")
    return doc


def annual(submissions, year, retrieved_at):
    f = submissions['filings']['recent']
    matches = []
    for i, form in enumerate(f['form']):
        if form != '10-K' or not f['reportDate'][i].startswith(str(year) + '-'):
            continue
        accepted = datetime.fromisoformat(f['acceptanceDateTime'][i].replace('Z', '+00:00'))
        if not accepted.tzinfo or accepted > retrieved_at:
            continue
        matches.append((accepted, f['accessionNumber'][i], f['reportDate'][i], f['filingDate'][i]))
    if not matches:
        raise Gap('missing_annual_filing')
    accepted, acc, end, filed = min(matches)
    if len({r[2] for r in matches}) != 1 or len([m for m in matches if m[0] == accepted]) != 1:
        raise Gap('ambiguous_filing')
    if end >= filed or date.fromisoformat(filed) > retrieved_at.date():
        raise Gap('inconsistent_filing_dates')
    return dict(accession=acc, end=end, filed=filed, accepted=accepted.isoformat())


def values(doc, field, filing, end, required_tag=None):
    unit, tags = TAGS[field]
    for tag in ([required_tag] if required_tag else tags):
        rows = doc['facts'].get('us-gaap', {}).get(tag, {}).get('units', {}).get(unit, [])
        choices = set()
        for r in rows:
            if (r.get('accn') != filing['accession'] or r.get('form') != '10-K'
                    or r.get('filed') != filing['filed'] or r.get('end') != end or not r.get('start')):
                continue
            days = (date.fromisoformat(end) - date.fromisoformat(r['start'])).days + 1
            if 350 <= days <= 380:
                amount = D(str(r['val']))
                if not amount.is_finite():
                    raise Gap('invalid_value')
                choices.add((r['start'], amount))
        if len(choices) > 1:
            raise Gap('conflicting_' + field)
        if choices:
            start, value = choices.pop()
            return dict(tag=tag, unit=unit, start=start, value=str(value))
    raise Gap('missing_' + field)


def extract(doc, filing):
    facts = {k: values(doc, k, filing, filing['end']) for k in FIELDS}
    starts = {item['start'] for item in facts.values()}
    if len(starts) != 1:
        raise Gap('mixed_periods')
    if any(D(facts[k]['value']) <= 0 for k in ('shares', 'revenue')):
        raise Gap('invalid_denominator')
    return dict(**filing, start=starts.pop(), facts=facts)


def check_pair(old, new, doc):
    if old['accepted'] >= new['accepted'] or (date.fromisoformat(new['start']) - date.fromisoformat(old['end'])).days != 1:
        raise Gap('period_discontinuity')
    if any(old['facts'][k]['tag'] != new['facts'][k]['tag'] for k in FIELDS):
        raise Gap('tag_change')
    shares = old['facts']['shares']
    try:
        prior = values(doc, 'shares', new, old['end'], shares['tag'])
    except Gap as exc:
        raise Gap('unverified_share_basis') from exc
    if prior['start'] != old['start'] or D(prior['value']) != D(shares['value']):
        raise Gap('changed_share_basis')


def drivers(period):
    r, ocf, capex, s = [D(period['facts'][k]['value']) for k in FIELDS]
    return r, (ocf - abs(capex)) / r, s, (ocf - abs(capex)) / s


def forecast(prior, current):
    """No target-period argument. C and C2 each change only one assumption."""
    r0, m0, s0, _ = drivers(prior)
    r, m, s, f = drivers(current)
    if f <= 0 or cents(f) <= 0:
        raise Gap('nonpositive_origin_fcf')
    growth = min(D('20'), max(D('-5'), cents((r / r0 - 1) * 100))) / 100
    def projected(g):
        return cents(max(D('0.01'), cents(f) * (1 + g)))
    # Express both alternatives relative to the same rounded starting numerator.
    adjusted = cents(f) * (1 + growth) * ((m + m0) / 2) / m
    predictions = dict(production_proxy=projected(growth), flat=projected(0), fixed6=projected(D('0.06')),
                       conversion_only=cents(adjusted), conversion_and_shares=cents(adjusted * s0 / s))
    return dict(forecasts={k: str(v) for k,v in predictions.items()}, origin_fcf=str(f),
                counter_flag=(r > r0 and m < m0))


def evaluate_one(sub, doc, retrieved, year):
    result = {'origin_year': year}
    try:
        sic = str(sub.get('sic') or '')
        if not sic.isdigit() or int(sic) == 0:
            raise Gap('unknown_sic')
        if 6000 <= int(sic) <= 6799:
            raise Gap('sic_out_of_scope')
        prior, current = (extract(doc, annual(sub, y, retrieved)) for y in (year-1, year))
        check_pair(prior, current, doc)
        result.update(prior=prior, current=current, **forecast(prior, current))
        target = extract(doc, annual(sub, year+1, retrieved))
        result['target'] = target
        check_pair(current, target, doc)
        actual = cents(drivers(target)[3])
        result.update(actual=str(actual), errors={k:str(abs(D(v) - actual)) for k,v in result['forecasts'].items()})
    except Gap as gap:
        result['gap'] = str(gap)
    return result


def mean(v):
    return sum(v, D(0)) / len(v) if v else None


def summary(companies):
    by_issuer = {}
    flags, retained = Counter(), Counter()
    all_rows = [row for c in companies for row in c['cases']]
    for c in companies:
        rows = [r for r in c['cases'] if 'errors' in r]
        if not rows:
            continue
        by_issuer[c['issuer']] = {
            'n': len(rows),
            'mae': {k: mean([D(r['errors'][k]) for r in rows]) for k in MODELS},
            'scaled_mae': {k: mean([D(r['errors'][k])/D(r['origin_fcf']) for r in rows]) for k in MODELS}}
        for r in rows:
            delta = D(r['errors']['conversion_and_shares']) - D(r['errors']['production_proxy'])
            bucket = flags if r['counter_flag'] else retained
            bucket['worse' if delta > 0 else 'better' if delta < 0 else 'equal'] += 1
    results = {}
    for k in MODELS:
        diff = [item['mae'][k]-item['mae']['production_proxy'] for item in by_issuer.values()]
        results[k] = dict(mean_scaled_error=mean([v['scaled_mae'][k] for v in by_issuer.values()]),
                          issuer_wins=sum(x < 0 for x in diff), issuer_losses=sum(x > 0 for x in diff),
                          ties=sum(x == 0 for x in diff))
    return dict(total=len(all_rows), predictions=sum('forecasts' in r for r in all_rows),
                scored=sum('errors' in r for r in all_rows),
                gaps=Counter(r['gap'] for r in all_rows if 'gap' in r), issuers=len(by_issuer),
                models=results, flagged=flags, retained=retained, by_issuer=by_issuer)


def run():
    companies = []
    for i,(cik,submeta,fmeta) in enumerate(data_files(),1):
        captured = min(datetime.fromisoformat(m['retrieved_at'].replace('Z','+00:00')) for m in (submeta,fmeta))
        sub, doc = archived(submeta, cik), archived(fmeta, cik)
        companies.append(dict(issuer=f'I{i:02}', sic=sub.get('sic'), source_files=[m['raw_file'] for m in (submeta,fmeta)],
                              source_sha256=[m['raw_sha256'] for m in (submeta,fmeta)],
                              cases=[evaluate_one(sub, doc, captured, year) for year in YEARS]))
    return dict(as_run=datetime.now(timezone.utc).isoformat(), model_calls=0, network_calls=0,
                inputs=[{'file': p.name, 'sha256': sha256(p.read_bytes()).hexdigest()}
                        for p in (Path(__file__), OUT/'preregistration.md', Path(__file__).with_name('recalculate_continuous_timeline.py'))],
                summary=summary(companies), companies=companies)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    result = run()
    with args.out.open('x') as target:
        json.dump(result, target, ensure_ascii=False, indent=2, default=str)
        target.write('\n')
    print(json.dumps({k:v for k,v in result['summary'].items() if k != 'by_issuer'}, default=str))
