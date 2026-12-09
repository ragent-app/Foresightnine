"""Isolated JPM/MSFT replay. SEC responses and licensed quotes stay local.

Set QA_SEC_INPUT_DIR, QA_SEC_TICKERS_FILE, QA_QUOTES_FILE, QA_BOUNDARY_LOG;
run from src/apps/api with PYTHONPATH=. This starts a memory-only normal API.
The SEC boundary is closed to all unmapped requests. JPM submissions contain
reconstructed Q3 rows; MSFT inputs are retrospective cutoff-filtered extracts.
Do not commit API responses or quote inputs. The process must remain alive for
successive price and holdings checks on the same account and topic.
"""
import gzip
import hashlib
import json
import os
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

os.environ['FORESIGHTNINE_LOCAL_AUTH_MODE'] = 'mock'
os.environ['FORESIGHTNINE_GDELT_ENABLED'] = '0'
os.environ['FORESIGHTNINE_RADAR_BG_ENABLED'] = '0'
os.environ['FORESIGHTNINE_STORAGE_MODE'] = 'memory'
for key in ('FORESIGHTNINE_POSTGRES_DSN', 'FORESIGHTNINE_POSTGRES_URL', 'DATABASE_URL'):
    os.environ.pop(key, None)


def required(name):
    value = os.environ.get(name)
    if not value:
        raise SystemExit(f'{name} is required')
    return Path(value).expanduser().resolve()


inputs, tickers, quotes, boundary = (required(x) for x in
    ('QA_SEC_INPUT_DIR', 'QA_SEC_TICKERS_FILE', 'QA_QUOTES_FILE', 'QA_BOUNDARY_LOG'))
root = Path(__file__).resolve().parents[4]
if boundary.is_relative_to(root) or quotes.is_relative_to(root):
    raise SystemExit('Quote input and boundary log must be outside the repository')
fixture = root / 'src/apps/api/tests/fixtures/background_sec_jpm'
manifest = json.loads((inputs / 'manifest.json').read_text())
for kind in ('submissions', 'companyfacts'):
    name = f'msft-t0-{kind}.json'
    if hashlib.sha256((inputs / name).read_bytes()).hexdigest() != manifest['inputs'][name]['sha256']:
        raise SystemExit(f'SEC input hash mismatch: {name}')
rows = json.loads(quotes.read_text())
if {(r['symbol'], r['as_of_date']) for r in rows} != {('JPM', '2025-11-05'), ('MSFT', '2025-11-05')} or len(rows) != 2:
    raise SystemExit('Expected exactly JPM and MSFT on 2025-11-05')
if any(not r.get('exchange') or not r.get('split_basis') for r in rows):
    raise SystemExit('Exchange and split basis are required')

import app.main as api
import app.fin_data.adapters.sec_events.pacing as pacing
import app.fin_data.adapters.sec_edgar as edgar
import uvicorn


def get_bytes(url):
    parts = urlsplit(url)
    path = parts.path
    source = None
    if parts.netloc == 'www.sec.gov' and path == '/files/company_tickers.json':
        source = tickers
    elif parts.netloc == 'data.sec.gov':
        if path == '/submissions/CIK0000789019.json': source = inputs / 'msft-t0-submissions.json'
        elif path == '/api/xbrl/companyfacts/CIK0000789019.json': source = inputs / 'msft-t0-companyfacts.json'
        elif path == '/submissions/CIK0000019617.json':
            document = json.loads((fixture / 'submissions.json').read_text())
            recent = document['filings']['recent']; size = len(recent['accessionNumber'])
            indices = [i for i, stamp in enumerate(recent['acceptanceDateTime']) if stamp and datetime.fromisoformat(stamp.replace('Z', '+00:00')) <= datetime.fromisoformat('2025-11-05T16:30:00-05:00')]
            document['filings']['recent'] = {k: [v[i] for i in indices] if isinstance(v, list) and len(v) == size else v for k, v in recent.items()}
            data = json.dumps(document).encode(); source = fixture / 'submissions.json'
        elif path == '/api/xbrl/companyfacts/CIK0000019617.json': source = fixture / 'jpm-companyfacts.json.gz'
    elif parts.netloc == 'www.sec.gov' and '/Archives/edgar/data/19617/000162828025044845/' in path:
        name = path.rsplit('/', 1)[-1]
        source = fixture / ('jpm_3q25_ex99_2.htm.gz' if name.endswith('supplement.htm') else 't0-' + name)
        if not source.exists(): source = None
    boundary.parent.mkdir(parents=True, exist_ok=True)
    with boundary.open('a', encoding='utf-8') as stream:
        stream.write(json.dumps({'url': url, 'input': source.name if source else None}) + '\n')
    if source is None:
        from app.openai_compatible import _TransportFailure
        raise _TransportFailure('Unmapped SEC request in controlled QA')
    if path == '/submissions/CIK0000019617.json': return data
    raw = source.read_bytes()
    return gzip.decompress(raw) if source.suffix == '.gz' else raw


def plain_factory(*args, **kwargs):
    def send(method, url, headers, body, timeout):
        return SimpleNamespace(status_code=200, body=get_bytes(url), headers={'content-type': 'text/html' if '.htm' in url else 'application/json'})
    return send


def stream_factory(*args, **kwargs):
    def send(method, url, headers, body, timeout, sink):
        sink.write(get_bytes(url))
        return SimpleNamespace(status_code=200, body=b'', headers={'content-type': 'text/html' if '.htm' in url else 'application/json'})
    return send

pacing.default_transport = edgar.default_transport = plain_factory
pacing.default_stream_transport = edgar.default_stream_transport = stream_factory
for row in rows:
    api.PEER_QUOTE_CACHE.put(f"q:{row['symbol']}:{row['as_of_date']}", {
        k: row[k] for k in ('price', 'as_of_date', 'source', 'exchange', 'split_basis')})
uvicorn.run(api.app, host='127.0.0.1', port=int(os.environ.get('QA_API_PORT', '19074')), log_level='warning')
