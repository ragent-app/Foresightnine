#!/usr/bin/env python3
"""Construct quarantined exploratory pair inputs; never include future filings."""
import argparse, hashlib, json
from pathlib import Path

def build(base):
    opportunities = json.loads((base / 'visibility/opportunities-supplemented.json').read_text())['annual_opportunities']
    pairs = json.loads((base / 'visibility/pair-timeline.json').read_text())
    extracts = {x['id']: x for x in json.loads((base / 'exploratory/excerpts.json').read_text())}
    dest = base / 'exploratory/pairs'
    dest.mkdir(mode=448, exist_ok=False)
    statuses = []
    for pair in pairs:
        permitted = []
        for op in opportunities:
            if op['cik'] not in pair['issuers'] or not pair.get('as_of') or op.get('cutoff', '9999') > pair['as_of']:
                continue
            ex = extracts[op['id']]
            if ex['state'] != 'exploratory_filing_date_proxy' or not any((item['state'] == 'source_extracted' for item in ex['items'])):
                continue
            permitted.append({'opportunity': op['id'], 'cutoff': op['cutoff'], 'excerpt': ex})
        payload = {'pair_id': pair['id'], 'as_of': pair['as_of'], 'state': pair['state'], 'basis': 'exploratory filing-date proxy; formal availability unproven', 'formal_admissible': False, 'price': pair['price'], 'input': permitted}
        data = (json.dumps(payload, sort_keys=True, indent=2) + '\n').encode()
        with (dest / (pair['id'] + '.json')).open('xb') as f:
            f.write(data)
        coverage = {op['cik'] for op in opportunities if any((p['opportunity'] == op['id'] for p in permitted))}
        new_filing_included = pair['state'] != 'new_filing' or any(
            p['excerpt'].get('source', {}).get('accession') == pair.get('trigger_accession')
            for p in permitted
        )
        status = ('price_unavailable' if pair['state'] == 'price_only' else
                  'missing_issuer_evidence' if len(coverage) != 2 else
                  'new_filing_unavailable' if not new_filing_included else
                  'exploratory_available')
        statuses.append({'pair_id': pair['id'], 'as_of': pair['as_of'], 'status': status,
                         'source_count': len(permitted), 'sha256': hashlib.sha256(data).hexdigest()})
    data = (json.dumps(statuses, sort_keys=True, indent=2) + '\n').encode()
    with (base / 'visibility/exploratory-pair-manifest.json').open('xb') as f:
        f.write(data)
    print('states=', len(statuses), 'exploratory_available=', sum((s['status'] == 'exploratory_available' for s in statuses)), 'formal_eligible=0', 'price_unavailable=', sum((s['status'] == 'price_unavailable' for s in statuses)), 'missing_evidence=', sum((s['status'] == 'missing_issuer_evidence' for s in statuses)), 'new_filing_unavailable=', sum((s['status'] == 'new_filing_unavailable' for s in statuses)))
if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('private_dir', type=Path)
    build(p.parse_args().private_dir)
