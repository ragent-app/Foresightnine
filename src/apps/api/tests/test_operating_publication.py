"""Joined 3B path: disclosed facts -> immutable judgment -> price and correction."""
from datetime import date

import pytest

from app import main as api
from app.fin_data.adapters.sec_events import pacing
from app.research_continuous import (
    CompanyFactBundleRef, apply_continuous_update, build_initial_continuous_snapshot,
    build_pinned_snapshot_context, render_continuous_snapshot_markdown,
)
from app.storage import InMemoryDocumentRepository
from tests.test_operating_cash import snapshot
from tests.test_continuous_ranking import item


def corporate_input(monkeypatch, *, revised=False):
    snap = snapshot()
    for tags in snap.facts_by_line.values():
        for units in tags.values():
            for rows in units.values():
                for r in rows:
                    r['accn'] = '0000000001-' + str(int(r['end'][:4]) + 1)[2:] + '-000001'
    if revised:
        rows = snap.facts_by_line['operating_cash_flow']['NetCashProvidedByUsedInOperatingActivities']['USD']
        rows.append(dict(rows[-1], val=31, filed='2025-03-06', accn='0000000001-25-000002'))
    doc = {'cik': snap.cik, 'filings': {'recent': {
        'accessionNumber': ['0000000001-25-000001'], 'form':['10-K'], 'filingDate':['2025-02-01'],
        'reportDate':['2024-12-31'], 'acceptanceDateTime':['2025-02-01T17:00:00Z'],
        'primaryDocument':['annual.htm']}, 'files':[]}}
    monkeypatch.setattr(pacing, 'sec_get_json', lambda *a, **kw: (doc, 'a' * 64))
    monkeypatch.setattr(api, 'load_or_fetch_company_snapshot', lambda **kw: (snap, False))
    bundle, _ = api._fetch_continuous_candidate_inputs(
        'test', 'T', as_of_date=date(2025, 4, 1), as_of_iso='2025-04-01T16:31:00-04:00', needs_price=False,
        hook_dict={'policy': object(), 'snapshot_cache': InMemoryDocumentRepository()})
    return bundle


def initial(bundle, question='为什么营收增加但每股现金流减少，如何估值？'):
    return build_initial_continuous_snapshot(account_id='a', topic_id='t', question=question,
        as_of='2025-04-01', candidates=[(bundle, None)])


def test_issuer_to_pinned_context_and_correction(monkeypatch):
    b = corporate_input(monkeypatch)
    first = initial(b)
    j = first.judgments[0]
    assert b.historical_reconstruction and not j.operating_expectation
    assert j.operating_review.status == 'observed'
    assert j.recommendation_status == 'needs_verification'
    assert j.operating_review.summary in j.statement
    assert set(j.operating_review.source_ids).issubset(j.evidence_refs)
    assert 'NetCashProvidedByUsedInOperatingActivities' in render_continuous_snapshot_markdown(first)
    assert build_pinned_snapshot_context(first)['judgments'][0]['operating_review'] == j.operating_review.model_dump()
    updated = corporate_input(monkeypatch, revised=True)
    new, _ = apply_continuous_update(first, as_of=first.as_of, trigger_kind='filing_update',
                                     updated_bundles={'T': updated})
    delta = new.judgments[0]
    assert delta.review_required and delta.change_kind == 'correction'
    assert delta.prior_statement == j.statement and delta.statement != j.statement
    assert 'sec:0000000001:0000000001-25-000002' in delta.operating_review.source_ids
    assert initial(b, '每股收益是多少？').judgments[0].operating_review is None


def test_price_retains_next_filing_test_and_review(monkeypatch):
    b = corporate_input(monkeypatch).model_copy(update={'historical_reconstruction': False})
    first = initial(b)
    check = first.judgments[0].operating_expectation
    assert check.origin_version_id == first.snapshot_id and check.registered_at == first.created_at
    _, quote = item('T', 95)
    new, _ = apply_continuous_update(first, as_of=first.as_of, trigger_kind='price_update',
                                     updated_prices={'T':quote.model_copy(update={'price_date':'2025-03-31'})})
    j = new.judgments[0]
    assert j.change_kind == 'price_only' and not j.review_required
    assert j.operating_expectation == check and j.operating_review == first.judgments[0].operating_review
    assert j.operating_version_id == first.snapshot_id


def test_no_cross_issuer_or_out_of_scope_review(monkeypatch):
    payload = corporate_input(monkeypatch).model_dump()
    for changed in ({'cik':'0000000002'}, {'period_end_date':'2025-03-31'},
                    {'source_ids':[]}, {'valuation_model':'bank_total_return_v1'}):
        with pytest.raises(ValueError, match="Operating"):
            CompanyFactBundleRef.model_validate({**payload, **changed})


def test_only_next_new_comparable_filing_can_check_the_original_observation(monkeypatch):
    from app.research_judgments import publish_judgments
    b = corporate_input(monkeypatch).model_copy(update={'historical_reconstruction': False})
    orig = initial(b)
    ori = publish_judgments(orig.model_copy(update={'created_at':'2025-04-01T18:00:00Z'}))
    check = ori.judgments[0].operating_expectation
    rows = [c.model_copy(update={'value':'0.8'}) if c.key=='fcf_per_share_current' else c
            for c in b.operating_review.components]
    review = b.operating_review.model_copy(update={'components':rows, 'period_end':'2025-03-31'})
    updated = b.model_copy(update={'accession':'second', 'period_end_date':'2025-03-31',
                                   'disclosed_at':'2025-05-01', 'operating_review':review,
                                   'fcf_per_share_ttm_usd':'0.80', 'form_type':'10-Q'})
    new, _ = apply_continuous_update(ori, as_of='2025-05-03', trigger_kind='filing_update',
                                    updated_bundles={'T':updated})
    assert new.judgments[0].review_required
    assert '低于登记值' in new.judgments[0].reason
    assert new.judgments[0].operating_expectation.origin_version_id == new.snapshot_id
    assert ori.judgments[0].operating_expectation == check
    late, _ = apply_continuous_update(ori, as_of='2025-05-03', trigger_kind='filing_update',
        updated_bundles={'T':updated.model_copy(update={'disclosed_at':'2025-04-01'})})
    assert '低于登记值' not in late.judgments[0].reason
    assert late.judgments[0].operating_expectation == check


def test_same_period_component_only_revision_and_no_duplicate(monkeypatch):
    b = corporate_input(monkeypatch)
    first = initial(b)
    parts = [c.model_copy(update={'value':'-4'}) if c.key=='cash_change_receivables_delta' else c
             for c in b.operating_review.components]
    amended = b.model_copy(update={'operating_review':b.operating_review.model_copy(update={'components':parts})})
    new, _ = apply_continuous_update(first, as_of=first.as_of, trigger_kind='filing_update',
        updated_bundles={'T':amended}, canonical_event_key='filing-component-correction')
    assert new.judgments[0].change_kind == 'correction' and new.judgments[0].review_required
    _, skip = apply_continuous_update(new, as_of=new.as_of, trigger_kind='filing_update',
        updated_bundles={'T':amended}, canonical_event_key='filing-component-correction')
    assert skip
    unchanged, _ = apply_continuous_update(new, as_of=new.as_of, trigger_kind='filing_update',
        updated_bundles={'T':amended}, canonical_event_key='later-refresh')
    assert unchanged.update_diff.check_status == 'checked_unchanged'
    assert not unchanged.judgments[0].review_required
