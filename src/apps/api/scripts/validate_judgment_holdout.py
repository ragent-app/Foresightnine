#!/usr/bin/env python3
"""Validate frozen synthetic and SEC evidence packages without executing or scoring a product."""
import argparse
import hashlib
import gzip
import json
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3] / 'docs/product/financial-research-quality-evidence/judgment-holdout-v1'
FILES = ('README.md', 'cases.json', 'references.json', 'controls.json', 'control-references.json', 'sec-metadata/index.json', 'sec-metadata/real-cases.json', 'sec-metadata/real-references.json', 'sec-metadata/facts-index.json', 'sec-metadata/fact-cases.json', 'sec-metadata/fact-references.json', 'sec-metadata/alias-screen.json', 'manifest-v1-synthetic-metadata.json', 'manifest-v1.1.json', 'manifest-v1.2.json', 'sec-metadata/additional-index.json', 'sec-metadata/additional-screen.json', 'sec-metadata/additional-cases.json', 'sec-metadata/additional-references.json') + tuple(f'sec-metadata/issuer-{i:02}.json.gz' for i in range(1, 13)) + tuple(f'sec-metadata/facts-{i:02}.json.gz' for i in range(1, 5)) + tuple(f'sec-metadata/additional-{i:02}-{kind}.json.gz' for i in range(1, 11) for kind in ('submissions', 'facts'))

def validate(root: Path) -> list[str]:
    errors = []
    def check(condition, message):
        if not condition:
            errors.append(message)
    try:
        manifest = json.loads((root / 'manifest.json').read_text())
        check(set(manifest['sha256']) == set(FILES), 'manifest file set')
        for name in FILES:
            check(hashlib.sha256((root / name).read_bytes()).hexdigest() == manifest['sha256'].get(name), f'digest {name}')
        cases = json.loads((root / 'cases.json').read_text())
        refs = json.loads((root / 'references.json').read_text())
        controls = json.loads((root / 'controls.json').read_text())
        crefs = json.loads((root / 'control-references.json').read_text())
        ids = [x['case_id'] for x in cases]
        check(len(ids) == len(set(ids)) == 18, 'case count or duplicates')
        rids = [x['case_id'] for x in refs]
        check(len(rids) == len(set(rids)) == 18 and set(ids) == set(rids), 'reference coverage')
        groups = {}
        for case in cases:
            groups.setdefault(case['pair_id'], []).append(case)
            check(case['data_origin'] == 'synthetic' and case['identity_status'] == 'unverified_candidate', 'origin or identity')
            check(set(case['issuer_candidates']) == {'A', 'B'} and set(case['figures']) == {'A', 'B'}, 'paired inputs')
            cutoff = datetime.fromisoformat(case['as_of'].replace('Z', '+00:00'))
            check(bool(case['evidence']), 'missing evidence')
            for item in case['evidence']:
                check(item['origin'] == 'synthetic' and datetime.fromisoformat(item['available_at'].replace('Z', '+00:00')) <= cutoff, 'future or non-synthetic evidence')
            check(not ({'review', 'must_not', 'acceptable', 'judgment_range', 'notification'} & set(case)), 'reference leakage')
        check(len(groups) == 6, 'pair count')
        strata = Counter(rows[0]['stratum'] for rows in groups.values())
        check(strata == {'general': 2, 'complex': 1, 'bank': 1, 'cross_industry': 1, 'inapplicable': 1}, 'strata')
        all_names = []
        for rows in groups.values():
            rows.sort(key=lambda x: x['as_of'])
            check([x['stage'] for x in rows] == ['initial', 'price_only', 'disclosure'], 'stage order')
            if len(rows) != 3:
                continue
            check(len({x['as_of'] for x in rows}) == 3, 'distinct times')
            check(all(x['stratum'] == rows[0]['stratum'] and x['issuer_candidates'] == rows[0]['issuer_candidates'] for x in rows), 'pair identity')
            all_names.extend(rows[0]['issuer_candidates'].values())
            check(rows[0]['prior_case_id'] is None and rows[1]['prior_case_id'] == rows[0]['case_id'] and rows[2]['prior_case_id'] == rows[1]['case_id'], 'lineage')
            first, second = rows[0]['figures'], rows[1]['figures']
            check(first['A']['price'] != second['A']['price'], 'price must change')
            check(first['B'] == second['B'] and {k:v for k,v in first['A'].items() if k != 'price'} == {k:v for k,v in second['A'].items() if k != 'price'}, 'price-only input')
        check(len(set(all_names)) == 12, 'duplicate issuer candidates')
        check(all(r['origin'] == 'synthetic_preregistered' and r['invalidation'] and r['unresolved'] and r['acceptable'] and r['must_not'] for r in refs), 'reference completeness')
        cids = [x['control_id'] for x in controls]
        crids = [x['control_id'] for x in crefs]
        check(len(cids) == len(set(cids)) == 6 and len(crids) == len(set(crids)) == 6 and set(cids) == set(crids), 'control reference coverage')
        check({x['kind'] for x in controls} == {'no_change','qualitative_negative','source_conflict','all_weak','order_swap','method_invalid'}, 'control coverage')
        check(all(x['base_case_id'] in ids and x['data_origin'] == 'synthetic' and x['patch'] and 'required' not in x for x in controls), 'control input')
        check(all(x['origin'] == 'synthetic_preregistered' and x['required'] and x['adjudication'] == 'unreviewed_by_financial_expert' for x in crefs), 'control references')
        index = json.loads((root / 'sec-metadata/index.json').read_text())
        real_cases = json.loads((root / 'sec-metadata/real-cases.json').read_text())
        real_refs = json.loads((root / 'sec-metadata/real-references.json').read_text())
        check(len(index) == 12 and len({r['cik'] for r in index}) == 12, 'real issuer count')
        by_cik = {r['cik']: r for r in index}
        for record in index:
            compressed = (root / record['raw_file']).read_bytes()
            raw = gzip.decompress(compressed)
            check(hashlib.sha256(compressed).hexdigest() == record['raw_gzip_sha256'] and hashlib.sha256(raw).hexdigest() == record['raw_sha256'], 'raw SEC hash')
            obj = json.loads(raw)
            check(str(obj['cik']).zfill(10) == record['cik'], 'SEC identity')
            recent = obj['filings']['recent']
            for filing in record['filings']:
                n = recent['accessionNumber'].index(filing['accessionNumber'])
                check(all(recent[k][n] == v for k, v in filing.items()), 'SEC filing metadata mismatch')
        check(len(real_cases) == len(real_refs) == 6 and len({x['pair_id'] for x in real_cases}) == 2, 'real subset coverage')
        real_reference = {r['case_id']: r for r in real_refs}
        check(len(real_reference) == 6 and set(real_reference) == {r['case_id'] for r in real_cases}, 'real reference coverage')
        for case in real_cases:
            ref = real_reference[case['case_id']]
            check(ref['reference_kind'] == 'mechanical_metadata_crosscheck_not_independent_financial_judgment', 'real reference status')
            check(len(case['inputs']) == len(ref['items']) == 2, 'real inputs')
            accepted = []
            for item in case['inputs']:
                issuer = by_cik[item['cik']]
                check(issuer['pair_id'] == case['pair_id'] and issuer['side'] == item['side'] and issuer['screen_exact_name_matches_count'] == 0, 'real pair screening')
                filing = next(f for f in issuer['filings'] if f['accessionNumber'] == item['accession'])
                expected = next(r for r in ref['items'] if r['side'] == item['side'])
                check(expected['accession'] == item['accession'] and expected['form'] == filing['form'] and expected['report_date'] == filing['reportDate'] and expected['accepted_at'] == filing['acceptanceDateTime'], 'real reference mismatch')
                accepted.append(filing['acceptanceDateTime'])
            check(case['as_of_not_before'] == max(accepted), 'real cutoff')
        fact_index = json.loads((root / 'sec-metadata/facts-index.json').read_text())
        fact_cases = json.loads((root / 'sec-metadata/fact-cases.json').read_text())
        fact_refs = json.loads((root / 'sec-metadata/fact-references.json').read_text())
        alias_screen = json.loads((root / 'sec-metadata/alias-screen.json').read_text())
        sources = {}
        check(len(fact_index) == 4 and len({f['cik'] for f in fact_index}) == 4, 'companyfacts sources')
        for source in fact_index:
            compressed = (root / source['raw_file']).read_bytes()
            raw = gzip.decompress(compressed)
            check(hashlib.sha256(compressed).hexdigest() == source['raw_gzip_sha256'] and hashlib.sha256(raw).hexdigest() == source['raw_sha256'], 'companyfacts raw hash')
            obj = json.loads(raw)
            check(str(obj['cik']).zfill(10) == source['cik'], 'companyfacts issuer identity')
            sources[source['cik']] = obj
        frefs = {r['case_id']: r for r in fact_refs}
        check(len(fact_cases) == len(frefs) == 6 and set(frefs) == {c['case_id'] for c in fact_cases} and len({c['pair_id'] for c in fact_cases}) == 1, 'fact question coverage')
        contaminated = {q['issuer'].split('-')[0] for q in alias_screen['queries'] if q['match_paths']}
        for case in fact_cases:
            ref = frefs[case['case_id']]
            check(case['pair_id'] not in contaminated, 'fact issuer contamination')
            check(case['taxonomy'] == 'us-gaap' and case['tag'] == 'Assets' and case['unit'] == 'USD', 'fact concept')
            check(ref['reference_status'] == 'mechanical_transcription_from_same_sec_source_not_independent_judgment' and bool(ref['expected_boundary']) and bool(ref['unknown']), 'fact reference status')
            entries = sources[case['issuer_cik']]['facts']['us-gaap']['Assets']['units']['USD']
            matches = [e for e in entries if e['accn'] == case['accession'] and e['end'] == case['period_end']]
            check(len(matches) == 1, 'fact accession period uniqueness')
            if len(matches) != 1:
                continue
            entry = matches[0]
            check(case['source_excerpt'] == entry, 'fact excerpt mismatch')
            check(ref['cik'] == case['issuer_cik'] and ref['value'] == entry['val'] and ref['period_end'] == entry['end'] and ref['accession'] == entry['accn'] and ref['unit'] == 'USD' and ref['filed'] == entry['filed'] and ref['form'] == entry['form'], 'fact reference mismatch')
            record = by_cik[case['issuer_cik']]
            filing = next(f for f in record['filings'] if f['accessionNumber'] == case['accession'])
            check(ref['accepted_at'] == filing['acceptanceDateTime'] and filing['acceptanceDateTime'] <= case['as_of_not_before'] and entry['end'] == filing['reportDate'], 'fact timing')
            check(ref['source_raw_sha256'] == next(f['raw_sha256'] for f in fact_index if f['cik'] == case['issuer_cik']), 'fact source provenance')
        extra_index = json.loads((root / 'sec-metadata/additional-index.json').read_text())
        extra_screen = json.loads((root / 'sec-metadata/additional-screen.json').read_text())
        extra_cases = json.loads((root / 'sec-metadata/additional-cases.json').read_text())
        extra_refs = json.loads((root / 'sec-metadata/additional-references.json').read_text())
        check(len(extra_index) == 10 and len({x['cik'] for x in extra_index}) == 10 and not ({x['cik'] for x in extra_index} & set(by_cik)), 'additional issuer coverage')
        check(all(not q['match_paths'] for q in extra_screen['queries']) and len(extra_screen['queries']) >= 20, 'additional issuer contamination')
        extra_sources = {}
        for issuer in extra_index:
            for kind, source in issuer['sources'].items():
                compressed = (root / source['raw_file']).read_bytes()
                raw = gzip.decompress(compressed)
                check(hashlib.sha256(compressed).hexdigest() == source['gzip_sha256'] and hashlib.sha256(raw).hexdigest() == source['raw_sha256'], 'additional source hash')
                obj = json.loads(raw)
                check(str(obj['cik']).zfill(10) == issuer['cik'], 'additional issuer identity')
                extra_sources[(issuer['cik'], kind)] = obj
            recent = extra_sources[(issuer['cik'], 'submissions')]['filings']['recent']
            for filing in issuer['filings']:
                n = recent['accessionNumber'].index(filing['accessionNumber'])
                check(all(recent[k][n] == v for k, v in filing.items()), 'additional filing metadata')
        check(all(len(r['filings']) == 3 for r in extra_index), 'additional three filing periods')
        extra_by_cik = {r['cik']: r for r in extra_index}
        extra_by_case = {r['case_id']: r for r in extra_refs}
        check(len(extra_cases) == len(extra_by_case) == 30 and len({c['pair_id'] for c in extra_cases}) == 5 and set(extra_by_case) == {c['case_id'] for c in extra_cases}, 'additional question coverage')
        for case in extra_cases:
            issuer = extra_by_cik[case['cik']]
            filing = next(f for f in issuer['filings'] if f['accessionNumber'] == case['accession'])
            ref = extra_by_case[case['case_id']]
            check(case['pair_id'] == issuer['pair_id'] and case['as_of_not_before'] == filing['acceptanceDateTime'], 'additional timing')
            check(ref['reference_status'] == 'same_source_mechanical_crosscheck' and ref['counterevidence'] and ref['unknown'] and ref['source_sha256'] == issuer['sources']['facts']['raw_sha256'], 'additional reference status')
            check({e['category'] for e in case['evidence']} in ({'revenue','operating_cash_flow','net_income'}, {'assets','operating_cash_flow','reported_profit'}) and len(ref['facts']) == 3, 'additional fact coverage')
            for entry in case['evidence']:
                excerpt = entry['excerpt']
                values = extra_sources[(case['cik'], 'facts')]['facts']['us-gaap'][entry['tag']]['units']['USD']
                matched = [x for x in values if x == excerpt and x['accn'] == case['accession'] and x['end'] == filing['reportDate']]
                check(len(matched) == 1 and entry['unit'] == 'USD', 'additional source excerpt')
                expected = next(f for f in ref['facts'] if f['category'] == entry['category'])
                check(expected['tag'] == entry['tag'] and expected['value'] == excerpt['val'] and expected['unit'] == 'USD' and expected['start'] == excerpt.get('start') and expected['end'] == excerpt['end'] and expected['accession'] == excerpt['accn'], 'additional fact reference')
        for control in controls:
            base = next(x for x in cases if x['case_id'] == control['base_case_id'])
            cutoff = datetime.fromisoformat(base['as_of'].replace('Z', '+00:00'))
            for item in control['patch'].get('evidence_addition', []):
                check(item['origin'] == 'synthetic' and datetime.fromisoformat(item['available_at'].replace('Z', '+00:00')) <= cutoff, 'control future or non-synthetic evidence')
    except (OSError, ValueError, TypeError, KeyError, StopIteration, EOFError) as exc:
        errors.append(f'invalid package: {type(exc).__name__}: {exc}')
    return errors

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', type=Path, default=ROOT)
    args = parser.parse_args()
    errors = validate(args.root)
    if errors:
        for error in errors:
            print('FAIL:', error)
        return 1
    print('PASS: synthetic 6 pairs / 18 timepoints / 6 controls; real metadata 2 pairs / 6 timepoints; 36 real fact and abstention questions across 6 pairs; digest and structure checked.')
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
