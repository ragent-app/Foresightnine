from datetime import datetime, timezone

import pytest

from app.research_continuous import CompanyFactBundleRef, ReferencePriceAnchor, build_initial_continuous_snapshot
from app.research_continuous_news import corroborate_news, match_news_evidence
from app.research_sources import ResearchSource, SourcePermissions

PERIOD = '2025-09-30'
URL = 'https://www.sec.gov/Archives/edgar/data/19617/000001961725000001/report.htm'
NOW = datetime(2025, 11, 7, tzinfo=timezone.utc)
ACCEPTED = datetime(2025, 11, 6, tzinfo=timezone.utc)


def setup(event='withdrew its guidance'):
    bundle = CompanyFactBundleRef(entity_id='JPM', cik='19617', symbol='JPM', company_name='JPMorgan Chase',
        accession='previous', form_type='10-Q', period_end_date=PERIOD, period_label='Q3',
        disclosed_at='2025-10-01', obtained_at='2025-10-01', content_sha256='12345678',
        valuation_model='corp_fcf_total_return_v1', fcf_per_share_ttm_usd='5',
        revenue_yoy_pct='5', dividends_per_share_annual_usd='0')
    quote = ReferencePriceAnchor(symbol='JPM', price_usd='100', price_date='2025-11-01', status='current_close')
    snapshot = build_initial_continuous_snapshot(topic_id='t', account_id='a', question='value', as_of='2025-11-01', candidates=[(bundle, quote)])
    permissions = SourcePermissions(store=True, display=True, export=True)
    common = dict(owner_id='a', obtained_at=NOW, permissions=permissions, is_simulated=False)
    lead = ResearchSource(source_id='news', title='news', text=f'For {PERIOD}, JPM {event}.\n{URL}',
                          kind='user_supplied', content_sha256='a'*64, **common)
    original = ResearchSource(source_id='sec', title='SEC', text=f'For {PERIOD}, the company {event}.',
                              url=URL, kind='official', retrieval_method='sec_filing_html',
                              response_sha256='c'*64, content_sha256='b'*64, **common)
    return snapshot.candidates[0], lead, original


@pytest.mark.parametrize('event', ['withdrew its guidance', 'lost a major customer',
    'identified a material weakness in its internal control over financial reporting'])
def test_explicit_qualitative_filing_is_review_evidence(event):
    candidate, lead, original = setup(event)
    bundle, reason = corroborate_news(lead, original, candidate, verified_published_at=ACCEPTED)
    assert bundle is not None and len(bundle.counter_evidence) == 1
    assert 'SEC source: sec; news lead: news' in bundle.counter_evidence[0]
    assert 'does not change a user judgment' in bundle.counter_evidence[0]
    assert bundle.source_ids == ['news', 'sec'] and bundle.revenue_yoy_pct == '5'
    assert not bundle.metric_provenance and 'review' in reason.lower()


@pytest.mark.parametrize('statement', [
    'For 2025-09-30, JPM did not withdraw its guidance.',
    'For 2025-09-30, JPM may have withdrawn its guidance.',
    'If conditions worsen, for 2025-09-30, JPM withdrew its guidance.',
    'For 2024-09-30, JPM withdrew its guidance.',
    'For 2025-09-30, a competitor withdrew its guidance.',
    'For 2025-09-30, JPM withdrew its guidance if conditions worsen.',
    'For 2025-09-30, JPM withdrew its guidance.\nJPM did not withdraw its guidance.',
])
def test_ambiguous_qualitative_claims_remain_leads(statement):
    candidate, lead, original = setup()
    lead = lead.model_copy(update={'text': statement + '\n' + URL})
    assert not match_news_evidence(lead, original, candidate)[0]
    assert corroborate_news(lead, original, candidate, verified_published_at=ACCEPTED)[0] is None


def test_existing_source_and_time_guards_apply():
    candidate, lead, original = setup()
    for changed in [original.model_copy(update={'retrieval_method': 'user_supplied'}),
                    original.model_copy(update={'response_sha256': None}),
                    original.model_copy(update={'url': lead.url}),
                    original.model_copy(update={'is_simulated': True})]:
        assert corroborate_news(lead, changed, candidate, verified_published_at=ACCEPTED)[0] is None
    assert corroborate_news(lead, original, candidate)[0] is None
    assert corroborate_news(lead, original, candidate, verified_published_at=NOW.replace(day=8))[0] is None
    denied = lead.model_copy(update={'permissions': SourcePermissions(store=False, display=True)})
    assert corroborate_news(denied, original, candidate, verified_published_at=ACCEPTED)[0] is None


def test_customer_loss_requires_a_matching_unconditional_primary_source():
    candidate, lead, original = setup("lost a major customer")
    for event in ("could lose a major customer", "did not lose a major customer", "withdrew its guidance"):
        source = original.model_copy(update={"text": f"For {PERIOD}, the company {event}."})
        assert not match_news_evidence(lead, source, candidate)[0]
    assert not match_news_evidence(lead, original.model_copy(update={"owner_id": "other"}), candidate)[0]
