"""Counterfactual observation metrics with explicit unknown denominators."""


def summarize_delivery(rows: list[dict]) -> dict:
    """Rows contain pre-labelled should_alert and observed delivered, each bool or None."""
    labelled = [r for r in rows if r['should_alert'] is not None and r['delivered'] is not None]
    expected = sum(r['should_alert'] is True for r in rows)
    delivered = sum(r['delivered'] for r in labelled)
    missed = sum(r['should_alert'] and not r['delivered'] for r in labelled)
    false = sum(not r['should_alert'] and r['delivered'] for r in labelled)
    unclassified_deliveries = sum(r['delivered'] is True and r['should_alert'] is None for r in rows)
    unknown_expected_delivery = sum(r['should_alert'] is True and r['delivered'] is None for r in rows)
    all_delivered = sum(r['delivered'] is True for r in rows)
    return {'expected_known': expected, 'actual_known': all_delivered, 'missed_known': missed,
            'false_positive_known': false,
            'miss_rate': missed / expected if expected and not unknown_expected_delivery else None,
            'false_positive_fraction': false / all_delivered if all_delivered and not unclassified_deliveries else None,
            'known_label_false_positive_fraction': false / delivered if delivered else None,
            'unknown_label_deliveries': unclassified_deliveries,
            'unknown_delivery_for_expected': unknown_expected_delivery,
            'unknown_excluded': len(rows) - len(labelled)}
