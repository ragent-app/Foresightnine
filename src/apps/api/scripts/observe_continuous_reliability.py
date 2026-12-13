"""Bounded, real-network observation of the app's own scheduler. No manual trigger.

Run with PYTHONPATH=. and a loopback FORESIGHTNINE_DISPOSABLE_POSTGRES_DSN.
Creates a fresh, random test database. Use only on a temporary server. Supply
approved SEC contact/market configuration and an external private output folder.
The shared meter also bounds a recovery run in that folder.
"""
from collections import Counter
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import sys
import threading
import time
from urllib.parse import urlsplit
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

SEC_ONLY = "--sec-only" in sys.argv
CIKS = ({"WMT": "0000104169", "NKE": "0000320187"} if SEC_ONLY else {"KO": "0000021344", "MSFT": "0000789019"})
HELD, WATCHED = CIKS
SEC = {"data.sec.gov", "www.sec.gov", "efts.sec.gov"}
CAP = {"sec": 240, "daily": 0} if SEC_ONLY else {"sec": 220, "daily": 4}


def now():
    return datetime.now(timezone.utc).isoformat()


def main(directory):
    if directory.is_relative_to(Path(__file__).resolve().parents[4]):
        raise ValueError("Private output must be external")
    directory.mkdir(exist_ok=True, mode=0o700)
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    admin = os.environ["FORESIGHTNINE_DISPOSABLE_POSTGRES_DSN"]
    params = conninfo_to_dict(admin)
    if params.get("host") != "127.0.0.1" or params.get("hostaddr") or params.get("service"):
        raise ValueError("Use a disposable loopback server")
    database = "observation_" + uuid4().hex
    with psycopg.connect(admin, autocommit=True) as cx:
        cx.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))
    dsn = make_conninfo(admin, dbname=database)
    with psycopg.connect(dsn) as cx:
        for migration in sorted((Path(__file__).resolve().parents[3] / "infra/migrations").glob("*.sql")):
            cx.execute(migration.read_text())
    for key in list(os.environ):
        if key.startswith("FORESIGHTNINE_") and key not in (
            "FORESIGHTNINE_TWELVEDATA_API_KEY", "FORESIGHTNINE_FIN_DATA_POLICY", "FORESIGHTNINE_SEC_USER_AGENT"
        ):
            del os.environ[key]
    os.environ.update(FORESIGHTNINE_STORAGE_MODE="postgres", FORESIGHTNINE_POSTGRES_DSN=dsn,
                      FORESIGHTNINE_RADAR_BG_ENABLED="1", FORESIGHTNINE_RADAR_BG_INTERVAL_SECONDS="30",
                      FORESIGHTNINE_LOCAL_AUTH_MODE="mock", FORESIGHTNINE_GDELT_ENABLED="0")
    from fastapi.testclient import TestClient
    from app import main as api, openai_compatible as transport
    from app.fin_data.adapters.sec_events.pacing import sec_get_json, SecPacingLimiter, sec_request_kind

    meter = directory / "calls.jsonl"
    meter.touch()
    counts = Counter(json.loads(x)["provider"] for x in meter.read_text().splitlines())
    phase = "baseline"
    wire = transport._execute_binary_transport
    lock = threading.Lock()
    last_request = 0.
    denied = Counter()
    blocked = 0
    def measured(method, url, *args, **kwargs):
        nonlocal last_request, blocked
        u = urlsplit(url)
        provider = "sec" if u.hostname in SEC else "daily" if (
            u.hostname == "api.twelvedata.com" and u.path == "/time_series") else None
        if not provider or method != "GET" or u.scheme != "https":
            blocked += 1
            raise transport._TransportFailure("Outside observation")
        with lock:
            if counts[provider] >= CAP[provider] - (2 if provider == "sec" and phase != "final" else 0):
                denied[provider] += 1
                raise transport._TransportFailure("Observation budget reached")
            if provider == "sec":
                time.sleep(max(0., last_request + .225 - time.monotonic()))
                last_request = time.monotonic()
            counts[provider] += 1
            with meter.open("a") as f:
                f.write(json.dumps({"provider": provider, "phase": phase, "started": now()}) + "\n")
        status = 0
        try:
            response = wire(method, url, *args, **kwargs)
            status = response.status_code
            return response
        finally:
            with (directory / "responses.jsonl").open("a") as f:
                kind = sec_request_kind(url) if provider == "sec" else "daily"
                f.write(json.dumps({"provider": provider, "phase": phase, "kind": kind,
                                    "status": status, "end": now()}) + "\n")
    transport._execute_binary_transport = measured
    ua, valid = api._configured_sec_user_agent()
    if not valid:
        raise ValueError("No valid SEC contact")
    limiter = SecPacingLimiter(rate_per_sec=4, burst=1)
    def index():
        result = {}
        for symbol, cik in CIKS.items():
            doc, _ = sec_get_json(f"https://data.sec.gov/submissions/CIK{cik}.json", category="filings",
                                  user_agent=ua, limiter=limiter, policy=api.load_fin_data_policy(), large=True)
            rows = doc["filings"]["recent"]
            result[symbol] = dict(zip(rows["accessionNumber"], rows["form"]))
        return result

    client = TestClient(api.app)
    def req(method, path, **body):
        resp = client.request(method, path, **({"json": body} if body else {}))
        if not resp.is_success:
            raise RuntimeError(f"Endpoint {path.rsplit('/', 1)[-1]} returned {resp.status_code}")
        return resp.json()
    auth = req("POST", "/v1/auth/local/register", email=f"{uuid4().hex}@example.test", password=uuid4().hex)
    client.headers["Authorization"] = "Bearer " + auth["access_token"]
    account = auth["account"]["account_id"]
    before = index()
    phase = "initial"
    topics = []
    def launch(symbols, question):
        response = req("POST", "/v2/research/continuous/launch", symbols=symbols, question=question,
                       controls={"max_model_calls": 0, "max_total_tokens": 0})
        topic = response["topic"]["topic_id"]
        req("POST", f"/v2/research/topics/{topic}/continuous/tracking", enabled=True, check_interval_minutes=5)
        topics.append(topic)
        print("topic", len(topics), response["snapshot"]["comparison_status"], flush=True)
    launch(list(CIKS), "比较 WMT 与 NKE 的分红是否安全" if SEC_ONLY else "比较 KO 与 MSFT 的投资价值")
    launch([HELD], "WMT 的营收同比是多少" if SEC_ONLY else "KO 的分红是否安全")
    req("PUT", "/v2/research/portfolio", mode="real", auto_watch=True, cache_only=True,
        positions=[dict(symbol=HELD, issuer_id=CIKS[HELD], company_name=HELD, weight_pct="10", is_watchlist=False)])
    req("POST", "/v2/research/radar/subscriptions", cik=CIKS[WATCHED], symbol=WATCHED, enabled=True,
        watched_channels=["v1_events", "earnings_delta"], check_interval_minutes=5)
    def histories():
        return [req("GET", f"/v2/research/topics/{t}/continuous/snapshots") for t in topics]
    baseline = histories()
    phase = "scheduled"
    observe_start = now()
    print("waiting for natural check", dict(counts), flush=True)
    first_read = {}
    expected_rounds = 2 if SEC_ONLY else 1
    sub_ids = {s.subscription_id for s in api._account_subscriptions(account) if s.enabled}
    observed = {sid: set() for sid in sub_ids}
    with client:
        until = time.monotonic() + (480 if SEC_ONLY else 180)
        while time.monotonic() < until:
            time.sleep(3)
            inbox = req("GET", "/v2/research/inbox")
            for item in inbox.get("items", []):
                first_read.setdefault(item["inbox_item_id"], now())
            for sid in sub_ids:
                lease = api.RUNTIME_MAINTENANCE_LEASES.get("lease:radar_sub:" + sid) or {}
                if lease.get("last_completed_at") and lease.get("last_processed_count"):
                    observed[sid].add(str(lease["last_completed_at"]))
            if len(sub_ids) == len(CIKS) and all(len(rounds) >= expected_rounds for rounds in observed.values()):
                break
        final = histories()
        health = req("GET", "/v2/research/radar/health")
        end = now()
    phase = "final"
    after = index()
    new = {s: sorted(after[s][k] for k in after[s].keys() - before[s].keys()) for s in CIKS}
    receipts = [v for k, v in api.CONTINUOUS_RESEARCH_EVENTS.items() if k.startswith(f"radar_receipt:{account}:")]
    events = []
    for i in inbox.get("items", []):
        if not i.get("snapshot_id"):
            continue
        match = next((s for h in final for s in h["snapshots"] if s["snapshot_id"] == i["snapshot_id"]), None)
        events.append({"link_ok": bool(match and match["topic_id"] == i["topic_id"]
                                        and match.get("parent_snapshot_id") == i.get("parent_snapshot_id")),
                       "published_at": i["created_at"], "first_seen_at": first_read[i["inbox_item_id"]]})
    def describe(h):
        s = h["latest_snapshot"]
        return dict(versions=len(h["snapshots"]), goal=s["task"]["goal"], comparison=s["comparison_status"],
                    sources={c["symbol"]+"/"+c["kind"]: c["status"] for c in h["source_checks"]},
                    reasons=h["tracking_reasons"])
    outcomes = [json.loads(x) for x in (directory/"responses.jsonl").read_text().splitlines()]
    summary = dict(start=observe_start, end=end, new_filings=new, initial=list(map(describe, baseline)),
        final=list(map(describe, final)), checked=sum(map(len, observed.values())), rounds=sorted(map(len, observed.values())), raw_cards=len(inbox["items"])-len(events),
        topic_alerts=events, subscriptions=health["enabled_subscriptions"], receipts=[
            {k: v for k, v in r.items() if k != "account_id"} for r in receipts],
        requests=dict(counts), by_phase=dict(Counter(f"{o['phase']}/{o['provider']}/{o['status']}" for o in outcomes)),
        by_source=dict(Counter(f"{o['phase']}/{o.get('kind', 'unclassified')}/{o['status']}" for o in outcomes)),
        budget_denied=dict(denied), outside_provider_blocked=blocked, model_calls=0, billed_cost=None)
    with (directory/"observation.json").open("x") as f:
        json.dump(summary, f, indent=2)
    print("observation saved", dict(counts), flush=True)
    return 0 if receipts and summary["checked"] == len(CIKS) * expected_rounds else 1


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]).resolve()))
