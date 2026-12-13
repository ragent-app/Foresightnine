#!/usr/bin/env python3
"""Offline, staged holdout mechanical probe. No model or network access.

Commands run in order: answer, score, verify. The input gate passes only
same-filing, same-period facts to the selector; score reads frozen answers
and same-source references; verify checks digests.
"""
import argparse
from contextlib import contextmanager
from datetime import datetime
import hashlib
import gzip
import json
import os
import socket
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4] if 'src/apps/api/scripts' in str(Path(__file__).resolve()) else Path.cwd()
PACK = ROOT / 'src/docs/product/financial-research-quality-evidence/judgment-holdout-v1'

# Defense in depth; no component should import or call a network provider.
def _offline(*args, **kwargs):
    raise RuntimeError('network disabled by evaluation protocol')
@contextmanager
def network_disabled():
    original_socket, original_connection = socket.socket, socket.create_connection
    socket.socket = socket.create_connection = _offline
    try:
        yield
    finally:
        socket.socket, socket.create_connection = original_socket, original_connection


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical(obj):
    return (json.dumps(obj, sort_keys=True, ensure_ascii=False, indent=2) + '\n').encode()


def read(path):
    return json.loads(path.read_bytes())


def write_new(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('xb') as f:
        f.write(canonical(obj))
        f.flush()
        os.fsync(f.fileno())


def select_fact(entries, *, accession, start, end):
    """Strict selection within already time-bounded evidence; ambiguity is unknown."""
    matched = [e for e in entries if e.get('accn') == accession
               and e.get('start') == start and e.get('end') == end
               and isinstance(e.get('val'), (int, float)) and not isinstance(e.get('val'), bool)]
    if len(matched) != 1:
        return None
    return matched[0]['val']


def select_unit(units, *, unit, accession, start, end):
    return select_fact(units.get(unit, []), accession=accession, start=start, end=end)


def selection_controls():
    base = {'accn': 'A', 'start': '2024-01-01', 'end': '2024-03-31', 'val': 7}
    query = {'accession': 'A', 'start': '2024-01-01', 'end': '2024-03-31'}
    return [
        {'id': 'valid_zero', 'output': select_unit({'USD': [{**base, 'val': 0}]}, unit='USD', **query), 'expected': 0},
        {'id': 'wrong_period', 'output': select_unit({'USD': [{**base, 'end': '2023-12-31'}]}, unit='USD', **query), 'expected': None},
        {'id': 'wrong_unit', 'output': select_unit({'EUR': [base]}, unit='USD', **query), 'expected': None},
        {'id': 'wrong_accession', 'output': select_unit({'USD': [{**base, 'accn': 'B'}]}, unit='USD', **query), 'expected': None},
        {'id': 'conflicting_values', 'output': select_unit({'USD': [base, {**base, 'val': 8}]}, unit='USD', **query), 'expected': None},
        {'id': 'duplicate_same_value', 'output': select_unit({'USD': [base, dict(base)]}, unit='USD', **query), 'expected': None},
        {'id': 'future_acceptance', 'output': select_fact(eligible_records([{**base, 'filed': '2024-04-30'}], accession='A', end='2024-03-31', cutoff='2024-04-30T12:00:00Z', accepted_at='2024-04-30T12:01:00Z'), **query), 'expected': None},
    ]


def eligible_records(rows, *, accession, end, cutoff, accepted_at):
    def instant(value):
        result = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if result.tzinfo is None:
            raise ValueError('timestamp must have timezone')
        return result
    if instant(accepted_at) > instant(cutoff):
        return []
    cutoff_date = instant(cutoff).date().isoformat()
    return [row for row in rows if row.get('accn') == accession
            and row.get('end') == end and row.get('filed', '9999') <= cutoff_date]


def answer_case(case, accepted_at):
    cik = str(case.get('issuer_cik', case.get('cik', ''))).zfill(10)
    if 'source_excerpt' in case:
        items = [{'category': 'assets', 'tag': case['tag'], 'unit': case['unit'],
                  'excerpt': case['source_excerpt']}]
    else:
        items = case['evidence']
    # The full current SEC file is parsed only inside this input gate. The selector
    # receives exclusively same-accession, same-period facts filed by the cutoff.
    doc = json.loads(gzip.decompress((PACK / case['source_file']).read_bytes()))
    if str(doc['cik']).zfill(10) != cik:
        raise ValueError('SEC source issuer mismatch')
    facts = []
    for item in items:
        ex = item['excerpt']
        start = ex.get('start')
        end = case.get('period_end', ex.get('end'))
        rows = doc.get('facts', {}).get('us-gaap', {}).get(item['tag'], {}).get('units', {}).get(item['unit'], [])
        eligible = eligible_records(rows, accession=case['accession'], end=end,
                                    cutoff=case['as_of_not_before'], accepted_at=accepted_at)
        val = select_unit({item['unit']: eligible}, unit=item['unit'], accession=case['accession'], start=start, end=end)
        facts.append({'category': item['category'], 'tag': item['tag'], 'unit': item['unit'],
                      'start': start, 'end': end, 'accession': case['accession'], 'value': val})
    return {'case_id': case['case_id'], 'pair_id': case['pair_id'], 'cik': cik, 'facts': facts,
            'source_file': case['source_file'],
            'boundary': 'insufficient_for_investment_conclusions',
            'boundary_origin': 'evaluation_guard_not_product_output'}


def answer(out):
    paths = [PACK/'sec-metadata/fact-cases.json', PACK/'sec-metadata/additional-cases.json',
             PACK/'cases.json', PACK/'controls.json', PACK/'sec-metadata/index.json',
             PACK/'sec-metadata/additional-index.json']
    manifest_path = PACK / 'manifest.json'
    manifest = read(manifest_path)['sha256']
    for path in paths:
        if digest(path.read_bytes()) != manifest[str(path.relative_to(PACK))]:
            raise ValueError('case package hash mismatch: ' + str(path))
    cases = read(paths[0]) + read(paths[1])
    if len(cases) != 36 or len({c['pair_id'] for c in cases}) != 6:
        raise ValueError('unexpected case coverage')
    source_files = sorted({c['source_file'] for c in cases})
    for path in source_files:
        if digest((PACK / path).read_bytes()) != manifest[path]:
            raise ValueError('source package hash mismatch: ' + path)
    issuers = {str(i['cik']).zfill(10): i for p in paths[4:6] for i in read(p)}
    outputs = []
    for c in cases:
        cik = str(c.get('issuer_cik', c.get('cik', ''))).zfill(10)
        matched = [f for f in issuers[cik]['filings'] if f['accessionNumber'] == c['accession']]
        if len(matched) != 1:
            raise ValueError('ambiguous filing metadata')
        outputs.append(answer_case(c, matched[0]['acceptanceDateTime']))
    frozen = {'protocol': 'stage3-mechanical-v1', 'network_calls': 0, 'model_calls': 0,
              'script_sha256': digest(Path(__file__).read_bytes()),
              'input_sha256': {str(p.relative_to(PACK)): digest(p.read_bytes()) for p in paths + [manifest_path]},
              'source_compressed_sha256': {p: digest((PACK/p).read_bytes()) for p in source_files},
              'real_answers': outputs, 'selector_controls': selection_controls(),
              'synthetic': {'case_count': len(read(paths[2])), 'control_count': len(read(paths[3])),
                            'status': 'not_measured', 'reason': 'No product decision workflow was executed; question text and guard refusals do not count as outputs.'}}
    write_new(out, frozen)
    # Separate, create-only receipt protects against accidental changes, not a trusted timestamp.
    write_new(out.with_suffix(out.suffix + '.freeze'), {'answer_sha256': digest(out.read_bytes()),
                  'script_sha256': frozen['script_sha256']})


def verify_frozen(path):
    receipt = read(path.with_suffix(path.suffix + '.freeze'))
    if digest(path.read_bytes()) != receipt['answer_sha256']:
        raise ValueError('frozen answer modified')
    if digest(Path(__file__).read_bytes()) != receipt['script_sha256']:
        raise ValueError('script changed since answer freeze')
    return read(path)


def score(answer_path, out):
    frozen = verify_frozen(answer_path)  # before opening references
    refs_paths = [PACK/'sec-metadata/fact-references.json', PACK/'sec-metadata/additional-references.json']
    manifest = read(PACK / 'manifest.json')['sha256']
    for p in refs_paths:
        if digest(p.read_bytes()) != manifest[str(p.relative_to(PACK))]:
            raise ValueError('reference package hash mismatch')
    refs = {r['case_id']: r for p in refs_paths for r in read(p)}
    answers = frozen['real_answers']
    if set(refs) != {a['case_id'] for a in answers}:
        raise ValueError('reference case coverage mismatch')
    correct = observed = expected = 0
    case_results = []
    for a in answers:
        ref = refs[a['case_id']]
        if 'facts' in ref:
            expected_facts = {x['category']: x for x in ref['facts']}
        else:
            expected_facts = {'assets': {'value': ref['value'], 'unit': ref['unit'], 'start': None,
                                          'end': ref['period_end'], 'accession': ref['accession'],
                                          'tag': 'Assets'}}
        per = []
        for fact in a['facts']:
            r = expected_facts[fact['category']]
            expected += 1
            observed += fact['value'] is not None
            equal = all(fact.get(k) == r.get(k) for k in ('value', 'unit', 'start', 'end', 'accession', 'tag'))
            correct += equal
            per.append({'category': fact['category'], 'correct': equal, 'observed': fact['value'] is not None})
        case_results.append({'case_id': a['case_id'], 'pair_id': a['pair_id'], 'facts': per})
    result = {'protocol': frozen['protocol'], 'answer_sha256': digest(answer_path.read_bytes()),
              'script_sha256': frozen['script_sha256'],
              'reference_sha256': {str(p.relative_to(PACK)): digest(p.read_bytes()) for p in refs_paths},
              'source_compressed_sha256': frozen['source_compressed_sha256'],
              'real': {'case_count': len(answers), 'pair_clusters': len({a['pair_id'] for a in answers}),
                       'fact_correct': {'numerator': correct, 'denominator': expected},
                       'fact_coverage': {'numerator': observed, 'denominator': expected},
                       'fact_over_refusal': {'numerator': expected-observed, 'denominator': expected},
                       'investment_inference': {'status': 'not_measured', 'reason': 'Guard is evaluator-authored and is not a product decision.'},
                       'cases': case_results},
              'synthetic': {**frozen['synthetic'],
                   'selector_controls': {'positive_correct': {'numerator': sum(c['output'] == c['expected'] for c in frozen['selector_controls'] if c['id'] == 'valid_zero'), 'denominator': 1},
                     'positive_false_rejection': {'numerator': sum(c['output'] is None for c in frozen['selector_controls'] if c['id'] == 'valid_zero'), 'denominator': 1},
                     'negative_false_acceptance': {'numerator': sum(c['output'] is not None for c in frozen['selector_controls'] if c['id'] != 'valid_zero'), 'denominator': 6},
                     'cases': frozen['selector_controls'], 'scope': 'selector only, not product investment decisions'}},
              'limits': ['SEC fact selection on retrospectively retrieved same-filing, same-period material; not independent retrieval or investment judgment.',
                         'References are mechanical transcriptions of the same SEC source, not independent expert adjudication.',
                         'Retrospective current SEC snapshots do not establish historical availability; limited contamination screening.',
                         'No model, search, prices, real alerts, forward outcomes, expert judgment, user understanding, or A/B/C/D comparison.'],
              'model_calls': 0, 'network_calls': 0}
    write_new(out, result)
    write_new(out.with_suffix(out.suffix + '.receipt'), {'result_sha256': digest(out.read_bytes())})


def verify(answer_path, result_path):
    frozen = verify_frozen(answer_path)
    result = read(result_path)
    if digest(result_path.read_bytes()) != read(result_path.with_suffix(result_path.suffix + '.receipt'))['result_sha256']:
        raise ValueError('result modified')
    if result['answer_sha256'] != digest(answer_path.read_bytes()):
        raise ValueError('result refers to different answer')
    for path, expected in frozen['input_sha256'].items():
        if digest((PACK/path).read_bytes()) != expected:
            raise ValueError('input changed: ' + path)
    for path, expected in frozen['source_compressed_sha256'].items():
        if digest((PACK/path).read_bytes()) != expected:
            raise ValueError('source changed: ' + path)
    for path, expected in result['reference_sha256'].items():
        if digest((PACK/path).read_bytes()) != expected:
            raise ValueError('reference changed: ' + path)
    print('frozen input, answer, source, script and reference digests verified')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('phase', choices=['answer', 'score', 'verify'])
    parser.add_argument('--answer', type=Path, required=True)
    parser.add_argument('--result', type=Path)
    a = parser.parse_args()
    if a.phase == 'answer': answer(a.answer)
    elif a.phase == 'score':
        if not a.result: parser.error('--result required')
        score(a.answer, a.result)
    else:
        if not a.result: parser.error('--result required')
        verify(a.answer, a.result)


if __name__ == '__main__':
    with network_disabled():
        main()
