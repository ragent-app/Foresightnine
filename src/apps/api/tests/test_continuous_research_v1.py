"""End-to-end API tests for Continuous Research v1 (JPM vs BAC T0/T1, pinned Q&A, reprice, proposals, Inbox, delete)."""
from __future__ import annotations

from decimal import Decimal
import json
from pathlib import Path
import time
from typing import Any
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

import app.main as api
from app.model_protocol import ModelResponse
from app.phase3 import ProviderPolicy
from app.research_equity_prices import price_disclosure_order, select_equity_close
from tests.semantic_review_fixture import fixture_review
from tests.test_research_runtime import turn

FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures" / "continuous_v1_jpm_bac"

COMPANY_NAMES = {
    "JPM": "JPMorgan Chase & Co.",
    "BAC": "Bank of America Corp",
}


def _load_fixture() -> tuple[dict[str, Any], dict[str, Any]]:
    manifest = json.loads((FIXTURE_DIR / "manifest.json").read_text(encoding="utf-8"))
    quotes = json.loads((FIXTURE_DIR / "quotes.json").read_text(encoding="utf-8"))
    return manifest, quotes


class _ScriptedModel:
    name = "continuous-v1-test"
    policy = ProviderPolicy(max_attempts=1, max_output_tokens=1200, timeout_seconds=5)

    def __init__(self, *steps: Any) -> None:
        self.steps = list(steps)
        self.calls = 0
        self.seen_messages: list[list[dict[str, Any]]] = []

    def complete(self, messages: list[dict[str, Any]], tools: list[Any], **kwargs: Any) -> ModelResponse:
        self.seen_messages.append(messages)
        if not tools:
            return fixture_review(messages[1]["content"], "supported")
        if self.calls >= len(self.steps):
            # Dynamically follow runtime-suggested next_action (e.g. remaining read range) or finalize
            last_tool = [m for m in messages if m["role"] == "tool"]
            if last_tool:
                parsed = json.loads(last_tool[-1]["content"])
                nxt = parsed.get("next_action")
                if isinstance(nxt, dict) and nxt.get("tool"):
                    return turn(nxt["tool"], nxt.get("arguments") or {}, f"auto-{len(self.seen_messages)}")
            return turn(
                "submit_research",
                {"report": "At T0, JPM 3Q25 ROTCE was 20.00%.", "claims": [], "limitations": [], "stopping_reason": "answered", "status": "completed"},
                f"s-auto-{len(self.seen_messages)}",
            )
        step = self.steps[self.calls]
        self.calls += 1
        return step(messages, kwargs)


def _bundle_from_manifest(
    manifest: dict[str, Any],
    metric_key: str,
    *,
    source_id: str,
    obtained_at: str,
    exportable: bool = True,
) -> dict[str, Any]:
    m = manifest["verified_metrics"][metric_key]
    src = manifest["sources"][m["source_key"]]
    sym = src["symbol"]
    return {
        "entity_id": f"cik:{src['cik']}",
        "cik": src["cik"],
        "symbol": sym,
        "company_name": COMPANY_NAMES[sym],
        "sector_plugin": "v4a_us_major_banks",
        "accession": src["accession"],
        "form_type": src["form"],
        "period_end_date": m["period_end_date"],
        "period_label": m["period_label"],
        "disclosed_at": m["disclosed_at"],
        "obtained_at": obtained_at,
        "source_ids": [source_id],
        "content_sha256": src["excerpt_sha256"],
        "tbvps_reported_usd": str(m["tbvps_reported_usd"]),
        "tbvps_reported_basis": "reported_market_convention",
        "tbvps_xbrl_std_usd": str(m["tbvps_xbrl_std_usd"]) if m.get("tbvps_xbrl_std_usd") else None,
        "rotce_pct": str(m["rotce_pct"]),
        "cet1_pct": str(m["cet1_pct"]),
        "cet1_buffer_bps": str(m["cet1_buffer_bps"]),
        "dividends_per_share_annual_usd": str(m["dividends_per_share_annual_usd"]),
        "counter_evidence": [
            f"{sym} faces macro credit & funding sensitivity ({m['period_label']})."
        ],
        "exportable": exportable,
    }


def _price_anchor_from_quotes(
    symbol: str,
    quotes: dict[str, Any],
    *,
    as_of_iso: str,
    disclosed_at_iso: str,
) -> dict[str, Any]:
    records = quotes["symbols"][symbol]["records"]
    quote, ref = select_equity_close(records, as_of_iso, allow_simulated=False)
    assert quote and ref["status"] in ("current_close", "stale_close", "historical_reference"), ref
    order = price_disclosure_order(ref, disclosed_at_iso)
    return {
        "symbol": symbol,
        "price_usd": quote["value"],
        "price_date": ref["price_date"],
        "session_close_at": ref.get("session_close_at"),
        "published_at": ref.get("published_at"),
        "exchange": ref["exchange"],
        "provider": quotes.get("provider", "twelve_data"),
        "is_simulated": False,
        "price_disclosure_order": order,
        "status": ref["status"],
        "source_ref": ref.get("source_ref"),
        "license_scope": quotes["license_scope"],
        "exportable": False,  # The frozen provider data is licensed for local replay.
    }


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch, allow_synthetic_continuous_inputs) -> Any:
    monkeypatch.setenv("FORESIGHTNINE_LOCAL_AUTH_MODE", "mock")
    api.reset_state()
    client = TestClient(api.app)
    auth = client.post(
        "/v1/auth/local/register",
        json={"email": f"{uuid4().hex}@example.test", "password": "correct horse battery staple!"},
    ).json()
    headers = {"Authorization": f"Bearer {auth['access_token']}"}
    manifest, quotes = _load_fixture()

    def create_src(title: str, rel_excerpt: str, *, export: bool = True) -> str:
        text = (FIXTURE_DIR / rel_excerpt).read_text(encoding="utf-8")
        resp = client.post(
            "/v2/research/sources",
            headers=headers,
            json={
                "title": title,
                "text": text,
                "permissions": {"store": True, "display": True, "model_input": True, "export": export},
            },
        )
        assert resp.status_code == 201, resp.text
        return resp.json()["source_id"]

    jpm_t0_src = create_src("JPM 3Q25 EX-99.2", manifest["sources"]["jpm_3q25_ex99_2"]["excerpt_file"])
    bac_t0_src = create_src("BAC 3Q25 EX-99.3", manifest["sources"]["bac_3q25_ex99_3"]["excerpt_file"])
    jpm_t1_src = create_src("JPM 4Q25 EX-99.2", manifest["sources"]["jpm_4q25_ex99_2"]["excerpt_file"])

    topic = client.post(
        "/v2/research/topics",
        headers=headers,
        json={
            "question": "Compare JPM and BAC for a 12-month holding horizon.",
            "source_ids": [jpm_t0_src, bac_t0_src],
        },
    ).json()

    return {
        "client": client,
        "headers": headers,
        "account_id": auth["account"]["account_id"],
        "topic_id": topic["topic_id"],
        "manifest": manifest,
        "quotes": quotes,
        "sources": {"jpm_t0": jpm_t0_src, "bac_t0": bac_t0_src, "jpm_t1": jpm_t1_src},
        "create_src": create_src,
    }


def _create_t0(env: dict[str, Any], *, omit_bac_price: bool = False) -> dict[str, Any]:
    m, q = env["manifest"], env["quotes"]
    t0_cutoff = m["cutoffs"]["T0"]["as_of"]
    jpm_m = m["verified_metrics"]["JPM_T0_3Q25"]
    bac_m = m["verified_metrics"]["BAC_T0_3Q25"]
    payload = {
        "as_of": t0_cutoff,
        "horizon_months": 12,
        "currency": "USD",
        "candidates": [
            {
                "fact_bundle": _bundle_from_manifest(
                    m, "JPM_T0_3Q25", source_id=env["sources"]["jpm_t0"], obtained_at=t0_cutoff
                ),
                "reference_price": _price_anchor_from_quotes(
                    "JPM", q, as_of_iso=t0_cutoff, disclosed_at_iso=jpm_m["disclosed_at"]
                ),
            },
            {
                "fact_bundle": _bundle_from_manifest(
                    m, "BAC_T0_3Q25", source_id=env["sources"]["bac_t0"], obtained_at=t0_cutoff
                ),
                "reference_price": (
                    None
                    if omit_bac_price
                    else _price_anchor_from_quotes(
                        "BAC", q, as_of_iso=t0_cutoff, disclosed_at_iso=bac_m["disclosed_at"]
                    )
                ),
            },
        ],
    }
    resp = env["client"].post(
        f"/v2/research/topics/{env['topic_id']}/continuous/snapshots",
        headers=env["headers"],
        json=payload,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_t0_jpm_vs_bac_comparison_exact_decimal_math_and_flip_conditions(env: dict[str, Any]) -> None:
    snap = _create_t0(env)
    assert snap["ranking_order"] == ["BAC", "JPM"]
    assert snap["version_id"] is not None
    assert snap["is_simulated"] is False

    by_sym = {c["symbol"]: c for c in snap["candidates"]}
    assert by_sym["BAC"]["recommendation_tier"] == "needs_verification"
    assert by_sym["JPM"]["recommendation_tier"] == "needs_verification"

    for sym in ("BAC", "JPM"):
        ref_px = Decimal(by_sym[sym]["reference_price"]["price_usd"])
        base = next(s for s in by_sym[sym]["scenarios"] if s["scenario_name"] == "base")
        end_px = Decimal(base["ending_price_usd"])
        div_ps = Decimal(base["period_cash_dividends_per_share_usd"])
        expected_tot = (((end_px - ref_px + div_ps) / ref_px) * Decimal("100")).quantize(Decimal("0.01"))
        assert Decimal(base["total_return_pct"]) == expected_tot

    assert any(
        f["target_symbol"] == "JPM" and f["metric_key"] == "reference_price_usd" and f["operator"] == "lte"
        for f in snap["flip_conditions"]
    )
    assert not any(f["metric_key"] == "rotce_pct" for f in snap["flip_conditions"])

    # The published cent threshold must agree with the rounded-return sort,
    # with strict crossings and ties preserved at the adjacent cent.
    from app.research_continuous import ContinuousResearchSnapshot, apply_continuous_update
    frozen = ContinuousResearchSnapshot.model_validate(snap)
    for condition in frozen.flip_conditions:
        if condition.kind != "price_threshold":
            continue
        candidate = next(c for c in frozen.candidates if c.symbol == condition.target_symbol)
        assert candidate.reference_price is not None
        boundary = Decimal(condition.threshold_value)
        outside = boundary + (Decimal("-0.01") if condition.operator == "gte" else Decimal("0.01"))
        for price, should_flip in ((boundary, True), (outside, False)):
            updated, _ = apply_continuous_update(
                frozen, as_of=frozen.as_of, trigger_kind="price_control_sim",
                updated_prices={candidate.symbol: candidate.reference_price.model_copy(update={"price_usd": str(price), "is_simulated": True})},
            )
            groups = updated.ranking_groups
            candidate_group = next(i for i, group in enumerate(groups) if candidate.symbol in group)
            peer_group = next(i for i, group in enumerate(groups) if candidate.symbol not in group) if len(groups) > 1 else candidate_group
            crossed = candidate_group > peer_group if condition.operator == "gte" else candidate_group < peer_group
            assert crossed is should_flip

    topic_resp = env["client"].get(f"/v2/research/topics/{env['topic_id']}", headers=env["headers"]).json()
    assert topic_resp["versions"][-1]["version_id"] == snap["version_id"]


def test_missing_price_downgrades_to_needs_verification(env: dict[str, Any]) -> None:
    snap = _create_t0(env, omit_bac_price=True)
    assert snap["ranking_order"] == [] and snap["comparison_status"] == "pending"
    assert snap["ranking_scope"] == "unavailable"
    by_sym = {c["symbol"]: c for c in snap["candidates"]}
    assert by_sym["BAC"]["recommendation_tier"] == "needs_verification"
    assert by_sym["BAC"]["missing_inputs"] == ["reference_price_usd"]
    assert by_sym["JPM"]["recommendation_tier"] == "needs_verification"
    assert any("仅 JPM" in w and "全组排序仍需补齐 BAC" in w for w in snap["comparability_warnings"])


@pytest.mark.parametrize("pending_release", [False, True])
def test_unverified_bank_inputs_cannot_publish_relative_ranking(env: dict[str, Any], pending_release: bool) -> None:
    t0 = _create_t0(env)
    jpm = next(c for c in t0["candidates"] if c["symbol"] == "JPM")
    bundle = dict(jpm["fact_bundle"])
    if pending_release:
        gap = "newer_earnings_release_pending_verification:0001628280-26-001902"
        bundle["open_gaps"] = [gap]
    else:
        gap = "dividends_per_share_annual_usd"
        bundle[gap] = None
    # A correction to the same filing must be newer than the original retrieval.
    bundle["content_sha256"] = "a" * 64
    bundle["revised_at"] = env["manifest"]["cutoffs"]["T1"]["as_of"]
    result = env["client"].post(
        f"/v2/research/topics/{env['topic_id']}/continuous/updates", headers=env["headers"],
        json={"as_of": bundle["revised_at"], "trigger_kind": "filing_update", "updated_bundles": {"JPM": bundle}},
    )
    assert result.status_code == 200, result.text
    snap = result.json()["snapshot"]
    assert snap["ranking_order"] == [] and snap["comparison_status"] == "pending"
    assert snap["ranking_scope"] == "unavailable"
    assert all(c["recommendation_tier"] == "needs_verification" for c in snap["candidates"])
    assert gap in next(c for c in snap["candidates"] if c["symbol"] == "JPM")["missing_inputs"]
    assert "暂不能" in snap["update_diff"]["explanation"]
    assert snap["last_valid_comparison"]["snapshot_id"] == t0["snapshot_id"]


def test_t1_staggered_update_reuses_bac_dual_price_and_dedup(env: dict[str, Any]) -> None:
    t0 = _create_t0(env)
    m, q = env["manifest"], env["quotes"]
    t1_cutoff = m["cutoffs"]["T1"]["as_of"]
    jpm_src = m["sources"]["jpm_4q25_ex99_2"]
    jpm_m = m["verified_metrics"]["JPM_T1_4Q25"]
    bac_m = m["verified_metrics"]["BAC_T0_3Q25"]
    event_key = f"sec:{jpm_src['accession']}"

    upd_payload = {
        "as_of": t1_cutoff,
        "trigger_kind": "filing_update",
        "canonical_event_key": event_key,
        "updated_bundles": {
            "JPM": _bundle_from_manifest(
                m, "JPM_T1_4Q25", source_id=env["sources"]["jpm_t1"], obtained_at=t1_cutoff
            ),
        },
        "updated_prices": {
            "JPM": _price_anchor_from_quotes("JPM", q, as_of_iso=t1_cutoff, disclosed_at_iso=jpm_m["disclosed_at"]),
            "BAC": _price_anchor_from_quotes("BAC", q, as_of_iso=t1_cutoff, disclosed_at_iso=bac_m["disclosed_at"]),
        },
    }
    r1 = env["client"].post(
        f"/v2/research/topics/{env['topic_id']}/continuous/updates",
        headers=env["headers"],
        json=upd_payload,
    )
    assert r1.status_code == 200, r1.text
    d1 = r1.json()
    assert d1["deduplicated"] is False
    assert d1["check_status"] == "checked_changed"
    assert d1["inbox_item_id"] is not None

    t1 = d1["snapshot"]
    assert t1["parent_snapshot_id"] == t0["snapshot_id"]
    diff = t1["update_diff"]
    assert diff["reused_symbols"] == ["BAC"]
    assert "JPM" in diff["affected_symbols"]
    assert any("2025-Q4" in n and "2025-Q3" in n for n in diff["report_period_mismatch_notes"])

    by_sym = {c["symbol"]: c for c in t1["candidates"]}
    assert by_sym["BAC"]["reused_from_snapshot_id"] == t0["snapshot_id"]
    jpm_decomp = next(x for x in diff["dual_price_decompositions"] if x["symbol"] == "JPM")
    assert jpm_decomp["old_price_usd"] == "311.68"
    assert jpm_decomp["new_price_usd"] == "310.90"
    assert jpm_decomp["fundamental_effect_pp"] is not None
    assert jpm_decomp["price_effect_pp"] is not None

    inbox = env["client"].get("/v2/research/inbox", headers=env["headers"]).json()
    matched = [it for it in inbox["items"] if it["inbox_item_id"] == d1["inbox_item_id"]]
    assert len(matched) == 1
    assert matched[0]["snapshot_id"] == t1["snapshot_id"]
    assert matched[0]["parent_snapshot_id"] == t0["snapshot_id"]

    # Duplicate / reprint event must deduplicate without creating a 3rd snapshot or duplicate inbox card
    r2 = env["client"].post(
        f"/v2/research/topics/{env['topic_id']}/continuous/updates",
        headers=env["headers"],
        json=upd_payload,
    )
    assert r2.status_code == 200
    assert r2.json()["deduplicated"] is True
    hist = env["client"].get(f"/v2/research/topics/{env['topic_id']}/continuous/snapshots", headers=env["headers"]).json()
    assert len(hist["snapshots"]) == 2
    assert len(env["client"].get("/v2/research/inbox", headers=env["headers"]).json()["items"]) == 1


def test_source_failure_preserves_t0_and_reports_check_failed(env: dict[str, Any]) -> None:
    t0 = _create_t0(env)
    r_fail = env["client"].post(
        f"/v2/research/topics/{env['topic_id']}/continuous/updates",
        headers=env["headers"],
        json={
            "as_of": env["manifest"]["cutoffs"]["T1"]["as_of"],
            "trigger_kind": "news_check",
            "check_error": "SEC EDGAR upstream 503",
        },
    )
    assert r_fail.status_code == 200
    assert r_fail.json()["check_status"] == "check_failed"

    t0_reloaded = env["client"].get(
        f"/v2/research/topics/{env['topic_id']}/continuous/snapshots/{t0['snapshot_id']}",
        headers=env["headers"],
    ).json()
    assert t0_reloaded.get("update_diff") is None

    hist = env["client"].get(f"/v2/research/topics/{env['topic_id']}/continuous/snapshots", headers=env["headers"]).json()
    assert len(hist["snapshots"]) == 1
    assert hist["latest_check_status"] == "check_failed"
    assert hist["latest_check_error"] == "SEC EDGAR upstream 503"


def test_confirmed_ledger_proposal_and_accept_updates_thesis_version(env: dict[str, Any]) -> None:
    _create_t0(env)
    conf_resp = env["client"].post(
        f"/v2/research/topics/{env['topic_id']}/thesis-ledger/confirm",
        headers=env["headers"],
        json={
            "expected_version": 0, "request_id": "initial-confirm",
            "claims": [
                {
                    "claim_id": "clm_jpm_rotce",
                    "pillar": "margin",
                    "statement": "JPM sustains 20.00% ROTCE on diversified NII and markets fees.",
                    "stance": "bull",
                    "watch_triggers": [{"kind": "metric_rule", "description": "ROTCE", "metric_key": "rotce_pct", "operator": "<", "threshold_decimal": "19"}],
                    "invalidation_condition": "ROTCE drops >= 100 bps",
                    "status": "active",
                    "evidence_refs": [env["sources"]["jpm_t0"]],
                }
            ],
            "symbol": "JPM",
            "cik": "0000019617",
            "company_name": "JPMorgan Chase & Co.",
            "decision_summary": "Confirmed JPM T0 ROTCE thesis",
        },
    )
    assert conf_resp.status_code == 200, conf_resp.text

    m = env["manifest"]
    t1_cutoff = m["cutoffs"]["T1"]["as_of"]
    jpm_src = m["sources"]["jpm_4q25_ex99_2"]
    jpm_m = m["verified_metrics"]["JPM_T1_4Q25"]
    upd = env["client"].post(
        f"/v2/research/topics/{env['topic_id']}/continuous/updates",
        headers=env["headers"],
        json={
            "as_of": t1_cutoff,
            "trigger_kind": "filing_update",
            "canonical_event_key": f"sec:{jpm_src['accession']}",
            "updated_bundles": {
                "JPM": _bundle_from_manifest(
                    m, "JPM_T1_4Q25", source_id=env["sources"]["jpm_t1"], obtained_at=t1_cutoff
                )
            },
            "updated_prices": {
                "JPM": _price_anchor_from_quotes("JPM", env["quotes"], as_of_iso=t1_cutoff, disclosed_at_iso=jpm_m["disclosed_at"])
            },
        },
    ).json()["snapshot"]
    assert len(upd["pending_proposals"]) == 1
    prop = upd["pending_proposals"][0]
    assert prop["status"] == "pending"
    assert prop["target_claim_id"] == "clm_jpm_rotce"

    def inbox_item() -> dict[str, Any]:
        response = env["client"].get("/v2/research/inbox", headers=env["headers"])
        assert response.status_code == 200
        return next(i for i in response.json()["items"] if i.get("snapshot_id") == upd["snapshot_id"])

    item = inbox_item()
    assert item["pending_proposal_count"] == 1
    read = env["client"].post(
        f"/v2/research/inbox/{item['inbox_item_id']}/decide",
        headers=env["headers"],
        json={"action": "mark_read"},
    )
    assert read.status_code == 200
    assert read.json()["item"]["review_state"] == "read"
    assert read.json()["item"]["pending_proposal_count"] == 1
    stored = api.CHANGE_INBOX_ITEMS.get(item["inbox_item_id"])
    snapshot = api.CONTINUOUS_RESEARCH_SNAPSHOTS.get(upd["snapshot_id"])
    for inaccessible in (
        {"topic_id": "another-topic"},
        {"account_id": "another-account"},
        {"snapshot_id": "another-snapshot"},
        {"is_simulated": True},
    ):
        assert api._inbox_item_view(stored, snapshot.model_copy(update=inaccessible)).pending_proposal_count is None
    shortcut = env["client"].post(
        f"/v2/research/inbox/{item['inbox_item_id']}/decide",
        headers=env["headers"],
        json={"action": "accept"},
    )
    assert shortcut.status_code == 409

    # Confirmed v1 ledger must NOT have been auto-mutated before user approval
    ledger_before = env["client"].get(
        f"/v2/research/topics/{env['topic_id']}/thesis-ledger",
        headers=env["headers"],
    ).json()
    assert ledger_before["latest_confirmed"]["version"] == 1

    decide_resp = env["client"].post(
        f"/v2/research/topics/{env['topic_id']}/continuous/snapshots/{upd['snapshot_id']}/proposals/{prop['proposal_id']}/decide",
        headers=env["headers"],
        json={"decision": "accept", "decision_note": "Approved after Q4 call", "request_id": "accept-q4"},
    )
    assert decide_resp.status_code == 200, decide_resp.text
    assert decide_resp.json()["pending_proposals"][0]["status"] == "accepted"
    assert inbox_item()["pending_proposal_count"] == 0

    ledger_after = env["client"].get(
        f"/v2/research/topics/{env['topic_id']}/thesis-ledger",
        headers=env["headers"],
    ).json()
    assert ledger_after["latest_confirmed"]["version"] == 2
    assert "18.00%" in ledger_after["latest_confirmed"]["claims"][0]["statement"]


def test_pinned_historical_t0_qa_strict_isolation_and_export_gate(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    t0 = _create_t0(env)
    # Attach T1 source to topic AND advance continuous state to T1
    attach = env["client"].post(
        f"/v2/research/topics/{env['topic_id']}/sources",
        headers=env["headers"],
        json={"parent_version_id": t0["version_id"], "source_ids": [env["sources"]["jpm_t1"]]},
    )
    assert attach.status_code == 201
    m = env["manifest"]
    t1_cutoff = m["cutoffs"]["T1"]["as_of"]
    jpm_src = m["sources"]["jpm_4q25_ex99_2"]
    env["client"].post(
        f"/v2/research/topics/{env['topic_id']}/continuous/updates",
        headers=env["headers"],
        json={
            "as_of": t1_cutoff,
            "trigger_kind": "filing_update",
            "canonical_event_key": f"sec:{jpm_src['accession']}",
            "updated_bundles": {
                "JPM": _bundle_from_manifest(
                    m, "JPM_T1_4Q25", source_id=env["sources"]["jpm_t1"], obtained_at=t1_cutoff
                )
            },
        },
    )

    topic_latest = env["client"].get(f"/v2/research/topics/{env['topic_id']}", headers=env["headers"]).json()
    head_ver_id = topic_latest["versions"][-1]["version_id"]

    src_jpm_t0 = env["sources"]["jpm_t0"]
    src_bac_t0 = env["sources"]["bac_t0"]
    provider = _ScriptedModel(
        lambda _m, _kw: turn(
            "read_sources",
            {"reads": [{"source_id": src_jpm_t0}, {"source_id": src_bac_t0}], "rationale": "read both T0"},
            "r1",
        ),
        lambda _m, _kw: turn(
            "submit_research",
            {"report": "At T0, JPM 3Q25 ROTCE was 20.00%.", "claims": [], "limitations": [], "stopping_reason": "answered"},
            "s1",
        ),
        lambda _m, _kw: turn(
            "submit_research",
            {"report": "At T0, JPM 3Q25 ROTCE was 20.00%.", "claims": [], "limitations": [], "stopping_reason": "answered"},
            "s2",
        ),
    )
    monkeypatch.setattr(api, "challenge_provider", provider)

    run_resp = env["client"].post(
        f"/v2/research/topics/{env['topic_id']}/runs",
        headers={**env["headers"], "Idempotency-Key": uuid4().hex},
        json={
            "parent_version_id": head_ver_id,
            "question_override": "In T0 snapshot, what was JPM ROTCE?",
            "discover_sources": False,
            "pinned_snapshot_id": t0["snapshot_id"],
        },
    )
    assert run_resp.status_code == 202, run_resp.text
    op_id = run_resp.json()["operation"]["operation_id"]
    st = "pending"
    for _ in range(300):
        st = env["client"].get(
            f"/v2/research/topics/{env['topic_id']}/runs/{op_id}",
            headers=env["headers"],
        ).json()["operation"]["status"]
        if st in ("completed", "failed", "cancelled"):
            break
        time.sleep(0.01)
    assert st == "completed"

    first_user_payload = json.dumps(provider.seen_messages[0])
    assert t0["snapshot_id"] in first_user_payload
    assert env["sources"]["jpm_t1"] not in first_user_payload
    assert jpm_src["accession"] not in first_user_payload

    after_topic = env["client"].get(f"/v2/research/topics/{env['topic_id']}", headers=env["headers"]).json()
    last_turn = after_topic["versions"][-1]["content"]["turns"][-1]
    assert last_turn["pinned_snapshot_id"] == t0["snapshot_id"]

    # The historical snapshot remains readable, but its frozen quotes cannot be exported.
    historical_export = env["client"].get(
        f"/v2/research/topics/{env['topic_id']}/continuous/snapshots/{t0['snapshot_id']}/export?format=markdown",
        headers=env["headers"],
    )
    assert historical_export.status_code == 403
    public_snapshot = env["client"].post(
        f"/v2/research/topics/{env['topic_id']}/continuous/snapshots",
        headers=env["headers"],
        json={
            "as_of": t0["as_of"],
            "candidates": [
                {"fact_bundle": c["fact_bundle"], "reference_price": None}
                for c in t0["candidates"]
            ],
        },
    )
    assert public_snapshot.status_code == 200, public_snapshot.text
    public_id = public_snapshot.json()["snapshot_id"]
    exp_ok = env["client"].get(
        f"/v2/research/topics/{env['topic_id']}/continuous/snapshots/{public_id}/export?format=markdown",
        headers=env["headers"],
    )
    assert exp_ok.status_code == 200
    assert "Continuous Research Snapshot" in exp_ok.text
    assert "Comparison baseline" not in exp_ok.text

    # Use public inputs and a synthetic price so this assertion exercises
    # the licensed Markdown export, independently of the restricted replay.
    continuous_path = f"/v2/research/topics/{env['topic_id']}/continuous"
    simulated = env["client"].post(
        f"{continuous_path}/reprice",
        headers=env["headers"],
        json={
            "parent_snapshot_id": public_id, "as_of": t1_cutoff, "is_simulated": True,
            "prices": {"JPM": {"symbol": "JPM", "price_usd": "100.00", "provider": "simulated_control",
                               "is_simulated": True, "status": "current_close"}},
        },
    )
    assert simulated.status_code == 200, simulated.text
    sim_export = env["client"].get(
        f"{continuous_path}/snapshots/{simulated.json()['snapshot_id']}/export?format=markdown",
        headers=env["headers"],
    )
    assert sim_export.status_code == 200, sim_export.text
    assert f"**Comparison baseline**: initial research, as of {t0['as_of']} (`{public_id}`)" in sim_export.text
    assert "hypothetical branch" in sim_export.text
    assert t0["snapshot_id"] not in sim_export.text

    # Non-exportable source permission blocks export with 403
    noexp_src = env["create_src"]("Restricted Excerpt", m["sources"]["jpm_3q25_ex99_2"]["excerpt_file"], export=False)
    noexp_topic = env["client"].post(
        "/v2/research/topics",
        headers=env["headers"],
        json={"question": "Compare restricted", "source_ids": [noexp_src]},
    ).json()
    noexp_snap = env["client"].post(
        f"/v2/research/topics/{noexp_topic['topic_id']}/continuous/snapshots",
        headers=env["headers"],
        json={
            "as_of": m["cutoffs"]["T0"]["as_of"],
            "candidates": [
                {
                    "fact_bundle": _bundle_from_manifest(
                        m, "JPM_T0_3Q25", source_id=noexp_src, obtained_at=m["cutoffs"]["T0"]["as_of"], exportable=False
                    ),
                    "reference_price": None,
                }
            ],
        },
    ).json()
    assert noexp_snap["exportable"] is False
    exp_denied = env["client"].get(
        f"/v2/research/topics/{noexp_topic['topic_id']}/continuous/snapshots/{noexp_snap['snapshot_id']}/export",
        headers=env["headers"],
    )
    assert exp_denied.status_code == 403


def test_simulated_price_control_reprice_flips_ranking_and_isolates_flag(env: dict[str, Any]) -> None:
    t0 = _create_t0(env)
    m = env["manifest"]
    sim = m["simulated_price_controls"]["t0_jpm_discount_flip"]
    resp = env["client"].post(
        f"/v2/research/topics/{env['topic_id']}/continuous/reprice",
        headers=env["headers"],
        json={
            "parent_snapshot_id": t0["snapshot_id"],
            "as_of": m["cutoffs"]["T0"]["as_of"],
            "is_simulated": True,
            "prices": {
                "JPM": {
                    "symbol": "JPM",
                    "price_usd": sim["value"],
                    "price_date": sim["period_end"],
                    "is_simulated": True,
                    "provider": "simulated_control",
                    "status": "current_close",
                    "source_ref": sim["source_ref"],
                }
            },
        },
    )
    assert resp.status_code == 200, resp.text
    repriced = resp.json()
    assert repriced["ranking_order"] == ["JPM", "BAC"]
    assert repriced["reused_operating_research"] is True
    assert repriced["is_simulated"] is True
    assert repriced["update_diff"]["ranking_changed"] is True
    history = env["client"].get(
        f"/v2/research/topics/{env['topic_id']}/continuous/snapshots", headers=env["headers"]
    ).json()
    assert history["latest_snapshot_id"] == t0["snapshot_id"]
    assert any(s["snapshot_id"] == repriced["snapshot_id"] for s in history["snapshots"])
    # Simulated control must not pollute user Change Inbox
    assert env["client"].get("/v2/research/inbox", headers=env["headers"]).json()["items"] == []


def test_tracking_subscriptions_and_account_delete_zero_residue(env: dict[str, Any]) -> None:
    _create_t0(env)
    tr_resp = env["client"].post(
        f"/v2/research/topics/{env['topic_id']}/continuous/tracking",
        headers=env["headers"],
        json={"enabled": True},
    )
    assert tr_resp.status_code == 200, tr_resp.text
    tr_data = tr_resp.json()
    assert tr_data["tracking_status"] == "tracked"
    assert len(tr_data["subscription_ids"]) == 2

    subs = env["client"].get("/v2/research/radar/subscriptions", headers=env["headers"]).json()
    assert {s["symbol"] for s in subs} == {"JPM", "BAC"}
    assert all(s["topic_id"] == env["topic_id"] for s in subs)

    del_resp = env["client"].delete("/v1/auth/account", headers=env["headers"])
    assert del_resp.status_code == 200, del_resp.text

    acct_id = env["account_id"]
    assert list(api.account_items(api.CONTINUOUS_RESEARCH_SNAPSHOTS, acct_id)) == []
    assert list(api.account_items(api.CONTINUOUS_RESEARCH_EVENTS, acct_id)) == []
    assert list(api.account_items(api.WATCH_SUBSCRIPTIONS, acct_id)) == []
