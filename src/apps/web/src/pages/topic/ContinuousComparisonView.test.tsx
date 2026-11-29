import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { ContinuousResearchSnapshot, ContinuousTopicHistoryView } from "../../api/continuous";
import { jsonResponse, storeSession } from "../../test/fixtures";
import { ContinuousComparisonView } from "./ContinuousComparisonView";

function makeSnapshot(overrides: Partial<ContinuousResearchSnapshot> = {}): ContinuousResearchSnapshot {
  return {
    schema_version: "v1",
    snapshot_id: "csnp_t0",
    topic_id: "topic_1",
    version_id: "ver_t0",
    parent_snapshot_id: null,
    account_id: "acct_1",
    as_of: "2025-11-05T16:30:00-05:00",
    created_at: "2025-11-05T21:30:00+00:00",
    trigger_kind: "initial_t0",
    question: "Compare JPM and BAC over 12 months",
    horizon_months: 12,
    currency: "USD",
    candidates: [
      {
        symbol: "BAC",
        cik: "0000070858",
        company_name: "Bank of America Corp",
        fact_bundle: {
          bundle_id: "bnd_bac",
          entity_id: "cik:0000070858",
          cik: "0000070858",
          symbol: "BAC",
          company_name: "Bank of America Corp",
          disclosure_rule_version: "v4a.3",
          accession: "0000070858-25-000390",
          form_type: "8-K",
          period_end_date: "2025-09-30",
          period_label: "2025-Q3",
          disclosed_at: "2025-10-31T20:36:23Z",
          obtained_at: "2025-11-05T21:30:00Z",
          source_ids: ["src_bac_t0"],
          content_sha256: "bac_sha",
          operating_metrics: [],
          counter_evidence: ["Deposit beta sensitivity"],
          open_gaps: [],
          tbvps_reported_usd: "28.39",
          rotce_pct: "15.43",
          cet1_pct: "11.60",
          exportable: true,
        },
        reference_price: {
          symbol: "BAC",
          price_usd: "52.45",
          price_date: "2025-11-05",
          exchange: "NYSE",
          provider: "twelve_data",
          license_scope: "dev_personal_non_commercial",
          is_simulated: false,
          split_basis: "split_adjusted_unadjusted_div",
          dividend_basis: "trailing_4q_declared_dps",
          price_disclosure_order: "close_after_disclosure",
          status: "current_close",
          exportable: true,
        },
        scenarios: [
          {
            scenario_name: "base",
            horizon_months: 12,
            currency: "USD",
            tbvps_basis: "reported_market_convention",
            starting_tbvps_usd: "28.39",
            rotce_assumption_pct: "15.43",
            coe_pct: "10.00",
            terminal_g_pct: "3.00",
            projected_ending_tbvps_usd: "31.71",
            target_ptbv_multiple: "1.78",
            multiple_rationale: "Gordon",
            ending_price_usd: "56.44",
            period_cash_dividends_per_share_usd: "1.06",
            dividend_rationale: "4Q",
            price_return_pct: "7.61",
            dividend_yield_pct: "2.02",
            total_return_pct: "9.63",
            formula_version: "bank_total_return_v1",
          },
          {
            scenario_name: "downside",
            horizon_months: 12,
            currency: "USD",
            tbvps_basis: "reported_market_convention",
            starting_tbvps_usd: "28.39",
            rotce_assumption_pct: "12.93",
            coe_pct: "11.00",
            terminal_g_pct: "2.50",
            projected_ending_tbvps_usd: "31.00",
            target_ptbv_multiple: "1.23",
            multiple_rationale: "Stress",
            ending_price_usd: "38.13",
            period_cash_dividends_per_share_usd: "1.06",
            dividend_rationale: "4Q",
            price_return_pct: "-27.30",
            dividend_yield_pct: "2.02",
            total_return_pct: "-25.28",
            formula_version: "bank_total_return_v1",
          },
        ],
        recommendation_tier: "prefer",
        relative_to: ["JPM"],
        decisive_reasons: ["Positive expected return"],
        strongest_counterpoint: "Deposit beta sensitivity",
        missing_inputs: [],
      },
      {
        symbol: "JPM",
        cik: "0000019617",
        company_name: "JPMorgan Chase & Co.",
        fact_bundle: {
          bundle_id: "bnd_jpm",
          entity_id: "cik:0000019617",
          cik: "0000019617",
          symbol: "JPM",
          company_name: "JPMorgan Chase & Co.",
          disclosure_rule_version: "v4a.3",
          accession: "0001628280-25-044845",
          form_type: "8-K",
          period_end_date: "2025-09-30",
          period_label: "2025-Q3",
          disclosed_at: "2025-11-04T21:18:08Z",
          obtained_at: "2025-11-05T21:30:00Z",
          source_ids: ["src_jpm_t0"],
          content_sha256: "jpm_sha",
          operating_metrics: [],
          counter_evidence: ["Rich P/TBV valuation"],
          open_gaps: [],
          tbvps_reported_usd: "105.70",
          rotce_pct: "20.00",
          cet1_pct: "14.80",
          exportable: true,
        },
        reference_price: {
          symbol: "JPM",
          price_usd: "311.68",
          price_date: "2025-11-05",
          exchange: "NYSE",
          provider: "twelve_data",
          license_scope: "dev_personal_non_commercial",
          is_simulated: false,
          split_basis: "split_adjusted_unadjusted_div",
          dividend_basis: "trailing_4q_declared_dps",
          price_disclosure_order: "close_after_disclosure",
          status: "current_close",
          exportable: true,
        },
        scenarios: [
          {
            scenario_name: "base",
            horizon_months: 12,
            currency: "USD",
            tbvps_basis: "reported_market_convention",
            starting_tbvps_usd: "105.70",
            rotce_assumption_pct: "20.00",
            coe_pct: "10.00",
            terminal_g_pct: "3.00",
            projected_ending_tbvps_usd: "121.29",
            target_ptbv_multiple: "2.43",
            multiple_rationale: "Gordon",
            ending_price_usd: "294.73",
            period_cash_dividends_per_share_usd: "5.55",
            dividend_rationale: "4Q",
            price_return_pct: "-5.44",
            dividend_yield_pct: "1.78",
            total_return_pct: "-3.66",
            formula_version: "bank_total_return_v1",
          },
        ],
        recommendation_tier: "low_appeal",
        relative_to: ["BAC"],
        decisive_reasons: ["Valuation stretch"],
        strongest_counterpoint: "Rich P/TBV valuation",
        missing_inputs: [],
      },
    ],
    ranking_order: ["BAC", "JPM"],
    flip_conditions: [
      {
        condition_id: "flp_1",
        kind: "price_threshold",
        target_symbol: "JPM",
        metric_key: "reference_price_usd",
        operator: "lte",
        threshold_value: "273.92",
        unit: "USD_per_share",
        description: "If JPM drops <= $273.92, JPM overtakes BAC.",
        effect_summary: "Flips #1 ranking from BAC to JPM.",
      },
    ],
    comparability_warnings: [],
    update_diff: null,
    pending_proposals: [],
    tracking_status: "untracked",
    source_event_keys: [],
    reused_operating_research: false,
    exportable: true,
    is_simulated: false,
    ...overrides,
  };
}

function wrap(ui: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

describe("ContinuousComparisonView", () => {
  it("renders T0 comparison, supports switching to historical snapshot, proposals, and tracking", async () => {
    storeSession();
    const fetchSpy = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/proposals/prop_1/decide")) {
        return jsonResponse(makeSnapshot({ snapshot_id: "csnp_t1" }));
      }
      if (url.includes("/tracking")) {
        return jsonResponse({ topic_id: "topic_1", tracking_status: "tracked", subscription_ids: ["sub_1", "sub_2"] });
      }
      return jsonResponse({});
    });
    vi.stubGlobal("fetch", fetchSpy);

    const t0 = makeSnapshot({ snapshot_id: "csnp_t0" });
    const t1 = makeSnapshot({
      snapshot_id: "csnp_t1",
      parent_snapshot_id: "csnp_t0",
      as_of: "2026-01-13T16:30:00-05:00",
      trigger_kind: "filing_update",
      pending_proposals: [
        {
          proposal_id: "prop_1",
          target_claim_id: "clm_jpm",
          target_kind: "confirmed_thesis",
          symbol: "JPM",
          old_statement: "JPM sustains 20% ROTCE",
          proposed_statement: "Reassess JPM after Q4 ROTCE 18.00%",
          evidence_refs: ["src_jpm_t1"],
          rationale: "4Q25 ROTCE fell 200bps",
          status: "pending",
        },
      ],
      update_diff: {
        parent_snapshot_id: "csnp_t0",
        trigger_kind: "filing_update",
        conclusion_changed: true,
        ranking_changed: false,
        old_ranking: ["BAC", "JPM"],
        new_ranking: ["BAC", "JPM"],
        affected_symbols: ["JPM"],
        reused_symbols: ["BAC"],
        report_period_mismatch_notes: ["Reporting period mismatch across candidates: JPM=2025-Q4, BAC=2025-Q3"],
        metric_changes: [],
        assumption_impacts: [],
        dual_price_decompositions: [
          {
            symbol: "JPM",
            old_price_usd: "311.68",
            new_price_usd: "310.90",
            fundamental_effect_pp: "-7.20",
            price_effect_pp: "+0.25",
            ranking_at_old_price: ["BAC", "JPM"],
            ranking_at_new_price: ["BAC", "JPM"],
          },
        ],
        explanation: "Updated JPM to 2025-Q4; reused BAC.",
        check_status: "checked_changed",
      },
    });

    const history: ContinuousTopicHistoryView = {
      topic_id: "topic_1",
      tracking_status: "untracked",
      latest_snapshot_id: "csnp_t1",
      latest_check_status: "check_failed",
      latest_check_error: "SEC upstream 503",
      last_successful_check_at: "2026-01-13T16:30:00-05:00",
      snapshots: [t0, t1],
      latest_snapshot: t1,
    };

    const onSelectSnapshot = vi.fn();
    const { unmount } = wrap(
      <ContinuousComparisonView
        topicId="topic_1"
        history={history}
        selectedSnapshotId="csnp_t0"
        onSelectSnapshot={onSelectSnapshot}
      />,
    );

    expect(screen.getByTestId("pinned-snapshot-banner")).toBeTruthy();
    expect(screen.getByTestId("check-failed-banner").textContent).toContain("SEC upstream 503");
    expect(screen.getByTestId("candidate-card-BAC").textContent).toContain("9.63%");
    expect(screen.getByTestId("candidate-card-JPM").textContent).toContain("-3.66%");

    fireEvent.click(screen.getByRole("button", { name: "回到最新快照" }));
    expect(onSelectSnapshot).toHaveBeenCalledWith(null);

    fireEvent.change(screen.getByLabelText("切换快照版本"), { target: { value: "csnp_t0" } });
    expect(onSelectSnapshot).toHaveBeenCalledWith("csnp_t0");

    // Re-render on T1 to verify proposal and tracking mutations
    unmount();
    wrap(
      <ContinuousComparisonView
        topicId="topic_1"
        history={history}
        selectedSnapshotId={null}
        onSelectSnapshot={onSelectSnapshot}
      />,
    );
    expect(screen.getByTestId("snapshot-diff-banner").textContent).toContain("Reporting period mismatch");
    fireEvent.click(screen.getByRole("button", { name: "接受判断更新" }));
    await waitFor(() =>
      expect(fetchSpy).toHaveBeenCalledWith(
        expect.stringContaining("/continuous/snapshots/csnp_t1/proposals/prop_1/decide"),
        expect.anything(),
      ),
    );
    fireEvent.click(screen.getByRole("button", { name: "开启持续跟踪" }));
    await waitFor(() =>
      expect(fetchSpy).toHaveBeenCalledWith(
        expect.stringContaining("/continuous/tracking"),
        expect.anything(),
      ),
    );
  });

  it("renders corporate metrics, triggers check-now, submits simulated reprice, and fills manual price", async () => {
    storeSession();
    const fetchSpy = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/continuous/check-now")) {
        return jsonResponse({
          snapshot: makeSnapshot({ snapshot_id: "csnp_corp_checked" }),
          deduplicated: false,
          check_status: "checked_changed",
        });
      }
      if (url.includes("/continuous/reprice")) {
        expect(String(init?.body ?? "")).toContain('"is_simulated":true');
        return jsonResponse(makeSnapshot({ snapshot_id: "csnp_sim_1", is_simulated: true }));
      }
      return jsonResponse({});
    });
    vi.stubGlobal("fetch", fetchSpy);

    const base = makeSnapshot({ snapshot_id: "csnp_corp_t0" });
    const cand0 = base.candidates[0]!;
    const corpSnap: ContinuousResearchSnapshot = {
      ...base,
      candidates: [
        {
          ...cand0,
          symbol: "NVDA",
          cik: "0001045810",
          company_name: "NVIDIA Corp",
          fact_bundle: {
            ...cand0.fact_bundle,
            symbol: "NVDA",
            valuation_model: "corp_fcf_total_return_v1",
            fcf_per_share_ttm_usd: "3.15",
            eps_ttm_usd: "2.95",
            revenue_yoy_pct: "78.40",
            roic_pct: "64.20",
          },
          reference_price: {
            ...cand0.reference_price!,
            symbol: "NVDA",
            price_usd: null,
            status: "unavailable",
          },
          scenarios: [],
          recommendation_tier: "needs_verification",
          missing_inputs: ["reference_price_usd"],
        },
      ],
      ranking_order: ["NVDA"],
    };
    const corpHistory: ContinuousTopicHistoryView = {
      topic_id: "topic_1",
      tracking_status: "untracked",
      latest_snapshot_id: "csnp_corp_t0",
      snapshots: [corpSnap],
      latest_snapshot: corpSnap,
    };

    const onSelectSnapshot = vi.fn();
    wrap(
      <ContinuousComparisonView
        topicId="topic_1"
        history={corpHistory}
        selectedSnapshotId={null}
        onSelectSnapshot={onSelectSnapshot}
      />,
    );

    const card = screen.getByTestId("candidate-card-NVDA");
    expect(card.textContent).toContain("FCF/股 $3.15");
    expect(card.textContent).toContain("EPS $2.95");
    expect(card.textContent).toContain("营收同比 78.40%");
    expect(card.textContent).toContain("ROIC 64.20%");

    fireEvent.click(screen.getByRole("button", { name: "立即检查更新" }));
    await waitFor(() =>
      expect(fetchSpy).toHaveBeenCalledWith(
        expect.stringContaining("/continuous/check-now"),
        expect.anything(),
      ),
    );

    fireEvent.click(screen.getByRole("button", { name: "模拟调价试算" }));
    fireEvent.change(screen.getByLabelText("模拟目标价（USD）"), { target: { value: "145.50" } });
    fireEvent.click(screen.getByRole("button", { name: "生成模拟对照" }));
    await waitFor(() =>
      expect(fetchSpy).toHaveBeenCalledWith(
        expect.stringContaining("/continuous/reprice"),
        expect.anything(),
      ),
    );

    fireEvent.change(screen.getByLabelText("NVDA 手动参考价"), { target: { value: "138.25" } });
    fireEvent.click(screen.getByRole("button", { name: "填入参考价并重算" }));
    await waitFor(() => {
      const calls = fetchSpy.mock.calls.filter(([u]) => String(u).includes("/continuous/check-now"));
      expect(calls.length).toBeGreaterThanOrEqual(2);
      expect(String(calls[calls.length - 1]?.[1]?.body ?? "")).toContain("138.25");
    });
  });
});
