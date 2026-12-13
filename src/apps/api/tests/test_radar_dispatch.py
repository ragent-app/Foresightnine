from datetime import datetime, timedelta, timezone
from threading import Event
from time import monotonic, sleep
import os
import subprocess
import sys
from uuid import uuid4

import pytest

import app.main as api
from app.research_radar_scheduler import FilingWatchSubscription
from app.storage import InMemoryDocumentRepository


def test_virtual_clock_backlog_slow_worker_throttle_stop_and_stale_lease(monkeypatch):
    now = [datetime(2026, 1, 1, tzinfo=timezone.utc)]
    monkeypatch.setattr(api.lifecycle_clock, "now", lambda: now[0])
    monkeypatch.setattr(api, "WATCH_SUBSCRIPTIONS", InMemoryDocumentRepository())
    monkeypatch.setattr(api, "RUNTIME_MAINTENANCE_LEASES", InMemoryDocumentRepository())
    monkeypatch.setattr(api, "_RADAR_WORKERS", {})
    release_slow = Event()
    slow_started = Event()
    done = set()
    attempts = {}
    for i in range(25):
        sub = FilingWatchSubscription(subscription_id=f"{i:02}", account_id=f"account-{i}", cik=str(i + 1),
            explicit_watch=True, enabled=True, next_check_at=now[0])
        api.WATCH_SUBSCRIPTIONS.put(sub.subscription_id, sub)

    def worker(sub, name, holder):
        if sub.subscription_id == "00":
            slow_started.set()
            release_slow.wait(5)
        current = api.WATCH_SUBSCRIPTIONS.get(sub.subscription_id)
        if current.enabled:
            attempts[sub.subscription_id] = attempts.get(sub.subscription_id, 0) + 1
            delay = 1 if sub.subscription_id == "01" and attempts[sub.subscription_id] == 1 else 60
            try:
                api._radar_fenced(name, holder, lambda: api.WATCH_SUBSCRIPTIONS.put(sub.subscription_id,
                    current.model_copy(update={"next_check_at": now[0] + timedelta(minutes=delay)})))
            except RuntimeError:
                return
            done.add(sub.subscription_id)
        api._release_maintenance_lease(name, holder_id=holder)

    monkeypatch.setattr(api, "_run_background_radar_subscription", worker)
    try:
        api._run_background_radar_sweep_once()
        assert slow_started.wait(2)
        stopped = api.WATCH_SUBSCRIPTIONS.get("24")
        api.WATCH_SUBSCRIPTIONS.put("24", stopped.model_copy(update={"enabled": False}))
        deadline = monotonic() + 5
        while len(done) < 23 and monotonic() < deadline:
            api._run_background_radar_sweep_once()
            sleep(.005)
        assert len(done) == 23 and "00" not in done and "24" not in done
        now[0] += timedelta(minutes=2)
        deadline = monotonic() + 2
        while attempts.get("01", 0) < 2 and monotonic() < deadline:
            api._run_background_radar_sweep_once()
            sleep(.005)
        assert attempts["01"] == 2
        # An expired worker cannot commit after another worker takes its lease.
        old_holder = api.RUNTIME_MAINTENANCE_LEASES.get("lease:radar_sub:00")["holder_id"]
        now[0] += timedelta(minutes=5)
        new_holder = api._claim_maintenance_lease("radar_sub:00")
        assert new_holder
        with pytest.raises(RuntimeError, match="lease lost"):
            api._radar_fenced("radar_sub:00", old_holder, lambda: None)
    finally:
        release_slow.set()
        deadline = monotonic() + 2
        while api._RADAR_WORKERS and monotonic() < deadline:
            sleep(.005)


@pytest.mark.skipif(not os.getenv("FORESIGHTNINE_DISPOSABLE_POSTGRES_DSN"), reason="isolated PostgreSQL not configured")
def test_postgres_process_claim_and_fenced_recovery():
    task = "radar_sub:test-" + uuid4().hex
    env = dict(os.environ, FORESIGHTNINE_STORAGE_MODE="postgres", FORESIGHTNINE_LOCAL_AUTH_MODE="mock",
        FORESIGHTNINE_POSTGRES_DSN=os.environ["FORESIGHTNINE_DISPOSABLE_POSTGRES_DSN"], RADAR_TEST_TASK=task,
        PYTHONDONTWRITEBYTECODE="1")
    seed = r'''
import os
import app.main as a
from app.research_radar_scheduler import FilingWatchSubscription
sid = os.environ['RADAR_TEST_TASK'].split(':', 1)[1]
sub = FilingWatchSubscription(subscription_id=sid, account_id=sid, cik='1', explicit_watch=True)
a.WATCH_SUBSCRIPTIONS.put(sid, sub)
'''
    subprocess.run([sys.executable, "-c", seed], env=env, check=True, timeout=60)
    claim = "import os; import app.main as a; print(a._claim_maintenance_lease(os.environ['RADAR_TEST_TASK']) or 'NONE')"
    workers = [subprocess.Popen([sys.executable, "-c", claim], env=env, stdout=subprocess.PIPE, text=True) for _ in range(2)]
    claims = [p.communicate(timeout=60)[0].strip() for p in workers]
    assert all(p.returncode == 0 for p in workers)
    assert sum(value != "NONE" for value in claims) == 1
    old = next(value for value in claims if value != "NONE")
    verify = r'''
import os
import app.main as a
from app.research_radar_due import due_subscriptions, current_topic_snapshot
from app.research_continuous import build_initial_continuous_snapshot
from tests.test_continuous_ranking import item
name = os.environ['RADAR_TEST_TASK']
sid = name.split(':', 1)[1]
key = 'lease:' + name
assert sid not in [s.subscription_id for s in due_subscriptions(a.WATCH_SUBSCRIPTIONS, a.lifecycle_clock.now(), 10000, a.RUNTIME_MAINTENANCE_LEASES)]
row = a.RUNTIME_MAINTENANCE_LEASES.get(key)
row['lease_expires_ts'] = 0
a.RUNTIME_MAINTENANCE_LEASES.put(key, row)
new = a._claim_maintenance_lease(name)
assert new and new != os.environ['RADAR_OLD_HOLDER']
try:
    a._radar_fenced(name, os.environ['RADAR_OLD_HOLDER'], lambda: a.CONTINUOUS_RESEARCH_EVENTS.put('stale:' + name, {'invalid': True}))
except RuntimeError:
    pass
else:
    raise AssertionError('expired owner committed')
assert a.CONTINUOUS_RESEARCH_EVENTS.get('stale:' + name) is None
a._radar_fenced(name, new, lambda: a.CONTINUOUS_RESEARCH_EVENTS.put('current:' + name, {'valid': True}))
assert a.CONTINUOUS_RESEARCH_EVENTS.get('current:' + name)['valid']
bundle, price = item('AAA', 100)
snapshot = build_initial_continuous_snapshot(topic_id=sid, account_id=sid, question='test',
    as_of='2026-01-01', candidates=[(bundle, price)])
def check_transaction_visibility():
    a.CONTINUOUS_RESEARCH_SNAPSHOTS.put(snapshot.snapshot_id, snapshot)
    assert current_topic_snapshot(a.CONTINUOUS_RESEARCH_SNAPSHOTS, sid, sid).snapshot_id == snapshot.snapshot_id
a.CONTINUOUS_RESEARCH_EVENTS.with_advisory_lock('test:' + sid, check_transaction_visibility)
a.CONTINUOUS_RESEARCH_SNAPSHOTS.delete(snapshot.snapshot_id)
a.RUNTIME_MAINTENANCE_LEASES.delete(key)
a.CONTINUOUS_RESEARCH_EVENTS.delete('current:' + name)
assert sid in [s.subscription_id for s in due_subscriptions(a.WATCH_SUBSCRIPTIONS, a.lifecycle_clock.now(), 10000, a.RUNTIME_MAINTENANCE_LEASES)]
a.WATCH_SUBSCRIPTIONS.delete(sid)
'''
    subprocess.run([sys.executable, "-c", verify], env={**env, "RADAR_OLD_HOLDER": old}, check=True, timeout=60)
