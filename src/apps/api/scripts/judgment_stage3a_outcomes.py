#!/usr/bin/env python3
"""Freeze evaluators' next-year outcomes separately from all research inputs."""
import argparse
import hashlib
import json
from decimal import Decimal
from pathlib import Path


def build(base):
    opportunities = json.loads((base / 'visibility/opportunities-supplemented.json').read_text())['annual_opportunities']
    selected = json.loads((base / 'pool/selected-provisional.json').read_text())['selected']
    groups = {row['cik']: row['group'] for row in selected}
    target_base = base / 'outcomes/target2023'
    targets = json.loads((target_base / 'visibility/opportunities-supplemented.json').read_text())['annual_opportunities']
    refs = (json.loads((base / 'references/cross-path.json').read_text()) +
            json.loads((target_base / 'references/cross-path.json').read_text()))
    excerpts = (json.loads((base / 'exploratory/excerpts.json').read_text()) +
                json.loads((target_base / 'exploratory/excerpts.json').read_text()))
    reference = {(r['id'], r['category']): r for r in refs}
    extracts = {x['id']: x for x in excerpts}
    by_issuer_year = {(x['cik'], x['fiscal_year']): x for x in opportunities + targets}
    results = []
    for op in opportunities:
        result = {'id': op['id'], 'target_year': op['target_year'], 'status': 'target_filing_not_acquired', 'value': None}
        if groups[op['cik']] == 'bank':
            result['status'] = 'bank_requires_earnings_tbv_and_capital_not_fcf'
            results.append(result)
            continue
        target = by_issuer_year.get((op['cik'], op['target_year']))
        if target:
            fields = [reference.get((target['id'], name)) for name in ('cfo', 'capex', 'shares')]
            excerpt = extracts.get(target['id'], {})
            items = {x['category']: x for x in excerpt.get('items', [])}
            source = [items.get(name) for name in ('cfo', 'capex', 'shares')]
            aligned = (all(x and x['state'] == 'source_extracted' for x in source) and
                       len({(x['start'], x['end']) for x in source}) == 1 and
                       [x['unit'] for x in source] == ['USD', 'USD', 'shares'] and
                       source[0]['end'] == target['filing']['reportDate'])
            if aligned and all(f and f['cross_path'] == 'match' for f in fields):
                cfo, capex, shares = (Decimal(f['original_value']) for f in fields)
                if shares > 0 and capex >= 0 and all(x.is_finite() for x in (cfo, capex, shares)):
                    result.update(status='same_filing_cross_path', value=str((cfo - capex) / shares),
                                  cfo=str(cfo), capex=str(capex), shares=str(shares),
                                  accession=target['filing']['accessionNumber'],
                                  caveat='same SEC source via two parsers; no expert adjudication')
                else:
                    result['status'] = 'invalid_denominator_or_value'
            else:
                result['status'] = 'missing_or_conflicting_components'
        results.append(result)
    data = (json.dumps(results, sort_keys=True, indent=2) + '\n').encode()
    with (base / 'outcomes/next-year.json').open('xb') as stream:
        stream.write(data)
    print('opportunities=', len(results), 'cross_path_terminal=', sum(x['status'] == 'same_filing_cross_path' for x in results),
          'unknown=', sum(x['value'] is None for x in results), 'sha256=', hashlib.sha256(data).hexdigest())


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('private_dir', type=Path)
    build(parser.parse_args().private_dir)
