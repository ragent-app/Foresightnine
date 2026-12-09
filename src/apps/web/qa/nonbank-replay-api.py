"""Start a local, memory-only API using staged SEC HTTP responses and quote cache.

Required environment variables:
  QA_SEC_INPUT_DIR: files {msft,aapl}-{t0,t1}-{submissions,companyfacts}.json
  QA_SEC_TICKERS_FILE: a genuine SEC company_tickers.json response
  QA_QUOTES_FILE: JSON array of {symbol, price, as_of_date, source, exchange, split_basis}
  QA_BOUNDARY_LOG: local path for price-free SEC boundary request records
Optional QA_API_PORT defaults to 19071. The two historical cutoff times are the
fixed experiment under test. Run with the API project on PYTHONPATH, e.g. from
src/apps/api: PYTHONPATH=. uv run python ../web/qa/nonbank-replay-api.py

The SEC inputs are cutoff-filtered derivatives of current SEC responses, not
historical wire captures. Only network responses are replayed: normal issuer
resolution, parsing, cache, valuation, and persistence code run unchanged.
No credentials, prices, response bodies, or computed research are logged here.
"""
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


inputs = required('QA_SEC_INPUT_DIR')
tickers = required('QA_SEC_TICKERS_FILE')
quotes = required('QA_QUOTES_FILE')
boundary_log = required('QA_BOUNDARY_LOG')
repo_root = Path(__file__).resolve().parents[4]
if boundary_log.is_relative_to(repo_root):
    raise SystemExit('QA_BOUNDARY_LOG must be outside the repository')
manifest = json.loads((inputs / 'manifest.json').read_text())
for symbol in ('msft', 'aapl'):
    for stage in ('t0', 't1'):
        for kind in ('submissions', 'companyfacts'):
            filename = f'{symbol}-{stage}-{kind}.json'
            expected = manifest['inputs'][filename]['sha256']
            actual = hashlib.sha256((inputs / filename).read_bytes()).hexdigest()
            if actual != expected:
                raise SystemExit(f'SEC input hash mismatch: {filename}')
rows = json.loads(quotes.read_text())
expected_pairs = {(symbol, day) for symbol in ('MSFT', 'AAPL') for day in ('2025-11-05', '2026-01-29')}
if len(rows) != 4 or {(row['symbol'], row['as_of_date']) for row in rows} != expected_pairs:
    raise SystemExit('Quote input must contain exactly the four frozen symbol/date pairs')
if any(not row.get('exchange') or not row.get('split_basis') for row in rows):
    raise SystemExit('Each quote must specify its verified exchange and split basis')

import app.main as api
import app.fin_data.adapters.sec_events.pacing as pacing
import app.fin_data.adapters.sec_edgar as edgar
import uvicorn

state = {'stage': 't0'}
ids = {'0000789019': 'msft', '0000320193': 'aapl'}


def get_bytes(url):
    parts = urlsplit(url)
    requested = None
    for cik, symbol in ids.items():
        if parts.netloc == 'data.sec.gov' and parts.path == f'/submissions/CIK{cik}.json':
            requested = inputs / f"{symbol}-{state['stage']}-submissions.json"
        if parts.netloc == 'data.sec.gov' and parts.path == f'/api/xbrl/companyfacts/CIK{cik}.json':
            requested = inputs / f"{symbol}-{state['stage']}-companyfacts.json"
    if parts.netloc == 'www.sec.gov' and parts.path == '/files/company_tickers.json':
        requested = tickers
    boundary_log.parent.mkdir(parents=True, exist_ok=True)
    with boundary_log.open('a', encoding='utf-8') as stream:
        stream.write(json.dumps({'stage': state['stage'], 'url': url,
                                 'input': requested.name if requested else None}) + '\n')
    if requested is None:
        from app.openai_compatible import _TransportFailure
        raise _TransportFailure('Unmapped SEC request in controlled QA')
    return requested.read_bytes()


def plain_factory(*args, **kwargs):
    def send(method, url, headers, body, timeout):
        return SimpleNamespace(status_code=200, body=get_bytes(url), headers={'content-type': 'application/json'})
    return send


def stream_factory(*args, **kwargs):
    def send(method, url, headers, body, timeout, sink):
        sink.write(get_bytes(url))
        return SimpleNamespace(status_code=200, body=b'', headers={'content-type': 'application/json'})
    return send


pacing.default_transport = plain_factory
pacing.default_stream_transport = stream_factory
edgar.default_transport = plain_factory
edgar.default_stream_transport = stream_factory
for row in rows:
    api.PEER_QUOTE_CACHE.put(f"q:{row['symbol']}:{row['as_of_date']}", {
        'price': row['price'], 'as_of_date': row['as_of_date'], 'source': row['source'],
        'exchange': row['exchange'], 'split_basis': row['split_basis']})


@api.app.middleware('http')
async def frozen_clock(request, call_next):
    pathname = request.url.path
    cutoff = ('2025-11-05T16:30:00-05:00' if pathname.endswith('/continuous/launch') else
              '2026-01-29T16:30:00-05:00' if pathname.endswith('/continuous/check-now') else None)
    if cutoff is None:
        return await call_next(request)
    state['stage'] = 't0' if pathname.endswith('/continuous/launch') else 't1'
    previous = api.lifecycle_clock.now
    api.lifecycle_clock.now = lambda: datetime.fromisoformat(cutoff)
    try:
        return await call_next(request)
    finally:
        api.lifecycle_clock.now = previous


uvicorn.run(api.app, host='127.0.0.1', port=int(os.environ.get('QA_API_PORT', '19071')), log_level='warning')
