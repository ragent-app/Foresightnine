"""Compare pinned issuer excerpts to complete, locally supplied SEC annual filings."""
from __future__ import annotations

import argparse
from datetime import date
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import sys

API_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(API_ROOT))
from app.fin_data.adapters.sec_insurer_disclosure import extract_insurer_disclosure, qualify_insurer

FIXTURES = API_ROOT / "tests" / "fixtures" / "v4c_insurer"


def _fact_key(fact: dict) -> tuple:
    return (
        fact["concept"], fact["context_ref"], fact["entity"], fact["period_start"],
        fact["period_end"], fact["unit"], Decimal(fact["value"]), fact["accession"],
    )


def replay(originals: Path) -> list[dict]:
    manifest = json.loads((FIXTURES / "manifest.json").read_text())
    records = []
    for name, entry in manifest.items():
        meta = entry["source"]
        raw = (originals / f"{name}.html").read_bytes()
        excerpt = (FIXTURES / f"{name}.html").read_bytes()
        if sha256(raw).hexdigest() != meta["sha256"] or sha256(excerpt).hexdigest() != entry["fixture_sha256"]:
            raise ValueError(f"{name} file digest mismatch")
        rebuilt = b"\n".join(raw[start:end] for start, end in entry["source_byte_ranges"]) + b"\n"
        if rebuilt != excerpt:
            raise ValueError(f"{name} excerpt does not match the archived byte ranges")
        row = {"sample": name, "accession": meta["accessionNumber"], "verified_source_bytes": len(raw)}
        if meta["form"] == "10-K":
            cutoff = date.fromisoformat(meta["filingDate"])
            subset = extract_insurer_disclosure(excerpt, meta, cutoff)
            full = extract_insurer_disclosure(raw, meta, cutoff)
            gate = qualify_insurer(meta["sic"], full)
            if qualify_insurer(meta["sic"], subset) != gate:
                raise ValueError(f"{name} qualification differs on the complete filing")
            count = 0
            for key, fact in subset["metrics"].items():
                if fact is None:
                    continue
                actual = full["metrics"].get(key)
                if actual is None or _fact_key(fact) != _fact_key(actual):
                    raise ValueError(f"{name} consolidated {key} disagrees with complete filing")
                count += 1
            segments = 0
            for key, facts in subset["segment_facts"].items():
                original_facts = {_fact_key(f) for f in full["segment_facts"].get(key, [])}
                for fact in facts:
                    if _fact_key(fact) not in original_facts:
                        raise ValueError(f"{name} {key}:{fact['context_ref']} missing in complete filing")
                    segments += 1
            row.update(subtype=gate["subtype"], compared_consolidated=count, compared_dimensional=segments)
        records.append(row)
    return records


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("originals", type=Path, help="Local directory of original SYMBOL.html and exhibit files")
    args = parser.parse_args()
    print(json.dumps(replay(args.originals), indent=2))
