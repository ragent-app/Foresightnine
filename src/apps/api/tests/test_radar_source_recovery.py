"""Deterministic recovery tests. No live SEC or price provider."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app import research_radar_scheduler as radar
from app.fin_data.adapters import sec_events
from app.fin_data.adapters.sec_events import form13dg, scale_anchor
from app.fin_data.adapters.sec_events.pacing import RawSubmissionRow, RawSubmissionsResult, SecPacingError
from app.research_continuous_coverage import checks, merge_checks
from app.research_radar_coverage import scan_checks
from app.research_signals import FailedAccession, PeriodicFilingRef, RawEventCandidate, ScaleAnchor, SecEventScanResult


START = datetime(2025, 10, 8, 19, tzinfo=timezone.utc)
CIK = "0000000011"
ACCESSION = "0000000011-25-000001"


def subscription(*channels):
    return radar.FilingWatchSubscription(
        cik=CIK, symbol="AAA", account_id="test", check_interval_minutes=5,
        watched_channels=list(channels or ("v1_events", "earnings_delta", "call_commitment_verify")))


def result(**kwargs):
    return SecEventScanResult(cik=CIK, entity_id="cik:" + CIK, **kwargs)


def directory(*rows):
    return RawSubmissionsResult(cik=CIK, company_name="AAA", tickers=["AAA"], exchanges=["NYSE"],
        sic=None, is_fpi=False, rows=list(rows), pages_fetched=0, earliest_loaded_date=None)


def by_source(sub):
    return {r.kind: r for r in sub.source_checks}


def sweep(monkeypatch, sub, now, scan, inbox):
    monkeypatch.setattr(radar, "_utcnow", lambda: now)
    saved = []
    summary = radar.run_p1b_radar_sweep(
        subscriptions=[sub], scan_fn=scan, analyze_v1_fn=lambda *_: pytest.fail("unexpected model run"),
        ledger_loader=lambda _: None, existing_inbox_loader=lambda _: inbox, save_subscription=saved.append,
        save_inbox_item=inbox.append)
    assert len(saved) == 1
    # Verify that a process restart does not reset the retry window.
    return radar.FilingWatchSubscription.model_validate_json(saved[0].model_dump_json()), summary


def test_directory_failure_is_not_a_quiet_check_and_backfills_exactly_once(monkeypatch):
    inbox = []
    sub, _ = sweep(monkeypatch, subscription(), START, lambda *_: (result(), {}), inbox)
    broken = result(open_gaps=["submissions_unavailable:provider_rate_limited"])
    sub, summary = sweep(monkeypatch, sub, START + timedelta(minutes=5), lambda *_: (broken, {}), inbox)
    assert summary.error_count == 1 and summary.l1_zero_change_count == 0
    first = by_source(sub)["directory"]
    assert first.status == "throttled" and first.gap_since == first.covered_through == START.isoformat()
    assert first.next_retry_at == (START + timedelta(minutes=15)).isoformat()
    sub, summary = sweep(monkeypatch, sub, START + timedelta(minutes=10), lambda *_: pytest.fail("backoff"), inbox)
    assert by_source(sub)["directory"] == first and summary.l1_zero_change_count == 0
    back = START + timedelta(days=41)

    def fetch(current, _seen):
        assert radar.radar_scan_options(current)["lookback_days"] == 41
        return result(periodic_filings=[PeriodicFilingRef(cik=CIK, accession=ACCESSION, form="NT 10-Q",
            filed_at=START.date() + timedelta(days=1), is_late_notice=True)]), {}

    sub, summary = sweep(monkeypatch, sub, back, fetch, inbox)
    assert len(inbox) == summary.inbox_items_created == 1
    assert by_source(sub)["directory"].covered_through == back.isoformat()
    assert sub.health_status == "healthy" and not by_source(sub)["directory"].gap_since
    duplicate = result(periodic_filings=[PeriodicFilingRef(cik=CIK, accession=ACCESSION,
        form="NT 10-Q", filed_at=START.date() + timedelta(days=1), is_late_notice=True)])
    _, summary = sweep(monkeypatch, sub, back + timedelta(minutes=5), lambda *_: (duplicate, {}), inbox)
    assert len(inbox) == 1 and summary.inbox_items_created == 0


def test_missing_xml_yields_degraded_coverage_and_no_phantom_recovery(monkeypatch):
    inbox = []
    initial = result(failed_accessions=[FailedAccession(accession=ACCESSION, form="4", error_reason="not_found")],
        periodic_filings=[PeriodicFilingRef(cik=CIK, accession="other", form="NT 10-Q",
                                          filed_at=START.date(), is_late_notice=True)])
    sub, summary = sweep(monkeypatch, subscription(), START, lambda *_: (initial, {}), inbox)
    assert len(inbox) == 1 and summary.degraded_count == 1
    rows = by_source(sub)
    assert rows["insider"].status == "missing" and rows["directory"].status == rows["ownership"].status == "ok"
    assert ACCESSION not in radar.seen_accessions_for_channel(sub, "v1")
    assert "insider_trade" not in radar.radar_scan_options(sub)["categories"]
    sub, _ = sweep(monkeypatch, sub, START + timedelta(minutes=5), lambda *_: (result(), {}), inbox)
    assert by_source(sub)["insider"] == rows["insider"]
    sub, summary = sweep(monkeypatch, sub, START + timedelta(minutes=10), lambda *_: (result(), {}), inbox)
    info = by_source(sub)["insider"]
    assert info.reason == "incomplete_backfill" and summary.l1_zero_change_count == 0
    assert info.next_retry_at == (START + timedelta(minutes=30)).isoformat()
    repaired = result(processed_accessions={ACCESSION: "context_only"})
    sub, summary = sweep(monkeypatch, sub, START + timedelta(minutes=30), lambda *_: (repaired, {}), inbox)
    assert summary.degraded_count == 0 and not sub.failed_accessions and len(inbox) == 1
    assert by_source(sub)["insider"].status == "ok" and not by_source(sub)["insider"].pending_accessions
    assert radar.summarize_radar_health([sub], inbox).subscriptions[0].source_checks == sub.source_checks


def test_efts_failure_is_not_empty_success_and_only_affected_work_backs_off(monkeypatch):
    monkeypatch.setattr(sec_events, "fetch_company_submissions", lambda *a, **k: directory())
    monkeypatch.setattr(sec_events, "build_scale_anchor", lambda *a, **k: pytest.fail("no event to size"))
    calls = []

    def efts(*args, **kwargs):
        calls.append(args[0])
        if len(calls) == 1:
            raise SecPacingError("source_timeout")
        return {"hits": {"hits": [], "total": {"value": 0}}}, ""

    monkeypatch.setattr(form13dg, "sec_get_json", efts)

    def scan(sub, seen):
        return sec_events.scan_sec_material_events(CIK, user_agent=None, as_of=START.date(),
                                                   **radar.radar_scan_options(sub))

    sub, _ = sweep(monkeypatch, subscription(), START, scan, [])
    assert len(calls) == 1 and by_source(sub)["ownership"].status == "failed"
    sub, _ = sweep(monkeypatch, sub, START + timedelta(minutes=5), scan, [])
    assert len(calls) == 1 and by_source(sub)["insider"].checked_at != START.isoformat()
    sub, _ = sweep(monkeypatch, sub, START + timedelta(minutes=10), scan, [])
    assert len(calls) == 2 and by_source(sub)["ownership"].status == "ok"
    assert sub.health_status == "healthy"


def test_periodic_only_uses_no_supplemental_source(monkeypatch):
    sub = subscription("call_commitment_verify")
    monkeypatch.setattr(sec_events, "parse_form4_raw", lambda *_a, **_k: pytest.fail("not enabled"))
    monkeypatch.setattr(sec_events, "build_scale_anchor", lambda *_a, **_k: pytest.fail("not enabled"))
    submissions = directory(*[RawSubmissionRow(cik=CIK, accession=str(i), nodash=str(i), form=f, filed_at=START.date())
                              for i, f in enumerate(("4", "10-Q"))])

    def scan(current, _seen):
        params = radar.radar_scan_options(current)
        assert params["categories"] == [] and not params["enable_13dg_efts_backfill"]
        res, text = sec_events.scan_sec_material_events(CIK, submissions_override=submissions,
                                                        user_agent=None, as_of=START.date(), **params)
        assert len(res.periodic_filings) == 1 and res.metrics.l1_cache_misses == 0
        return res, text

    checked, _ = sweep(monkeypatch, sub, START, scan, [])
    assert by_source(checked)["insider"].status == by_source(checked)["ownership"].status == "disabled"


def test_scale_throttle_stops_followup_taxonomies(monkeypatch):
    calls = []
    def limited(*args, **kwargs):
        calls.append(args[0])
        raise SecPacingError("provider_rate_limited")
    monkeypatch.setattr(scale_anchor, "sec_get_json", limited)
    anchor = scale_anchor.build_scale_anchor(CIK, as_of_filed_date=START.date(), user_agent=None, is_fpi=False)
    assert len(calls) == 1
    sub, _ = sweep(monkeypatch, subscription(), START, lambda *_: (result(scale_anchor=anchor), {}), [])
    assert by_source(sub)["scale"].status == "throttled"
    assert not radar.radar_scan_options(sub)["include_scale_anchor"]


def scale_event(category="material_8k", items=(), **facts):
    form = {"material_8k": "8-K", "ownership_13dg": "SC 13D", "insider_trade": "4"}[category]
    return RawEventCandidate(candidate_id="event", cik=CIK, category=category, form=form, accession=ACCESSION,
                             event_thread_key="thread", filed_at=START.date(), source_id="s", sec_url="",
                             items=list(items), facts=facts)


def checked_scale(anchor, *candidates, prior=None, minutes=0):
    sub = prior or subscription()
    rows = scan_checks(sub, START + timedelta(minutes=minutes),
                       result(scale_anchor=anchor, target_candidates=list(candidates)))
    return sub.model_copy(update={"source_checks": rows})


def test_scale_optional_404_and_missing_required_metric_recovery(monkeypatch):
    flow = {"start": "2024-01-01", "end": "2024-12-31", "val": 100, "filed": "2025-02-01", "form": "10-K"}
    available = {"Assets": {"units": {"USD": [{k: v for k, v in flow.items() if k != "start"}]}}}
    missing_tags = []

    def concept(url, **kwargs):
        tag = url.split("/")[-1].removesuffix(".json")
        if tag not in available:
            missing_tags.append(tag)
            raise SecPacingError("not_found", status_code=404)
        return available[tag], ""

    monkeypatch.setattr(scale_anchor, "sec_get_json", concept)
    event = scale_event(items=["1.01"])
    partial = scale_anchor.build_scale_anchor(CIK, as_of_filed_date=START.date(), user_agent=None)
    assert partial.latest_total_assets == "100" and "Revenues" in missing_tags
    sub = checked_scale(partial, event)
    assert by_source(sub)["scale"].status == "missing"
    assert by_source(sub)["scale"].reason == "missing_scale_metrics|needs=revenue"
    assert by_source(sub)["filing"].status == by_source(sub)["directory"].status == "ok"
    # The filing has been seen. An otherwise successful retry must still obtain revenue.
    sub = checked_scale(partial, prior=sub, minutes=10)
    assert by_source(sub)["scale"].consecutive_failures == 2
    assert not by_source(sub)["scale"].covered_through
    available["SalesRevenueNet"] = {"units": {"USD": [flow]}}
    missing_tags.clear()
    complete = scale_anchor.build_scale_anchor(CIK, as_of_filed_date=START.date(), user_agent=None)
    assert complete.latest_ttm_revenue == "100" and "Revenues" in missing_tags
    sub = checked_scale(complete, prior=sub, minutes=30)
    assert by_source(sub)["scale"].status == "ok" and not by_source(sub)["scale"].reason
    assert by_source(checked_scale(complete, event))["scale"].status == "ok"


def test_scale_requires_only_relevant_share_and_value_denominators():
    shares = ScaleAnchor(cik=CIK, shares_outstanding="100", scale_anchor_gaps=["missing_us_gaap_and_ifrs_scale_facts"])
    owner = scale_event("ownership_13dg", aggregate_shares="9")
    reported = scale_event("ownership_13dg", aggregate_shares="0", percent_of_class="0")
    assert by_source(checked_scale(shares, owner))["scale"].status == "ok"
    assert by_source(checked_scale(ScaleAnchor(cik=CIK), reported))["scale"].status == "ok"
    adr = shares.model_copy(update={"share_unit_basis": "ordinary_vs_adr_unverified"})
    assert by_source(checked_scale(adr, owner))["scale"].reason.endswith("needs=shares_outstanding")
    trade = scale_event("insider_trade", aggregated_trades=[{"total_value_usd": "50000"}])
    assert by_source(checked_scale(shares, trade))["scale"].reason.endswith("needs=public_float")
    assert by_source(checked_scale(shares, scale_event("insider_trade")))["scale"].status == "ok"


def test_scale_pending_fields_survive_throttle_and_recheck_after_cooldown():
    limited = ScaleAnchor(cik=CIK, scale_anchor_gaps=["xbrl_fetch_failed:provider_rate_limited"])
    sub = checked_scale(limited, scale_event(items=["2.01"]))
    assert by_source(sub)["scale"].status == "throttled"
    sub = checked_scale(None, scale_event("insider_trade"), prior=sub, minutes=5)
    assert by_source(sub)["scale"].checked_at == START.isoformat()
    assert by_source(sub)["scale"].reason.endswith("needs=shares_outstanding,total_assets")
    assets = ScaleAnchor(cik=CIK, latest_total_assets="100", currency="USD")
    sub = checked_scale(assets, prior=sub, minutes=10)
    assert by_source(sub)["scale"].status == "missing"
    assert by_source(sub)["scale"].reason.endswith("needs=shares_outstanding")


def test_scale_rejects_wrong_units_only_for_affected_metrics():
    fact = {"end": "2024-12-31", "val": 100, "filed": "2025-02-01", "form": "10-K"}
    facts = {"us-gaap": {"Assets": {"units": {"EUR": [fact]}},
                         "Revenues": {"units": {"USD": [dict(fact, start="2024-01-01")]}}},
             "dei": {"EntityCommonStockSharesOutstanding": {"units": {"USD": [fact]}}}}
    anchor = scale_anchor.build_scale_anchor(CIK, as_of_filed_date=START.date(), user_agent=None, facts_override=facts)
    assert anchor.latest_total_assets is None and anchor.shares_outstanding is None
    assert by_source(checked_scale(anchor, scale_event(items=["1.01"])))["scale"].status == "ok"
    sub = checked_scale(anchor, scale_event(items=["2.06"]), scale_event("insider_trade"))
    assert by_source(sub)["scale"].reason.endswith("needs=shares_outstanding,total_assets")


def test_quote_staleness_and_dividend_gap_are_independent():
    quote = SimpleNamespace(provider="licensed", status="current_close", price_usd="100", price_date="2025-10-08")
    bundle = SimpleNamespace(dividends_per_share_annual_usd=None)
    meta, error = merge_checks({"tracking_status": "untracked"}, checks("AAA", START.isoformat(), False, quote, bundle=bundle), None)
    assert meta["tracking_status"] == "untracked"
    assert not error and next(r for r in meta["source_checks"] if r["kind"] == "dividend")["status"] == "missing"
    quote.status = "stale_close"
    bundle.dividends_per_share_annual_usd = "0"
    later = (START + timedelta(days=1)).isoformat()
    meta, error = merge_checks(meta, checks("AAA", later, False, quote, bundle=bundle), None)
    rows = {r["kind"]: r for r in meta["source_checks"]}
    assert "报价过期" in error and rows["price"]["covered_through"] == START.isoformat()
    assert rows["dividend"]["status"] == "ok" and rows["disclosure"]["covered_through"] == later
    earlier = (START - timedelta(hours=2)).astimezone(timezone(timedelta(hours=8))).isoformat()
    replay, _ = merge_checks(meta, checks("AAA", earlier, True, None, failed=True), None)
    assert replay == meta


@pytest.mark.parametrize(("reason", "status"), [
    ("submissions_page_failed:part.json:source_timeout", "failed"),
    ("submissions_pagination_cap_reached:stopped_at_2025-10-07", "missing"),
    ("submissions_unavailable:policy_denied", "blocked"),
])
def test_incomplete_directory_cannot_advance_success(monkeypatch, reason, status):
    sub, _ = sweep(monkeypatch, subscription(), START, lambda *_: (result(), {}), [])
    partial = result(open_gaps=[reason])
    sub, summary = sweep(monkeypatch, sub, START + timedelta(minutes=5), lambda *_: (partial, {}), [])
    rows = by_source(sub)
    assert summary.error_count == 1 and not summary.l1_zero_change_count
    assert rows["directory"].status == status
    assert rows["directory"].last_successful_at == rows["insider"].covered_through == START.isoformat()


def test_xml_rate_limit_does_not_fan_out_to_every_filing(monkeypatch):
    calls = []
    def throttle(*args, **kwargs):
        calls.append(args[0].accession)
        raise SecPacingError("provider_rate_limited")
    monkeypatch.setattr(sec_events, "parse_form4_raw", throttle)
    submissions = directory(*[RawSubmissionRow(cik=CIK, accession=str(i), nodash=str(i), form=f, filed_at=START.date())
                              for i, f in enumerate(("4", "4/A", "4", "10-Q"))])

    def scan(current, _seen):
        res, text = sec_events.scan_sec_material_events(CIK, submissions_override=submissions,
            as_of=START.date(), user_agent=None, **radar.radar_scan_options(current))
        assert len(res.periodic_filings) == 1
        return res, text

    sub, _ = sweep(monkeypatch, subscription(), START, scan, [])
    info = by_source(sub)["insider"]
    assert len(calls) == 1 and info.status == "throttled"
    assert info.pending_accessions == ["0", "1", "2"]
    assert not radar.seen_accessions_for_channel(sub, "v1")


def test_scale_failure_is_isolated_from_directory(monkeypatch):
    def broken(*args, **kwargs):
        raise ValueError("unexpected payload")
    monkeypatch.setattr(sec_events, "build_scale_anchor", broken)
    def scan(current, _seen):
        return sec_events.scan_sec_material_events(CIK, submissions_override=directory(), as_of=START.date(),
                                                    user_agent=None, include_scale_anchor=True)
    sub, summary = sweep(monkeypatch, subscription(), START, scan, [])
    assert by_source(sub)["scale"].status == "failed"
    assert by_source(sub)["directory"].status == "ok"
    assert summary.degraded_count == 1 and summary.error_count == 0


@pytest.mark.parametrize("days", [48, 365, 400])
def test_process_downtime_resumes_from_coverage_and_does_not_hide_an_older_gap(monkeypatch, days):
    inbox = []
    sub, _ = sweep(monkeypatch, subscription(), START, lambda *_: (result(), {}), inbox)
    assert not by_source(sub)["directory"].gap_since  # No explicit failure before shutdown.
    resumed = START + timedelta(days=days)

    def check_backfill(current, _seen):
        width = radar.radar_scan_options(current)["lookback_days"]
        assert width == min(days, 365)
        notice = PeriodicFilingRef(cik=CIK, accession=ACCESSION, form="NT 10-Q",
                                   filed_at=resumed.date() - timedelta(days=32), is_late_notice=True)
        return result(as_of=resumed.date(), lookback_days=width, periodic_filings=[notice]), {}

    sub, summary = sweep(monkeypatch, sub, resumed, check_backfill, inbox)
    assert len(inbox) == 1 and summary.inbox_items_created == 1
    row = by_source(sub)["directory"]
    assert row.last_successful_at == resumed.isoformat()
    if days <= 365:
        assert sub.health_status == "healthy" and row.covered_through == resumed.isoformat()
        assert not row.gap_since and not row.gap_until
        return
    assert sub.health_status == "degraded" and row.reason == "history_window_incomplete"
    assert row.gap_since == row.covered_through == START.isoformat()
    assert row.gap_until == (resumed - timedelta(days=365)).replace(hour=0).isoformat()
    assert radar.radar_scan_options(sub)["lookback_days"] == sub.lookback_days
    later = resumed + timedelta(minutes=5)
    sub, quiet = sweep(monkeypatch, sub, later, lambda *_: (result(lookback_days=30), {}), inbox)
    state = by_source(sub)["directory"]
    assert state.last_successful_at == later.isoformat() and state.gap_until == row.gap_until
    assert state.covered_through == START.isoformat() and sub.health_status == "degraded"
    assert quiet.l1_zero_change_count == 0 and len(inbox) == 1
