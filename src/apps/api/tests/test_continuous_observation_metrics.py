from app.continuous_observation_metrics import summarize_delivery


def test_unknown_outcomes_do_not_silently_enter_rates():
    rows = [{'should_alert': True, 'delivered': False}, {'should_alert': False, 'delivered': True},
            {'should_alert': None, 'delivered': True}, {'should_alert': True, 'delivered': None}]
    result = summarize_delivery(rows)
    assert result['expected_known'] == 2 and result['missed_known'] == 1
    assert result['actual_known'] == 2 and result['false_positive_known'] == 1
    assert result['miss_rate'] is None and result['false_positive_fraction'] is None
    assert result['unknown_label_deliveries'] == 1 and result['unknown_delivery_for_expected'] == 1


def test_no_denominator_is_unknown_and_known_rates_are_explicit():
    result = summarize_delivery([])
    assert result['miss_rate'] is None and result['false_positive_fraction'] is None
    result = summarize_delivery([{'should_alert': True, 'delivered': True}, {'should_alert': False, 'delivered': True}])
    assert result['miss_rate'] == 0 and result['false_positive_fraction'] == .5


def test_shared_offline_record_has_actionable_proposal_and_no_fake_human_results():
    import json
    import re
    from pathlib import Path
    artifact = Path(__file__).resolve().parents[3] / 'docs/product/financial-research-quality-evidence/continuous-improvement-offline.json'
    text = artifact.read_text(encoding='utf-8')
    data = json.loads(text)
    assert data['controls']['blocked_network_attempts'] == 0
    assert data['controls']['human_readers'] == data['controls']['model_calls'] == 0
    assert data['report_and_topic_page']['synthetic_decision_check']['succeeded']
    assert data['report_and_topic_page']['topic_update_page_data']['proposals'][0]['status'] == 'pending'
    assert data['delivery_proxy']['false_positive_fraction'] == 0
    assert data['all_message_proxy']['false_positive_fraction'] is None
    assert next(r for r in data['cases'] if r['case'] == 'maintain')['message_impact_levels'] == ['medium']
    assert data['measurement']['effective_review']['rate'] is None
    assert data['measurement']['readable_latency_seconds'] is None
    assert data['measurement']['cost_per_effective_alert'] is None
    assert not re.search(r'\b(?:account|topic|csnp|bnd|prop|src)_[0-9a-f]{12,}\b', text)
