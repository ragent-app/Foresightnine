"""Offline preregistered holdout. No model calls or external services."""
import json
import os
import sys
import time
from pathlib import Path
from uuid import uuid4

os.environ.update(FORESIGHTNINE_STORAGE_MODE="memory", FORESIGHTNINE_LOCAL_AUTH_MODE="mock", FORESIGHTNINE_RADAR_BG_ENABLED="0", FORESIGHTNINE_GDELT_ENABLED="0")
for key in ("FORESIGHTNINE_POSTGRES_DSN", "FORESIGHTNINE_POSTGRES_URL", "DATABASE_URL"):
    os.environ.pop(key, None)
from fastapi.testclient import TestClient
import app.main as api

OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[3] / "docs/product/financial-research-quality-evidence/continuous-research-v1-holdout-2026-12-12.json"


def main():
    # This offline, isolated in-process replay deliberately injects synthetic data.
    api.app.dependency_overrides[api._allow_raw_continuous_test_fixtures] = lambda: True
    client = TestClient(api.app)
    session = client.post("/v1/auth/local/register", json={"email": f"{uuid4().hex}@example.test", "password": "offline fixture password!"})
    session.raise_for_status()
    client.headers.update({"Authorization": "Bearer " + session.json()["access_token"]})
    results = []
    for case, expected in (("H1", "maintained"), ("H2", "changed"), ("H3", "partial"), ("H4", "maintained")):
        sources = []
        texts = [f"SYNTHETIC {case} {sym}: Q3 FCF/share $10, annual dividend $1, revenue growth 8%, margin 20%." for sym in ("DTA", "ETB")]
        texts.append("SYNTHETIC " + case + ": " + {"H1": "ETB FCF/share rises to $11", "H2": "ETB price falls to $120", "H3": "ETB dividend is unverified", "H4": "ETB operating margin rises to 21%"}[case])
        for i, text in enumerate(texts):
            title = f"{case} synthetic source {i + 1}"
            r = client.post("/v2/research/sources", json={"title": title, "text": text, "permissions": {"store": True, "display": True, "model_input": True, "export": True}})
            r.raise_for_status()
            sources.append({**r.json(), "title": title, "text": text})
        topic = client.post("/v2/research/topics", json={"question": f"{case}: Compare DTA and ETB for one year", "source_ids": [s["source_id"] for s in sources]})
        topic.raise_for_status()
        path = f"/v2/research/topics/{topic.json()['topic_id']}/continuous"
        def bundle(sym, source):
            return {"entity_id": f"fixture:{sym}", "cik": "0000000001" if sym == "DTA" else "0000000002", "symbol": sym,
                    "company_name": f"Synthetic {sym}", "accession": f"fixture-{case}-{sym}", "form_type": "fixture",
                    "period_end_date": "2025-09-30", "period_label": "2025Q3", "disclosed_at": "2025-10-01", "obtained_at": "2025-10-02",
                    "content_sha256": "a" * 64, "source_ids": [source], "valuation_model": "corp_fcf_total_return_v1",
                    "fcf_per_share_ttm_usd": "10", "revenue_yoy_pct": "8", "operating_margin_pct": "20", "dividends_per_share_annual_usd": "1"}
        def quote(sym, value, date="2025-10-02"):
            return {"symbol": sym, "price_usd": value, "price_date": date, "provider": "synthetic_fixture", "status": "current_close"}
        items = [{"fact_bundle": bundle(sym, src["source_id"]), "reference_price": quote(sym, price)} for sym, price, src in (("DTA", "160", sources[0]), ("ETB", "200", sources[1]))]
        initial = {"as_of": "2025-10-02", "candidates": items}
        start = time.perf_counter(); response = client.post(path + "/snapshots", json=initial); initial_ms = (time.perf_counter() - start) * 1000
        response.raise_for_status(); t0 = response.json()
        event = {"as_of": "2025-11-01", "trigger_kind": "filing_update", "canonical_event_key": f"fixture:{case}"}
        if case == "H2":
            event.update(trigger_kind="price_update", updated_prices={"ETB": quote("ETB", "120", "2025-11-01")})
        else:
            b = dict(items[1]["fact_bundle"], source_ids=[sources[1]["source_id"], sources[2]["source_id"]], accession=f"fixture-{case}-ETB-Q4", period_end_date="2025-10-31", period_label="2025Q4", disclosed_at="2025-11-01", obtained_at="2025-11-01", content_sha256="b" * 64)
            if case == "H1": b["fcf_per_share_ttm_usd"] = "11"
            if case == "H3": b["dividends_per_share_annual_usd"] = None
            if case == "H4": b["operating_margin_pct"] = "21"
            event["updated_bundles"] = {"ETB": b}
        start = time.perf_counter(); response = client.post(path + "/updates", json=event); update_ms = (time.perf_counter() - start) * 1000
        response.raise_for_status(); update = response.json(); snap = update["snapshot"]
        history = client.get(path + "/snapshots"); history.raise_for_status()
        report = client.get(path + f"/snapshots/{snap['snapshot_id']}/export?format=markdown"); report.raise_for_status()
        actual = "partial" if snap["ranking_scope"] == "partial" else "changed" if snap["update_diff"]["ranking_changed"] else "maintained"
        diff = snap["update_diff"]
        inbox = client.get("/v2/research/inbox"); inbox.raise_for_status()
        inbox_id = update.get("inbox_item_id")
        inbox_item = next((item for item in inbox.json()["items"] if item["inbox_item_id"] == inbox_id), None)
        expected_notification = case != "H4"
        checks = {"outcome": actual == expected,
            "case_condition": (("ETB" in diff["affected_symbols"] and any(m["symbol"] == "ETB" and m["metric_name"] == "FCF/Share TTM" for m in diff["metric_changes"])) if case == "H1" else
                snap["ranking_order"][0] == "ETB" if case == "H2" else
                (snap["ranking_order"] == ["DTA"] and any("dividends_per_share_annual_usd" in c["missing_inputs"] for c in snap["candidates"] if c["symbol"] == "ETB")) if case == "H3" else
                not any("reference price move" in x for x in diff["assumption_impacts"])),
            "notification": bool(inbox_id) == expected_notification and (not inbox_id or inbox_item is not None)}
        results.append({"case": case, "expected": expected, "observed": actual, "passed": all(checks.values()), "checks": checks,
                        "inbox_item_id": inbox_id, "inbox_item": inbox_item, "expected_notification": expected_notification,
                        "notification_false_positive": bool(inbox_id) and not expected_notification,
                        "notification_false_negative": not inbox_id and expected_notification,
                        "false_positive": expected == "maintained" and snap["update_diff"]["ranking_changed"],
                        "false_negative": expected == "changed" and not snap["update_diff"]["ranking_changed"],
                        "timing_ms": {"initial": round(initial_ms, 3), "update": round(update_ms, 3)},
                        "external_model_calls": 0, "external_cost_usd": 0, "sources": sources,
                        "requests": {"initial": initial, "update": event}, "topic": topic.json(),
                        "initial_snapshot": t0, "update_response": update, "history": history.json(), "report_markdown": report.text})
    OUT.write_text(json.dumps({"fixture": "synthetic offline; no live model or network", "cases": results}, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"output": str(OUT), "results": [{k: row[k] for k in ("case", "expected", "observed", "passed", "false_positive", "false_negative", "timing_ms")} for row in results]}, ensure_ascii=False, indent=2))


if __name__ == "__main__": main()
