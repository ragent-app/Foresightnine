"""Prepare the SEC input files for nonbank-replay-api.py from local, unmodified downloads.

Supply msft-subs.json, msft-companyfacts.json, aapl-subs.json and
aapl-companyfacts.json. This creates retrospective subsets, not historical archives.
The source JSON, generated subsets and source receipts stay in the specified directory.
"""
import argparse
from datetime import date, datetime
from hashlib import sha256
import json
from pathlib import Path


CUTOFFS = {"t0": "2025-11-05T16:30:00-05:00", "t1": "2026-01-29T16:30:00-05:00"}


def filter_submissions(document, cutoff):
    recent = document["filings"]["recent"]
    keep = []
    for index, stamp in enumerate(recent["acceptanceDateTime"]):
        if stamp:
            accepted = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
            if accepted.tzinfo and accepted <= cutoff:
                keep.append(index)
    size = len(recent["accessionNumber"])
    for key, values in recent.items():
        if isinstance(values, list) and len(values) == size:
            recent[key] = [values[i] for i in keep]


def filter_companyfacts(document, cutoff):
    # companyfacts.filed is date-only. Exclude same-day observations rather than
    # silently treating a post-close filing as available during the session.
    for tags in document["facts"].values():
        for tag in tags.values():
            for unit, rows in tag["units"].items():
                tag["units"][unit] = [r for r in rows if r.get("filed") and r["filed"] < cutoff.date().isoformat()]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--capture-date", required=True, type=date.fromisoformat)
    args = parser.parse_args()
    args.output.mkdir(mode=0o700, parents=True, exist_ok=True)
    manifest = {"captured_from_sec_on": args.capture_date.isoformat(), "source_sha256": {}, "inputs": {}}
    for symbol in ("msft", "aapl"):
        for kind, suffix, filter_rows in (
            ("submissions", "subs", filter_submissions),
            ("companyfacts", "companyfacts", filter_companyfacts),
        ):
            original = args.source / f"{symbol}-{suffix}.json"
            raw = original.read_bytes()
            manifest["source_sha256"][original.name] = sha256(raw).hexdigest()
            for stage, iso in CUTOFFS.items():
                document = json.loads(raw)
                filter_rows(document, datetime.fromisoformat(iso))
                encoded = json.dumps(document, separators=(",", ":"), ensure_ascii=False).encode()
                dest = args.output / f"{symbol}-{stage}-{kind}.json"
                dest.write_bytes(encoded)
                manifest["inputs"][dest.name] = {"sha256": sha256(encoded).hexdigest(), "cutoff": iso, "bytes": len(encoded)}
    (args.output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")


if __name__ == "__main__":
    main()
