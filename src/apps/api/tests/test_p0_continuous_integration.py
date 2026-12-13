"""P0 verification tests: radar/cache bug fixes, corporate continuous generalization, fan-out & pure-Web routes."""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
import json
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

import app.main as api
from app.fin_data.adapters.twelve_data import TwelveDataAdapter
from app.research_peer_compare import project_companyfacts_to_snapshot
from app.research_signals import SecEventScanResult, SuppressedEventRecord
from app.research_thesis_ledger import confirm_thesis_ledger_version


def _register(client: TestClient) -> tuple[dict[str, str], str]:
    resp = client.post(
        "/v1/auth/local/register",
        json={"email": f"{uuid4().hex}@example.test", "password": "correct horse battery staple!"},
    )
    assert resp.status_code in (200, 201), resp.text
    body = resp.json()
    return {"Authorization": f"Bearer {body['access_token']}"}, body["account"]["account_id"]


def _seed_corp_snapshot(symbol: str, cik: str, base_rev_q: float, *, growth: float, cutoff: datetime) -> None:
    quarters = [
        ("2024-07-01", "2024-09-30", "2024-10-30"),
        ("2024-10-01", "2024-12-31", "2025-01-30"),
        ("2025-01-01", "2025-03-31", "2025-04-30"),
        ("2025-04-01", "2025-06-30", "2025-07-30"),
        ("2025-07-01", "2025-09-30", "2025-10-30"),
        ("2025-10-01", "2025-12-31", "2026-01-30"),
        ("2026-01-01", "2026-03-31", "2026-04-30"),
        ("2026-04-01", "2026-06-30", "2026-07-30"),
    ]
    rev_rows = []
    oi_rows = []
    ni_rows = []
    ocf_rows = []
    capex_rows = []
    for idx, (st, en, filed) in enumerate(quarters):
        v = base_rev_q * (growth if idx >= 4 else 1.0)
        acc = f"{cik}-26-{idx:06d}"
        rev_rows.append({"start": st, "end": en, "val": v, "filed": filed, "form": "10-Q", "accn": acc})
        oi_rows.append({"start": st, "end": en, "val": v * 0.40, "filed": filed, "form": "10-Q", "accn": acc})
        ni_rows.append({"start": st, "end": en, "val": v * 0.32, "filed": filed, "form": "10-Q", "accn": acc})
        ocf_rows.append({"start": st, "end": en, "val": v * 0.36, "filed": filed, "form": "10-Q", "accn": acc})
        capex_rows.append({"start": st, "end": en, "val": v * 0.04, "filed": filed, "form": "10-Q", "accn": acc})

    bs_row = [{"end": "2026-06-30", "val": 1_000_000_000, "filed": "2026-07-30", "form": "10-Q", "accn": "0000000000-26-000007"}]
    cf_doc: dict[str, Any] = {
        "facts": {
            "us-gaap": {
                "Revenues": {"units": {"USD": rev_rows}},
                "OperatingIncomeLoss": {"units": {"USD": oi_rows}},
                "NetIncomeLoss": {"units": {"USD": ni_rows}},
                "NetCashProvidedByUsedInOperatingActivities": {"units": {"USD": ocf_rows}},
                "PaymentsToAcquirePropertyPlantAndEquipment": {"units": {"USD": capex_rows}},
                "CashAndCashEquivalentsAtCarryingValue": {"units": {"USD": [{"end": "2026-06-30", "val": 20_000_000_000, "filed": "2026-07-30", "form": "10-Q", "accn": "acc"}]}},
                "LongTermDebt": {"units": {"USD": [{"end": "2026-06-30", "val": 8_000_000_000, "filed": "2026-07-30", "form": "10-Q", "accn": "acc"}]}},
                "StockholdersEquity": {"units": {"USD": [{"end": "2026-06-30", "val": 50_000_000_000, "filed": "2026-07-30", "form": "10-Q", "accn": "acc"}]}},
                "WeightedAverageNumberOfDilutedSharesOutstanding": {"units": {"shares": [
                    {"start": st, "end": en, "val": 1_000_000_000, "filed": filed, "form": "10-Q", "accn": f"{cik}-26-{idx:06d}"}
                    for idx, (st, en, filed) in enumerate(quarters)]}},
                "CommonStockDividendsPerShareDeclared": {"units": {"USD/shares": [
                    {"start": st, "end": en, "val": 0, "filed": filed, "form": "10-Q", "accn": f"{cik}-26-{idx:06d}"}
                    for idx, (st, en, filed) in enumerate(quarters)]}},
                "EarningsPerShareDiluted": {"units": {"USD/shares": [{"start": st, "end": en, "val": 1.25 if idx >= 4 else 0.90, "filed": filed, "form": "10-Q", "accn": "acc"} for idx, (st, en, filed) in enumerate(quarters)]}},
            }
        }
    }
    snap = project_companyfacts_to_snapshot(
        cik=cik,
        symbol=symbol,
        company_name=f"{symbol} Corp",
        sic="3674",
        sic_description="Semiconductors",
        latest_periodic_accession=f"0001045810-26-{symbol}",
        latest_periodic_filed_at="2026-07-30",
        companyfacts_doc=cf_doc,
    )
    api.PEER_COMPANY_SNAPSHOTS.put(f"snap:{cik}", snap.model_dump(mode="json"))
    api.PEER_COMPANY_SNAPSHOTS.put(f"sym:{symbol}", {"symbol": symbol, "cik": cik})
    from app.fin_data.adapters.sec_periodic import select_periodic_submissions, store_verified_periodic_selection
    doc = {'filings': {'recent': {'accessionNumber': [f'{cik}-26-000007'], 'form': ['10-Q'],
        'filingDate': ['2026-07-30'], 'acceptanceDateTime': ['2026-07-30T20:00:00Z'],
        'reportDate': ['2026-06-30'], 'primaryDocument': ['filing.htm']}, 'files': []}}
    selection = select_periodic_submissions(cik, doc, as_of=cutoff)
    store_verified_periodic_selection(api.PEER_COMPANY_SNAPSHOTS, cik, cutoff, selection, source_sha256='synthetic-test-source')


def _poll_radar_op(client: TestClient, headers: dict[str, str], op_id: str) -> dict[str, Any]:
    for _ in range(40):
        resp = client.get(f"/v2/research/radar/check-now/{op_id}", headers=headers)
        assert resp.status_code in (200, 201), resp.text
        data = resp.json()
        if data["operation"]["status"] in ("completed", "failed"):
            return data
    raise AssertionError("Radar operation did not finish in time")


@pytest.fixture(autouse=True)
def _clean_state(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("FORESIGHTNINE_LOCAL_AUTH_MODE", "mock")
    monkeypatch.setenv("FORESIGHTNINE_SEC_USER_AGENT", "ForesightNine/1.0 (test@example.com)")
    monkeypatch.setenv("SEC_EDGAR_USER_AGENT", "ForesightNine/1.0 (test@example.com)")
    api.set_sec_events_hook(None)
    api.reset_state()
    yield
    api.set_sec_events_hook(None)
    api.reset_state()


def test_p0_radar_health_reflects_env_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    client = TestClient(api.app)
    headers, _ = _register(client)

    h1 = client.get("/v2/research/radar/health", headers=headers)
    assert h1.status_code == 200, h1.text
    assert h1.json()["maintenance_lease"]["radar_bg_enabled"] is False

    monkeypatch.setenv("FORESIGHTNINE_RADAR_BG_ENABLED", "1")
    h2 = client.get("/v2/research/radar/health", headers=headers)
    assert h2.status_code == 200, h2.text
    assert h2.json()["maintenance_lease"]["radar_bg_enabled"] is True


def test_p0_user_byok_quote_cache_is_owner_isolated_and_deleted_with_account(monkeypatch: pytest.MonkeyPatch) -> None:
    client = TestClient(api.app)
    headers_a, acct_a = _register(client)
    _headers_b, acct_b = _register(client)

    monkeypatch.setattr(
        api,
        "_resolve_market_key",
        lambda account_id, *, policy=None: ("td-byok-key", "user_byok") if account_id == acct_a else (None, None),
    )
    monkeypatch.setattr(
        TwelveDataAdapter,
        "bars",
        lambda self, symbol, **kw: SimpleNamespace(
            status="ok",
            reason=None,
            data=[SimpleNamespace(
                close=Decimal("125.50"), ts_start=datetime(2026, 7, 30, 20, 0, tzinfo=timezone.utc),
                entity_id="NASDAQ:NVDA", adjustment="none",
            )],
        ),
    )

    p_a, dt_a, src_a = api._resolve_peer_quote_usd(
        "NVDA",
        account_id=acct_a,
        as_of=date(2026, 7, 30),
        cache_only=False,
        manual_prices=None,
        policy=api.load_fin_data_policy(),
    )
    assert p_a == Decimal("125.50")
    assert dt_a == "2026-07-30"
    assert src_a == "twelve_data"
    close = api._resolve_peer_close(
        "NVDA", account_id=acct_a, as_of=date(2026, 7, 30), cache_only=True,
        manual_prices=None, policy=api.load_fin_data_policy(),
    )
    assert (close.exchange, close.split_basis) == ("NASDAQ", "unadjusted")
    assert api.PEER_QUOTE_CACHE.get("q:NVDA:2026-07-30") is None

    # Account B must NOT see Account A's user_byok cached quote
    p_b, _dt_b, _src_b = api._resolve_peer_quote_usd(
        "NVDA",
        account_id=acct_b,
        as_of=date(2026, 7, 30),
        cache_only=True,
        manual_prices=None,
        policy=api.load_fin_data_policy(),
    )
    assert p_b is None

    # Account deletion removes owner-scoped PEER_QUOTE_CACHE rows with zero residue
    del_resp = client.delete("/v1/auth/local/account", headers=headers_a)
    assert del_resp.status_code == 200, del_resp.text
    assert api.PEER_QUOTE_CACHE.get(f"q:acct:{acct_a}:NVDA:2026-07-30") is None


def test_p0_manual_radar_earnings_delta_no_nameerror(monkeypatch: pytest.MonkeyPatch) -> None:
    client = TestClient(api.app)
    headers, acct_id = _register(client)

    topic = client.post("/v2/research/topics", headers=headers, json={"question": "Track JPM earnings"}).json()
    tid = topic["topic_id"]

    # Seed confirmed ThesisLedger + locked prior dossier + subscription on earnings_delta
    dossier_dict = {
        "dossier_id": f"dos_{tid}",
        "symbol": "JPM",
        "cik": "0000019617",
        "company_name": "JPMorgan Chase & Co.",
        "period_label": "2025-Q3",
        "locked": True,
        "snapshot": {},
    }
    api.EARNINGS_SQUAD_STATES.put(
        api._squad_state_key(acct_id, tid),
        {"account_id": acct_id, "topic_id": tid, "dossier": dossier_dict},
    )
    draft = api.build_thesis_draft_from_dossier(account_id=acct_id, topic_id=tid, dossier=dossier_dict)
    confirmed = confirm_thesis_ledger_version(
        account_id=acct_id,
        topic_id=tid,
        claims=draft.claims,
        base_draft=draft,
        symbol="JPM",
        cik="0000019617",
        company_name="JPMorgan Chase & Co.",
    )
    api.THESIS_LEDGERS.put(f"{acct_id}:{tid}:v{confirmed.version}", confirmed)

    subscription = client.post("/v2/research/radar/subscriptions", headers=headers, json={
        "topic_id": tid, "cik": "0000019617", "symbol": "JPM", "company_name": "JPMorgan Chase & Co.",
        "enabled": True, "watched_channels": ["earnings_delta"],
    })
    assert subscription.status_code == 200 and subscription.json()["explicit_watch"], subscription.text

    monkeypatch.setattr(
        api,
        "scan_sec_material_events",
        lambda *a, **kw: (
            SecEventScanResult(
                entity_id="cik:0000019617",
                cik="0000019617",
                symbol="JPM",
                suppressed_events=[
                    SuppressedEventRecord(
                        accession="0000019617-26-000111",
                        form="8-K",
                        filed_at="2026-01-13",
                        category="material_8k",
                        suppression_reason="routed_to_earnings_engine",
                    )
                ],
            ),
            {},
        ),
    )
    monkeypatch.setattr(api, "_build_bank_delta_inputs", lambda **kw: ({"rotce_pct": "18.5"}, "JPM 4Q25 release text"))

    class _FakeDiff:
        accession = "0000019617-26-000111"
        headline = "[JPM] Q4 ROTCE 18.5%"
        summary = "Delta review ran cleanly without NameError."
        impact_level = "medium"
        direction = "neutral"
        def model_dump(self, mode: str = "json") -> dict[str, Any]:
            return {"summary": self.summary}

    import app.research_delta_review as rdr
    monkeypatch.setattr(rdr, "run_earnings_delta_review", lambda **kw: _FakeDiff())
    from app.research_radar_scheduler import ChangeInboxItem
    monkeypatch.setattr(
        rdr,
        "build_inbox_item_from_delta_review",
        lambda *, account_id, subscription, diff: ChangeInboxItem(
            account_id=account_id,
            topic_id=subscription.topic_id,
            cik=subscription.cik,
            symbol=subscription.symbol,
            company_name=subscription.company_name,
            source_channel="earnings_delta",
            event_thread_key=f"earn:{subscription.cik}:{diff.accession}",
            accession=diff.accession,
            headline=diff.headline,
            summary=diff.summary,
            impact_level="medium",
            direction="neutral",
            has_confirmed_ledger=True,
        ),
    )

    op_resp = client.post(
        "/v2/research/radar/check-now",
        headers={**headers, "Idempotency-Key": uuid4().hex},
        json={},
    )
    assert op_resp.status_code == 202, op_resp.text
    res = _poll_radar_op(client, headers, op_resp.json()["operation"]["operation_id"])
    assert res["operation"]["status"] == "completed", res
    assert res["sweep"]["inbox_items_created"] >= 1


def test_p0_corporate_launch_check_now_multi_topic_tracking_radar_flip_and_ledger_draft(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.research_clock import exchange_session, last_completed_session
    cutoff = datetime.now(timezone.utc)
    session = last_completed_session(cutoff, exchange_session("NYSE")).isoformat()
    monkeypatch.setattr(api.lifecycle_clock, 'now', lambda: cutoff)
    client = TestClient(api.app)
    headers, acct_id = _register(client)

    _seed_corp_snapshot("NVDA", "0001045810", 25_000_000_000, growth=1.45, cutoff=cutoff)
    _seed_corp_snapshot("AMD", "0000002488", 10_000_000_000, growth=1.15, cutoff=cutoff)

    # Hold a market session fixed. User-entered prices must not seed live tracking.
    original_close = api._resolve_peer_close
    monkeypatch.setattr(api, "_resolve_peer_close", lambda symbol, **kw:
        original_close(symbol, **kw) if kw.get("manual_prices") else
        api._PeerClose(Decimal("120" if symbol == "NVDA" else "150"), session, "fixture_market", "NASDAQ", "split_adjusted"))
    # 1. Pure-Web Corporate Launch
    launch_resp = client.post(
        "/v2/research/continuous/launch",
        headers=headers,
        json={
            "symbols": ["NVDA", "AMD"],
            "horizon_months": 12,
            "cache_only": True,
        },
    )
    assert launch_resp.status_code == 200, launch_resp.text
    launched = launch_resp.json()
    tid1 = launched["topic"]["topic_id"]
    snap_t0 = launched["snapshot"]
    assert snap_t0["candidates"][0]["fact_bundle"]["valuation_model"] == "corp_fcf_total_return_v1"
    assert not snap_t0["is_simulated"]
    assert snap_t0["comparison_status"] == "complete", snap_t0["comparison_issues"]
    assert len(snap_t0["flip_conditions"]) >= 1
    second_sym = snap_t0["ranking_order"][1]
    second_flip = next(f for f in snap_t0["flip_conditions"] if f["target_symbol"] == second_sym)
    breached_px = str((Decimal(second_flip["threshold_value"]) - Decimal("2.00")).quantize(Decimal("0.01")))

    # 2. Check-now manual price update on Topic 1 (then check another Topic 2 sharing same CIKs)
    chk_resp = client.post(
        f"/v2/research/topics/{tid1}/continuous/check-now",
        headers=headers,
        json={"manual_prices": {"NVDA": "120.00", "AMD": "149.00"}, "cache_only": True},
    )
    assert chk_resp.status_code == 200, chk_resp.text
    assert chk_resp.json()["snapshot"]["is_simulated"]
    assert client.get(f"/v2/research/topics/{tid1}/continuous/snapshots", headers=headers).json()["latest_snapshot_id"] == snap_t0["snapshot_id"]

    launch_2 = client.post(
        "/v2/research/continuous/launch",
        headers=headers,
        json={
            "symbols": ["NVDA", "AMD"],
            "horizon_months": 24,
            "cache_only": True,
        },
    )
    assert launch_2.status_code == 200, launch_2.text
    tid2 = launch_2.json()["topic"]["topic_id"]

    # 3. Multi-topic tracking preserves topic_ids without overwriting/disabling sibling topics
    tr1 = client.post(f"/v2/research/topics/{tid1}/continuous/tracking", headers=headers, json={"enabled": True})
    assert tr1.status_code == 200, tr1.text
    tr2 = client.post(f"/v2/research/topics/{tid2}/continuous/tracking", headers=headers, json={"enabled": True})
    assert tr2.status_code == 200, tr2.text

    sub_ids = tr2.json()["subscription_ids"]
    assert len(sub_ids) == 2
    for sid in sub_ids:
        sub_obj = api.WATCH_SUBSCRIPTIONS.get(sid)
        assert sub_obj is not None and tid1 in sub_obj.topic_ids and tid2 in sub_obj.topic_ids

    pause2 = client.post(f"/v2/research/topics/{tid2}/continuous/tracking", headers=headers, json={"enabled": False})
    assert pause2.status_code == 200, pause2.text
    for sid in sub_ids:
        sub_obj = api.WATCH_SUBSCRIPTIONS.get(sid)
        assert sub_obj is not None and sub_obj.enabled is True and sub_obj.topic_ids == [tid1]

    # 4. Thesis-Ledger Draft fallback works for BOTH Continuous Topic and general plain Topic
    draft_cont = client.post(f"/v2/research/topics/{tid1}/thesis-ledger/draft", headers=headers, json={})
    assert draft_cont.status_code == 200, draft_cont.text
    assert len(draft_cont.json()["claims"]) >= 1

    plain_topic = client.post("/v2/research/topics", headers=headers, json={"question": "Evaluate MSFT Azure durability"}).json()
    draft_plain = client.post(f"/v2/research/topics/{plain_topic['topic_id']}/thesis-ledger/draft", headers=headers, json={})
    assert draft_plain.status_code == 200, draft_plain.text
    assert len(draft_plain.json()["claims"]) >= 1

    # 5. Radar sweep with ZERO new SEC filings detects 0-LLM price flip breach and emits Inbox item with snapshot_id
    monkeypatch.setattr(api, "scan_sec_material_events", lambda *a, **kw: (SecEventScanResult(entity_id=f"cik:{a[0]}", cik=a[0]), {}))
    api.set_sec_events_hook(
        {
            "cache_only": True,
            "quote_resolver": lambda sym, _dt: (
                (Decimal(breached_px) if sym == second_sym else Decimal("120.00" if sym == "NVDA" else "150.00")),
                session,
                "fixture_market", "NASDAQ", "split_adjusted",
            ),
        }
    )

    radar_op = client.post(
        "/v2/research/radar/check-now",
        headers={**headers, "Idempotency-Key": uuid4().hex},
        json={},
    )
    assert radar_op.status_code == 202, radar_op.text
    radar_res = _poll_radar_op(client, headers, radar_op.json()["operation"]["operation_id"])
    assert radar_res["operation"]["status"] == "completed", radar_res
    assert radar_res["sweep"]["inbox_items_created"] >= 1

    inbox_resp = client.get("/v2/research/inbox", headers=headers)
    assert inbox_resp.status_code == 200, inbox_resp.text
    matched = [it for it in inbox_resp.json()["items"] if it.get("topic_id") == tid1 and it.get("snapshot_id")]
    assert len(matched) >= 1
    assert matched[0]["snapshot_id"] != snap_t0["snapshot_id"]
