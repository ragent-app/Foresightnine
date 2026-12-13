"""Read-only audit of the frozen AAPL declaration holdout. No model, network or live state.

From src/apps/api use
    .venv/bin/python -B -m scripts.audit_declaration_holdout PRIVATE_CAPTURE_DIR
Writes a new holdout.json in the same private directory. The control parser and
the reviewed annotations below belong strictly to this audit, never production.
"""
from __future__ import annotations

from datetime import datetime
from hashlib import sha256
import html
import json
from pathlib import Path
import re
import sys

from app import research_declaration_evidence as product


_CIK = "0000320193"
_CAPTURE = "6d1046710d8e3136bc24b7f297709dac0e459c173ae044d8907d1f4b9ba8f11f"
_SUBMISSIONS = "303b9b9a5b32474c109f1760e5035185f7aee83f526b597d6ef276b89eed535a"
# Independent document review: no explicit board decision date in any of these
# four exhibits. Announcement and acceptance dates cannot fill this field.
_REVIEW = {
    "0000320193-24-000120": ("e8e03bb9021c0a61ea4de5f4e4f5ea3df9eb5efd680600e303b32da304f1cf8e",
                             "0.25", "2024-11-11", "2024-11-14"),
    "0000320193-25-000007": ("ee48f73a254064ce215d469e80c4cf1a728517984f8bc1e0bbc594594f6fd969",
                             "0.25", "2025-02-10", "2025-02-13"),
    "0000320193-25-000055": ("9d1648a65d28d171d3f2941c8fa4d34eec72858f4cfee447504b3e31d97df1f5",
                             "0.26", "2025-05-12", "2025-05-15"),
    "0000320193-25-000071": ("8d6457c300fb0f8c861cc987e9337078a261b3e86efa2b20d81a873f3f6eb656",
                             "0.26", "2025-08-11", "2025-08-14"),
}
_DATE = r"([A-Z][a-z]+ \d{1,2}, \d{4})"
_PARAGRAPH = re.compile(
    r"board of directors has declared a cash dividend of \$(\d+\.\d+) per share of the Company['’]s common stock"
    r"(?:, an increase of \d+ percent)?\. The dividend is payable on " + _DATE
    + r",? to shareholders of record as of the close of business on " + _DATE, re.I)


def checked_bytes(path: Path, digest: str) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise ValueError("Expected a regular capture file")
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != digest:
        raise ValueError("Unexpected capture digest")
    return raw


def control(body: str, expected: tuple[str, str, str]) -> dict:
    flat = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", body)).split())
    matches = list(_PARAGRAPH.finditer(flat))
    if len(matches) != 1 or "EX-99.1" not in flat[:110]:
        raise ValueError("Unexpected exhibit structure")
    match = matches[0]
    amount, payment, record = match.groups()
    record_day, payment_day = (datetime.strptime(s, "%B %d, %Y").date().isoformat() for s in (record, payment))
    if (amount, record_day, payment_day) != expected:
        raise ValueError("Independent field cross-check failed")
    return {
        "location": f"flattened_html_text:{match.start()}-{match.end()}",
        "amount_usd_per_share": amount, "share_class": "common", "type": "cash",
        "quarterly_explicit_in_declaration": "quarterly" in match[0].lower(),
        "quarterly_mentioned_elsewhere": "quarterly dividend" in flat[match.end():].lower(),
        "declared_on": None, "record_on": record_day, "payable_on": payment_day, "ex_dividend_on": None,
    }


def check_product(doc: dict, reference: dict) -> dict:
    issuer = {"symbol": "AAPL", "cik": _CIK, "split_basis": "unadjusted"}
    product._validate(doc, issuer)
    filing = datetime.fromisoformat(doc["published_at"]).date()
    actual = product._extract(doc, issuer, filing)
    # Diagnostic only: why would parsing have stopped? No synthesized dates or
    # edits to the document are passed back into the application.
    text = product._visible(doc["text"], strict_blocks=True)
    direct = list(product._DIRECT.finditer(text))
    missing = []
    if not direct:
        missing.append("no_supported_direct_phrase")
    elif not any("quarterly" in m["basis"].lower() for m in direct):
        missing.append("quarterly_frequency_not_in_declaration")
    if reference["declared_on"] is None:
        missing.append("explicit_declaration_date_missing")
    return {"direct_phrase_matches": len(direct), "events_accepted": len(actual),
            "blocked_by": missing, "unsafe_acceptance": bool(actual and missing)}


def audit(root: Path) -> dict:
    if root.is_relative_to(Path(__file__).resolve().parents[4]):
        raise ValueError("Private input only")
    rows = [json.loads(line) for line in checked_bytes(root / "capture.jsonl", _CAPTURE).splitlines()]
    meta = json.loads(checked_bytes(root / "aapl-sub.json", _SUBMISSIONS))
    if str(meta["cik"]).zfill(10) != _CIK or "AAPL" not in meta["tickers"]:
        raise ValueError("Issuer mismatch")
    recent = meta["filings"]["recent"]
    result = []
    for acc, (digest, *fields) in _REVIEW.items():
        matches = [r for r in rows if r["path"].startswith(acc + "-") and r["path"].endswith(".htm")]
        if len(matches) != 1 or matches[0]["status"] != 200:
            raise ValueError("Missing frozen exhibit")
        row = matches[0]
        i = recent["accessionNumber"].index(acc)
        if recent["form"][i] != "8-K":
            raise ValueError("Unexpected form")
        body = checked_bytes(root / row["path"], digest).decode("utf-8")
        doc = {"kind": "sec_exhibit", "url": row["url"], "sha256": digest,
               "accession": acc, "published_at": recent["acceptanceDateTime"][i], "text": body}
        reference = control(body, tuple(fields))
        result.append({
            "accession": acc, "form": "8-K", "exhibit": "99.1", "url": row["url"], "sha256": digest,
            "sec_accepted_at": doc["published_at"], "reference": reference,
            "product": check_product(doc, reference),
        })
    return {
        "symbol": "AAPL", "cik": _CIK, "scope": "offline_sec_exhibits_only",
        "capture_sha256": _CAPTURE, "submissions_sha256": _SUBMISSIONS,
        "module_sha256": sha256(Path(product.__file__).read_bytes()).hexdigest(),
        "documents": result,
        "counts": {
            "exhibits": len(result),
            "independent_amount_record_and_payment_matches": len(result),
            "explicit_declaration_dates": sum(r["reference"]["declared_on"] is not None for r in result),
            "product_matched_documents": sum(bool(r["product"]["events_accepted"]) for r in result),
            "unsafe_acceptances": sum(r["product"]["unsafe_acceptance"] for r in result),
        },
        "annual_declared_dps_verified": False,
    }


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python -m scripts.audit_declaration_holdout PRIVATE_CAPTURE_DIR")
    try:
        folder = Path(sys.argv[1]).expanduser().resolve()
        report = audit(folder)
        with (folder / "holdout.json").open("x", encoding="utf-8") as f:
            json.dump(report, f, indent=2)
            f.write("\n")
        print(json.dumps(report["counts"]))
    except (OSError, TypeError, KeyError, ValueError):
        raise SystemExit("Capture mismatch or invalid output. No existing report was replaced.") from None
