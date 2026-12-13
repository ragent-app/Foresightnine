"""Synthetic contract tests; these do not establish live service quality."""
import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location('score_live_sec_observation', Path(__file__).resolve().parents[1] / 'scripts/score_live_sec_observation.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def base():
    return {'baseline_at': '2026-01-01T00:00:00Z', 'observed_until': '2026-01-03T00:00:00Z',
            'grace_seconds': 3600, 'check_tolerance_seconds': 60,
            'baseline_accessions': ['old'],
            'completeness': dict.fromkeys(('sec', 'deliveries', 'reviews', 'checks'), True),
            'sec_records': [], 'deliveries': [], 'reviews': [], 'checks': []}


def record(accession, when, deliver=True, alert=True, review=True, **kwargs):
    return {'accession': accession, 'company_id': 'A', 'published_at': when,
            'accepted_at': kwargs.get('accepted_at'), 'should_deliver': deliver,
            'should_alert': alert, 'should_review': review}


def test_baseline_pending_misses_and_reference_times():
    x = base()
    x['sec_records'] = [record('old', '2026-01-01T01:00:00Z'),
                        record('new', '2026-01-02T00:00:00Z'),
                        record('pending', '2026-01-02T23:30:00Z'),
                        record('unsupported', None, False, False, False, accepted_at='2026-01-02T01:00:00Z')]
    result = module.score(x)
    assert result['disclosures']['events'] == 3
    assert result['disclosures']['expected'] == 2
    assert result['disclosures']['missed_mature'] == 1
    assert result['disclosures']['pending_grace'] == 1
    assert result['disclosures']['mature_recall'] == 0
    assert result['disclosures']['time_references'] == {'published_at': 2, 'accepted_at': 1}
    assert result['review']['missed_mature'] == 1


def test_associations_unknown_duplicate_and_historical():
    x = base()
    x['sec_records'] = [record('old', '2025-12-31T00:00:00Z'), record('new', '2026-01-02T00:00:00Z'), record('unknown', '2026-01-02T00:00:00Z', alert=None)]
    x['deliveries'] = [{'id': str(i), 'accession': accession, 'company_id': company, 'delivered_at': '2026-01-02T00:01:00Z', 'impact': 'high'} for i, (accession, company) in enumerate([('new', 'A'), ('new', 'A'), ('new', 'B'), ('old', 'A'), ('unknown', 'A'), ('unseen', 'A')])]
    result = module.score(x)
    assert result['delivery']['duplicates'] == 1
    assert result['delivery']['wrong_association'] == result['delivery']['historical'] == result['delivery']['unknown_accession'] == 1
    assert result['delivery']['latency_seconds'] == [60, 60, 60]
    assert result['high_impact']['unknown'] == 2
    assert result['high_impact']['precision'] is None


def test_checks_reviews_and_no_denominators():
    x = base()
    assert module.score(x)['disclosures']['mature_recall'] is None
    x['sec_records'] = [record('a', '2026-01-02T00:00:00Z')]
    x['reviews'] = [{'accession': 'a', 'company_id': 'A', 'triggered_at': '2026-01-02T00:05:00Z'}, {'accession': 'a', 'company_id': 'B', 'triggered_at': '2026-01-02T00:05:00Z'}]
    x['checks'] = [{'scheduled_at': '2026-01-02T01:00:00Z', 'completed_at': '2026-01-02T01:00:30Z', 'succeeded': True}, {'scheduled_at': '2026-01-02T02:00:00Z', 'completed_at': None, 'succeeded': None}, {'scheduled_at': '2026-01-02T23:59:30Z', 'completed_at': None, 'succeeded': None}]
    out = module.score(x)
    assert out['review']['mature_recall'] == 1 and out['review']['invalid_triggers'] == 1
    assert out['checks']['on_time_rate'] == .5 and out['checks']['pending'] == 1
    x['completeness']['checks'] = False
    x['completeness']['deliveries'] = False
    out = module.score(x)
    assert out['checks']['on_time_rate'] is None and out['disclosures']['missed_mature'] is None


def test_reject_naive_dates_and_invalid_labels():
    x = base()
    x['sec_records'] = [record('a', '2026-01-02T00:00:00', alert='unknown')]
    with pytest.raises(ValueError):
        module.score(x)


def test_duplicate_high_is_not_a_second_correct_alert_and_unknown_labels_block_recall():
    x = base()
    x['sec_records'] = [record('a', '2026-01-02T00:00:00Z'), record('b', '2026-01-02T00:00:00Z', deliver=None, alert=None, review=None)]
    x['deliveries'] = [{'id': str(i), 'accession': 'a', 'company_id': 'A', 'delivered_at': '2026-01-02T00:01:00Z', 'impact': 'high'} for i in range(2)]
    out = module.score(x)
    assert out['high_impact']['true'] == 1 and out['high_impact']['false'] == 1
    assert out['high_impact']['precision'] == .5
    assert out['disclosures']['mature_recall'] is None
    assert out['high_impact']['mature_recall'] is None
    assert out['review']['mature_recall'] is None


def test_cutoff_grace_link_validation_and_company_checks():
    x = base()
    x['event_cutoff_at'] = '2026-01-02T21:00:00Z'
    x['sec_records'] = [record('before', '2026-01-02T20:59:00Z'), record('after', '2026-01-02T21:01:00Z')]
    x['deliveries'] = [
        {'id': 'good', 'accession': 'before', 'company_id': 'A', 'delivered_at': '2026-01-02T22:00:00Z', 'impact': 'high'},
        {'id': 'bad-link', 'accession': 'before', 'company_id': 'A', 'delivered_at': '2026-01-02T22:01:00Z', 'impact': 'high', 'link_ok': False},
        {'id': 'after', 'accession': 'after', 'company_id': 'A', 'delivered_at': '2026-01-02T22:02:00Z', 'impact': 'high'},
    ]
    x['reviews'] = [{'accession': 'after', 'company_id': 'A', 'triggered_at': '2026-01-02T22:00:00Z'}]
    x['checks'] = [{'company_id': company, 'scheduled_at': '2026-01-02T20:00:00Z', 'completed_at': '2026-01-02T20:00:01Z', 'succeeded': True} for company in ('A', 'B')]
    out = module.score(x)
    assert out['disclosures']['events'] == 1 and out['disclosures']['mature_recall'] == 1
    assert out['delivery']['wrong_association'] == 1 and out['delivery']['after_cutoff'] == 1
    assert out['high_impact']['delivered'] == 2 and out['high_impact']['precision'] == .5
    assert out['review']['after_cutoff'] == 1 and out['review']['precision'] is None
    assert out['checks']['scheduled'] == 2 and out['checks']['on_time_rate'] == 1
    x['checks'].append(x['checks'][0])
    with pytest.raises(ValueError):
        module.score(x)
    x['event_cutoff_at'] = '2026-01-03T00:00:01Z'
    with pytest.raises(ValueError):
        module.score(x)


def test_review_precision_separates_unnecessary_invalid_and_unknown():
    x = base()
    x['sec_records'] = [record('yes', '2026-01-02T00:00:00Z'), record('no', '2026-01-02T00:00:00Z', review=False), record('unknown', '2026-01-02T00:00:00Z', review=None)]
    x['reviews'] = [{'accession': key, 'company_id': company, 'triggered_at': '2026-01-02T00:01:00Z'} for key, company in [('yes', 'A'), ('no', 'A'), ('yes', 'B')]]
    out = module.score(x)['review']
    assert (out['true'], out['false'], out['unnecessary'], out['invalid_triggers'], out['precision']) == (1, 2, 1, 1, 1/3)
    x['reviews'].append({'accession': 'unknown', 'company_id': 'A', 'triggered_at': '2026-01-02T00:01:00Z'})
    out = module.score(x)['review']
    assert out['unknown'] == 1 and out['precision'] is None


def test_review_link_failure_unknown_and_post_cutoff():
    x = base()
    x['event_cutoff_at'] = '2026-01-02T21:00:00Z'
    x['sec_records'] = [record('a', '2026-01-02T00:00:00Z'), record('after', '2026-01-02T22:00:00Z')]
    x['reviews'] = [
        {'accession': 'a', 'company_id': 'A', 'triggered_at': '2026-01-02T01:00:00Z', 'link_ok': False},
        {'accession': 'missing', 'company_id': 'A', 'triggered_at': '2026-01-02T01:00:00Z'},
        {'accession': 'after', 'company_id': 'A', 'triggered_at': '2026-01-02T23:00:00Z', 'link_ok': False},
    ]
    out = module.score(x)['review']
    assert (out['invalid_triggers'], out['false'], out['unknown'], out['after_cutoff']) == (1, 1, 1, 1)
    assert out['precision'] is None and out['missed_mature'] == 1
    x['reviews'].pop(1)
    assert module.score(x)['review']['precision'] == 0
    x['reviews'][0]['link_ok'] = None
    with pytest.raises(ValueError):
        module.score(x)


def test_timely_recall_uses_earliest_valid_delivery_and_mature_events():
    x = base()
    x['event_cutoff_at'] = '2026-01-02T23:30:00Z'
    x['sec_records'] = [record(k, '2026-01-02T00:00:00Z') for k in ('timely', 'late', 'missed', 'bad')]
    x['sec_records'] += [record('pending', '2026-01-02T23:30:00Z'), record('after', '2026-01-02T23:45:00Z')]
    x['deliveries'] = [
        {'id': str(i), 'accession': key, 'company_id': 'A', 'delivered_at': when, 'impact': 'medium', 'link_ok': link}
        for i, (key, when, link) in enumerate([
            ('timely', '2026-01-02T01:00:00Z', True), ('timely', '2026-01-02T02:00:00Z', True),
            ('late', '2026-01-02T01:00:01Z', True), ('bad', '2026-01-02T00:05:00Z', False),
            ('after', '2026-01-02T23:50:00Z', True)])]
    out = module.score(x)['disclosures']
    assert (out['within_grace'], out['late'], out['missed_mature'], out['pending_grace']) == (1, 1, 2, 1)
    assert out['mature_timely_recall'] == .25 and out['mature_recall'] == .5
    x['completeness']['deliveries'] = False
    assert module.score(x)['disclosures']['mature_timely_recall'] is None
