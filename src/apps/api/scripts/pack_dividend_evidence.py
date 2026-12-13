"""Build a server-side declaration package from an approved local capture.

From src/apps/api:
    .venv/bin/python -m scripts.pack_dividend_evidence MANIFEST OUTPUT
    .venv/bin/python -m scripts.pack_dividend_evidence MANIFEST --check-only

No network, environment changes, or source registration. See
src/docs/product/dividend-evidence-inputs.md for the input contract.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from urllib.parse import urlsplit

from app.research_declaration_evidence import _extract, _permitted, _validate, _validate_origin

_REPO = Path(__file__).resolve().parents[4]
_HASH = re.compile("[0-9a-f]{64}")
_HOST = re.compile(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")
_ISSUER = {"symbol", "cik", "account_id", "shared_public", "permissions", "allowed_hosts", "documents",
           "split_basis", "currency", "share_class"}
_DOCUMENT = {"kind", "url", "published_at", "accession", "form", "text_path", "sha256",
             "permissions", "supersedes_sha256", "split_basis", "currency", "share_class"}


class ManifestError(ValueError):
    """Fixed error codes only. Never echo paths, accounts or document contents."""


def _require(condition, code: str) -> None:
    if not condition:
        raise ManifestError(code)


def _unique_keys(entries):
    result = {}
    for key, value in entries:
        _require(key not in result, "duplicate_key")
        result[key] = value
    return result


def _external(path: Path) -> Path:
    resolved = path.expanduser().resolve()
    _require(not resolved.is_relative_to(_REPO), "repo_path_forbidden")
    return resolved


def _permissions(value: dict) -> None:
    _require(isinstance(value, dict) and set(value) == {"use", "store", "display", "export"}
             and _permitted(value) and type(value["export"]) is bool, "permission_denied")


def _publication(timestamp: str) -> date:
    try:
        if re.fullmatch(r"\d{4}-\d\d-\d\d", timestamp):
            return date.fromisoformat(timestamp)
        instant = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        _require(instant.tzinfo is not None and "T" in timestamp, "invalid_published_at")
        return instant.date()
    except (ValueError, TypeError):
        raise ManifestError("invalid_published_at") from None


def _document(doc: dict, issuer: dict, base: Path) -> tuple[dict, list[dict]]:
    _require(isinstance(doc, dict) and set(doc) <= _DOCUMENT, "document_fields")
    if "permissions" in doc:
        _permissions(doc["permissions"])
        _require(not doc["permissions"]["export"] or issuer["permissions"]["export"], "permission_escalation")
    _require(_HASH.fullmatch(doc["sha256"]), "invalid_digest")
    if "supersedes_sha256" in doc:
        _require(_HASH.fullmatch(doc["supersedes_sha256"]), "invalid_revision")
    day = _publication(doc["published_at"])
    if doc["kind"] == "issuer_release":
        _require(not {"accession", "form"}.intersection(doc), "unexpected_sec_identity")
    else:
        _require(doc.get("form") in {"10-Q", "10-K", "8-K", "10-Q/A", "10-K/A", "8-K/A"}, "invalid_sec_form")
    _require(isinstance(doc["url"], str) and not any(c.isspace() for c in doc["url"]), "invalid_origin")
    _require(urlsplit(doc["url"]).path not in ("", "/"), "invalid_origin")
    try:
        _validate_origin(doc, issuer)
    except (KeyError, ValueError, TypeError):
        raise ManifestError("invalid_origin_or_basis") from None

    relative = Path(doc["text_path"])
    _require(not relative.is_absolute() and ".." not in relative.parts, "invalid_capture_path")
    source = _external(base / relative)
    _require(source.is_relative_to(base) and source.is_file(), "invalid_capture_path")
    # Read bytes first so CRLF or a trailing newline cannot change the frozen hash.
    body = source.read_bytes().decode("utf-8")
    _require("\x00" not in body and not body.startswith("%PDF-"), "expected_utf8_text")
    packed = {k: v for k, v in doc.items() if k != "text_path"}
    packed["text"] = body
    try:
        _validate(packed, issuer)
    except ValueError:
        raise ManifestError("digest_mismatch") from None
    try:
        events = _extract(packed, issuer, day)
    except (ValueError, ArithmeticError, OverflowError):
        raise ManifestError("invalid_declaration") from None
    _require(events, "no_verifiable_declaration")
    return packed, events


def _issuer(raw: dict, base: Path) -> dict:
    _require(isinstance(raw, dict) and set(raw) <= _ISSUER, "issuer_fields")
    _permissions(raw["permissions"])
    _require(isinstance(raw["cik"], str) and re.fullmatch("[0-9]{1,10}", raw["cik"]) and int(raw["cik"]), "invalid_cik")
    _require(re.fullmatch(r"[A-Z0-9][A-Z0-9.-]{0,19}", raw["symbol"]), "invalid_symbol")
    _require(raw.get("split_basis") == "unadjusted", "missing_split_basis")
    if "account_id" in raw:
        _require("shared_public" not in raw and isinstance(raw["account_id"], str)
                 and raw["account_id"].strip() == raw["account_id"] and raw["account_id"], "invalid_scope")
    else:
        _require(raw.get("shared_public") is True, "invalid_scope")
    hosts = raw.get("allowed_hosts", [])
    _require(isinstance(hosts, list) and all(isinstance(h, str) and _HOST.fullmatch(h) for h in hosts), "invalid_hosts")
    _require(isinstance(raw["documents"], list) and raw["documents"], "empty_documents")
    issuer = {**raw, "cik": raw["cik"].zfill(10), "documents": []}
    by_hash = {}
    for i, row in enumerate(raw["documents"], 1):
        try:
            doc, events = _document(row, issuer, base)
            _require(doc["sha256"] not in by_hash, "duplicate_document")
            by_hash[doc["sha256"]] = (doc, {(e["declared_on"], e["dividend_type"]) for e in events})
            issuer["documents"].append(doc)
        except ManifestError as exc:
            raise ManifestError(f"document_{i}:{exc}") from None
    revised = set()
    for doc, identities in by_hash.values():
        original = doc.get("supersedes_sha256")
        if not original:
            continue
        _require(original in by_hash and original not in revised, "missing_or_forked_revision")
        prior, old_identities = by_hash[original]
        _require(identities == old_identities and doc["published_at"][:10] > prior["published_at"][:10],
                 "mismatched_revision")
        revised.add(original)
    return issuer


def build(path: Path) -> dict:
    manifest = _external(path)
    _require(manifest.is_file(), "invalid_manifest_path")
    data = json.loads(manifest.read_bytes(), object_pairs_hook=_unique_keys)
    _require(isinstance(data, dict) and set(data) == {"issuers"} and isinstance(data["issuers"], list)
             and data["issuers"], "invalid_manifest")
    issuers, scopes = [], {}
    for i, raw in enumerate(data["issuers"], 1):
        try:
            issuer = _issuer(raw, manifest.parent)
            seen = scopes.setdefault((issuer["cik"], issuer["symbol"]), set())
            scope = issuer.get("account_id")
            _require(not seen or (scope is not None and None not in seen and scope not in seen), "ambiguous_scope")
            seen.add(scope)
            issuers.append(issuer)
        except ManifestError as exc:
            raise ManifestError(f"issuer_{i}:{exc}") from None
    return {"issuers": issuers}


def save(package: dict, output: Path) -> None:
    dest = output.expanduser()
    _require(not dest.is_symlink(), "invalid_output_path")
    dest = _external(dest)
    _require(dest.parent.is_dir() and not dest.exists(), "output_must_be_new")
    # Write privately, then install without replacing an existing capture.
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=dest.parent) as tmp:
        json.dump(package, tmp, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        tmp.flush()
        os.fsync(tmp.fileno())
        os.link(tmp.name, dest)


def main(args=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path, nargs="?")
    parser.add_argument("--check-only", action="store_true")
    opts = parser.parse_args(args)
    if opts.check_only == (opts.output is not None):
        parser.error("Supply either OUTPUT or --check-only")
    try:
        package = build(opts.manifest)
        if opts.output is not None:
            save(package, opts.output)
    except ManifestError as exc:
        print(f"Capture rejected ({exc}).", file=sys.stderr)
        return 1
    except (OSError, ValueError, TypeError, KeyError, RecursionError, OverflowError, RuntimeError):
        print("Capture rejected (input_format_or_file_access).", file=sys.stderr)
        return 1
    print(json.dumps({"written": not opts.check_only, "issuers": len(package["issuers"]),
                      "documents": sum(len(r["documents"]) for r in package["issuers"])}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
