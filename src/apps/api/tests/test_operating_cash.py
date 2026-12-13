from datetime import date
from decimal import Decimal
from app.research_operating_cash import operating_cash_review
from app.research_peer_compare import project_companyfacts_to_snapshot

TAGS = {'RevenueFromContractWithCustomerExcludingAssessedTax': ('USD', [100, 120]),
        'NetCashProvidedByUsedInOperatingActivities': ('USD', [30, 25]),
        'PaymentsToAcquirePropertyPlantAndEquipment': ('USD', [10, 12]),
        'WeightedAverageNumberOfDilutedSharesOutstanding': ('shares', [10, 11]),
        'IncreaseDecreaseInAccountsReceivable': ('USD', [2, 5]),
        'IncreaseDecreaseInAccountsPayable': ('USD', [1, 4])}

def snapshot(changes=None):
    facts = {}
    for tag, (unit, values) in TAGS.items():
        vals = (changes or {}).get(tag, values)
        if vals is None:
            continue
        rows = [dict(start=f'{year}-01-01', end=f'{year}-12-31', val=value,
                     filed=f'{year+1}-02-01', accn=f'acc{year}', form='10-K')
                for year, value in zip((2023, 2024), vals)]
        facts[tag] = {'units': {unit: rows}}
    return project_companyfacts_to_snapshot(cik='1', symbol='T', company_name='T', sic='1234',
        sic_description=None, latest_periodic_accession=None, latest_periodic_filed_at=None,
        companyfacts_doc={'facts': {'us-gaap': facts}})

def test_reconciles_and_working_capital_is_not_double_counted():
    result = operating_cash_review(snapshot(), date(2025, 4, 1), date(2024, 12, 31))
    values = {c.key: Decimal(c.value) for c in result.components}
    assert result.status == 'observed' and result.interpretation == 'unresolved'
    assert values['cash_change_receivables_delta'] == -3
    assert values['cash_change_payables_delta'] == 3
    assert values['ocf_unexplained_change'] == -5
    assert abs(values['fcf_per_share_current'] - values['fcf_per_share_prior'] -
        values['ocf_per_share_effect'] - values['capex_per_share_effect'] -
        values['shares_per_share_effect'] - values['residual_per_share']) < Decimal('1e-25')
    assert result.source_ids == ['sec:0000000001:acc2023', 'sec:0000000001:acc2024']
    assert all(c.sources and '#' in c.sources[0] for c in result.components)

def test_missing_and_nonpositive_shares_fail_closed():
    for change in ({'PaymentsToAcquirePropertyPlantAndEquipment': None},
                   {'WeightedAverageNumberOfDilutedSharesOutstanding': [10, 0]}):
        result = operating_cash_review(snapshot(change), date(2025, 4, 1), date(2024, 12, 31))
        assert result.status == 'partial'
        assert 'fcf_per_share_current' not in {c.key for c in result.components}

def test_revision_is_point_in_time_and_same_day_excluded():
    snap = snapshot()
    rows = snap.facts_by_line['operating_cash_flow']['NetCashProvidedByUsedInOperatingActivities']['USD']
    rows.append(dict(rows[-1], val=99, filed='2025-04-01', accn='revision'))
    old = operating_cash_review(snap, date(2025, 4, 1), date(2024, 12, 31))
    new = operating_cash_review(snap, date(2025, 4, 2), date(2024, 12, 31))
    get = lambda x: next(c.value for c in x.components if c.key == 'operating_cash_flow_current')
    assert get(old) == '25' and get(new) == '99'
    assert 'sec:0000000001:revision' in new.source_ids

def test_historical_recovery_and_deterioration_are_observations_not_causes():
    for previous2, expected in [(40, '历史恢复'), (40, '连续两次下降')]:
        snap = snapshot()
        for line, tags in snap.facts_by_line.items():
            for tag, units in tags.items():
                for rows in units.values():
                    earlier = dict(rows[0], start='2022-01-01', end='2022-12-31',
                                   filed='2023-02-01', accn='acc2022')
                    if line == 'operating_cash_flow':
                        earlier['val'] = previous2
                    rows.insert(0, earlier)
        # Set three OCF observations to 40/20 -> 30 -> 25.
        if expected == '历史恢复':
            rows = snap.facts_by_line['operating_cash_flow']['NetCashProvidedByUsedInOperatingActivities']['USD']
            rows[-1]['val'] = 35
        result = operating_cash_review(snap, date(2025, 4, 1), date(2024, 12, 31))
        assert any(expected in x for x in result.alternatives)
        assert result.interpretation == 'unresolved'
        assert any(c.key == 'operating_cash_flow_earlier' and 'acc2022' in c.sources[0] for c in result.components)

def test_mixed_annual_starts_and_absent_snapshot():
    from types import SimpleNamespace
    snap = snapshot()
    rows = snap.facts_by_line['capex']['PaymentsToAcquirePropertyPlantAndEquipment']['USD']
    rows[-1]['start'] = '2023-12-25'
    result = operating_cash_review(snap, date(2025, 4, 1), date(2024, 12, 31))
    assert result.status == 'partial'
    assert any('起点' in gap for gap in result.gaps)
    assert operating_cash_review(SimpleNamespace(), date(2025, 4, 1), date(2024, 12, 31)).status == 'unavailable'

def test_same_filing_date_conflicting_values_do_not_create_a_cause():
    snap = snapshot()
    rows = snap.facts_by_line['operating_cash_flow']['NetCashProvidedByUsedInOperatingActivities']['USD']
    rows.append(dict(rows[-1], val=70, accn='conflict'))
    result = operating_cash_review(snap, date(2025, 4, 1), date(2024, 12, 31))
    assert result.status == 'partial'
    assert result.interpretation == 'unresolved'
    assert 'fcf_per_share_current' not in {c.key for c in result.components}

def test_diluted_share_restatement_blocks_per_share_and_expectation():
    from app.research_operating_types import expectation_for
    snap = snapshot()
    rows = snap.facts_by_line['shares_diluted']['WeightedAverageNumberOfDilutedSharesOutstanding']['shares']
    rows.append(dict(rows[0], val='20', filed='2025-03-01', accn='restated'))
    prior = operating_cash_review(snap, date(2025, 2, 28), date(2024, 12, 31))
    result = operating_cash_review(snap, date(2025, 4, 1), date(2024, 12, 31))
    assert prior.status == 'observed'
    assert result.status == 'partial'
    components = {c.key: c for c in result.components}
    assert 'fcf_per_share_current' not in components and 'shares_per_share_effect' not in components
    original = next(c for k, c in components.items() if k.startswith('shares_restatement_') and k.endswith('_original'))
    latest = next(c for k, c in components.items() if k.startswith('shares_restatement_') and k.endswith('_latest'))
    assert Decimal(original.value) == 10 and Decimal(latest.value) == 20
    assert 'acc2023' in original.sources[0] and 'restated' in latest.sources[0]
    assert expectation_for(result, 'v1', '2025-04-01T00:00:00Z') is None
    assert any('重述' in w for w in result.watch)


def test_equal_decimal_share_values_are_not_restatements():
    snap = snapshot()
    rows = snap.facts_by_line['shares_diluted']['WeightedAverageNumberOfDilutedSharesOutstanding']['shares']
    rows.append(dict(rows[0], val='10.0', filed='2025-03-01', accn='same'))
    result = operating_cash_review(snap, date(2025, 4, 1), date(2024, 12, 31))
    assert result.status == 'observed'
    assert not any(c.key.startswith('shares_restatement_') for c in result.components)


def test_unaligned_working_capital_is_not_subtracted_from_ocf():
    snap = snapshot()
    rows = snap.facts_by_line['cash_change_receivables']['IncreaseDecreaseInAccountsReceivable']['USD']
    rows[-1]['start'] = '2023-12-25'
    result = operating_cash_review(snap, date(2025, 4, 1), date(2024, 12, 31))
    components = {c.key: Decimal(c.value) for c in result.components}
    assert 'cash_change_receivables_delta' not in components
    assert components['cash_change_payables_delta'] == 3
    assert components['ocf_unexplained_change'] == -8
    assert any('应收账款' in gap and '未对齐' in gap for gap in result.gaps)


def test_followup_tracks_present_largest_cash_movement_and_countercase():
    snap = snapshot()
    result = operating_cash_review(snap, date(2025, 4, 1), date(2024, 12, 31))
    assert any('应收账款' in w and '回款恢复' in w and '持续占用' in w for w in result.watch)
    assert any('资本开支' in w and '12' in w for w in result.watch)
    assert any('稀释加权股数' in w and '11' in w for w in result.watch)
    assert any('客户付款放缓' in a and '不能确定原因' in a for a in result.alternatives)
    assert not any('存货' in w for w in result.watch)
