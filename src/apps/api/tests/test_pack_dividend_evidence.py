"""Temporary synthetic captures only. The command must not contact providers."""
from datetime import date, datetime
from hashlib import sha256
import json
from pathlib import Path
import socket
import stat
from types import SimpleNamespace

import pytest

from app.research_declaration_evidence import supplement_declared_dividends
from scripts.pack_dividend_evidence import main


def capture(root, index, text, when, kind="issuer_release", **fields):
    path = root / f"raw-{index}.html"
    path.write_bytes(text.encode("utf-8"))
    origin = {"url": f"https://press.example.org/news/{index}"}
    if kind.startswith("sec_"):
        origin = {"url": f"https://www.sec.gov/Archives/edgar/data/123/00000001232500000{index}/item.htm",
                  "accession": f"0000000123-25-00000{index}", "form": "8-K" if kind == "sec_exhibit" else "10-Q"}
    return {"kind": kind, "text_path": path.name, "published_at": when,
            "sha256": sha256(path.read_bytes()).hexdigest(), **origin, **fields}


@pytest.fixture
def inputs(tmp_path, monkeypatch):
    def offline(*args, **kwargs):
        raise AssertionError("Unexpected network access")
    monkeypatch.setattr(socket, "getaddrinfo", offline)
    monkeypatch.setattr(socket.socket, "connect", offline)
    docs = [
        capture(tmp_path, 1, "<p>Example declared a regular quarterly dividend of $0.10 per common share.</p>\r\n",
                "2025-01-20"),
        capture(tmp_path, 2, "<p>On April 22, 2025, the board declared a quarterly cash dividend of $0.11 per share.</p>",
                "2025-05-02T13:15:00-04:00", kind="sec_filing"),
        capture(tmp_path, 3, "On July 25, 2025, the board declared a quarterly cash dividend of $0.12 per share.",
                "2025-07-29", kind="sec_exhibit"),
        capture(tmp_path, 4, "The board declared a quarterly dividend of $0.13 per share of common stock.",
                "2025-10-28"),
    ]
    return {"issuers": [{"cik": "123", "symbol": "EXAMPLE", "account_id": "private-account",
                         "allowed_hosts": ["press.example.org"], "documents": docs, "split_basis": "unadjusted",
                         "permissions": {"use": True, "store": True, "display": True, "export": False}}]}


def prepare(tmp_path, inputs):
    src = tmp_path / "manifest.json"
    out = tmp_path / "bundle.json"
    src.write_text(json.dumps(inputs))
    return src, out


def test_pack_verified_capture_for_offline_product(tmp_path, inputs, capsys, monkeypatch):
    src, out = prepare(tmp_path, inputs)
    assert main([str(src), "--check-only"]) == 0 and not out.exists()
    assert main([str(src), str(out)]) == 0
    assert stat.S_IMODE(out.stat().st_mode) == 0o600
    text = out.read_text()
    assert "text_path" not in text and str(tmp_path) not in text
    first = json.loads(text)["issuers"][0]["documents"][0]
    assert sha256(first["text"].encode()).hexdigest() == first["sha256"]
    assert "private-account" not in capsys.readouterr().out
    monkeypatch.setenv("FORESIGHTNINE_DIVIDEND_EVIDENCE_FILE", str(out))
    rows = [{"start": f"2025-{q*3+1:02}-01", "end": f"2025-{q*3+3:02}-{end}",
             "form": "10-Q", "accn": f"quarter{q}", "filed": "2026-01-04"}
            for q, end in enumerate([31, 30, 30, 31])]
    snap = SimpleNamespace(cik="0000000123", symbol="EXAMPLE", facts_by_line={"revenue": {"T": {"USD": rows}}})
    values = {"dps": None, "metric_provenance": {}, "accessions": []}
    args = (values, snap, date(2025, 12, 31), datetime.fromisoformat("2026-02-01T12:00:00+00:00"))
    assert supplement_declared_dividends(*args, account_id="another-user") == values
    result = supplement_declared_dividends(*args, account_id="private-account")
    assert result["dps"] == "0.46" and not result["declaration_exportable"]
    assert len(result["declaration_source_ids"]) == 4


def test_public_manifest_and_explicit_revision(tmp_path, inputs):
    issuer = inputs["issuers"][0]
    del issuer["account_id"]
    issuer["shared_public"] = True
    correction = capture(tmp_path, 5, "On October 28, 2025, the board declared a quarterly dividend of $0.15 per share.",
                         "2025-11-02", supersedes_sha256=issuer["documents"][-1]["sha256"])
    issuer["documents"].insert(0, correction)
    src, out = prepare(tmp_path, inputs)
    assert main([str(src), str(out)]) == 0
    assert len(json.loads(out.read_bytes())["issuers"][0]["documents"]) == 5
    old = out.read_bytes()
    assert main([str(src), str(out)]) == 1 and out.read_bytes() == old


@pytest.mark.parametrize("error", [
    "untrusted", "wrong_form", "wrong_cik", "traversal", "symlink", "permission", "scope",
    "ambiguous", "conflicting_scope", "digest", "secret", "unsupported", "date", "unknown_revision",
    "malformed", "no_storage", "unbound_grant", "not_a_declaration", "output_in_repo",
])
def test_rejects_unapproved_or_invalid_material(tmp_path, inputs, error, capsys):
    issuer = inputs["issuers"][0]
    doc = issuer["documents"][0]
    if error == "untrusted":
        doc["url"] = "https://press.example.org.bad.invalid/1"
    elif error == "wrong_form":
        issuer["documents"][1]["form"] = "N/A"
    elif error == "wrong_cik":
        issuer["documents"][2]["url"] = issuer["documents"][2]["url"].replace("/123/", "/321/")
    elif error == "traversal":
        doc["text_path"] = "../top-secret"
    elif error == "symlink":
        link = tmp_path / "symlink.html"
        link.symlink_to(Path(__file__).resolve())
        doc["text_path"] = link.name
    elif error == "permission":
        doc["permissions"] = {**issuer["permissions"], "export": True}
    elif error == "scope":
        del issuer["account_id"]
    elif error == "ambiguous":
        inputs["issuers"].append(issuer)
    elif error == "conflicting_scope":
        issuer["shared_public"] = True
    elif error == "digest":
        doc["sha256"] = "0" * 64
    elif error == "secret":
        doc["url"] += "?token=top-secret"
    elif error == "unsupported":
        doc["kind"] = "search_result"
    elif error == "date":
        doc["published_at"] = "2025-01-20T17:00:00"
    elif error == "unknown_revision":
        doc["supersedes_sha256"] = "1" * 64
    elif error == "malformed":
        doc["sha256"] = True
    elif error == "no_storage":
        issuer["permissions"]["store"] = False
    elif error == "unbound_grant":
        issuer["permissions"] = {"use": True}
    elif error == "not_a_declaration":
        issuer["documents"][0] = capture(tmp_path, 1, "A dividend has been paid.", "2025-01-20")
    src, out = prepare(tmp_path, inputs)
    if error == "output_in_repo":
        out = Path(__file__).resolve()
    initial = out.read_bytes() if out.exists() else None
    assert main([str(src), str(out)]) == 1
    assert (out.read_bytes() if out.exists() else None) == initial
    output = capsys.readouterr()
    assert not output.out and "rejected" in output.err
    assert all(item not in output.err for item in ("top-secret", "private-account", "example.org", str(tmp_path)))
