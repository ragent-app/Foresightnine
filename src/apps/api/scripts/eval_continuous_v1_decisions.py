"""Observe continuous research decision boundaries. Run as a separate process from src/apps/api:
PYTHONPATH=. .venv/bin/python scripts/eval_continuous_v1_decisions.py

Isolated memory API, no model calls or real securities. Output describes behavior, not expected results.
"""
import argparse
import json
import os
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lifecycle", action="store_true", help="Run the independent ledger and tracking cases.")
    lifecycle = parser.parse_args().lifecycle
    os.environ.update(FORESIGHTNINE_STORAGE_MODE="memory", FORESIGHTNINE_LOCAL_AUTH_MODE="mock",
                      FORESIGHTNINE_RADAR_BG_ENABLED="0", FORESIGHTNINE_GDELT_ENABLED="0")
    for key in ("FORESIGHTNINE_POSTGRES_DSN", "FORESIGHTNINE_POSTGRES_URL", "DATABASE_URL"):
        os.environ.pop(key, None)
    from fastapi.testclient import TestClient
    import app.main as api
    from app.research_continuous import (
        CompanyFactBundleRef, ReferencePriceAnchor, apply_continuous_update,
        build_initial_continuous_snapshot, decide_judgment_proposal, evaluate_price_flip_conditions,
    )

    day = "2025-11-05"
    following = "2025-11-06"
    symbols = ("AAA", "BBB", "CCC")

    def bundle(symbol):
        cik = f"{symbols.index(symbol) + 1:010d}"
        return CompanyFactBundleRef(
            symbol=symbol, company_name="Fixture " + symbol, entity_id="fixture:" + symbol, cik=cik,
            accession="fixture-" + symbol, form_type="10-Q", period_end_date="2025-09-30",
            period_label="2025Q3", disclosed_at="2025-10-30", obtained_at=day, content_sha256="0" * 64,
            valuation_model="corp_fcf_total_return_v1", fcf_per_share_ttm_usd="10",
            revenue_yoy_pct="10", dividends_per_share_annual_usd="0",
        )

    def price(symbol, value, stamp=day):
        return ReferencePriceAnchor(symbol=symbol, price_usd=str(value), price_date=stamp,
                                    status="current_close", provider="offline_fixture")

    def initial(*prices, question="Compare base returns"):
        return build_initial_continuous_snapshot(
            topic_id="fixture", account_id="fixture", question=question, as_of=day,
            candidates=[(bundle(s), price(s, value) if value is not None else None)
                        for s, value in zip(symbols, prices)],
        )

    def results(snapshot):
        return [(c.symbol, *(s.total_return_pct for s in c.scenarios[:2]), c.recommendation_tier)
                for c in snapshot.candidates]

    out = {}
    root = initial(180, 200, 220)
    change = {"CCC": price("CCC", 150, following)}
    if not lifecycle:
        for name, prices in [("tie", [240, 240]), ("negative", [240, 250]),
                             ("single", [180]), ("close_peer", [180, 181]), ("missing", [180, 181, None])]:
            out[name] = results(initial(*prices))

        alternate = initial(180, 200, 220, question="Which has the safest cash dividend?")
        out["only_question_changed_same_returns_and_tiers"] = results(root) == results(alternate)
        out["threshold_symbols"] = [f.target_symbol for f in root.flip_conditions if f.kind == "price_threshold"]
        out["third_breaches"] = len(evaluate_price_flip_conditions(root, {"CCC": Decimal("150")}))
        claims = [{"claim_id": "cash", "statement": "CCC has stable operating cash flow.", "symbol": "CCC"},
                  {"claim_id": "other", "statement": "AAA will keep its auditor.", "symbol": "AAA"}]
        updated, _ = apply_continuous_update(root, as_of=following, trigger_kind="price_update",
                                             updated_prices=change, confirmed_claims=claims)
        out["forced_recalculation"] = updated.ranking_order
        out["price_only_proposals"] = [p.target_claim_id for p in updated.pending_proposals]
        if updated.pending_proposals:
            pid = updated.pending_proposals[0].proposal_id
            accepted = decide_judgment_proposal(updated, proposal_id=pid, decision="accept")
            again = decide_judgment_proposal(accepted, proposal_id=pid, decision="reject")
            out["second_decision_status"] = again.pending_proposals[0].status

    # This offline, isolated in-process replay deliberately injects synthetic data.
    api.app.dependency_overrides[api._allow_raw_continuous_test_fixtures] = lambda: True
    client = TestClient(api.app)
    session = client.post("/v1/auth/local/register", json={
        "email": f"{uuid4().hex}@example.test", "password": "offline fixture password!"})
    session.raise_for_status()
    account = session.json()["account"]["account_id"]
    client.headers.update({"Authorization": "Bearer " + session.json()["access_token"]})

    def post(endpoint, **payload):
        response = client.post(endpoint, json=payload)
        response.raise_for_status()
        return response.json()

    topic = post("/v2/research/topics", question="Offline comparison")["topic_id"]
    path = f"/v2/research/topics/{topic}/continuous"
    snap = post(path + "/snapshots", as_of=day, candidates=[
        {"fact_bundle": c.fact_bundle.model_dump(), "reference_price": c.reference_price.model_dump()}
        for c in root.candidates])

    def history():
        response = client.get(path + "/snapshots")
        response.raise_for_status()
        return response.json()

    if lifecycle:
        portfolio = client.put("/v2/research/portfolio", json={
            "mode": "real", "cache_only": True, "auto_watch": True,
            "positions": [{"symbol": "AAA", "issuer_id": bundle("AAA").cik, "company_name": "Fixture AAA",
                           "weight_pct": "15", "is_watchlist": False}],
        })
        portfolio.raise_for_status()

        def watching():
            return [sub.enabled for sub in api._account_subscriptions(account) if sub.symbol == "AAA"]

        statuses = [watching()]
        for enabled in (True, False):
            post(path + "/tracking", enabled=enabled)
            statuses.append(watching())
        out["holding_watch_before_during_after_topic"] = statuses

        ledger = f"/v2/research/topics/{topic}/thesis-ledger"
        draft = post(ledger + "/draft")
        out["draft_before_simulation"] = draft.get("symbol")
        confirmed = post(ledger + "/confirm", claims=draft["claims"], symbol="AAA", expected_version=0, request_id="initial")
        simulated = post(path + "/reprice", as_of=following, is_simulated=True,
                         prices={"CCC": change["CCC"].model_dump()})
        out["latest_real_after_simulation"] = history()["latest_snapshot"]["ranking_order"]
        draft = post(ledger + "/draft")
        out["draft_after_simulation"] = {
            "symbol": draft.get("symbol"), "based_on_simulation": draft.get("base_dossier_id") == simulated["snapshot_id"],
        }
        actual = post(path + "/updates", as_of=following, trigger_kind="price_update",
                      updated_prices={"CCC": change["CCC"].model_dump()})["snapshot"]
        out["proposals_by_claim"] = [(p["target_claim_id"], p["symbol"]) for p in actual["pending_proposals"]]
        if actual["pending_proposals"]:
            proposal = actual["pending_proposals"][0]
            target = f"{path}/snapshots/{actual['snapshot_id']}/proposals/{proposal['proposal_id']}/decide"
            out["ledger_versions"] = [confirmed["version"]]
            out["responses"] = []
            for decision in ("accept", "accept", "reject"):
                res = client.post(target, json={"decision": decision, "request_id": "accept" if decision == "accept" else "reject"})
                out["responses"].append(res.status_code)
                out["ledger_versions"].append(api._latest_confirmed_ledger(account, topic).version)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return

    subs = post(path + "/tracking", enabled=True)["subscription_ids"]
    sub = next(s for key in subs if (s := api.WATCH_SUBSCRIPTIONS.get(key)).symbol == "CCC")
    with patch.object(api, "_fetch_continuous_candidate_inputs", return_value=(bundle("CCC"), change["CCC"])):
        ids = api._refresh_continuous_topics_for_subscription(account, sub, new_accessions=[])
    out["background_third"] = {"ranking": history()["latest_snapshot"]["ranking_order"], "inbox": len(ids)}

    with patch.object(api, "_fetch_continuous_candidate_inputs", side_effect=lambda _, sym, **kw: (bundle(sym), None)):
        checked = post(path + "/check-now", as_of=following)
    out["all_quotes_absent"] = [checked["check_status"], checked["snapshot"]["ranking_order"],
                                 [c["reference_price"]["status"] for c in checked["snapshot"]["candidates"]]]

    event = dict(as_of=following, trigger_kind="price_update", canonical_event_key="fixture:CCC:1",
                 updated_prices={"CCC": change["CCC"].model_dump()})
    first = post(path + "/updates", parent_snapshot_id=snap["snapshot_id"], **event)
    current = post(path + "/updates", **event)
    retried = post(path + "/updates", parent_snapshot_id=snap["snapshot_id"], **event)
    out["same_event_deduplicated"] = [r["deduplicated"] for r in (first, current, retried)]
    out["versions_after_retries"] = len(history()["snapshots"])
    post(path + "/updates", parent_snapshot_id=snap["snapshot_id"], as_of=day, trigger_kind="price_update",
         canonical_event_key="fixture:BBB:late", updated_prices={"BBB": price("BBB", 201).model_dump()})
    latest = history()["latest_snapshot"]
    out["late_old_parent_became_current"] = [latest["as_of"], latest["ranking_order"]]
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
