"""Create one T0 through the normal API and store local-only session/evidence.

Run against cross-industry-replay-api.py after all implementation is loaded.
Set QA_API_PORT and QA_OUTPUT_DIR (outside the repository). Responses contain
licensed quotes; never print or commit these files. A later check must reuse
this running API process, account and topic rather than creating another T0.
"""
import json
import os
from pathlib import Path
from urllib.request import Request, urlopen
from uuid import uuid4

root = Path(__file__).resolve().parents[4]
out = Path(os.environ['QA_OUTPUT_DIR']).resolve()
if out.is_relative_to(root):
    raise SystemExit('QA_OUTPUT_DIR must be outside the repository')
out.mkdir(parents=True, exist_ok=True, mode=0o700)
base = 'http://127.0.0.1:' + os.environ.get('QA_API_PORT', '19074')


def post(path, payload, token=None):
    headers = {'Content-Type': 'application/json'}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    request = Request(base + path, json.dumps(payload).encode(), headers)
    with urlopen(request, timeout=120) as response:
        return json.load(response)


def save(name, obj):
    fd = os.open(out / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(obj, stream)


auth = post('/v1/auth/local/register', {
    'email': uuid4().hex + '@example.test', 'password': 'correct horse battery staple!'})
save('auth.json', auth)
launch = post('/v2/research/continuous/launch', {
    'symbols': ['JPM', 'MSFT'], 'as_of': '2025-11-05T16:30:00-05:00',
    'horizon_months': 12,
    'question': 'Compare JPM and MSFT over a 12-month holding horizon using available filings and same-day closing prices.',
}, auth['access_token'])
save('t0.json', launch)
save('session.json', {'token': auth['access_token'], 'topic_id': launch['topic']['topic_id'],
                      'snapshot_id': launch['snapshot']['snapshot_id']})
print('T0 created; restricted auth, session and full response saved to', out)
