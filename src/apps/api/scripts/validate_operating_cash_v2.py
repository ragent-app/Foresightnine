#!/usr/bin/env python3
"""Offline development check using only the previously frozen ADP/PAYX capture."""
import hashlib
import json
from datetime import date
from pathlib import Path
from app.research_operating_cash import operating_cash_review
from app.research_peer_compare import project_companyfacts_to_snapshot

def verify_capture(root):
    entries = json.loads((root / 'capture.json').read_text())
    expected = {(symbol, kind) for symbol in ('ADP', 'PAYX') for kind in ('submissions', 'companyfacts')}
    seen = set()
    for row in entries:
        key = (row.get('symbol'), row.get('kind'))
        if key not in expected or key in seen or row.get('status') != 'ok':
            raise ValueError('invalid capture record')
        seen.add(key)
        digest = hashlib.sha256((root / f'{key[0]}-{key[1]}.json').read_bytes()).hexdigest()
        if digest != row.get('sha256'):
            raise ValueError('capture SHA-256 mismatch')
    if seen != expected:
        raise ValueError('incomplete capture')


def run(root):
    verify_capture(root)
    cutoff = date(2026, 12, 11)
    output = {'method': 'corporate_cash_v1', 'cutoff': cutoff.isoformat(),
              'scope': 'offline development evidence; no held-out sample', 'companies': {}}
    for symbol, cik, end in [('ADP', '8670', date(2026, 9, 30)), ('PAYX', '723531', date(2026, 8, 31))]:
        raw = (root / f'{symbol}-companyfacts.json').read_bytes()
        doc = json.loads(raw)
        if int(doc['cik']) != int(cik):
            raise ValueError('issuer mismatch')
        snap = project_companyfacts_to_snapshot(cik=cik, symbol=symbol, company_name=symbol,
            sic=None, sic_description=None, latest_periodic_accession=None,
            latest_periodic_filed_at=None, companyfacts_doc=doc)
        review = operating_cash_review(snap, cutoff, end)
        output['companies'][symbol] = {'sha256': hashlib.sha256(raw).hexdigest(),
                                       'review': review.model_dump(mode='json')}
    return output


if __name__ == '__main__':
    import sys
    result = run(Path(sys.argv[1]))
    target = Path(sys.argv[2])
    if target.exists():
        raise SystemExit('Output already exists')
    target.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
