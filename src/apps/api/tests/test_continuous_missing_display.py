from app.research_continuous import CompanyFactBundleRef, ReferencePriceAnchor, build_initial_continuous_snapshot


def test_missing_counterpoint_and_operating_values_do_not_gain_units_or_signs():
    bundle = CompanyFactBundleRef(
        entity_id='cik:1', cik='1', symbol='ABC', company_name='Example', accession='acc', form_type='10-Q',
        period_end_date='2025-09-30', period_label='2025-Q3', disclosed_at='2025-10-01', obtained_at='2025-10-01',
        content_sha256='abcdefgh', tbvps_reported_usd='20', rotce_pct='15', cet1_pct=None, cet1_buffer_bps=None,
    )
    price = ReferencePriceAnchor(symbol='ABC', price_usd='25', price_date='2025-10-01', status='ok')
    def candidate(b):
        return build_initial_continuous_snapshot(topic_id='t', account_id='a', question='Compare', as_of='2025-10-02T00:00:00Z', candidates=[(b, price)]).candidates[0]
    missing = candidate(bundle)
    assert 'CET1=unavailable' in missing.decisive_reasons[0]
    assert 'CET1 buffer unavailable / ROTCE 15%' in missing.strongest_counterpoint
    assert 'None' not in missing.strongest_counterpoint
    for value, expected in [('-50', '-50 bps'), ('50', '+50 bps'), ('0', '0 bps')]:
        assert expected in candidate(bundle.model_copy(update={'cet1_buffer_bps': value})).strongest_counterpoint
