"""Score a captured SEC subscription observation offline; no network or credentials.

Input is JSON with timezone-qualified baseline_at/observed_until, optional
event_cutoff_at, grace_seconds,
check_tolerance_seconds, completeness flags (sec, deliveries, reviews, checks),
baseline_accessions, SEC records (accession, company_id, published_at, accepted_at,
should_deliver, should_alert, should_review),
deliveries (id, accession, company_id, delivered_at, impact, optional link_ok), reviews (accession,
company_id, triggered_at, optional link_ok), and checks (optional company_id, scheduled_at, completed_at, succeeded).
Labels are true/false/null, independently adjudicated. Completeness flags attest
that the whole observation window was independently captured, not its quality.
Historical records may be included for association diagnosis, never as positives.
All times are UTC-offset ISO 8601. Run: python score_live_sec_observation.py input.json
"""
import argparse
from datetime import datetime, timedelta
import json
from pathlib import Path


def timestamp(value):
    if not isinstance(value, str):
        raise ValueError('timestamp must be an ISO 8601 string')
    result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError('timestamps must include a UTC offset')
    return result


def ratio(numerator, denominator, valid=True):
    return numerator / denominator if denominator and valid else None


def score(data):
    start, end = timestamp(data['baseline_at']), timestamp(data['observed_until'])
    if end <= start:
        raise ValueError('observed_until must follow baseline_at')
    cutoff = timestamp(data['event_cutoff_at']) if data.get('event_cutoff_at') is not None else end
    if not start < cutoff <= end:
        raise ValueError('event_cutoff_at must be after baseline_at and no later than observed_until')
    grace, tolerance = data['grace_seconds'], data['check_tolerance_seconds']
    if any(isinstance(x, bool) or not isinstance(x, (int, float)) or x < 0 for x in (grace, tolerance)):
        raise ValueError('grace and tolerance must be nonnegative seconds')
    complete = data['completeness']
    if any(type(complete.get(k)) is not bool for k in ('sec', 'deliveries', 'reviews', 'checks')):
        raise ValueError('all completeness flags must be booleans')
    baseline_accessions = data['baseline_accessions']
    if not isinstance(baseline_accessions, list) or any(not isinstance(x, str) or not x for x in baseline_accessions) or len(set(baseline_accessions)) != len(baseline_accessions):
        raise ValueError('baseline_accessions must be unique nonempty strings')
    baseline_accessions = set(baseline_accessions)
    records = {}
    for row in data['sec_records']:
        key = row['accession']
        if not key or not row['company_id'] or key in records:
            raise ValueError('SEC accession and company must be nonempty; accession must be unique')
        for label in ('should_deliver', 'should_alert', 'should_review'):
            if row[label] is not None and type(row[label]) is not bool:
                raise ValueError('labels must be true, false or null')
        source = 'published_at' if row['published_at'] is not None else 'accepted_at'
        reference = row[source]
        if reference is None:
            raise ValueError('record requires published_at or accepted_at')
        records[key] = {**row, '_at': timestamp(reference), '_time_reference': source}
    events = {k: v for k, v in records.items() if k not in baseline_accessions and start < v['_at'] <= cutoff}
    mature = {k for k, v in events.items() if v['_at'] + timedelta(seconds=grace) <= end}
    deliveries = []
    ids = set()
    for row in data['deliveries']:
        if not row['id'] or row['id'] in ids:
            raise ValueError('delivery IDs must be nonempty and unique')
        ids.add(row['id'])
        at = timestamp(row['delivered_at'])
        if not start < at <= end:
            raise ValueError('delivery outside observation window')
        link_ok = row.get('link_ok', True)
        if type(link_ok) is not bool:
            raise ValueError('link_ok must be boolean')
        record = records.get(row['accession'])
        if record is not None and record['company_id'] == row['company_id'] and at >= record['_at'] and record['_at'] > cutoff and row['accession'] not in baseline_accessions:
            status = 'after_cutoff'
        elif not link_ok:
            status = 'wrong_association'
        elif record is None:
            status = 'unknown_accession'
        elif record['company_id'] != row['company_id'] or at < record['_at']:
            status = 'wrong_association'
        elif record['_at'] > cutoff and row['accession'] not in baseline_accessions:
            status = 'after_cutoff'
        elif row['accession'] not in events:
            status = 'historical'
        else:
            status = 'matched'
        deliveries.append((row, at, status))
    matched = [(r, at) for r, at, status in deliveries if status == 'matched']
    delivered_events = {r['accession'] for r, _ in matched}
    latencies = [(at - events[r['accession']]['_at']).total_seconds() for r, at in matched]
    duplicate_count = len(matched) - len(delivered_events)
    high = [(r, at, status) for r, at, status in deliveries if r['impact'] == 'high' and status != 'after_cutoff']
    high_matched = [(r, at) for r, at, status in high if status == 'matched']
    high_events = {r['accession'] for r, _ in high_matched}
    expected_high = {k for k, v in events.items() if v['should_alert'] is True}
    unknown_high = sum(status == 'unknown_accession' or (status == 'matched' and events[r['accession']]['should_alert'] is None) for r, _, status in high)
    false_high = sum(status in ('wrong_association', 'historical') or (status == 'matched' and events[r['accession']]['should_alert'] is False) for r, _, status in high)
    # A second high-impact delivery for the same event is a duplicate, not another correct alert.
    high_known_seen = set()
    duplicate_high = 0
    true_high = 0
    for r, _ in sorted(high_matched, key=lambda item: item[1]):
        accession = r['accession']
        if accession in high_known_seen:
            duplicate_high += 1
            if events[accession]['should_alert'] is True:
                false_high += 1
        else:
            high_known_seen.add(accession)
            true_high += events[accession]['should_alert'] is True
    review_events = set()
    invalid_reviews = 0
    review_unknown = 0
    review_false = 0
    review_unnecessary = 0
    review_duplicates = 0
    review_true = 0
    review_after_cutoff = 0
    for row in sorted(data['reviews'], key=lambda r: timestamp(r['triggered_at'])):
        at = timestamp(row['triggered_at'])
        if not start < at <= end:
            raise ValueError('review outside observation window')
        link_ok = row.get('link_ok', True)
        if type(link_ok) is not bool:
            raise ValueError('review link_ok must be boolean')
        record = records.get(row['accession'])
        if record is not None and record['company_id'] == row['company_id'] and at >= record['_at'] and record['_at'] > cutoff and row['accession'] not in baseline_accessions:
            review_after_cutoff += 1
        elif not link_ok:
            invalid_reviews += 1
            review_false += 1
        elif record is None:
            review_unknown += 1
        elif record['company_id'] != row['company_id'] or at < record['_at']:
            invalid_reviews += 1
            review_false += 1
        elif record['_at'] > cutoff and row['accession'] not in baseline_accessions:
            review_after_cutoff += 1
        elif row['accession'] not in events:
            invalid_reviews += 1
            review_false += 1
        else:
            label = record['should_review']
            duplicate = row['accession'] in review_events
            review_events.add(row['accession'])
            if label is None:
                review_unknown += 1
            elif not label or duplicate:
                review_false += 1
                review_unnecessary += not label
                review_duplicates += duplicate
            else:
                review_true += 1
    expected_reviews = {k for k, v in events.items() if v['should_review'] is True}
    checks = []
    scheduled_seen = set()
    for row in data['checks']:
        scheduled = timestamp(row['scheduled_at'])
        check_key = (row.get('company_id'), scheduled)
        if not start < scheduled <= end or check_key in scheduled_seen:
            raise ValueError('check schedule must be unique and inside observation window')
        scheduled_seen.add(check_key)
        completed = timestamp(row['completed_at']) if row['completed_at'] is not None else None
        if completed is not None and (completed < scheduled or completed > end):
            raise ValueError('invalid check completion time')
        if type(row['succeeded']) is not bool and row['succeeded'] is not None:
            raise ValueError('check success must be true, false or null')
        on_time = completed is not None and completed <= scheduled + timedelta(seconds=tolerance) and row['succeeded'] is True
        pending = not on_time and scheduled + timedelta(seconds=tolerance) > end and row['succeeded'] is not False
        checks.append((on_time, pending))
    eligible_checks = sum(not pending for _, pending in checks)
    expected_delivery = {k for k, v in events.items() if v['should_deliver'] is True}
    mature_expected_delivery = expected_delivery & mature
    timely_delivery = {r['accession'] for r, at in matched
                       if r['accession'] in mature_expected_delivery
                       and at <= events[r['accession']]['_at'] + timedelta(seconds=grace)}
    late_delivery = (mature_expected_delivery & delivered_events) - timely_delivery
    mature_expected_high = expected_high & mature
    mature_expected_reviews = expected_reviews & mature
    return {
        'window': {'baseline_at': data['baseline_at'], 'observed_until': data['observed_until'], 'event_cutoff_at': data.get('event_cutoff_at') or data['observed_until'], 'grace_seconds': grace, 'completeness': complete},
        'disclosures': {'events': len(events), 'excluded_records': len(records) - len(events), 'mature': len(mature),
                        'time_references': {k: sum(v['_time_reference'] == k for v in events.values()) for k in ('published_at', 'accepted_at')},
                        'expected': len(expected_delivery), 'unknown_labels': sum(v['should_deliver'] is None for v in events.values()),
                        'delivered_events': len(delivered_events), 'missed_mature': len(mature_expected_delivery - delivered_events) if complete['deliveries'] else None,
                        'pending_grace': len(expected_delivery - mature - delivered_events),
                        'within_grace': len(timely_delivery), 'late': len(late_delivery),
                        'mature_timely_recall': ratio(len(timely_delivery), len(mature_expected_delivery), complete['sec'] and complete['deliveries'] and all(events[k]['should_deliver'] is not None for k in mature)),
                        'mature_recall': ratio(len(mature_expected_delivery & delivered_events), len(mature_expected_delivery), complete['sec'] and complete['deliveries'] and all(events[k]['should_deliver'] is not None for k in mature))},
        'delivery': {'total': len(deliveries), 'matched': len(matched), 'duplicates': duplicate_count,
                     'wrong_association': sum(s == 'wrong_association' for _, _, s in deliveries),
                     'unknown_accession': sum(s == 'unknown_accession' for _, _, s in deliveries),
                     'historical': sum(s == 'historical' for _, _, s in deliveries),
                     'after_cutoff': sum(s == 'after_cutoff' for _, _, s in deliveries),
                     'latency_seconds': latencies,
                     'latencies': [{'accession': r['accession'], 'seconds': (at - events[r['accession']]['_at']).total_seconds(), 'time_reference': events[r['accession']]['_time_reference']} for r, at in matched]},
        'high_impact': {'delivered': len(high), 'true': true_high, 'false': false_high, 'unknown': unknown_high, 'duplicates': duplicate_high,
                        'precision': ratio(true_high, len(high), complete['sec'] and complete['deliveries'] and unknown_high == 0),
                        'expected': len(expected_high), 'unknown_labels': sum(v['should_alert'] is None for v in events.values()),
                        'missed_mature': len(mature_expected_high - high_events) if complete['deliveries'] else None,
                        'pending_grace': len(expected_high - mature - high_events),
                        'mature_recall': ratio(len(mature_expected_high & high_events), len(mature_expected_high), complete['sec'] and complete['deliveries'] and all(events[k]['should_alert'] is not None for k in mature))},
        'review': {'expected': len(expected_reviews), 'triggered_events': len(review_events), 'invalid_triggers': invalid_reviews,
                   'true': review_true, 'false': review_false, 'unknown': review_unknown, 'unnecessary': review_unnecessary, 'duplicates': review_duplicates, 'after_cutoff': review_after_cutoff,
                   'precision': ratio(review_true, review_true + review_false + review_unknown, complete['sec'] and complete['reviews'] and review_unknown == 0),
                   'unknown_labels': sum(v['should_review'] is None for v in events.values()),
                   'missed_mature': len(mature_expected_reviews - review_events) if complete['reviews'] else None,
                   'pending_grace': len(expected_reviews - mature - review_events),
                   'mature_recall': ratio(len(mature_expected_reviews & review_events), len(mature_expected_reviews), complete['sec'] and complete['reviews'] and all(events[k]['should_review'] is not None for k in mature))},
        'checks': {'scheduled': len(checks), 'eligible': eligible_checks, 'on_time': sum(x for x, _ in checks),
                   'pending': sum(p for _, p in checks),
                   'on_time_rate': ratio(sum(x for x, _ in checks), eligible_checks, complete['checks'])},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    args = parser.parse_args()
    print(json.dumps(score(json.loads(args.input.read_text(encoding='utf-8'))), ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
