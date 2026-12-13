"""Frozen synthetic engineering replay. No external sources, models or human readers.

Run from src/apps/api: python scripts/observe_improvement_offline.py OUTPUT.json
The independent labels are declared before running the application. They are
engineering expectations, not human annotations or a quality holdout.
"""
from __future__ import annotations

import json
import os
import socket
import sys
from pathlib import Path

from fastapi.testclient import TestClient

# A fresh process must never point at a developer's configured persistent store.
os.environ['FORESIGHTNINE_STORAGE_MODE'] = 'memory'
os.environ['FORESIGHTNINE_LOCAL_AUTH_MODE'] = 'mock'
from app import main as api
from app.continuous_observation_metrics import summarize_delivery

CUTOFF = '2025-11-01T00:00:00+00:00'
CASES = (
    ('maintain', '8.01', False),
    ('flip', '4', True),
    ('missing', None, None),
    ('irrelevant', '8', False),
    ('correction', '9', True),
    ('counterevidence', '8', None),
)


def bundle(symbol: str, value: str, source: str) -> dict:
    return {'entity_id': 'synthetic:' + symbol, 'cik': '0000000001' if symbol == 'ALP' else '0000000002',
        'symbol': symbol, 'company_name': 'Synthetic ' + symbol, 'accession': 'SYN-' + symbol,
        'form_type': '10-Q', 'period_end_date': '2025-09-30', 'period_label': '2025Q3',
        'disclosed_at': '2025-10-01', 'obtained_at': CUTOFF, 'content_sha256': 'a' * 64,
        'valuation_model': 'corp_fcf_total_return_v1', 'fcf_per_share_ttm_usd': value,
        'eps_ttm_usd': '2', 'revenue_yoy_pct': '0', 'dividends_per_share_annual_usd': '0',
        'source_ids': [source], 'metric_provenance': {'fcf_per_share_ttm_usd': {'source_id': source, 'location': 'synthetic table 1'}}}


def price(symbol: str) -> dict:
    return {'symbol': symbol, 'price_usd': '100', 'price_date': '2025-10-31', 'provider': 'synthetic_fixture',
        'status': 'current_close', 'source_ref': 'synthetic:quote:' + symbol}


def require(response):
    if response.status_code not in (200, 201):
        raise RuntimeError(f'HTTP {response.status_code}: {response.text[:500]}')
    return response.json()


def run() -> dict:
    os.environ['FORESIGHTNINE_LOCAL_AUTH_MODE'] = 'mock'
    # This offline, isolated in-process replay deliberately injects synthetic data.
    api.app.dependency_overrides[api._allow_raw_continuous_test_fixtures] = lambda: True
    client = TestClient(api.app)
    auth = require(client.post('/v1/auth/local/register', json={'email': 'offline-synthetic@example.test', 'password': 'offline experiment password!'}))
    client.headers.update({'Authorization': 'Bearer ' + auth['access_token']})
    srcs = []
    for title, text in [('initial', 'Synthetic ALP free cash flow per share 8; BET 6.'),
                        ('update', 'Synthetic ALP free cash flow per share 4; a counterargument is weak cash conversion.')]:
        srcs.append(require(client.post('/v2/research/sources', json={'title': title, 'text': text,
            'permissions': {'store': True, 'display': True, 'model_input': True, 'export': True}}))['source_id'])
    rows = []
    flip_export = None
    for case, value, expected in CASES:
        topic = require(client.post('/v2/research/topics', json={'question': 'Compare synthetic ALP and BET.', 'source_ids': srcs}))['topic_id']
        path = f'/v2/research/topics/{topic}/continuous'
        initial = require(client.post(path + '/snapshots', json={'as_of': CUTOFF,
            'candidates': [{'fact_bundle': bundle(s, n, srcs[0]), 'reference_price': price(s)} for s, n in [('ALP', '8'), ('BET', '6')]]}))
        require(client.post(f'/v2/research/topics/{topic}/thesis-ledger/confirm', json={
            'expected_version': 0, 'request_id': 'synthetic-confirm', 'symbol': 'ALP', 'cik': '0000000001',
            'company_name': 'Synthetic ALP', 'decision_summary': 'Synthetic hypothesis',
            'claims': [{'claim_id': 'synthetic-cash-condition', 'pillar': 'cash_quality',
                'statement': 'ALP free cash flow per share remains at or above 5.', 'stance': 'bull',
                'watch_triggers': [{'kind': 'metric_rule', 'description': 'Review below 5',
                    'metric_key': 'fcf_per_share_ttm_usd', 'operator': '<', 'threshold_decimal': '5'}],
                'invalidation_condition': 'FCF per share below 5', 'status': 'active', 'evidence_refs': [srcs[0]]}]}))
        def update(num, *, counter=False):
            changed = bundle('ALP', num or '8', srcs[1])
            changed['content_sha256'] = ('b' if num != '9' else 'c') * 64
            if num is None:
                changed['fcf_per_share_ttm_usd'] = None
                changed['eps_ttm_usd'] = None
            if counter:
                changed['counter_evidence'] = ['Synthetic: weak cash conversion may undermine the hypothesis.']
            return require(client.post(path + '/updates', json={'as_of': CUTOFF,
                'trigger_kind': 'filing_update', 'updated_bundles': {'ALP': changed}}))['snapshot']
        if case == 'correction':
            update('4')
        snap = update(value, counter=case in ('flip', 'counterevidence'))
        history = require(client.get(path + '/snapshots'))
        latest = history['latest_snapshot']
        inbox = require(client.get('/v2/research/inbox'))['items']
        matching = [i for i in inbox if i.get('topic_id') == topic and i.get('snapshot_id') == snap['snapshot_id']]
        # The frozen oracle concerns high-impact review interruptions, not ordinary disclosure summaries.
        delivered = any(i.get('impact_level') == 'high' for i in matching)
        message_delivered = bool(matching)
        report_response = client.get(path + '/snapshots/' + snap['snapshot_id'] + '/export', params={'format': 'markdown'})
        if report_response.status_code != 200:
            raise RuntimeError(f'export HTTP {report_response.status_code}: {report_response.text[:500]}')
        report = report_response.text
        proposals = snap.get('pending_proposals', [])
        rows.append({'case': case, 'should_alert': expected, 'delivered': delivered, 'message_delivered': message_delivered,
            'message_impact_levels': sorted({i.get('impact_level') for i in matching if i.get('impact_level')}),
            'comparison_status': snap['comparison_status'], 'ranking_changed': snap.get('update_diff', {}).get('ranking_changed'),
            'initial_ranking': initial['ranking_order'], 'current_ranking': snap['ranking_order'],
            'proposal_count': len(proposals), 'counter_evidence_present': any(c['fact_bundle'].get('counter_evidence') for c in snap['candidates']),
            'report_has_candidate_evidence': 'synthetic table 1' in report,
            'report_has_counter_evidence': 'Synthetic: weak cash conversion may undermine the hypothesis.' in report,
            'page_latest_matches_update': latest['snapshot_id'] == snap['snapshot_id'],
            'limitations': ['Synthetic pre-labelled fixture; not independent adjudication.']})
        if case == 'flip':
            # Product-generated report and GET snapshot JSON. Remove all account,
            # topic, source, snapshot and proposal IDs before sharing the result.
            for private in [topic, snap['snapshot_id'], initial['snapshot_id'], *srcs]:
                report = report.replace(private, '[redacted-id]')
            for p in proposals:
                report = report.replace(p['proposal_id'], '[redacted-id]')
            candidate = next(c for c in latest['candidates'] if c['symbol'] == 'ALP')
            flip_export = {'report_markdown': report, 'topic_update_page_data': {
                'comparison_status': latest['comparison_status'], 'ranking_order': latest['ranking_order'],
                'update_diff': {k: latest['update_diff'].get(k) for k in ('ranking_changed', 'primary_driver_symbol', 'primary_driver_reason', 'cumulative_decompositions')},
                'candidate': {k: candidate.get(k) for k in ('symbol', 'recommendation_tier', 'verification_reasons', 'verification_next_steps', 'counter_evidence')},
                'proposals': [{k: p.get(k) for k in ('target_claim_id', 'symbol', 'old_statement', 'proposed_statement', 'rationale', 'status')} for p in proposals]},
                'page_delivery': 'actual GET snapshot data; browser rendering and human comprehension not tested'}
            if proposals:
                decision = client.post(path + '/snapshots/' + snap['snapshot_id'] + '/proposals/' + proposals[0]['proposal_id'] + '/decide', json={'decision': 'reject', 'request_id': 'synthetic-decision', 'decision_note': 'Synthetic interface check, not a human decision.'})
                flip_export['synthetic_decision_check'] = {'http_status': decision.status_code,
                    'succeeded': decision.status_code == 200,
                    'meaning': 'Automated test action only; not an effective human review.'}
            else:
                flip_export['synthetic_decision_check'] = {'http_status': None, 'succeeded': False, 'meaning': 'No proposal to test.'}
    return {'protocol': 'continuous-improvement-offline-v1', 'data': 'fully synthetic',
        'sample_role': 'development regression; not independent holdout',
        'controls': {'network_calls': 0, 'model_calls': 0, 'human_readers': 0, 'fixed_cutoff': CUTOFF,
            'cases_predeclared': [c[0] for c in CASES], 'variable': 'one synthetic evidence update per isolated topic, except correction'},
        'delivery_proxy': summarize_delivery(rows), 'all_message_proxy': summarize_delivery([{**r, 'delivered': r['message_delivered']} for r in rows]), 'delivery_definition': 'High-impact review interruption; medium disclosure summaries are counted separately in message_delivered.', 'cases': rows, 'report_and_topic_page': flip_export,
        'measurement': {'effective_review': {'numerator': None, 'denominator': None, 'rate': None, 'reason': 'No independent human reviewer or decisions.'},
            'readable_latency_seconds': None, 'latency_reason': 'No actual source publication or observed human-readable delivery time.',
            'cost_per_company_day': None, 'cost_per_effective_alert': None, 'cost_reason': 'No provider bill and no observed effective review.',
            'unknown_duplicate_wrong_links': {'unknown': sum(r['should_alert'] is None for r in rows), 'duplicates': None, 'wrong_links': None},
            'human_reading_comparison': None, 'proxy_readers': None, 'counterevidence_independently_checked': None},
        'interpretation': 'Controlled development replay only; predeclared case labels target high-impact review interruptions. Rates are engineering checks, not independent human labels or real-world alert quality. The before artifact counted medium disclosure summaries as interruptions.'}


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit('usage: observe_improvement_offline.py OUTPUT.json')
    attempts = []
    def block_network(*args, **kwargs):
        attempts.append(True)
        raise RuntimeError('network disabled for offline replay')
    socket.create_connection = block_network
    socket.socket.connect = block_network
    result = run()
    result['controls']['blocked_network_attempts'] = len(attempts)
    destination = Path(sys.argv[1])
    destination.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'output': str(destination), 'case_count': len(result['cases']), 'delivery_proxy': result['delivery_proxy']}, ensure_ascii=False))


if __name__ == '__main__':
    main()
