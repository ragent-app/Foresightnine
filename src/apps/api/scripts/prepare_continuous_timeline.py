"""Make point-in-time SEC slices from private downloads, without external calls.

Input folder: capture.jsonl (one object per request: url, path, status, ms),
SEC downloads at the named paths and quotes.json as documented in replay_continuous_timeline.py.
Never put the input directory or licensed quote data in the repository.
"""
import hashlib
import json
import os
from datetime import datetime
from pathlib import Path
import sys
from urllib.parse import urlsplit

CIKS = {"KO": "0000021344", "PEP": "0000077476"}
DATES = ["2025-10-08", "2025-10-10", "2025-10-24"]


def at_cutoff(document, cutoff):
    recent = document['filings']['recent']
    indexes = []
    for i, when in enumerate(recent['acceptanceDateTime']):
        if not when:
            continue
        instant = datetime.fromisoformat(when.replace("Z", "+00:00"))
        if instant.tzinfo and instant <= cutoff and recent["filingDate"][i] <= cutoff.date().isoformat():
            indexes.append(i)
    size = len(recent['accessionNumber'])
    for field, values in recent.items():
        if isinstance(values, list) and len(values) == size:
            recent[field] = [values[i] for i in indexes]
    # No metadata pointers to a later historical index segment.
    document['filings']['files'] = [entry for entry in document['filings'].get('files', [])
                                    if entry.get('filingTo', '9999') < cutoff.date().isoformat()]
    return {s.replace('-', '') for s in recent['accessionNumber']}


def limit_facts(document, cutoff):
    for tags in document['facts'].values():
        for definition in tags.values():
            for unit, rows in definition['units'].items():
                definition['units'][unit] = [r for r in rows if r.get('filed') and r['filed'] < cutoff.date().isoformat()]


def prepare(root):
    root = root.resolve()
    if root.is_relative_to(Path(__file__).resolve().parents[4]):
        raise ValueError("Use a private directory outside the repository")
    if (root/'manifest.json').exists():
        raise FileExistsError("Refusing to modify a frozen capture")
    raw = {}
    for line in (root/'capture.jsonl').read_text().splitlines():
        row = json.loads(line)
        if row["status"] != 200:
            continue
        url, path = row['url'], (root/row['path']).resolve()
        parsed = urlsplit(url)
        if (not path.is_relative_to(root) or parsed.scheme != 'https'
                or parsed.netloc not in ('data.sec.gov', 'www.sec.gov') or parsed.query or parsed.fragment):
            raise ValueError('Invalid SEC input')
        raw[url] = path

    def ref(path):
        return dict(path=str(path.relative_to(root)), sha256=hashlib.sha256(path.read_bytes()).hexdigest())

    def write(name, data):
        path = root/name
        with path.open('x') as fp:
            json.dump(data, fp, separators=(',', ':'), ensure_ascii=False)
        return ref(path)

    tickers = 'https://www.sec.gov/files/company_tickers.json'
    ticker_ids = {row['ticker']: str(row['cik_str']).zfill(10) for row in json.loads(raw[tickers].read_bytes()).values()}
    if any(ticker_ids.get(s) != cik for s, cik in CIKS.items()):
        raise ValueError("Unexpected issuer identity")
    manifest = dict(symbols=list(CIKS), ciks=CIKS, stages=[], quotes_sha256=ref(root/'quotes.json')['sha256'])
    for index, day in enumerate(DATES):
        instant = datetime.fromisoformat(day + 'T16:30:00-04:00')
        stage = f't{index}'
        files = {tickers: ref(raw[tickers])}
        for sym, cik in CIKS.items():
            submissions = f'https://data.sec.gov/submissions/CIK{cik}.json'
            companyfacts = f'https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json'
            subs = json.loads(raw[submissions].read_bytes())
            facts = json.loads(raw[companyfacts].read_bytes())
            if int(subs['cik']) != int(cik) or int(facts['cik']) != int(cik):
                raise ValueError('Unexpected CIK')
            visible = at_cutoff(subs, instant)
            limit_facts(facts, instant)
            files[submissions] = write(f'{stage}-{sym}-submissions.json', subs)
            files[companyfacts] = write(f'{stage}-{sym}-companyfacts.json', facts)
            for url, path in raw.items():
                prefix = f'https://www.sec.gov/Archives/edgar/data/{int(cik)}/'
                if url.startswith(prefix) and url.removeprefix(prefix).split('/')[0] in visible:
                    files[url] = ref(path)
        manifest['stages'].append(dict(name=stage, cutoff=instant.isoformat(), files=files))
    write("manifest.json", manifest)


if __name__ == "__main__":
    os.umask(0o077)
    prepare(Path(sys.argv[1]))
