"""Archived 10-K identity paragraphs and 8-K table slices, no network or provider."""

import hashlib
import json
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from app.fin_data.adapters.sec_reit_disclosure import classify_reit, extract_reit_disclosures
from app.research_reit import analyze_reit_documents


FIXTURES = Path(__file__).parent / "fixtures" / "v4b_reit" / "replay"
MANIFEST = json.loads((FIXTURES / "manifest.json").read_text())
FILINGS = {s["fixture"].removesuffix(".html"): s for s in MANIFEST["samples"]}


def load_filing(key):
    meta = FILINGS[key]
    content = (FIXTURES / meta["fixture"]).read_bytes()
    assert hashlib.sha256(content).hexdigest() == meta["slice_sha256"]
    result = {
        "cik": str(meta["cik"]), "issuer": meta.get("issuer"), "form": meta["form"],
        "accession": meta["accessionNumber"], "published_at": meta["acceptanceDateTime"],
        "source_ref": meta["source_url"], "sha256": meta["sha256"], "html": content.decode(),
        "slice_sha256": meta["slice_sha256"],
    }
    if meta["form"] == "8-K":
        annual = FILINGS[meta["ticker"]]
        result.update(currency="USD", table_index_offset=meta["table_index_zero_based"],
                      currency_published_at=annual["acceptanceDateTime"],
                      currency_source_ref=annual["source_url"])
    return result


@pytest.mark.parametrize("symbol", [k for k, s in FILINGS.items() if s["form"] == "10-K"])
def test_frozen_issuer_identity_evidence(symbol):
    meta = FILINGS[symbol]
    doc = load_filing(symbol)
    before = (datetime.fromisoformat(doc["published_at"]) - timedelta(seconds=1)).isoformat()
    early = classify_reit(sic=meta["sic"], documents=[doc], issuer_cik=doc["cik"], as_of=before)
    assert early["eligible"] is False
    actual = classify_reit(sic=meta["sic"], documents=[doc], issuer_cik=doc["cik"], as_of=doc["published_at"])
    assert actual["eligible"] is meta["expected_eligible"], actual


@pytest.mark.parametrize("symbol", ["O", "EQIX"])
def test_annual_and_quarter_eps_with_distinct_source_times(symbol):
    meta = FILINGS[symbol]
    exhibit = load_filing(f"{symbol}-EX-99.1")
    doc = load_filing(symbol)
    cik = doc["cik"]
    docs = [doc, exhibit]
    before = (datetime.fromisoformat(exhibit["published_at"]) - timedelta(seconds=1)).isoformat()
    assert extract_reit_disclosures(documents=docs, issuer_cik=cik, as_of=before) == []
    # On these excerpts the issuer's explicit reporting currency was only established later.
    before_currency = extract_reit_disclosures(documents=docs, issuer_cik=cik, as_of=exhibit["published_at"])
    assert not any(r["unit"] == "USD_per_share" for r in before_currency)
    rows = extract_reit_disclosures(documents=docs, issuer_cik=cik, as_of=doc["published_at"])
    annual = [r for r in rows if r["period_start"] == "2025-01-01" and r["period_end"] == "2025-12-31"]
    expected = MANIFEST["expected_fy_2025"][symbol]
    for key, value in expected.items():
        metric = key.removesuffix("_basic").removesuffix("_diluted")
        assert any(r["metric_id"] == metric and Decimal(str(r["value"])) == Decimal(value)
                   and r["unit"] == "USD_per_share" and r["accession"] == exhibit["accession"]
                   and r["source_ref"].startswith(exhibit["source_ref"])
                   for r in annual), (symbol, metric, annual)
    assert all(abs(Decimal(r["value"])) < 100 for r in rows if r["unit"] == "USD_per_share")
    keys = [(r["raw_label"], r["period_start"], r["period_end"], r["value"]) for r in rows]
    assert len(keys) == len(set(keys)), "spanned numeric cells must produce one fact"
    assert any(r["period_start"] == "2025-10-01" and r["period_end"] == "2025-12-31" for r in rows)
    # The sampled identity evidence appeared after this 8-K, on the same UTC day.
    assert not classify_reit(sic=meta["sic"], documents=docs, issuer_cik=cik, as_of=exhibit["published_at"])["eligible"]
    assert classify_reit(sic=meta["sic"], documents=docs, issuer_cik=cik, as_of=doc["published_at"])["eligible"]


@pytest.mark.parametrize("symbol", ["O", "EQIX"])
def test_dossier_with_real_reported_facts_and_no_market_quote(symbol):
    filing = load_filing(symbol)
    exhibit = load_filing(f"{symbol}-EX-99.1")
    report = analyze_reit_documents(
        cik=filing["cik"], sic=FILINGS[symbol]["sic"], as_of=filing["published_at"],
        documents=[exhibit, filing, load_filing("NLY")],
    )
    assert report["active_sector_plugin"] == "us_reit_v4b" and report["method_pack_id"] == "kpi_us_reits"
    actual = {Decimal(item["value"]) for item in report["diagnostics"]["reported"]
              if item["unit"] == "USD_per_share" and item["inputs"][0]["period_start"] == "2025-01-01"}
    assert {Decimal(v) for v in MANIFEST["expected_fy_2025"][symbol].values()} <= actual
    assert all(item["value"] is None and item["reason"] for item in report["valuation"]["multiples"].values())
    assert all(r["accession"] == exhibit["accession"] for r in report["observations"])


def test_same_sic_ordered_calls_keep_issuer_identity_separate():
    pos, neg = load_filing("PLD"), load_filing("NLY")
    for doc, eligible in [(pos, True), (neg, False), (pos, True)]:
        result = analyze_reit_documents(cik=doc["cik"], sic="6798", as_of="2026-03-10",
                                        documents=[pos, neg])
        assert result["qualification"]["eligible"] is eligible
        if not eligible:
            assert result["active_sector_plugin"] is None and result["observations"] == []


def test_realty_income_reconciliation_components_are_not_reported_ffo():
    import gzip
    exhibit = load_filing('O-EX-99.1')
    annual = load_filing('O')
    # Exact original SEC bytes [255337, 369388), tables 10 and 11 with their units.
    assert exhibit['sha256'] == 'f520541f50677887b6da1eab71b6ceba6d067458f6c385b92a63838841a61894'
    data = gzip.decompress((FIXTURES / 'O-ffo-reconciliation.html.gz').read_bytes())
    assert hashlib.sha256(data).hexdigest() == '85bbc2a2ee1e1588586a67feccf700ad1a6647d37ed76c6227529627058c0fee'
    exhibit.update(html=data.decode(), table_index_offset=9, slice_sha256=hashlib.sha256(data).hexdigest())
    rows = extract_reit_disclosures([annual, exhibit], annual['published_at'], exhibit['cik'])
    funds = [r for r in rows if r['metric_id'] in ('ffo', 'affo') and r['period_start'] == '2025-01-01']
    labels = {r['raw_label'] for r in funds}
    assert labels.isdisjoint({
        'FFO adjustments allocable to noncontrolling interests', 'Cumulative adjustments to calculate Normalized FFO (1)',
        'FFO after distributions', 'Normalized FFO after distributions', 'AFFO allocable to dilutive noncontrolling interests',
    })
    totals = {(r['raw_label'], r['value'], r['basis'], r['source_ref'].split('#')[1]) for r in funds}
    assert ('FFO available to common stockholders', '3860323000', 'ffo', 'table=10&row=12&column=20') in totals
    assert ('Normalized FFO available to common stockholders', '3884537000', 'normalized_ffo', 'table=10&row=18&column=20') in totals
    assert ('AFFO available to common stockholders', '3885898000', 'affo', 'table=11&row=26&column=20') in totals


@pytest.mark.parametrize('support_change', [{'mode': 'simulated'}, {'is_simulated': True}, {'cik': '1'}])
def test_referenced_currency_source_must_match_real_issuer_evidence(support_change):
    annual, exhibit = load_filing('O'), load_filing('O-EX-99.1')
    rows = extract_reit_disclosures([exhibit, {**annual, **support_change}], annual['published_at'], exhibit['cik'])
    assert not any(r['unit'].startswith('USD') for r in rows)


def test_understated_currency_time_cannot_precede_the_referenced_annual_filing():
    annual, exhibit = load_filing('O'), load_filing('O-EX-99.1')
    exhibit['currency_published_at'] = exhibit['published_at']
    docs = [exhibit, annual]
    before = extract_reit_disclosures(docs, exhibit['published_at'], exhibit['cik'])
    assert not any(r['unit'].startswith('USD') for r in before)
    after = extract_reit_disclosures(docs, annual['published_at'], exhibit['cik'])
    ffo = next(r for r in after if r['metric_id'] == 'ffo_per_share' and r['value'] == '4.25')
    assert ffo['published_at'] == ffo['currency_published_at'] == annual['published_at']


def test_dated_external_currency_needs_a_reference_and_cannot_override_conflicting_source_versions():
    annual, exhibit = load_filing('O'), load_filing('O-EX-99.1')
    cutoff, cik = annual['published_at'], exhibit['cik']
    missing_ref = {**exhibit, 'currency_source_ref': ''}
    wrong_hash = {**annual, 'sha256': '0' * 64}
    for docs in ([missing_ref], [exhibit, annual, {**annual, 'mode': 'simulated'}],
                 [wrong_hash, exhibit, annual], [annual, exhibit, wrong_hash]):
        rows = extract_reit_disclosures(docs, cutoff, cik)
        assert not any(r['unit'].startswith('USD') for r in rows)
    # Outside this batch the adapter can still take an explicitly dated, pre-verified currency note.
    approved = extract_reit_disclosures([exhibit], cutoff, cik)
    assert any(r['metric_id'] == 'ffo_per_share' and r['value'] == '4.25' for r in approved)


def test_realty_income_hedging_adjustment_is_not_reported_net_income():
    import gzip

    annual = load_filing('O')
    assert annual['sha256'] == '27baee2f776eb892a09f1546a1e4a0f93569866b29e0482d948e9c5ea946a148'
    documents = [annual]
    for filename, table, expected_hash in (
        # Exact SEC bytes [1514584, 1594442) and [2733324, 2766233), including the units.
        ('O-income-statement.html.gz', 36, 'd56f9fc8af63a285bbc537611444f6a526f92ef09ffa8d593a9baee4479da66d'),
        ('O-derivatives-income-adjustment.html.gz', 71, '5540d400ff844afaa4a2307966578dc6fd553aab6319bb5a4b6a15756e1fa20d'),
    ):
        excerpt = gzip.decompress((FIXTURES / filename).read_bytes())
        assert hashlib.sha256(excerpt).hexdigest() == expected_hash
        documents.append({**annual, 'html': excerpt.decode(), 'currency': 'USD',
                          'table_index_offset': table - 1, 'slice_sha256': expected_hash})

    report = analyze_reit_documents(cik=annual['cik'], sic='6798', as_of=annual['published_at'],
                                    documents=documents)
    net_income = [fact['inputs'][0] for fact in report['diagnostics']['reported']
                  if fact['inputs'][0]['metric_id'] == 'net_income']
    amounts = {(r['period_end'], r['value'], r['source_ref'].partition('#')[2]) for r in net_income}
    assert ('2025-12-31', '1069783000', 'table=36&row=22&column=19') in amounts
    assert ('2024-12-31', '867341000', 'table=36&row=22&column=25') in amounts
    # Table 71 includes -724 and 40,453 thousand of derivative adjustments.
    assert all(r['raw_label'] != 'Net (decrease) increase to net income' for r in net_income), amounts
