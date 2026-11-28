from dataclasses import replace
from datetime import date, datetime, timezone
from hashlib import sha256

from app.research_supply_chain import Evidence, Relationship, evaluate_readthrough
from app.research_supply_chain_projection import capex_from_annual_statement

CUTOFF = datetime(2028, 1, 1, tzinfo=timezone.utc)


def anchor(text, *, cik="2", filed="2024-01-03", sequence=1, form="8-K"):
    accepted = datetime.fromisoformat(filed + "T18:05:00+00:00")
    accession = f"{int(cik):010}-{accepted.year % 100:02d}-{sequence:06d}"
    url = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/doc.htm"
    return Evidence(cik, accession, accepted.date(), accepted, url, text, sha256(text.encode()).hexdigest(),
                    0, len(text), text, True, True, form=form)


def extract(evidence, year, start, end, **opts):
    return capex_from_annual_statement(evidence, fiscal_year=year, period_start=date.fromisoformat(start),
        period_end=date.fromisoformat(end), reporting_currency="USD", as_of=CUTOFF, **opts)


def guidance(filed, amount=100, year=2025):
    return anchor(f"Capital expenditure guidance for storage units is USD {amount} million for fiscal {year}.", filed=filed)


def compare(previous, current):
    supplier = anchor("We supply storage units.", cik="1", form="10-K")
    rel = Relationship("1", "2", "1", "storage units", "storage units", "active", supplier, True, True)
    return evaluate_readthrough(supplier_cik="1", customer_cik="2", product="storage units",
        relations=[rel], coverage=[], previous=previous, current=current, as_of=CUTOFF)


def test_fiscal_label_alone_cannot_bind_arbitrary_supplied_dates():
    quote = guidance("2024-02-01")
    assert extract(quote, 2025, "2020-01-01", "2020-12-31") is None
    assert extract(quote, 2025, "2025-01-01", "2025-12-31") is None


def test_issuer_mapping_is_used_by_both_guidance_versions():
    calendar = anchor("Fiscal 2025 runs from 2024-07-01 through 2025-06-30.", form="10-K", sequence=9)
    old = extract(guidance("2024-02-01"), 2025, "2024-07-01", "2025-06-30", calendar_evidence=calendar)
    new = extract(guidance("2025-03-02", 120), 2025, "2024-07-01", "2025-06-30", calendar_evidence=calendar)
    assert old and new
    result = compare(old, new)
    assert result.readthrough.change == 20
    assert result.readthrough.calendar_evidence == (calendar,)
    changed = dict(period_start=date(2020, 1, 1), period_end=date(2020, 12, 31))
    assert not compare(replace(old, **changed), replace(new, **changed)).readthrough
    assert not compare(replace(old, calendar_evidence=None), replace(new, calendar_evidence=None)).readthrough
    assert not compare(replace(old, calendar_evidence=replace(calendar, display_allowed=False)), new).readthrough


def test_52_week_reports_may_move_days_but_extra_week_blocks_like_for_like_growth():
    def actual(year, start, end, amount, filed):
        calendar = anchor(f"Fiscal {year} runs from {start} through {end}.", filed=filed, form="10-K")
        statement = anchor(f"Capital expenditures for storage units totaled USD {amount} million in fiscal {year}.",
                           filed=filed, sequence=2, form="10-K")
        return extract(statement, year, start, end, calendar_evidence=calendar)
    old = actual(2023, "2022-01-30", "2023-01-28", 100, "2023-03-01")
    new = actual(2024, "2023-01-29", "2024-01-27", 110, "2024-03-01")
    longer = actual(2025, "2024-01-28", "2025-02-01", 130, "2025-03-01")
    assert old and new and longer
    assert compare(old, new).readthrough.change == 10
    assert not compare(new, longer).readthrough


def test_mapping_must_belong_to_the_issuer_and_be_public_when_each_forecast_was_made():
    from app.research_supply_chain import readthrough_period_gap
    text = "FY2025 runs from July 1, 2024 through June 30, 2025."
    source = guidance("2024-02-01")
    opts = (source, 2025, "2024-07-01", "2025-06-30")
    for bad in (
        anchor(text, cik="3"), anchor(text, filed="2024-03-01"), anchor(text, form="4"),
        replace(anchor(text, sequence=9), research_allowed=False),
        replace(anchor(text, sequence=9), content_sha256="0" * 64),
        anchor("Fiscal 2025 runs from 2020-01-01 through 2020-12-31.", sequence=9),
    ):
        assert extract(*opts, calendar_evidence=bad) is None
    end = anchor(text, sequence=9)
    old = extract(*opts, calendar_evidence=end)
    new = extract(guidance("2025-02-01", 150), *opts[1:], calendar_evidence=end)
    signal = compare(old, new).readthrough
    assert readthrough_period_gap(signal, CUTOFF) is None
    assert readthrough_period_gap(replace(signal, calendar_evidence=()), CUTOFF)
    assert readthrough_period_gap(replace(signal, previous_period_start=date(2020, 7, 1)), CUTOFF)
    assert extract(guidance("2025-07-10", 150), *opts[1:], calendar_evidence=end) is None


def test_fiscal_label_can_follow_start_year_and_same_document_separate_span():
    text = "Capital expenditure guidance for storage units is USD 100 million for FY2024."
    mapping = "FY2024 runs from July 1, 2024 through June 30, 2025."
    content = text + "\n" + mapping
    doc = anchor(content, filed="2024-04-01")
    amount = replace(doc, end=len(text), quote=text)
    calendar = replace(doc, start=len(text) + 1, quote=mapping)
    assert extract(amount, 2024, "2024-07-01", "2025-06-30", calendar_evidence=calendar)
    assert extract(amount, 2024, "2024-01-01", "2024-12-31", calendar_evidence=calendar) is None


def test_calendar_date_pair_from_archived_noncalendar_annual_report():
    import gzip
    from pathlib import Path
    from app.fin_data.adapters.sec_deep import split_filing_sections
    source = Path(__file__).resolve().parents[3] / "docs/product/phase-a/44-reserved-cross-domain/nvidia-2023-sec.html.gz"
    raw = gzip.decompress(source.read_bytes())
    assert sha256(raw).hexdigest() == "bf8e287df4a1a2d6b37a73c5bcbde2a134e081eb2af3e75009cb98a479d1d85b"
    body = split_filing_sections(raw.decode(), form="10-K").clean_text
    start = body.index("Fiscal Year 2023 Summary\n")
    end = body.index("\n", body.index("January 30, 2022", start))
    calendar = Evidence("1045810", "0001045810-23-000017", date(2023, 2, 24), None,
        "https://www.sec.gov/Archives/edgar/data/1045810/000104581023000017/nvda-20230129.htm",
        body, sha256(body.encode()).hexdigest(), start, end, body[start:end], True, True, form="10-K")
    # The issuer's calendar is real. The later amount sentence is a test input.
    example = anchor("Capital expenditures for storage units totaled USD 100 million in fiscal 2023.",
                     cik="1045810", filed="2023-03-02")
    assert extract(example, 2023, "2022-01-31", "2023-01-29", calendar_evidence=calendar)
    assert extract(example, 2023, "2023-01-01", "2023-12-31", calendar_evidence=calendar) is None


def test_customer_or_hypothetical_clause_cannot_be_reanchored_as_issuer_calendar():
    line = "FY2025 runs from 2024-07-01 through 2025-06-30."
    for prefix in ("Our customer's ", "Suppose "):
        whole = anchor(prefix + line, sequence=7)
        clipped = replace(whole, start=len(prefix), quote=line)
        assert not extract(guidance("2024-02-01"), 2025, "2024-07-01", "2025-06-30", calendar_evidence=clipped)


def test_reference_to_prior_guidance_is_not_a_new_forecast():
    old = anchor("Capital expenditure guidance for storage units was USD 100 million for calendar year 2025.",
                 filed="2025-04-01")
    assert extract(old, 2025, "2025-01-01", "2025-12-31") is None


def _quoted_observations():
    def item(value, filed, sequence):
        quote = f"Capital expenditure guidance for storage units is USD {value} million for calendar year 2025."
        return extract(anchor(quote, filed=filed, sequence=sequence), 2025, "2025-01-01", "2025-12-31")
    return item(100, "2025-02-01", 2), item(120, "2025-04-01", 3)


def test_observation_amount_is_bound_to_source_even_when_structured_value_is_changed():
    from decimal import Decimal
    old, new = _quoted_observations()
    assert compare(old, new).readthrough.change == 20
    altered = compare(old, replace(new, amount=Decimal("900")))
    assert altered.readthrough is None
    assert altered.gaps == ("capex_amount_mismatch",)


def test_factor_projection_rechecks_capex_inputs_and_derived_change():
    from decimal import Decimal
    import pytest
    from app.research_supply_chain_projection import portfolio_factor_from_readthrough
    old, new = _quoted_observations()
    from tests.test_supply_chain_projection import ALIAS_DATE, IssuerAlias, extract_sample
    relation, = extract_sample("We use suppliers such as Alpha to produce our storage units.",
                               [IssuerAlias("Alpha", "1", ALIAS_DATE)]).relationships
    signal = evaluate_readthrough(supplier_cik="1", customer_cik="2", product="storage units",
        relations=[relation], coverage=[], previous=old, current=new, as_of=CUTOFF).readthrough
    options = dict(version=1, recorded_at=CUTOFF, trusted_relation=relation)
    assert portfolio_factor_from_readthrough(signal, **options).observation
    for modifications in (
        dict(current_amount=Decimal("900"), change=Decimal("800"), change_percent=Decimal("800")),
        dict(previous_amount=Decimal("1")), dict(change=Decimal("800")), dict(change_percent=Decimal("4")),
        dict(currency="EUR"), dict(unit="billion"), dict(purpose="servers"),
    ):
        with pytest.raises(ValueError, match="capex_"):
            portfolio_factor_from_readthrough(replace(signal, **modifications), **options)


def test_matching_structured_currency_unit_and_purpose_still_need_source_support():
    old, new = _quoted_observations()
    for field, value, gap in (("currency", "EUR", "capex_currency_or_unit_mismatch"),
                              ("unit", "billion", "capex_currency_or_unit_mismatch"),
                              ("purpose", "servers", "capex_purpose_mismatch")):
        rel = Relationship("1", "2", "1", "storage units", value if field == "purpose" else "storage units",
                           "active", anchor("Supplier disclosure.", cik="1", form="10-K"), True, True)
        result = evaluate_readthrough(supplier_cik="1", customer_cik="2", product="storage units",
            relations=[rel], coverage=[], previous=replace(old, **{field: value}),
            current=replace(new, **{field: value}), as_of=CUTOFF)
        assert result.readthrough is None and result.gaps == (gap,)


def test_annual_amount_must_be_a_single_unconditional_point_in_the_original_sentence():
    from decimal import Decimal
    old, new = _quoted_observations()
    quote = new.evidence.quote
    for prefix, span, suffix in (
        ("If approved, ", quote, ""),
        ("", quote[:-1], " if approved."),
        ("", quote.replace("120", "120 to 900"), ""),
        ("", quote.replace("USD 120", "up to USD 120"), ""),
    ):
        full = anchor(prefix + span + suffix, filed="2025-04-01")
        clipped = replace(full, start=len(prefix), end=len(prefix + span), quote=span)
        assert extract(clipped, 2025, "2025-01-01", "2025-12-31") is None
        assert compare(old, replace(new, evidence=clipped)).gaps == ("capex_statement_unverified",)
    printed = anchor(quote.replace("120", "1,234.50"), filed="2025-04-01")
    current = extract(printed, 2025, "2025-01-01", "2025-12-31")
    assert current.amount == Decimal("1234.50")
    assert compare(old, current).readthrough.change == Decimal("1134.50")
