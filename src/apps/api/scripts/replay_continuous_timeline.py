"""Offline continuous-research timeline; never run against a network.

Run from src/apps/api: PYTHONPATH=. python scripts/replay_continuous_timeline.py
    /absolute/private/input /absolute/private/new-output-directory

Manifest: {"symbols": ["AAA", "BBB"], "ciks": {"AAA": "...", ...}, "quotes_sha256": "...",
 "stages": [{"name": "t0", "cutoff": "...", "files": {
   "https://www.sec.gov/files/company_tickers.json": {"path": "...", "sha256": "..."}}}, ...]}
Three stages named t0, t1 and t2 must be ordered; repeats advance six minutes.
quotes.json is an array of objects with symbol, price (possibly null),
as_of_date, source, exchange and split_basis. Each stage needs one row per symbol.
SEC responses are cutoff-filtered derivatives, not historical wire captures.
Both result files are private: history.json contains full API responses, prices
and derived values; receipt.json contains only explicitly selected safe fields.
The output directory must be new, external to the repository, and mode 0700.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import socket
import sys
import time
from collections import Counter
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit
from uuid import uuid4

REPO = Path(__file__).resolve().parents[4]


def outside(path: Path) -> Path:
    path = path.expanduser().resolve()
    if path.is_relative_to(REPO):
        raise ValueError('Input and output must be outside the repository')
    return path


def load_inputs(root: Path):
    manifest_bytes = (root / 'manifest.json').read_bytes()
    manifest = json.loads(manifest_bytes)
    symbols = manifest['symbols']
    if len(symbols) != 2 or len(set(symbols)) != 2 or set(manifest['ciks']) != set(symbols):
        raise ValueError('Exactly two distinct symbols and CIKs are required')
    quote_bytes = (root / 'quotes.json').read_bytes()
    if manifest['quotes_sha256'] != hashlib.sha256(quote_bytes).hexdigest():
        raise ValueError('Quote input hash mismatch')
    all_quotes = json.loads(quote_bytes)
    hashes = {'manifest.json': hashlib.sha256(manifest_bytes).hexdigest(),
              'quotes.json': hashlib.sha256(quote_bytes).hexdigest()}
    stages, clocks = {}, []
    rows = manifest['stages']
    if [row['name'] for row in rows] != ['t0', 't1', 't2']:
        raise ValueError('Expected ordered t0, t1, t2 stages')
    for row in rows:
        stage = row['name']
        clock = datetime.fromisoformat(row['cutoff'].replace('Z', '+00:00'))
        if clock.utcoffset() is None:
            raise ValueError('Clocks must include timezones')
        repeat = clock + timedelta(minutes=6) if stage != 't0' else None
        clocks.append(clock)
        if repeat:
            clocks.append(repeat)
        quotes = [q for q in all_quotes if q.get('as_of_date') == clock.date().isoformat() and q.get('symbol') in symbols]
        if len(quotes) != 2 or {q['symbol'] for q in quotes} != set(symbols):
            raise ValueError('Each stage requires one quote row per symbol, including missing prices')
        for q in quotes:
            if not all(q.get(k) for k in ('source', 'exchange', 'split_basis')):
                raise ValueError('Incomplete quote metadata')
            if q.get('price') is not None and Decimal(str(q['price'])) <= 0:
                raise ValueError('Invalid quote')
        responses = {}
        for url, spec in row['files'].items():
            u = urlsplit(url)
            if u.scheme != 'https' or u.netloc not in ('www.sec.gov', 'data.sec.gov') or u.fragment:
                raise ValueError('Only exact SEC HTTPS response URLs may be mapped')
            path = (root / spec['path']).resolve()
            if not path.is_relative_to(root) or not path.is_file():
                raise ValueError('Invalid input path')
            data = path.read_bytes()
            actual = hashlib.sha256(data).hexdigest()
            if actual != spec['sha256'].lower():
                raise ValueError('Input hash mismatch')
            hashes[spec['path']] = actual
            responses[url] = data
        stages[stage] = {'clock': clock, 'repeat': repeat, 'quotes': quotes, 'responses': responses}
    if any(a >= b for a, b in zip(clocks, clocks[1:])):
        raise ValueError('Timeline clocks must strictly increase')
    return symbols, stages, hashes


def run(input_dir: Path, output: Path):
    symbols, stages, hashes = load_inputs(input_dir)
    evidence_path = os.environ.get("FORESIGHTNINE_DIVIDEND_EVIDENCE_FILE")
    evidence_bytes = outside(Path(evidence_path)).read_bytes() if evidence_path else None
    output.mkdir(mode=0o700, parents=False, exist_ok=False)
    os.chmod(output, 0o700)
    os.environ.update(FORESIGHTNINE_LOCAL_AUTH_MODE='mock', FORESIGHTNINE_GDELT_ENABLED='0',
                      FORESIGHTNINE_RADAR_BG_ENABLED='0', FORESIGHTNINE_STORAGE_MODE='memory',
                      FORESIGHTNINE_SEC_USER_AGENT='ForesightNine Offline replay@example.com')
    for key in ('FORESIGHTNINE_POSTGRES_DSN', 'FORESIGHTNINE_POSTGRES_URL', 'DATABASE_URL'):
        os.environ.pop(key, None)
    # Block unanticipated transports, including providers outside the SEC adapter.
    original_connect = socket.socket.connect
    original_getaddrinfo = socket.getaddrinfo
    original_connect_ex = socket.socket.connect_ex
    def offline_connect(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6):
            raise OSError('Network disabled in offline replay')
        return original_connect(sock, address)
    socket.socket.connect = offline_connect
    def offline_connect_ex(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6):
            raise OSError('Network disabled in offline replay')
        return original_connect_ex(sock, address)
    socket.socket.connect_ex = offline_connect_ex
    socket.getaddrinfo = lambda *args, **kwargs: (_ for _ in ()).throw(OSError('DNS disabled in offline replay'))
    logging.disable(logging.CRITICAL)

    from fastapi.testclient import TestClient
    import app.main as api
    import app.research_radar_scheduler as scheduler
    import app.fin_data.adapters.sec_events.pacing as pacing
    import app.fin_data.adapters.sec_edgar as edgar
    from app.fin_data.adapters.sec_events import SecPacingLimiter

    state = {'stage': 't0', 'round': 't0', 'clock': stages['t0']['clock']}
    calls = []
    def get_bytes(url):
        data = stages[state['stage']]['responses'].get(url)
        calls.append({'round': state['round'], 'url': url, 'mapped': data is not None})
        if data is None:
            raise OSError('Unmapped SEC response')
        return data
    def send(method, url, headers, body, timeout):
        data = get_bytes(url)
        mime = 'application/json' if urlsplit(url).path.endswith('.json') else 'text/html'
        return SimpleNamespace(status_code=200, body=data, headers={'content-type': mime})
    def stream(method, url, headers, body, timeout, sink):
        response = send(method, url, headers, body, timeout)
        sink.write(response.body)
        return SimpleNamespace(status_code=200, body=b'', headers=response.headers)
    pacing.default_transport = edgar.default_transport = lambda *args, **kwargs: send
    pacing.default_stream_transport = edgar.default_stream_transport = lambda *args, **kwargs: stream
    scheduler._utcnow = lambda: state['clock']
    api._radar_bg_sweep_interval_seconds = lambda: 10
    limiter = SecPacingLimiter(rate_per_sec=9, burst=1000)
    def quote(symbol, as_of):
        q = next(q for q in stages[state['stage']]['quotes'] if q['symbol'] == symbol)
        return (Decimal(str(q['price'])) if q.get('price') is not None else None, q['as_of_date'], q['source'], q['exchange'], q['split_basis'])
    api.reset_state()
    api.set_sec_events_hook({'transport': send, 'stream_transport': stream, 'limiter': limiter,
                             'now_fn': lambda: state['clock'], 'quote_resolver': quote})
    api._resolve_v3a_runtime_for_account_id = lambda account_id: (None, None)
    original_quote_lookup = api._resolve_peer_close
    def offline_quote_lookup(*args, **kwargs):
        kwargs['cache_only'] = True
        return original_quote_lookup(*args, **kwargs)
    api._resolve_peer_close = offline_quote_lookup
    client = TestClient(api.app)
    history = {'input_sha256': hashes, 'rounds': [], 'requests': calls}
    if evidence_bytes:
        history["declaration_input_sha256"] = hashlib.sha256(evidence_bytes).hexdigest()
    receipt = {'input_kind': 'cutoff-filtered SEC derivatives', 'rounds': []}
    def request(method, path, **kwargs):
        response = client.request(method, path, **kwargs)
        if response.status_code not in (200, 201):
            history.setdefault('api_failures', []).append({'round': state['round'], 'path': path,
                'status': response.status_code, 'body': response.text})
            receipt.setdefault('api_failures', []).append({'round': state['round'], 'status': response.status_code})
            raise RuntimeError('Product API request failed')
        return response.json()
    def seed_quotes(stage):
        for q in stages[stage]['quotes']:
            if q.get('price') is not None:
                api.PEER_QUOTE_CACHE.put(f"q:{q['symbol']}:{q['as_of_date']}", {k: q[k] for k in ('price', 'as_of_date', 'source', 'exchange', 'split_basis')})
    def capture(name, elapsed, processed):
        read_start = time.monotonic()
        h = request('GET', f'/v2/research/topics/{topic}/continuous/snapshots', headers=headers)
        inbox = request('GET', '/v2/research/inbox', headers=headers)
        elapsed_to_read = elapsed + time.monotonic() - read_start
        subs = request('GET', '/v2/research/radar/subscriptions', headers=headers)
        prior = history['rounds'][-1]['history'] if history['rounds'] else None
        history.update(h)
        history['rounds'].append({'round': name, 'history': h, 'inbox': inbox, 'subscriptions': subs,
                                  'elapsed_seconds': elapsed, 'processed': processed})
        items = inbox.get('items', [])
        snapshots = h.get('snapshots', [])
        stage_calls = [c for c in calls if c['round'] == name]
        latest = h.get('latest_snapshot') or {}
        expected_ciks = json.loads((input_dir / 'manifest.json').read_text())['ciks']
        previous = {c['symbol']: c for c in ((prior or {}).get('latest_snapshot') or {}).get('candidates', [])}
        evidence = []
        for c in latest.get('candidates', []):
            sym = c.get('symbol')
            bundle = c.get('fact_bundle') or {}
            old = (previous.get(sym) or {}).get('fact_bundle') or {}
            accession = bundle.get('accession')
            evidence.append({'symbol': sym, 'cik_matches_manifest': c.get('cik') == expected_ciks.get(sym),
                'accession': accession, 'previous_accession': old.get('accession'),
                'filing_changed': bool(prior and accession and accession != old.get('accession')),
                'linked_snapshot_ids': [s.get('snapshot_id') for s in snapshots if any(
                    (x.get('fact_bundle') or {}).get('accession') == accession and x.get('symbol') == sym
                    for x in s.get('candidates', []))] if accession else [],
                'price_date_matches_cutoff': (c.get('reference_price') or {}).get('price_date') == state['clock'].date().isoformat()})
        receipt['rounds'].append({
            'round': name, 'clock': state['clock'].isoformat(), 'elapsed_seconds': round(elapsed, 3),
            'through_history_and_inbox_seconds': round(elapsed_to_read, 3),
            'processed_subscriptions': processed, 'sec_requests': len(stage_calls),
            'sec_requests_unmapped': sum(not c['mapped'] for c in stage_calls),
            'sec_requests_by_host': dict(Counter(urlsplit(c['url']).netloc for c in stage_calls)),
            'sec_requests_by_company': {sym: sum(cik in c['url'] or str(int(cik)) in urlsplit(c['url']).path.split('/')
                for c in stage_calls) for sym, cik in expected_ciks.items()},
            'unmapped_request_path_hashes': [hashlib.sha256(c['url'].encode()).hexdigest()
                for c in stage_calls if not c['mapped']],
            'repeat_snapshot_ids_changed': (
                {s.get('snapshot_id') for s in snapshots} != {s.get('snapshot_id') for s in prior.get('snapshots', [])}
                if name.endswith('_repeat') and prior else None),
            'repeat_inbox_ids_changed': (
                {i.get('inbox_item_id') for i in items} != {i.get('inbox_item_id') for i in history['rounds'][-2]['inbox'].get('items', [])}
                if name.endswith('_repeat') and prior else None),
            'discovered_companies': [{'symbol': c.get('symbol'), 'cik': c.get('cik')}
                                     for c in (h.get('latest_snapshot') or {}).get('candidates', [])],
            'snapshots': [{'snapshot_id': s.get('snapshot_id'), 'parent_snapshot_id': s.get('parent_snapshot_id'),
                           'version_id': s.get('version_id'), 'trigger_kind': s.get('trigger_kind')}
                          for s in snapshots],
            'company_evidence': evidence,
            'source_checks': [{k: c.get(k) for k in ('symbol', 'kind', 'provider', 'status', 'checked_at', 'price_date', 'last_successful_at')}
                              for c in h.get('source_checks', [])],
            'inbox': [{k: i.get(k) for k in ('inbox_item_id', 'symbol', 'snapshot_id', 'accession', 'topic_id')}
                      for i in items],
            'subscriptions': [{k: s.get(k) for k in ('subscription_id', 'symbol', 'enabled', 'last_checked_at', 'next_check_at', 'topic_ids')}
                              for s in subs],
            'latest_check_status': h.get('latest_check_status'),
        })
    try:
        registration = request('POST', '/v1/auth/local/register', json={'email': f'{uuid4().hex}@example.test', 'password': uuid4().hex})
        headers = {'Authorization': 'Bearer ' + registration['access_token']}
        # Authenticate at actual wall time, then move only the business clock.
        api.lifecycle_clock.now = lambda: state['clock']
        seed_quotes('t0')
        start = time.monotonic()
        launched = request('POST', '/v2/research/continuous/launch', headers=headers,
                           json={'symbols': symbols, 'horizon_months': 12, 'cache_only': False})
        topic = launched['topic']['topic_id']
        tracking = request('POST', f'/v2/research/topics/{topic}/continuous/tracking', headers=headers,
                           json={'enabled': True, 'check_interval_minutes': 5})
        history['launch'] = launched
        history['tracking'] = tracking
        def run_radar_cycle():
            total = 0
            for _ in range(100):
                launched = api._run_background_radar_sweep_once()
                if not launched:
                    return total
                total += launched
                if not api._wait_radar_workers(120):
                    raise TimeoutError('radar workers did not finish')
            raise RuntimeError('radar due work did not drain')
        processed = run_radar_cycle()
        capture('t0', time.monotonic() - start, processed)
        for name, stage, repeat in [('t1', 't1', False), ('t1_repeat', 't1', True),
                                    ('t2', 't2', False), ('t2_repeat', 't2', True)]:
            state.update(stage=stage, round=name, clock=stages[stage]['repeat' if repeat else 'clock'])
            seed_quotes(stage)
            start = time.monotonic()
            processed = run_radar_cycle()
            capture(name, time.monotonic() - start, processed)
    except Exception as exc:
        receipt['failure'] = {'round': state['round'], 'type': type(exc).__name__}
        history['failure'] = {'round': state['round'], 'type': type(exc).__name__, 'detail': str(exc)}
        raise
    finally:
        if evidence_bytes and outside(Path(evidence_path)).read_bytes() != evidence_bytes:
            history["failure"] = {"type": "evidence_changed"}
            receipt["failure"] = history["failure"]
        # Keep partial private evidence on failure; never print response bodies or exception text.
        history['missing_sec_urls'] = sorted({c['url'] for c in calls if not c['mapped']})
        for name, data in (('history.json', history), ('receipt.json', receipt)):
            path = output / name
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, 'w') as f:
                json.dump(data, f, ensure_ascii=False, indent=2, default=str)
        api.set_sec_events_hook(None)
        socket.socket.connect = original_connect
        socket.socket.connect_ex = original_connect_ex
        socket.getaddrinfo = original_getaddrinfo
    if history.get("failure"):
        raise ValueError("Evidence changed during replay")


def main():
    if len(sys.argv) != 3:
        raise SystemExit('Usage: replay_continuous_timeline.py PRIVATE_INPUT_DIR PRIVATE_NEW_OUTPUT_DIR')
    try:
        run(outside(Path(sys.argv[1])), outside(Path(sys.argv[2])))
    except Exception as exc:
        print('Offline replay failed; inspect private artifacts. Error type:', type(exc).__name__, file=sys.stderr)
        return 1
    print('Offline replay complete; private history and price-free receipt saved.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
