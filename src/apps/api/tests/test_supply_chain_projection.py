import gzip
from datetime import date, datetime, timezone
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import pytest

from app.fin_data.adapters.sec_deep import split_filing_sections
from app.research_portfolio_exposure import PortfolioSnapshot, Position, calculate_exposure
from app.research_supply_chain import Evidence, evaluate_readthrough
from app.research_supply_chain_projection import (
    IssuerAlias,
    capex_from_annual_statement,
    extract_named_suppliers,
    portfolio_factor_from_readthrough,
)

UTC = timezone.utc
CUTOFF = datetime(2024, 1, 1, tzinfo=UTC)
ALIAS_DATE = datetime(2022, 1, 1, tzinfo=UTC)
NVDA_SOURCE = (
    Path(__file__).resolve().parents[3] / "docs/product/phase-a/44-reserved-cross-domain/nvidia-2023-sec.html.gz"
)


def filing_fields(cik, accession, filename):
    path = f"/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/{filename}"
    return dict(
        customer_cik=cik, accession=accession, source_url=f"https://www.sec.gov{path}",
        research_allowed=True, display_allowed=True, is_simulated=False, as_of=CUTOFF,
    )


def test_archived_nvidia_filing_identifies_named_wafer_supplier():
    raw = gzip.decompress(NVDA_SOURCE.read_bytes())
    assert sha256(raw).hexdigest() == "bf8e287df4a1a2d6b37a73c5bcbde2a134e081eb2af3e75009cb98a479d1d85b"
    filing = split_filing_sections(raw.decode(), form="10-K")
    options = filing_fields("1045810", "0001045810-23-000017", "nvda-20230129.htm")
    # Test directory supplies a point-in-time identity; the filing establishes the relation.
    directory = [IssuerAlias("Taiwan Semiconductor Manufacturing Company Limited", "1046179", ALIAS_DATE)]
    extraction = extract_named_suppliers(
        filing, **options, filed_date=date(2023, 2, 24), accepted_at=None, directory=directory,
    )
    matches = [r for r in extraction.relationships if r.product == "semiconductor wafers"]
    assert len(matches) == 1
    relation = matches[0]
    assert (relation.supplier_cik, relation.customer_cik) == ("0001046179", "0001045810")
    assert relation.discloser_cik == relation.customer_cik
    evidence = relation.evidence
    assert evidence.content[evidence.start:evidence.end] == evidence.quote
    assert evidence.quote.startswith("We utilize suppliers, such as Taiwan Semiconductor")
    assert "supplier_identity_unresolved" in extraction.gaps  # second listed supplier
    assert relation.concentration is None


def sample_filing(phrase):
    return split_filing_sections(
        "Item 1. Business\n\n" + phrase + "\n\nItem 1A. Risk Factors\n\nRisk disclosure.",
        form="10-K", is_html=False,
    )


def extract_sample(phrase, aliases):
    return extract_named_suppliers(
        sample_filing(phrase), **filing_fields("2", "0000000002-23-000001", "annual.htm"),
        filed_date=date(2023, 1, 2), accepted_at=None, directory=aliases,
    )


@pytest.mark.parametrize("phrase,aliases", [
    ("We may use suppliers such as Alpha to produce our storage units.", [IssuerAlias("Alpha", "1", ALIAS_DATE)]),
    ("We use suppliers such as Alpha to produce our storage units.", [
        IssuerAlias("Alpha", "1", ALIAS_DATE), IssuerAlias("Alpha", "3", ALIAS_DATE),
    ]),
    ("We use suppliers such as Alpha to produce our storage units.", [
        IssuerAlias("Alpha", "1", datetime(2025, 1, 1, tzinfo=UTC)),
    ]),
    ("One customer accounted for 12% of our net sales.", [IssuerAlias("Alpha", "1", ALIAS_DATE)]),
])
def test_negative_or_ambiguous_clause_is_never_named(phrase, aliases):
    assert not extract_sample(phrase, aliases).relationships


def spending(accession, disclosed_at, amount):
    text = f"Capital expenditure guidance for storage units is USD {amount} million for calendar year 2023."
    evidence = Evidence(
        cik="2", accession=accession, filed_date=disclosed_at.date(), accepted_at=disclosed_at,
        source_url=filing_fields("2", accession, "guidance.htm")["source_url"],
        content=text, content_sha256=sha256(text.encode()).hexdigest(), start=0, end=len(text),
        quote=text, research_allowed=True, display_allowed=True, form="8-K",
    )
    return capex_from_annual_statement(
        evidence, fiscal_year=2023, period_start=date(2023, 1, 1),
        period_end=date(2023, 12, 31), reporting_currency="USD", as_of=CUTOFF,
    )


def test_offline_relationship_guidance_and_private_share_class_exposure():
    relation, = extract_sample("We use suppliers such as Alpha to produce our storage units.",
                               [IssuerAlias("Alpha", "1", ALIAS_DATE)]).relationships
    previous = spending("0000000002-23-000002", datetime(2023, 2, 1, tzinfo=UTC), "100")
    current = spending("0000000002-23-000003", datetime(2023, 4, 1, tzinfo=UTC), "120")
    evaluated = evaluate_readthrough(supplier_cik="1", customer_cik="2", product="storage units",
                                     relations=[relation], coverage=[], previous=previous, current=current,
                                     as_of=CUTOFF)
    assert not evaluated.gaps
    signal = evaluated.readthrough
    assert signal.change == Decimal("20")
    evaluation = portfolio_factor_from_readthrough(signal, version=1, recorded_at=CUTOFF, trusted_relation=relation)
    link = evaluation.observation
    assert link.evidence_refs == tuple(dict.fromkeys(e.evidence_id for e in (
        relation.evidence, previous.evidence, current.evidence, *signal.calendar_evidence)))
    snapshot = PortfolioSnapshot("owner", "real", 1, ALIAS_DATE, ALIAS_DATE, (
        Position("EXAMPLE:A", link.subject_id, "30"), Position("EXAMPLE:B", link.subject_id, "15"),
        Position("EXAMPLE:C", "0000000003", None),
    ))
    before = calculate_exposure("owner", "real", current.evidence.accepted_at, [snapshot], factor_links=[link],
                                trusted_evaluations=[evaluation])
    assert before.factor_pct == {}
    now = calculate_exposure("owner", "real", CUTOFF, [snapshot], factor_links=[link, link],
                             trusted_evaluations=[evaluation])
    assert now.factor_pct == {link.factor_id: Decimal("45")}
    assert now.unknown_pct == Decimal("45") and now.red_flag_pct == Decimal("0")
    assert all(row.factor_evidence[link.factor_id] == tuple(sorted(link.evidence_refs))
               for row in now.position_exposures[:2])


def test_annual_capex_extraction_rejects_range_currencies_and_unclosed_actual_period():
    from dataclasses import replace

    sample = spending("0000000002-23-000003", datetime(2023, 4, 1, tzinfo=UTC), "120")
    fields = dict(fiscal_year=2023, period_start=date(2023, 1, 1), period_end=date(2023, 12, 31),
                  reporting_currency="USD", as_of=CUTOFF)
    for text in (
        "Capital expenditures for storage units were USD 120 million in fiscal 2023.",
        "Capital expenditure guidance for storage units is not 120 million for fiscal 2023.",
        "Capital expenditure guidance for storage units is USD 120 to 140 million for fiscal 2023.",
        "Capital expenditure guidance for storage units is CAD 120 million for fiscal 2023.",
    ):
        item = replace(sample.evidence, content=text, quote=text, end=len(text),
                       content_sha256=sha256(text.encode()).hexdigest())
        assert capex_from_annual_statement(item, **fields) is None


def test_portfolio_readthrough_keeps_an_independent_calendar_as_a_required_source():
    from dataclasses import replace

    source, = extract_sample("We use suppliers such as Alpha to produce our storage units.",
                             [IssuerAlias("Alpha", "1", ALIAS_DATE)]).relationships

    def quote(evidence, text):
        return replace(evidence, content=text, quote=text, start=0, end=len(text),
                       content_sha256=sha256(text.encode()).hexdigest())

    previous = spending("0000000002-23-000002", datetime(2023, 2, 1, tzinfo=UTC), "100")
    current = spending("0000000002-23-000003", datetime(2023, 4, 1, tzinfo=UTC), "120")
    accession = "0000000002-22-000009"
    calendar_source = replace(source.evidence, accession=accession, filed_date=date(2022, 12, 1),
                              source_url=filing_fields("2", accession, "annual.htm")["source_url"])
    fiscal = quote(calendar_source, "Fiscal year 2023 runs from 2023-01-01 through 2023-12-31.")
    observations = [replace(o, evidence=quote(o.evidence, o.evidence.quote.replace("calendar year", "fiscal year")),
                            calendar_evidence=fiscal) for o in (previous, current)]
    result = evaluate_readthrough(supplier_cik="1", customer_cik="2", product=source.product,
                                  relations=[source], coverage=[], previous=observations[0], current=observations[1],
                                  as_of=CUTOFF)
    assert not result.gaps
    evaluation = portfolio_factor_from_readthrough(result.readthrough, version=1, recorded_at=CUTOFF, trusted_relation=source)
    link = evaluation.observation
    assert len(link.evidence_refs) == 4
    assert [s.ref_id for s in evaluation.sources].count(fiscal.evidence_id) == 1
    portfolio = PortfolioSnapshot("owner", "real", 1, ALIAS_DATE, ALIAS_DATE,
                                 (Position("EXAMPLE:A", link.subject_id, "30"),))
    restricted = replace(evaluation, sources=tuple(
        replace(s, display_allowed=False) if s.ref_id == fiscal.evidence_id else s for s in evaluation.sources
    ))
    after_denial = calculate_exposure("owner", "real", CUTOFF, [portfolio], factor_links=[link],
                                      trusted_evaluations=[restricted])
    assert after_denial.factor_pct == {} and after_denial.position_exposures[0].evidence_gaps == (link.event_id,)


def test_a_confirmed_readthrough_cannot_be_reassigned_to_an_unrelated_holding():
    from dataclasses import replace

    relation, = extract_sample("We use suppliers such as Alpha to produce our storage units.",
                               [IssuerAlias("Alpha", "1", ALIAS_DATE)]).relationships
    old = spending("0000000002-23-000002", datetime(2023, 2, 1, tzinfo=UTC), "100")
    new = spending("0000000002-23-000003", datetime(2023, 4, 1, tzinfo=UTC), "120")
    signal = evaluate_readthrough(supplier_cik="1", customer_cik="2", product=relation.product,
                                  relations=[relation], coverage=[], previous=old, current=new,
                                  as_of=CUTOFF).readthrough
    portfolio = PortfolioSnapshot("owner", "real", 1, ALIAS_DATE, ALIAS_DATE, (
        Position("EXAMPLE:Alpha", "0000000001", "15"), Position("EXAMPLE:Other", "0000000099", "40"),
    ))

    def exposure(sig):
        proof = portfolio_factor_from_readthrough(sig, version=1, recorded_at=CUTOFF, trusted_relation=relation)
        result = calculate_exposure("owner", "real", CUTOFF, [portfolio], factor_links=[proof.observation],
                                    trusted_evaluations=[proof])
        return result.factor_pct[proof.observation.factor_id]

    assert exposure(signal) == Decimal("15")
    with pytest.raises(ValueError, match="relation_identity_mismatch"):
        exposure(replace(signal, supplier_cik="0000000099"))
    tampered = replace(signal, supplier_cik="0000000099", signal_id="supply_recomputed",
                       original_relationship=replace(relation, supplier_cik="0000000099"))
    with pytest.raises(ValueError, match="relation_record_mismatch"):
        exposure(tampered)
    with pytest.raises(ValueError, match="trusted_relation_missing"):
        portfolio_factor_from_readthrough(signal, version=1, recorded_at=CUTOFF)



def test_each_name_in_joint_supplier_disclosure_has_its_own_target():
    from dataclasses import replace

    alpha, beta = extract_sample(
        "We use suppliers such as Alpha and Beta to produce our storage units.",
        [IssuerAlias("Alpha", "1", ALIAS_DATE), IssuerAlias("Beta", "99", ALIAS_DATE)],
    ).relationships
    old = spending("0000000002-23-000002", datetime(2023, 2, 1, tzinfo=UTC), "100")
    new = spending("0000000002-23-000003", datetime(2023, 4, 1, tzinfo=UTC), "120")
    signals = []
    for relation in (alpha, beta):
        result = evaluate_readthrough(supplier_cik=relation.supplier_cik, customer_cik="2",
                                      product=relation.product, relations=[alpha, beta], coverage=[],
                                      previous=old, current=new, as_of=CUTOFF)
        assert not result.gaps
        signals.append(result.readthrough)
        slot = relation.named_counterparty
        assert relation.evidence.content[slot.start:slot.end] == slot.name
        proof = portfolio_factor_from_readthrough(result.readthrough, version=1, recorded_at=CUTOFF,
                                                  trusted_relation=relation)
        assert proof.observation.subject_id == slot.cik
        assert f"supplier CIK={slot.cik} name_chars={slot.start}:{slot.end}" in proof.sources[0].location
    assert alpha.evidence == beta.evidence
    with pytest.raises(ValueError, match="relation_record_mismatch"):
        portfolio_factor_from_readthrough(replace(signals[0], supplier_cik=beta.supplier_cik, signal_id=signals[1].signal_id),
                                          version=1, recorded_at=CUTOFF, trusted_relation=beta)


def test_supplier_filed_relation_binds_discloser_and_named_customer():
    from dataclasses import replace
    from app.research_supply_chain import NamedCounterparty, Relationship

    text = "We supply Customer Co with storage units."
    customer_name = "Customer Co"
    name_start = text.index(customer_name)
    source = Evidence(
        cik="1", accession="0000000001-23-000001", filed_date=date(2023, 1, 2), accepted_at=None,
        source_url=filing_fields("1", "0000000001-23-000001", "annual.htm")["source_url"], content=text,
        content_sha256=sha256(text.encode()).hexdigest(), start=0, end=len(text), quote=text,
        research_allowed=True, display_allowed=True, form="10-K",
    )
    name = NamedCounterparty(customer_name, "2", name_start, name_start + len(customer_name), ALIAS_DATE, "customer")
    supplier_filing = Relationship("1", "2", "1", "storage units", "storage units", "active", source,
                                   identity_resolved=True, relation_verified=True, named_counterparty=name)
    old = spending("0000000002-23-000002", datetime(2023, 2, 1, tzinfo=UTC), "100")
    new = spending("0000000002-23-000003", datetime(2023, 4, 1, tzinfo=UTC), "120")
    result = evaluate_readthrough(supplier_cik="1", customer_cik="2", product="storage units",
                                  relations=[supplier_filing], coverage=[], previous=old, current=new, as_of=CUTOFF)
    assert not result.gaps
    proof = portfolio_factor_from_readthrough(result.readthrough, version=1, recorded_at=CUTOFF,
                                              trusted_relation=supplier_filing)
    assert proof.observation.subject_id == "0000000001"
    # This registered name comes from the supplier's 10-K and an independent
    # identity mapping. The same customer's third-person wording is supportable.
    def named_statement(obs, issuer_name):
        text = f"{issuer_name} expects storage units capital expenditure of USD {obs.amount} million for calendar year 2023."
        return replace(obs, evidence=replace(obs.evidence, content=text, quote=text, start=0, end=len(text),
                                             content_sha256=sha256(text.encode()).hexdigest()))
    for name_in_quote in ("Customer Co", "Rival Corp"):
        named = evaluate_readthrough(supplier_cik="1", customer_cik="2", product="storage units",
                                     relations=[supplier_filing], coverage=[], previous=named_statement(old, name_in_quote),
                                     current=named_statement(new, name_in_quote), as_of=CUTOFF)
        if name_in_quote == "Customer Co":
            evaluated = portfolio_factor_from_readthrough(named.readthrough, version=1, recorded_at=CUTOFF,
                                                          trusted_relation=supplier_filing)
            assert evaluated.observation.subject_id == "0000000001"
        else:
            assert named.gaps == ("capex_issuer_unverified",)
    with pytest.raises(ValueError, match="capex_customer_mismatch|relation_identity_mismatch"):
        portfolio_factor_from_readthrough(replace(result.readthrough, customer_cik="0000000009"),
                                          version=1, recorded_at=CUTOFF, trusted_relation=supplier_filing)
    for wrong in (replace(name, start=0), replace(name, known_at=datetime(2025, 1, 1, tzinfo=UTC))):
        bad_relation = replace(supplier_filing, named_counterparty=wrong)
        with pytest.raises(ValueError, match="relation_counterparty_unverified"):
            portfolio_factor_from_readthrough(replace(result.readthrough, original_relationship=bad_relation),
                                              version=1, recorded_at=CUTOFF, trusted_relation=bad_relation)


def test_hypothetical_wrapped_sentence_does_not_establish_a_supplier():
    r = extract_sample("In the following hypothetical production scenario,\nwe use suppliers such as Alpha to produce our storage units.",
                       [IssuerAlias("Alpha", "1", ALIAS_DATE)])
    assert not r.relationships


@pytest.mark.parametrize("defect", ["third_party", "single_accession_revision"])
def test_unattributed_or_conflicting_capex_cannot_reach_the_portfolio(defect):
    from dataclasses import replace

    rel, = extract_sample("We use suppliers such as Alpha to produce our storage units.",
                          [IssuerAlias("Alpha", "1", ALIAS_DATE)]).relationships
    acc1, acc2 = "0000000002-23-000002", "0000000002-23-000003"
    old = spending(acc1, datetime(2023, 2, 1, tzinfo=UTC), "100")
    new = spending(acc2, datetime(2023, 4, 1, tzinfo=UTC), "120")
    kw = dict(supplier_cik="1", customer_cik="2", product=rel.product, relations=[rel], coverage=[], as_of=CUTOFF)
    good = evaluate_readthrough(previous=old, current=new, **kw).readthrough
    if defect == "third_party":
        def rival(obs):
            text = f"Rival Corp expects storage units capital expenditure of USD {obs.amount} million for calendar year 2023."
            return replace(obs, evidence=replace(obs.evidence, content=text, quote=text, start=0, end=len(text),
                                                 content_sha256=sha256(text.encode()).hexdigest()))
        old, new = rival(old), rival(new)
    else:
        new = spending(acc1, datetime(2023, 4, 1, tzinfo=UTC), "120")
    assert evaluate_readthrough(previous=old, current=new, **kw).readthrough is None
    candidate = replace(good, previous_evidence=old.evidence, current_evidence=new.evidence)
    with pytest.raises(ValueError):
        portfolio_factor_from_readthrough(candidate, version=1, recorded_at=CUTOFF, trusted_relation=rel)


def test_same_document_same_acceptance_allows_two_actual_comparative_periods():
    from dataclasses import replace
    from app.research_supply_chain import readthrough_capex_gap

    rel, = extract_sample("We use suppliers such as Alpha to produce our storage units.",
                          [IssuerAlias("Alpha", "1", ALIAS_DATE)]).relationships
    submission = spending("0000000002-23-000002", datetime(2023, 2, 1, tzinfo=UTC), "100").evidence
    quotes = [f"Capital expenditures for storage units totaled USD {amount} million for calendar year {year}."
              for year, amount in [(2021, 100), (2022, 120)]]
    body = "\n".join(quotes)
    facts = []
    for year, quote in zip((2021, 2022), quotes):
        start = body.index(quote)
        evidence = replace(submission, content=body, quote=quote, start=start, end=start + len(quote),
                           content_sha256=sha256(body.encode()).hexdigest(), form="10-K")
        facts.append(capex_from_annual_statement(evidence, fiscal_year=year, period_start=date(year, 1, 1),
                                                 period_end=date(year, 12, 31), reporting_currency="USD", as_of=CUTOFF))
    options = dict(supplier_cik="1", customer_cik="2", product=rel.product, relations=[rel], coverage=[], as_of=CUTOFF)
    good = evaluate_readthrough(previous=facts[0], current=facts[1], **options).readthrough
    assert good and good.change == 20
    assert readthrough_capex_gap(good, CUTOFF) is None
    assert portfolio_factor_from_readthrough(good, version=1, recorded_at=CUTOFF, trusted_relation=rel)
    # Two independently valid hashes at one immutable document URL are a conflict.
    wrong = body + "\nUnrelated appendix."
    conflicting = replace(facts[1].evidence, content=wrong, content_sha256=sha256(wrong.encode()).hexdigest())
    assert evaluate_readthrough(previous=facts[0], current=replace(facts[1], evidence=conflicting),
                                **options).gaps == ("capex_filing_version_conflict",)
    assert readthrough_capex_gap(replace(good, current_evidence=conflicting), CUTOFF) == "capex_filing_version_conflict"
