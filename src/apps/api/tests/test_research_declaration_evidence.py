from datetime import date, datetime
from hashlib import sha256
import json
from types import SimpleNamespace

import pytest

from app.research_declaration_evidence import supplement_declared_dividends
from app.research_dividends import trailing_declared_dps

FIELD = "dividends_per_share_annual_usd"
END = date(2025, 9, 26)
CUTOFF = datetime.fromisoformat("2025-10-24T16:30:00-04:00")
PERIODS = [
    ("2024-06-29", "2024-09-27"), ("2024-09-28", "2024-12-31"),
    ("2025-01-01", "2025-03-28"), ("2025-03-29", "2025-06-27"), ("2025-06-28", "2025-09-26"),
]


def fact(start, stop, form="10-Q", value="1"):
    return {"start": start, "end": stop, "filed": stop, "form": form, "accn": "sec-" + stop, "val": value}


def snapshot(declared=()):
    # A fiscal year ending on Dec 31 with no direct Q4 datapoint.
    rows = [fact(s, e) for i, (s, e) in enumerate(PERIODS) if i != 1]
    rows += [fact("2024-01-01", "2024-09-27"), fact("2024-01-01", "2024-12-31", "10-K")]
    return SimpleNamespace(cik="0000000007", symbol="ACME", facts_by_line={
        "eps_diluted": {"EarningsPerShareDiluted": {"USD/shares": rows}},
        "common_dividends_per_share_declared": {
            "CommonStockDividendsPerShareDeclared": {"USD/shares": list(declared)}}})


def release(day, text, **kw):
    return {"kind": "issuer_release", "url": "https://ir.example.org/releases/" + day,
            "published_at": day, "text": text, "sha256": sha256(text.encode()).hexdigest(), **kw}


def direct(day, amount="0.51", **kw):
    return release(day, f"Release {day}. Board declared a quarterly cash dividend of ${amount} per share.", **kw)


def documents():
    return [
        direct("2024-07-09", "0.485"),
        release("2024-10-10", """<head><title>New officer</title></head>
            <script>We declared a quarterly cash dividend of $5 per share.</script>
            <p>The board declared a regular quarterly <strong>dividend</strong> of
            48.5&nbsp;cents per common share, payable Dec. 16 to shareholders
            of record as of Nov. 29.</p>"""),
        release("2025-02-21", """Directors today approved a fifth annual dividend increase,
            raising the quarterly dividend approximately 5% from 48.5 cents to 51 cents per common share.
            The new annual rate is $2.04. The dividend is payable April 1 to holders of record on March 15."""),
        direct("2025-05-01"),
        release("2025-07-17", """We declared a quarterly cash dividend of $0.51 per share of common stock
            payable on October 1, 2025 to shareholders of record at the close of business on September 2, 2025."""),
        direct("2025-10-17", "0.61"),
    ]


def package(docs, **opts):
    return {"issuers": [{
        "symbol": "ACME", "cik": "7", "allowed_hosts": ["ir.example.org"], "split_basis": "unadjusted",
        "permissions": {"use": True, "store": True, "display": True, "export": False},
        "documents": docs, **opts,
    }]}


def resolve(pkg, *, snap=None, cutoff=CUTOFF, end=END, account="local"):
    snap = snap or snapshot()
    amount, accessions, _ = trailing_declared_dps(snap, end, cutoff.date())
    values = {"dps": str(amount) if amount is not None else None, "accessions": accessions,
              "metric_provenance": {FIELD: {"source": "sec_companyfacts"}} if amount is not None else {}}
    return supplement_declared_dividends(values, snap, end, cutoff, evidence=pkg, account_id=account)


def events(values):
    return json.loads(values["metric_provenance"][FIELD]["events_json"])


@pytest.mark.parametrize(("end", "expected", "precise"), [(date(2025, 6, 27), "1.99", "1.990"), (END, "2.02", "2.015")])
def test_real_fiscal_boundaries_and_common_announcement_styles(end, expected, precise):
    out = resolve(package(documents()), end=end)
    assert out["dps"] == expected
    assert out["metric_provenance"][FIELD]["unrounded_usd"] == precise
    rows = events(out)
    assert len([r for r in rows if r["status"] == "included"]) == 4
    assert rows[-1]["status"] == "post_period"
    october = next(r for r in rows if r["declared_on"] == "2024-10-10")
    assert october["record_on"] == "2024-11-29" and october["payable_on"] == "2024-12-16"
    assert october["ex_dividend_on"] is None and october["amount"] == "0.485"
    assert october["source_id"] in out["declaration_source_ids"] and october["location"]
    assert out["declaration_exportable"] is False
    assert out["declaration_gaps"] == []


@pytest.mark.parametrize("kind", ["sec_filing", "sec_exhibit"])
def test_sec_original_has_own_declaration_date_and_not_filing_date(kind):
    docs = documents()
    docs[4] = release("2025-10-23", "On July 17, 2025, the board declared a quarterly cash dividend of $0.51 per share.",
                      kind=kind, accession="0000000007-25-000042",
                      url="https://www.sec.gov/Archives/edgar/data/7/000000000725000042/release.htm")
    out = resolve(package(docs))
    assert out["dps"] == "2.02"
    row = next(r for r in events(out) if r["kind"] == kind)
    assert row["declared_on"] == "2025-07-17" and row["published_at"] == "2025-10-23"
    docs[4]["url"] = docs[4]["url"].replace("data/7/", "data/8/")
    assert resolve(package(docs))["dps"] is None


def test_publication_cutoff_and_restatement_are_point_in_time():
    original = documents()
    correction = release("2025-10-24T16:31:00-04:00",
                         "On July 17, 2025, the board declared a quarterly cash dividend of $0.61 per share.",
                         supersedes_sha256=original[4]["sha256"])
    pkg = package(original + [correction])
    before = resolve(pkg)
    assert before["dps"] == "2.02" and correction["sha256"] not in str(before)
    after = resolve(pkg, cutoff=CUTOFF.replace(minute=32))
    assert after["dps"] == "2.12"
    assert any(e["status"] == "superseded" for e in events(after))
    correction["published_at"] = "2025-10-24"
    assert resolve(pkg)["dps"] == "2.02"


@pytest.mark.parametrize("defect", ["wrong_origin", "hash", "permission", "wrong_account", "identity", "basis",
                                     "wrong_currency", "no_grant", "missing_period", "future_filed"])
def test_unauthorized_unsupported_and_incomplete_inputs_fail_closed(defect):
    docs = documents()
    pkg = package(docs)
    issuer = pkg["issuers"][0]
    if defect == "wrong_origin":
        docs[1]["url"] = "https://ir.example.org.bad.invalid/a"
    elif defect == "hash":
        docs[1]["text"] += "revised"
    elif defect == "permission":
        issuer["permissions"]["display"] = False
    elif defect == "wrong_account":
        issuer["account_id"] = "other"
    elif defect == "identity":
        issuer["symbol"] = "OTHER"
    elif defect == "basis":
        docs[2]["split_basis"] = "adjusted"
    elif defect == "wrong_currency":
        docs[2]["currency"] = "CAD"
    elif defect == "no_grant":
        issuer.pop("permissions")
    elif defect == "missing_period":
        docs.pop(2)
    elif defect == "future_filed":
        docs[2]["published_at"] = "2025-11-30"
    result = resolve(pkg)
    assert result["dps"] is None and FIELD not in result["metric_provenance"]


@pytest.mark.parametrize("text", [
    "We paid a quarterly dividend of $0.51 per common share.",
    "We have not declared a quarterly dividend of $0.51 per share.",
    "The board declared a quarterly dividend of $0.51 per share of preferred stock.",
    "The board declared a special dividend of $0.51 per share.",
    "The board declared a quarterly dividend of CAD $0.51 per common share.",
    "A regular dividend of $0.51 per common share was paid in July.",
])
def test_paid_special_or_unverified_amount_not_substituted(text):
    docs = documents()
    docs[3] = release("2025-05-01", text)
    assert resolve(package(docs))["dps"] is None


def test_deduplicates_regular_and_tracks_special_separately():
    docs = documents()
    docs.append(direct("2025-07-17"))
    docs.append(release("2025-07-22", "Board declared a special dividend of $1.10 per common share."))
    out = resolve(package(docs))
    assert out["dps"] == "2.02"
    assert {"special", "duplicate"} <= {e["status"] for e in events(out)}
    docs.append(direct("2025-07-17", "0.53"))
    failure = resolve(package(docs))
    assert failure["dps"] is None and "contradictory" in str(failure["declaration_gaps"])


def test_mixed_quarters_do_not_double_count_or_mask_conflicts():
    docs = documents()
    row = fact(*PERIODS[3], value="0.51")
    out = resolve(package(docs), snap=snapshot([row]))
    assert out["dps"] == "2.02" and any(e["status"] == "corroborated" for e in events(out))
    docs.pop(3)
    out = resolve(package(docs), snap=snapshot([row]))
    assert out["dps"] == "2.02" and row["accn"] in out["accessions"]
    conflict = resolve(package(documents()), snap=snapshot([{**row, "val": "0.52"}]))
    assert conflict["dps"] is None and "inconsistent_sources" in str(conflict["declaration_gaps"])


def test_server_config_is_explicit_and_does_not_cross_account(tmp_path, monkeypatch):
    monkeypatch.delenv("FORESIGHTNINE_DIVIDEND_EVIDENCE_FILE", raising=False)
    assert resolve(None)["dps"] is None
    path = tmp_path / "evidence.json"
    path.write_text(json.dumps(package(documents(), account_id="local")))
    monkeypatch.setenv("FORESIGHTNINE_DIVIDEND_EVIDENCE_FILE", str(path))
    assert resolve(None)["dps"] == "2.02"
    other = resolve(None, account="other")
    assert other["dps"] is None and "ir.example.org" not in str(other)


@pytest.mark.parametrize("body", [
    "<title>On July 17, 2025</title><p>The board declared a quarterly cash dividend of $0.51 per share.</p>",
    "<h1>On July 17, 2025</h1><p>The board declared a quarterly cash dividend of $0.51 per share.</p>",
    "Report filed on July 17, 2025. The board declared a quarterly cash dividend of $0.51 per share.",
    "Report filed on July 17, 2025, the board declared a quarterly cash dividend of $0.51 per share.",
    "The board declared a quarterly cash dividend of $0.51 per share payable on July 17, 2025.",
])
def test_no_sec_date_inference_from_filing_header_or_payment(body):
    docs = documents()
    docs[4] = release("2025-07-17", body, kind="sec_filing", accession="0000000007-25-000042",
                      url="https://www.sec.gov/Archives/edgar/data/7/000000000725000042/report.htm")
    assert resolve(package(docs))["dps"] is None


@pytest.mark.parametrize("denied", ["use", "store", "display"])
def test_document_permission_is_intersection_with_issuer_grant(denied):
    docs = documents()
    package_data = package(docs)
    issuer = package_data["issuers"][0]
    allowed = {"use": True, "store": True, "display": True, "export": True}
    issuer["permissions"] = allowed
    docs[4]["permissions"] = {**allowed, denied: False}
    out = resolve(package_data)
    assert out["dps"] is None and "declaration_source_blocked" in out["declaration_gaps"]
    assert docs[4]["sha256"] not in str(out) and docs[4]["url"] not in str(out)
    docs[4]["permissions"] = {**allowed, "export": False}
    assert resolve(package_data)["declaration_exportable"] is False
    docs[4]["permissions"] = allowed
    issuer["permissions"] = {**allowed, denied: False}
    assert resolve(package_data)["dps"] is None


def test_without_supplement_identifies_uncovered_fiscal_quarters_and_calendar(monkeypatch):
    monkeypatch.delenv("FORESIGHTNINE_DIVIDEND_EVIDENCE_FILE", raising=False)
    snap = snapshot([fact(*PERIODS[2]), fact(*PERIODS[4])])
    missing = resolve(None, snap=snap)
    assert missing["dps"] is None
    assert missing["declaration_gaps"] == ["declaration_missing:2024-12-31", "declaration_missing:2025-06-27"]
    del snap.facts_by_line["eps_diluted"]
    assert resolve(None, snap=snap)["declaration_gaps"] == ["declaration_fiscal_calendar_unverified"]
