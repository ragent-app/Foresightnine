"""Online API tests for V5 Supply-Chain Readthrough & Phase D Manual Portfolio Exposure."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import time
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

import app.main as api
from app.research_signals import SecEventScanResult


def _register(client: TestClient) -> tuple[dict[str, str], str]:
    resp = client.post(
        "/v1/auth/local/register",
        json={"email": f"{uuid4().hex}@example.test", "password": "correct horse battery staple!"},
    )
    assert resp.status_code in (200, 201), resp.text
    body = resp.json()
    return {"Authorization": f"Bearer {body['access_token']}"}, body["account"]["account_id"]


@pytest.fixture(autouse=True)
def _clean_state(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FORESIGHTNINE_LOCAL_AUTH_MODE", "mock")
    monkeypatch.setenv("FORESIGHTNINE_SEC_USER_AGENT", "ForesightNine/1.0 (test@example.com)")
    api.set_sec_events_hook(None)
    api.reset_state()
    yield
    api.set_sec_events_hook(None)
    api.reset_state()


def _capex_anchor(
    *,
    accession: str,
    filed_date: str,
    accepted_at: str,
    amount: str,
) -> dict[str, object]:
    text = f"Capital expenditure guidance for storage units is USD {amount} million for calendar year 2023."
    acc_nodash = accession.replace("-", "")
    return {
        "cik": "2",
        "accession": accession,
        "form": "8-K",
        "filed_date": filed_date,
        "accepted_at": accepted_at,
        "source_url": f"https://www.sec.gov/Archives/edgar/data/2/{acc_nodash}/guidance.htm",
        "content": text,
        "start": 0,
        "end": len(text),
        "quote": text,
        "fiscal_year": 2023,
        "period_start": "2023-01-01",
        "period_end": "2023-12-31",
        "reporting_currency": "USD",
    }


def test_portfolio_crud_validation_concurrency_isolation_and_delete() -> None:
    client = TestClient(api.app)
    headers_a, acct_a = _register(client)
    headers_b, _acct_b = _register(client)

    # Empty initial portfolio
    r0 = client.get("/v2/research/portfolio?mode=real", headers=headers_a)
    assert r0.status_code == 200 and r0.json() is None

    # Reject sum > 100% and duplicate securities
    r_bad_sum = client.put(
        "/v2/research/portfolio",
        headers=headers_a,
        json={
            "mode": "real",
            "cache_only": True,
            "positions": [
                {"symbol": "AAA", "issuer_id": "1", "weight_pct": "60"},
                {"symbol": "BBB", "issuer_id": "2", "weight_pct": "50"},
            ],
        },
    )
    assert r_bad_sum.status_code == 422

    r_dup = client.put(
        "/v2/research/portfolio",
        headers=headers_a,
        json={
            "mode": "real",
            "cache_only": True,
            "positions": [
                {"symbol": "AAA", "weight_pct": "10"},
                {"symbol": "AAA", "weight_pct": "20"},
            ],
        },
    )
    assert r_dup.status_code == 422

    # Save v1 real with watchlist (None), explicit zero ("0"), and weighted positions
    v1 = client.put(
        "/v2/research/portfolio",
        headers=headers_a,
        json={
            "mode": "real",
            "cache_only": True,
            "effective_at": "2023-05-01T00:00:00Z",
            "positions": [
                {"symbol": "AAA", "security_id": "EXAMPLE:A", "issuer_id": "1", "weight_pct": "30", "holding_thesis": "Wafer leader"},
                {"symbol": "BBB", "security_id": "EXAMPLE:B", "issuer_id": "1", "weight_pct": "15"},
                {"symbol": "CCC", "security_id": "EXAMPLE:C", "issuer_id": "3", "weight_pct": "20"},
                {"symbol": "DDD", "security_id": "EXAMPLE:D", "issuer_id": "4", "weight_pct": None},
                {"symbol": "EEE", "security_id": "EXAMPLE:E", "issuer_id": "5", "weight_pct": "0"},
                {"symbol": "FFF", "security_id": "EXAMPLE:F", "issuer_id": "6", "is_watchlist": False, "holding_thesis": "Valuation supports holding"},
            ],
        },
    )
    assert v1.status_code == 200, v1.text
    v1_body = v1.json()
    assert v1_body["version"] == 1
    assert v1_body["input_weight_pct"] == "65"
    assert v1_body["unallocated_pct"] == "35"
    by_sec = {p["security_id"]: p for p in v1_body["positions"]}
    assert by_sec["EXAMPLE:D"]["is_watchlist"] is True and by_sec["EXAMPLE:D"].get("weight_pct") is None
    assert by_sec["EXAMPLE:E"]["is_watchlist"] is False and by_sec["EXAMPLE:E"]["weight_pct"] == "0"
    saved = client.get("/v2/research/portfolio?mode=real", headers=headers_a).json()
    unknown = next(p for p in saved["positions"] if p["security_id"] == "EXAMPLE:F")
    assert unknown["is_watchlist"] is False and unknown.get("weight_pct") is None
    assert unknown["holding_thesis"] == "Valuation supports holding"
    exposure = client.get("/v2/research/portfolio/exposure?mode=real", headers=headers_a).json()
    assert exposure["input_weight_pct"] == "65"
    assert next(p for p in exposure["positions"] if p["security_id"] == "EXAMPLE:F")["is_watchlist"] is False

    # Optimistic concurrency conflict -> 409
    r_conflict = client.put(
        "/v2/research/portfolio",
        headers=headers_a,
        json={
            "mode": "real",
            "cache_only": True,
            "expected_version": 99,
            "positions": [{"symbol": "AAA", "weight_pct": "10"}],
        },
    )
    assert r_conflict.status_code == 409

    # Simulation portfolio isolated from real
    sim = client.put(
        "/v2/research/portfolio",
        headers=headers_a,
        json={"mode": "simulation", "cache_only": True, "positions": [{"symbol": "SIM", "weight_pct": "80"}]},
    )
    assert sim.status_code == 200
    assert sim.json()["version"] == 1
    assert client.get("/v2/research/portfolio?mode=real", headers=headers_a).json()["version"] == 1

    # Cross-account isolation + zero-residue account delete
    assert client.get("/v2/research/portfolio?mode=real", headers=headers_b).json() is None
    del_resp = client.delete("/v1/auth/local/account", headers=headers_a)
    assert del_resp.status_code == 200
    assert [k for k, _v in api.PORTFOLIO_SNAPSHOTS.items() if acct_a in k] == []


def test_v5_supply_chain_scan_readthrough_exposure_replay_and_radar_retraction(monkeypatch: pytest.MonkeyPatch) -> None:
    client = TestClient(api.app)
    headers_a, acct_a = _register(client)

    # Seed simulation portfolio with supplier Alpha and verify real-only Inbox behavior
    client.put(
        "/v2/research/portfolio",
        headers=headers_a,
        json={
            "mode": "simulation",
            "cache_only": True,
            "positions": [{"symbol": "ALFA", "security_id": "EXAMPLE:A", "issuer_id": "1", "weight_pct": "50"}],
        },
    )

    ten_k_text = "Item 1. Business\n\nWe use suppliers such as Alpha to produce our storage units.\n\nItem 1A. Risk Factors\n\nRisk disclosure."
    api.set_sec_events_hook(
        {
            "cache_only": True,
            "supply_chain_10k_loader": lambda **kw: {
                "accession": "0000000002-23-000001",
                "form": "10-K",
                "filed_date": "2023-01-02",
                "accepted_at": "2023-01-02T17:00:00Z",
                "source_url": "https://www.sec.gov/Archives/edgar/data/2/000000000223000001/annual.htm",
                "content": ten_k_text,
            },
        }
    )

    # 1. Scan customer 10-K for named supplier
    scan_resp = client.post(
        "/v2/research/supply-chain/scan",
        headers=headers_a,
        json={
            "customer_cik": "2",
            "customer_symbol": "CUST",
            "aliases": [{"name": "Alpha", "cik": "1", "known_at": "2022-01-01T00:00:00Z"}],
            "as_of": "2024-01-01T00:00:00Z",
        },
    )
    assert scan_resp.status_code == 200, scan_resp.text
    scan_body = scan_resp.json()
    assert len(scan_body["relationships"]) == 1
    assert scan_body["relationships"][0]["supplier_cik"] == "0000000001"
    assert scan_body["relationships"][0]["product"] == "storage units"

    # 2. Evaluate CapEx readthrough (while account A only has simulation portfolio -> 0 Inbox alerts)
    eval_payload = {
        "supplier_cik": "1",
        "supplier_symbol": "ALFA",
        "customer_cik": "2",
        "customer_symbol": "CUST",
        "product": "storage units",
        "previous": _capex_anchor(
            accession="0000000002-23-000002",
            filed_date="2023-02-01",
            accepted_at="2023-02-01T17:00:00Z",
            amount="100",
        ),
        "current": _capex_anchor(
            accession="0000000002-23-000003",
            filed_date="2023-04-01",
            accepted_at="2023-04-01T17:00:00Z",
            amount="120",
        ),
        "as_of": "2024-01-01T00:00:00Z",
    }
    ev_resp = client.post("/v2/research/supply-chain/readthrough/evaluate", headers=headers_a, json=eval_payload)
    assert ev_resp.status_code == 200, ev_resp.text
    ev_body = ev_resp.json()
    assert ev_body["readthrough"] is not None
    assert ev_body["readthrough"]["change"] == "20"
    assert ev_body.get("inbox_item_id") is None  # simulation portfolio never creates real Inbox alerts
    assert client.get("/v2/research/inbox", headers=headers_a).json()["total_count"] == 0

    # 3. Put A2 real portfolio: 30% + 15% on supplier Alpha ("1"), 20% unknown ("3"), watchlist ("4") -> 35% unallocated
    # Seed 1 verified direct red-flag diagnostic on EXAMPLE:A (and duplicate diagnostic to confirm deduplication)
    for ev_id in ("flag_rev_acc_1", "flag_rev_acc_2"):
        api.PORTFOLIO_DIAGNOSTICS.put(
            f"{acct_a}:diag:{ev_id}",
            {
                "account_id": acct_a,
                "mode": "real",
                "event_id": ev_id,
                "scope": "security",
                "subject_id": "EXAMPLE:A",
                "version": 1,
                "known_at": "2023-05-01T00:00:00Z",
                "effective_at": "2023-05-01T00:00:00Z",
                "checked": True,
                "red_flag": True,
                "evidence_refs": ["ref_diag_a"],
                "sources": [
                    {
                        "ref_id": "ref_diag_a",
                        "source_id": "https://www.sec.gov/Archives/edgar/data/1/000000000123000001/a10q.htm",
                        "location": "0000000001-23-000001 chars=0:10",
                        "public_at": "2023-05-01T00:00:00Z",
                        "known_at": "2023-05-01T00:00:00Z",
                        "research_allowed": True,
                        "display_allowed": True,
                        "verified": True,
                    }
                ],
            },
        )

    real_put = client.put(
        "/v2/research/portfolio",
        headers=headers_a,
        json={
            "mode": "real",
            "cache_only": True,
            "auto_watch": True,
            "effective_at": "2023-05-01T00:00:00Z",
            "positions": [
                {"symbol": "ALFA", "security_id": "EXAMPLE:A", "issuer_id": "1", "weight_pct": "30", "holding_thesis": "Core wafer vendor"},
                {"symbol": "ALFB", "security_id": "EXAMPLE:B", "issuer_id": "1", "weight_pct": "15"},
                {"symbol": "UNKN", "security_id": "EXAMPLE:C", "issuer_id": "3", "weight_pct": "20"},
                {"symbol": "WTCH", "security_id": "EXAMPLE:D", "issuer_id": "4", "weight_pct": None},
            ],
        },
    )
    assert real_put.status_code == 200, real_put.text

    # 4. Verify A2 arithmetic + point-in-time replay
    exp_now = client.get("/v2/research/portfolio/exposure?mode=real", headers=headers_a)
    assert exp_now.status_code == 200, exp_now.text
    eb = exp_now.json()
    assert eb["input_weight_pct"] == "65"
    assert eb["red_flag_pct"] == "30"
    assert eb["unallocated_pct"] == "35"
    assert len(eb["factor_exposures"]) == 1
    assert eb["factor_exposures"][0]["weight_pct"] == "45"
    assert sorted(eb["factor_exposures"][0]["affected_security_ids"]) == ["EXAMPLE:A", "EXAMPLE:B"]

    # Replay prior to 2023-05-01 -> no snapshot yet
    exp_before_snap = client.get("/v2/research/portfolio/exposure?mode=real&as_of=2023-04-02T00:00:00Z", headers=headers_a)
    assert exp_before_snap.status_code == 200 and exp_before_snap.json()["has_snapshot"] is False

    # Replay company readthrough endpoint at point-in-time (prior to CapEx disclosure vs current)
    comp_before = client.get("/v2/research/companies/0000000001/readthrough?as_of=2023-03-01T00:00:00Z", headers=headers_a)
    assert comp_before.status_code == 200 and comp_before.json()["readthroughs"] == []
    comp_after = client.get("/v2/research/companies/0000000001/readthrough", headers=headers_a)
    assert comp_after.status_code == 200 and len(comp_after.json()["readthroughs"]) == 1

    # 5. Radar sweep projects verified readthrough into Change Inbox and deduplicates on repeat sweep
    import app.fin_data.adapters.sec_events.pacing as pacing

    monkeypatch.setattr(pacing, "fetch_company_submissions", lambda *a, **kw: None)
    monkeypatch.setattr(
        api,
        "scan_sec_material_events",
        lambda *a, **kw: (SecEventScanResult(entity_id=f"cik:{a[0]}", cik=a[0]), {}),
    )
    op1 = client.post(
        "/v2/research/radar/check-now",
        headers={**headers_a, "Idempotency-Key": uuid4().hex},
        json={},
    )
    assert op1.status_code == 202, op1.text
    done_st = None
    for _ in range(60):
        st = client.get(f"/v2/research/radar/check-now/{op1.json()['operation']['operation_id']}", headers=headers_a).json()
        if st["operation"]["status"] in ("completed", "failed"):
            done_st = st
            break
        time.sleep(0.02)
    assert done_st is not None and done_st["operation"]["status"] == "completed", done_st
    assert done_st["sweep"]["inbox_items_created"] >= 1

    inbox_items = client.get("/v2/research/inbox", headers=headers_a).json()["items"]
    sc_items = [it for it in inbox_items if it["source_channel"] == "supply_chain_readthrough"]
    assert len(sc_items) == 1
    assert sc_items[0]["impact_level"] == "high"  # 45% >= 20% and +20% >= 15%
    assert sc_items[0]["scorecard_diff"]["supply_chain_readthrough"]["affected_weight_pct"] == "45"
    assert sc_items[0]["scorecard_diff"]["supply_chain_readthrough"]["affected_holding_theses"] == ["Core wafer vendor"]

    # Repeat sweep -> idempotent folding, count remains 1
    op2 = client.post(
        "/v2/research/radar/check-now",
        headers={**headers_a, "Idempotency-Key": uuid4().hex},
        json={},
    )
    assert op2.status_code == 202
    for _ in range(60):
        st2 = client.get(f"/v2/research/radar/check-now/{op2.json()['operation']['operation_id']}", headers=headers_a).json()
        if st2["operation"]["status"] in ("completed", "failed"):
            break
        time.sleep(0.02)
    assert len([it for it in client.get("/v2/research/inbox", headers=headers_a).json()["items"] if it["source_channel"] == "supply_chain_readthrough"]) == 1

    # 6. Retraction lowers exposure to 0 and lowers Inbox severity instead of freezing at high
    ret_resp = client.post(
        "/v2/research/supply-chain/readthrough/evaluate",
        headers=headers_a,
        json={**eval_payload, "retract": True},
    )
    assert ret_resp.status_code == 200, ret_resp.text
    assert ret_resp.json()["readthrough"]["active"] is False

    exp_retracted = client.get("/v2/research/portfolio/exposure?mode=real", headers=headers_a).json()
    assert exp_retracted["factor_exposures"] == []

    sc_after_ret = [
        it for it in client.get("/v2/research/inbox", headers=headers_a).json()["items"] if it["source_channel"] == "supply_chain_readthrough"
    ]
    assert len(sc_after_ret) == 1
    assert sc_after_ret[0]["impact_level"] == "low"


def test_portfolio_history_uses_metadata_from_selected_version(monkeypatch: pytest.MonkeyPatch) -> None:
    from datetime import timedelta

    client = TestClient(api.app)
    headers, _ = _register(client)
    initial = api.lifecycle_clock.now()
    current = [initial]
    monkeypatch.setattr(api.lifecycle_clock, "now", lambda: current[0])
    v1 = client.put("/v2/research/portfolio", headers=headers, json={
        "mode": "real", "cache_only": True,
        "positions": [{"symbol": "MSFT", "security_id": "US:MSFT", "is_watchlist": True}],
    })
    assert v1.status_code == 200, v1.text
    current[0] = initial + timedelta(seconds=10)
    v2 = client.put("/v2/research/portfolio", headers=headers, json={
        "mode": "real", "cache_only": True, "expected_version": 1,
        "positions": [{"symbol": "MSFT", "security_id": "US:MSFT", "is_watchlist": False,
                       "holding_thesis": "估值仍支持持有"}],
    })
    assert v2.status_code == 200, v2.text
    old = client.get("/v2/research/portfolio?mode=real&version=1", headers=headers).json()["positions"][0]
    latest = client.get("/v2/research/portfolio?mode=real", headers=headers).json()["positions"][0]
    assert old["is_watchlist"] is True and old.get("holding_thesis") is None
    assert latest["is_watchlist"] is False and latest["holding_thesis"] == "估值仍支持持有"
    historic_time = (initial + timedelta(seconds=5)).isoformat()
    historical = client.get("/v2/research/portfolio/exposure", params={"mode": "real", "as_of": historic_time}, headers=headers).json()
    recent = client.get("/v2/research/portfolio/exposure?mode=real", headers=headers).json()
    assert historical["portfolio_version"] == 1 and historical["positions"][0]["is_watchlist"] is True
    assert historical["positions"][0].get("holding_thesis") is None
    assert recent["portfolio_version"] == 2 and recent["positions"][0]["is_watchlist"] is False
    assert recent["positions"][0]["holding_thesis"] == "估值仍支持持有"
    assert recent["input_weight_pct"] == "0"
