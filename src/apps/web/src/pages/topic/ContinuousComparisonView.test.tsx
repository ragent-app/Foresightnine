import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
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
  it("keeps public comparison unchanged while reviewing a held price change", async () => {
    storeSession();
    let positions: object[] = [];
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse({ positions })));
    const t0 = makeSnapshot();
    const t1 = makeSnapshot({ snapshot_id: "csnp_t1", parent_snapshot_id: t0.snapshot_id, update_diff: {
      parent_snapshot_id: t0.snapshot_id, trigger_kind: "filing_update", conclusion_changed: true,
      ranking_changed: false, old_ranking: ["BAC", "JPM"], new_ranking: ["BAC", "JPM"],
      affected_symbols: ["JPM"], reused_symbols: ["BAC", "JPM"], report_period_mismatch_notes: [],
      metric_changes: [], assumption_impacts: [], dual_price_decompositions: [{
        symbol: "JPM", old_price_usd: "300", new_price_usd: "320", ranking_at_old_price: ["BAC", "JPM"], ranking_at_new_price: ["BAC", "JPM"],
      }], explanation: "Price update", check_status: "checked_changed",
    }});
    const history: ContinuousTopicHistoryView = { topic_id: "topic_1", tracking_status: "untracked", snapshots: [t0, t1], latest_snapshot: t1 };
    const renderState = async (state: object[]) => {
      positions = state;
      const view = wrap(<ContinuousComparisonView topicId="topic_1" history={history} selectedSnapshotId={null} onSelectSnapshot={vi.fn()} />);
      await waitFor(() => expect(vi.mocked(fetch)).toHaveBeenCalled());
      return view;
    };
    let view = await renderState([]);
    const publicText = ["BAC", "JPM"].map((symbol) => screen.getByTestId(`candidate-card-${symbol}`).textContent);
    expect(screen.queryByTestId("holding-review-JPM")).toBeNull();
    view.unmount();
    view = await renderState([{symbol: "JPM", is_watchlist: false, weight_pct: null}]);
    await waitFor(() => expect(screen.getByTestId("holding-review-JPM").textContent).toContain("持仓比例未知"));
    expect(screen.getByTestId("holding-review-JPM").textContent).toContain("参考价 $300 → $320");
    expect(screen.getByTestId("holding-review-JPM").textContent).toContain("未列出该标的经营数据变化");
    expect(screen.queryByTestId("holding-review-BAC")).toBeNull();
    expect(screen.getByTestId("candidate-card-BAC").textContent).toBe(publicText[0]);
    view.unmount();
    view = await renderState([{symbol: "JPM", is_watchlist: false, weight_pct: null, holding_thesis: "估值仍合理"}]);
    await waitFor(() => expect(screen.getByTestId("candidate-card-JPM").textContent).toContain("持仓备注 · 估值仍合理"));
    expect(screen.getByTestId("holding-review-JPM").textContent).toContain("已确认条件另行复核");
    expect(screen.getByTestId("candidate-card-JPM").textContent).not.toContain("#2 JPM");
    view.unmount();
    const historical = wrap(<ContinuousComparisonView topicId="topic_1" history={history} selectedSnapshotId={t0.snapshot_id} onSelectSnapshot={vi.fn()} />);
    expect(screen.queryByTestId("holding-review-JPM")).toBeNull();
    expect(screen.queryByText(/持仓备注/)).toBeNull();
    historical.unmount();
  });
  it("shows versioned judgments and distinguishes evidence from risk prompts", () => {
    storeSession();
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse({})));
    const prior = makeSnapshot({ snapshot_id: "prior" });
    const snapshot = { ...makeSnapshot({ snapshot_id: "current" }), judgments: [{
      judgment_id: "j1", symbol: "JPM", version_id: "current", previous_version_id: "prior",
      statement: "现金流转换仍需验证", status: "unresolved" as const, reason: "资料不足",
      subject: "现金流转换", assumptions: [], observed_metrics: {}, calculation_status: "available" as const,
      comparison_scope: "complete" as const, recommendation_status: "needs_verification" as const, review_required: true,
      counter_evidence: ["现金流下降"], evidence_refs: ["src_1"], gaps: ["缺少分部数据"],
      watch_conditions: ["下次披露"], metric_keys: [], affected_claim_ids: [], change_kind: "initial" as const,
    }] };
    const onSelect = vi.fn();
    const history: ContinuousTopicHistoryView = { topic_id: "topic_1", tracking_status: "untracked", snapshots: [prior, snapshot], latest_snapshot: snapshot };
    wrap(<ContinuousComparisonView topicId="topic_1" history={history} selectedSnapshotId={null} onSelectSnapshot={onSelect} />);
    const panel = screen.getByRole("region", { name: "本版研究判断" });
    expect(panel.textContent).toContain("JPM · 尚待核实");
    expect(panel.textContent).toContain("可做情景试算");
    expect(panel.textContent).toContain("推荐度待核实");
    expect(panel.textContent).toContain("反证：现金流下降");
    expect(panel.textContent).toContain("待核实：缺少分部数据");
    fireEvent.click(within(panel).getByText("判断依据与版本"));
    expect(panel.textContent).toContain("证据：src_1");
    fireEvent.click(within(panel).getByRole("button", { name: "查看上一版" }));
    expect(onSelect).toHaveBeenCalledWith("prior");
    const returns = screen.getByRole("table", {name: "持有期情景回报对比"});
    expect(returns.querySelector("caption")?.textContent).toContain("2025-11-05");
    expect(returns.querySelector("tbody")?.textContent).not.toContain("2025-11-05");
    expect(screen.getByText(/排序取决于假设，不构成投资建议/)).toBeTruthy();
    expect(screen.getByText("风险提示（证据待核实）")).toBeTruthy();
  });

  it("does not assign ranks when the comparison is unranked", () => {
    storeSession();
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse({})));
    const snapshot = makeSnapshot({ ranking_order: [], flip_conditions: [] });
    const history: ContinuousTopicHistoryView = {
      topic_id: "topic_1", tracking_status: "untracked", latest_snapshot_id: snapshot.snapshot_id,
      snapshots: [snapshot], latest_snapshot: snapshot,
    };
    wrap(<ContinuousComparisonView topicId="topic_1" history={history} selectedSnapshotId={null} onSelectSnapshot={vi.fn()} />);
    expect(screen.getByText(/情景排序 待核实/)).toBeTruthy();
    expect(screen.getByTestId("candidate-card-BAC").textContent).not.toContain("#1 BAC");
    expect(screen.getByTestId("candidate-card-JPM").textContent).not.not.toContain("#2 JPM");
  });

  it("labels tied ranks and the partial comparison scope", () => {
    storeSession();
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse({})));
    const snapshot = makeSnapshot({ ranking_order: ["BAC", "JPM"], ranking_groups: [["BAC", "JPM"]], ranking_scope: "partial" });
    const history: ContinuousTopicHistoryView = { topic_id: "topic_1", tracking_status: "untracked", snapshots: [snapshot], latest_snapshot: snapshot };
    wrap(<ContinuousComparisonView topicId="topic_1" history={history} selectedSnapshotId={null} onSelectSnapshot={vi.fn()} />);
    expect(screen.getAllByText(/局部可比，全组待核实 BAC = JPM/).length).toBeGreaterThan(0);
    expect(screen.getByTestId("candidate-card-BAC").textContent).not.toContain("#1 BAC");
    expect(screen.getByTestId("candidate-card-JPM").textContent).not.toContain("#1 JPM");
  });

  it("shows unavailable metrics without invented units or a blank ranking", () => {
    storeSession();
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse({})));
    const base = makeSnapshot();
    const snapshot = makeSnapshot({
      candidates: base.candidates.map((candidate) => ({ ...candidate, fact_bundle: { ...candidate.fact_bundle, cet1_pct: null } })),
      update_diff: {
        trigger_kind: "filing_update", conclusion_changed: false, ranking_changed: false,
        old_ranking: [], new_ranking: [], affected_symbols: [], reused_symbols: [],
        report_period_mismatch_notes: [], metric_changes: [], assumption_impacts: [],
        dual_price_decompositions: [{ symbol: "JPM", fundamental_effect_pp: null, price_effect_pp: "-1.20", ranking_at_old_price: [], ranking_at_new_price: [] }],
        explanation: "update", check_status: "checked_changed",
      },
    });
    const history: ContinuousTopicHistoryView = {
      topic_id: "topic_1", tracking_status: "untracked", latest_snapshot_id: snapshot.snapshot_id,
      snapshots: [snapshot], latest_snapshot: snapshot,
    };
    wrap(<ContinuousComparisonView topicId="topic_1" history={history} selectedSnapshotId={null} onSelectSnapshot={vi.fn()} />);
    expect(screen.getByTestId("snapshot-diff-banner").textContent).toContain("基本面贡献 待核实 / 股价变动 -1.20pp");
    expect(screen.getByTestId("snapshot-diff-banner").textContent).toContain("旧价下排行 待核实");
    expect(screen.getByTestId("candidate-card-JPM").textContent).toContain("CET1 待核实");
    expect(screen.getByTestId("candidate-card-JPM").textContent).not.toContain("待核实%");
  });

  it("shows recorded changes and lets the reader return to the prior judgment", () => {
    storeSession();
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse({})));
    const prior = makeSnapshot({ snapshot_id: "prior" });
    const snapshot = makeSnapshot({ snapshot_id: "updated", update_diff: {
      parent_snapshot_id: "prior", trigger_kind: "filing_update", conclusion_changed: true, ranking_changed: true,
      old_ranking: ["BAC", "JPM"], new_ranking: ["JPM", "BAC"], affected_symbols: ["JPM"], reused_symbols: [],
      report_period_mismatch_notes: [], metric_changes: [{ symbol: "JPM", metric_name: "ROTCE", old_value: "20", new_value: "18", unit: "%", source_id: "src_1", impact_note: "回报下降" }],
      assumption_impacts: ["盈利假设需复核"], dual_price_decompositions: [], explanation: "新披露", check_status: "checked_changed",
    } });
    const onSelect = vi.fn();
    const history: ContinuousTopicHistoryView = { topic_id: "topic_1", tracking_status: "tracked", snapshots: [prior, snapshot], latest_snapshot: snapshot };
    wrap(<ContinuousComparisonView topicId="topic_1" history={history} selectedSnapshotId={null} onSelectSnapshot={onSelect} />);
    const diff = screen.getByTestId("snapshot-diff-banner");
    expect(diff.textContent).toContain("情景次序已变化（BAC > JPM → JPM > BAC）");
    expect(diff.textContent).toContain("ROTCE：20 → 18 %；回报下降");
    const reference = within(diff).getByText("资料编号").closest("details")!;
    expect(reference.open).toBe(false);
    fireEvent.click(within(reference).getByText("资料编号"));
    expect(reference.textContent).toContain("src_1");
    expect(diff.textContent).toContain("盈利假设需复核");
    fireEvent.click(screen.getByText("查看比较基准"));
    expect(onSelect).toHaveBeenCalledWith("prior");
    expect(screen.queryByText(/待确认的判断修改建议|项待确认，查看建议/)).toBeNull();
  });

  it("names the shared starting point next to the simulated ranking only for sibling branches", () => {
    storeSession();
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse({})));
    const initial = makeSnapshot({ snapshot_id: "initial" });
    const real = makeSnapshot({ snapshot_id: "actual", trigger_kind: "price_update", parent_snapshot_id: "initial" });
    const simulated = makeSnapshot({
      snapshot_id: "simulated", trigger_kind: "price_control_sim", is_simulated: true,
      parent_snapshot_id: "initial", update_diff: {
        trigger_kind: "price_control_sim", conclusion_changed: true, ranking_changed: true,
        old_ranking: ["BAC", "JPM"], new_ranking: ["JPM", "BAC"], affected_symbols: ["JPM"],
        reused_symbols: ["BAC", "JPM"], report_period_mismatch_notes: [], metric_changes: [],
        assumption_impacts: [], dual_price_decompositions: [], explanation: "模拟调价", check_status: "checked_changed",
      },
    });
    for (const [parent, expected] of [
      [initial, "本次模拟和当前真实更新都以 2025-11-05 的初次研究为起点。模拟情景次序已变化"],
      [real, "本次模拟以 2025-11-05 的实际更新为起点。模拟情景次序已变化"],
    ] as const) {
      const history: ContinuousTopicHistoryView = {
        topic_id: "topic_1", tracking_status: "untracked", latest_snapshot_id: real.snapshot_id,
        snapshots: [initial, real, { ...simulated, parent_snapshot_id: parent.snapshot_id }],
      };
      const view = wrap(<ContinuousComparisonView topicId="topic_1" history={history}
        selectedSnapshotId="simulated" onSelectSnapshot={vi.fn()} />);
      expect(screen.getByTestId("snapshot-diff-banner").textContent).toContain(expected);
      view.unmount();
    }
  });

  it("identifies same-day real updates and chained historical simulations by recorded parent", () => {
    storeSession();
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse({})));
    const initial = makeSnapshot({ snapshot_id: "initial" });
    const real1 = makeSnapshot({ snapshot_id: "real-1", trigger_kind: "price_update", parent_snapshot_id: initial.snapshot_id });
    const real2 = makeSnapshot({ snapshot_id: "real-2", trigger_kind: "price_update", parent_snapshot_id: real1.snapshot_id, ranking_order: ["JPM", "BAC"] });
    const sim1 = makeSnapshot({ snapshot_id: "sim-1", trigger_kind: "price_control_sim", is_simulated: true, parent_snapshot_id: real1.snapshot_id });
    const sim2 = makeSnapshot({ snapshot_id: "sim-2", trigger_kind: "price_control_sim", is_simulated: true, parent_snapshot_id: sim1.snapshot_id });
    const history: ContinuousTopicHistoryView = { topic_id: "topic_1", tracking_status: "untracked", snapshots: [initial, real1, sim1, real2, sim2], latest_snapshot: real2 };
    const onSelect = vi.fn();
    const view = wrap(<ContinuousComparisonView topicId="topic_1" history={history} selectedSnapshotId="sim-2" onSelectSnapshot={onSelect} />);
    const lineage = screen.getByTestId("snapshot-lineage");
    expect(lineage.textContent).toContain("当前查看：模拟对照 · 2025-11-05 · sim-2");
    expect(lineage.textContent).toContain("比较基准：模拟对照 · 2025-11-05 · sim-1");
    expect(lineage.textContent).toContain("当前真实判断：实际更新 · 2025-11-05 · real-2 · 情景次序 JPM > BAC");
    fireEvent.click(within(lineage).getByText("查看比较基准"));
    fireEvent.click(within(lineage).getByText("查看当前真实判断"));
    expect(onSelect).toHaveBeenNthCalledWith(1, "sim-1");
    expect(onSelect).toHaveBeenNthCalledWith(2, null);
    expect(screen.getByRole("option", { name: /real-1/ })).toBeTruthy();
    expect(screen.getByRole("option", { name: /real-2/ })).toBeTruthy();
    view.rerender(<QueryClientProvider client={new QueryClient()}><ContinuousComparisonView topicId="topic_1" history={history} selectedSnapshotId="real-2" onSelectSnapshot={onSelect} /></QueryClientProvider>);
    expect(screen.getByTestId("snapshot-lineage").textContent).toContain("比较基准：实际更新 · 2025-11-05 · real-1");
  });

  it("reports unavailable or unspecified baselines without inferring an adjacent snapshot", () => {
    storeSession();
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse({})));
    const initial = makeSnapshot({ snapshot_id: "initial" });
    const missing = makeSnapshot({ snapshot_id: "missing-parent", trigger_kind: "price_update", parent_snapshot_id: "unavailable" });
    const history: ContinuousTopicHistoryView = { topic_id: "topic_1", tracking_status: "untracked", snapshots: [initial, missing], latest_snapshot: missing };
    const view = wrap(<ContinuousComparisonView topicId="topic_1" history={history} selectedSnapshotId={null} onSelectSnapshot={vi.fn()} />);
    expect(screen.getByTestId("snapshot-lineage").textContent).toContain("比较基准：版本 unavailable 当前不可用");
    expect(within(screen.getByTestId("snapshot-lineage")).queryByText("查看比较基准")).toBeNull();
    view.unmount();
    const onlySim = makeSnapshot({ snapshot_id: "sim", trigger_kind: "price_control_sim", is_simulated: true, parent_snapshot_id: null });
    wrap(<ContinuousComparisonView topicId="topic_1" history={{ ...history, snapshots: [onlySim], latest_snapshot: onlySim }} selectedSnapshotId={null} onSelectSnapshot={vi.fn()} />);
    expect(screen.getByTestId("snapshot-lineage").textContent).toContain("比较基准：未提供比较基准");
    expect(screen.getByTestId("snapshot-lineage").textContent).toContain("当前真实判断：暂无可用的真实研究");
  });

  it("keeps pending when deferred and sends only the chosen decision when keeping a judgment", async () => {
    storeSession();
    const decisions: unknown[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url, init) => {
      if (String(url).includes("/decide")) decisions.push(JSON.parse(init.body));
      return jsonResponse({});
    }));
    const snapshot = makeSnapshot({ pending_proposals: [{
      proposal_id: "p1", target_claim_id: "claim", target_kind: "holding_reason", symbol: "JPM",
      old_statement: "原判断", proposed_statement: "建议", evidence_refs: [], rationale: "依据", status: "pending",
    }] });
    const history: ContinuousTopicHistoryView = { topic_id: "topic_1", tracking_status: "tracked", snapshots: [snapshot], latest_snapshot: snapshot };
    wrap(<ContinuousComparisonView topicId="topic_1" history={history} selectedSnapshotId={null} onSelectSnapshot={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "暂缓决定" }));
    await waitFor(() => expect(decisions).toEqual([expect.objectContaining({ decision: "defer", request_id: expect.any(String) })]));
    expect(screen.getByText(/1 项待确认，查看建议/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "保留原判断" }));
    await waitFor(() => expect(decisions).toEqual([expect.objectContaining({ decision: "defer" }), expect.objectContaining({ decision: "keep_dissent", request_id: expect.any(String) })]));
  });

  it("separates dividend evidence from price controls, inspects news and appends to the same topic", async () => {
    storeSession();
    const snapshot = makeSnapshot({ task: { goal: "dividend_safety", scope: "核实年度分红", cache_only: false,
      evidence_required: ["年度每股股息"], attachments: [], source_ids: ["news", "original"], model_calls: 0,
      search_calls: 0, requested_symbols: ["BAC"] }, ranking_order: [],
      candidates: [{ ...makeSnapshot().candidates[0]!, scenarios: [], reference_price: null, decisive_reasons: ["覆盖 4 倍"] }] });
    const history: ContinuousTopicHistoryView = { topic_id: "topic_1", tracking_status: "untracked", snapshots: [snapshot],
      latest_snapshot: snapshot, source_checks: [{ symbol: "BAC", provider: "SEC", kind: "disclosure",
        status: "ok", checked_at: snapshot.as_of, last_successful_at: snapshot.as_of }] };
    const requests: unknown[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url, init) => {
      if (init?.body) requests.push(JSON.parse(init.body));
      return jsonResponse(String(url).includes("news-check") ? { status: "lead_only", reason: "缺少原文" } :
        { topic: { topic_id: "topic_1" }, snapshot });
    }));
    wrap(<ContinuousComparisonView topicId="topic_1" history={history} selectedSnapshotId={null} onSelectSnapshot={vi.fn()}
      sourceTitles={new Map([["news", "新闻"], ["original", "原始披露"]])} />);
    expect(screen.getByText("分红安全性研究")).toBeTruthy();
    expect(screen.getByText(/覆盖 4 倍/)).toBeTruthy();
    expect(screen.queryByLabelText("BAC 手动参考价")).toBeNull();
    expect(screen.queryByRole("button", { name: "模拟调价试算" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "更多对比操作" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "核查新闻" }));
    await screen.findByLabelText("新闻线索");
    fireEvent.change(screen.getByLabelText("新闻线索"), { target: { value: "news" } });
    fireEvent.click(screen.getByRole("button", { name: "核查" }));
    expect(await screen.findByText(/仅作线索/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "取消" }));
    fireEvent.click(screen.getByRole("button", { name: "更多对比操作" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "追加公司" }));
    await screen.findByLabelText("美股代码");
    fireEvent.change(screen.getByLabelText("美股代码"), { target: { value: "jpm" } });
    fireEvent.click(screen.getByRole("button", { name: "追加并研究" }));
    await waitFor(() => expect(requests).toEqual([{ symbol: "BAC", source_id: "news" }, { topic_id: "topic_1", symbols: ["JPM"] }]));
  });

  it("invalidates inbox and ledger caches after a proposal decision", async () => {
    storeSession();
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse({})));
    const snapshot = makeSnapshot({ pending_proposals: [{
      proposal_id: "p1", target_claim_id: "claim", target_kind: "confirmed_thesis", symbol: "JPM",
      old_statement: "原判断", proposed_statement: "建议", evidence_refs: [], rationale: "依据", status: "pending",
    }] });
    const history: ContinuousTopicHistoryView = { topic_id: "topic_1", tracking_status: "tracked", snapshots: [snapshot], latest_snapshot: snapshot };
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
    const inboxKey = ["radar", "inbox", { state: "all" }];
    const ledgerKey = ["radar", "ledger", "topic_1"];
    qc.setQueryData(inboxKey, { items: [] });
    qc.setQueryData(ledgerKey, {});
    render(<QueryClientProvider client={qc}><ContinuousComparisonView topicId="topic_1" history={history} selectedSnapshotId={null} onSelectSnapshot={vi.fn()} /></QueryClientProvider>);
    fireEvent.click(screen.getByRole("button", { name: "拒绝" }));
    await waitFor(() => expect(qc.getQueryState(inboxKey)?.isInvalidated).toBe(true));
    expect(qc.getQueryState(ledgerKey)?.isInvalidated).toBe(true);
  });

  it("shows selected-snapshot source evidence and rejects an untrusted URL", () => {
    storeSession();
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse({})));
    const base = makeSnapshot();
    const first = base.candidates[0]!;
    const snapshot = makeSnapshot({ candidates: [{ ...first, fact_bundle: { ...first.fact_bundle, metric_provenance: {
      tbvps_reported_usd: { accession: "0000070858-25-000390", url: "https://www.sec.gov/Archives/edgar/data/70858/000007085825000390/report.htm", row: "Tangible book value per share", column: "Third Quarter 2025", raw_value: "28.39" },
      rotce_pct: { accession: "0000070858-25-000390", url: "https://example.com/report.htm", row: "ROTCE", column: "3Q25", raw_value: "15.43" },
    } } }] });
    const history: ContinuousTopicHistoryView = { topic_id: "topic_1", tracking_status: "untracked", latest_snapshot_id: snapshot.snapshot_id, snapshots: [snapshot], latest_snapshot: snapshot };
    wrap(<ContinuousComparisonView topicId="topic_1" history={history} selectedSnapshotId={snapshot.snapshot_id} onSelectSnapshot={vi.fn()} />);
    fireEvent.click(screen.getByText("查看依据"));
    expect(screen.getByText(/原文行：Tangible book value per share/)).toBeTruthy();
    expect(screen.getByRole("link", { name: "打开 SEC 原始披露" }).getAttribute("href")).toBe("https://www.sec.gov/Archives/edgar/data/70858/000007085825000390/report.htm");
    expect(screen.getByText(/原文链接未核实/)).toBeTruthy();
  });

  it("shows corporate formulas, units and validated filing directories for each metric", () => {
    storeSession();
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse({})));
    const first = makeSnapshot().candidates[0]!;
    const snapshot = makeSnapshot({ candidates: [{ ...first, fact_bundle: {
      ...first.fact_bundle, valuation_model: "corp_fcf_total_return_v1", fcf_per_share_ttm_usd: "12.34",
      operating_margin_pct: "30.00", metric_provenance: {
        fcf_per_share_ttm_usd: { formula: "(operating cash flow - capex) / diluted shares", unit: "USD/share", accessions: "0000070858-25-000390, 0000070858-24-000321, https://example.com/evil" },
        operating_margin_pct: { formula: "operating income / revenue * 100", unit: "percent", accessions: "0000070858-25-000390" },
      },
    } }] });
    const history: ContinuousTopicHistoryView = { topic_id: "topic_1", tracking_status: "untracked", snapshots: [snapshot], latest_snapshot: snapshot };
    wrap(<ContinuousComparisonView topicId="topic_1" history={history} selectedSnapshotId={null} onSelectSnapshot={vi.fn()} />);
    const card = within(screen.getByTestId("candidate-card-BAC"));
    expect(card.getByText("营业利润率", { selector: "dt" }).nextElementSibling?.textContent).toBe("30.00%");
    fireEvent.click(card.getByText("查看依据"));
    expect(card.getByText("公式：(operating cash flow - capex) / diluted shares")).toBeTruthy();
    expect(card.getByText("公式：operating income / revenue * 100")).toBeTruthy();
    expect(card.getByText("单位：USD/share")).toBeTruthy();
    expect(card.getByText("单位：percent")).toBeTruthy();
    expect(card.getByRole("link", { name: "SEC 申报目录 0000070858-24-000321" }).getAttribute("href")).toBe("https://www.sec.gov/Archives/edgar/data/70858/000007085824000321/0000070858-24-000321-index.html");
    expect(card.getAllByRole("link", { name: "SEC 申报目录 0000070858-25-000390" })).toHaveLength(2);
    expect(card.getByText("申报编号未核实：https://example.com/evil")).toBeTruthy();
    expect(card.queryByRole("link", { name: /example.com/ })).toBeNull();
    expect(card.queryByText(/原文链接未核实/)).toBeNull();
  });

  it("renders T0 comparison, supports switching to historical snapshot, proposals, and tracking", async () => {
    storeSession();
    const fetchSpy = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/portfolio?mode=real")) {
        return jsonResponse({positions: [{symbol: "JPM", holding_thesis: "这周才确认的理由", is_watchlist: false}]});
      }
      if (url.includes("/proposals/prop_1/decide")) {
        return jsonResponse(makeSnapshot({ snapshot_id: "csnp_t1" }));
      }
      if (url.includes("/tracking")) {
        return jsonResponse({ topic_id: "topic_1", tracking_status: "tracked", subscription_ids: ["sub_1", "sub_2"] });
      }
      return jsonResponse({});
    });
    vi.stubGlobal("fetch", fetchSpy);

    const t0 = makeSnapshot({ snapshot_id: "csnp_t0", tracking_status: "tracked" });
    const t1 = makeSnapshot({
      snapshot_id: "csnp_t1",
      parent_snapshot_id: "csnp_t0",
      as_of: "2026-01-13T16:30:00-05:00",
      trigger_kind: "filing_update",
      comparability_warnings: ["Dividend data unavailable"],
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
      tracking_reasons: { JPM: ["holding"] },
      source_checks: [
        { symbol: "JPM", kind: "price", status: "stale", provider: "test",
          price_date: "2026-01-09", checked_at: "2026-01-13T16:30:00-05:00",
          last_successful_at: "2026-01-09T16:30:00-05:00" },
        { symbol: "JPM", kind: "disclosure", status: "failed", provider: "SEC",
          checked_at: "2026-01-13T16:30:00-05:00" },
      ],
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
    expect(screen.queryByTestId("continuous-coverage")).toBeNull();
    expect(screen.queryByText(/仍因持仓跟踪/)).toBeNull();
    expect(fetchSpy.mock.calls.some(([input]) => String(input).includes("/portfolio?mode=real"))).toBe(false);
    expect(screen.queryByText(/这周才确认的理由/)).toBeNull();
    expect(screen.getByTestId("check-failed-banner").textContent).toContain("SEC upstream 503");
    expect(screen.getByTestId("candidate-card-BAC").textContent).toContain("9.63%");
    expect(screen.getByTestId("candidate-card-JPM").textContent).toContain("-3.66%");
    // A historical view cannot start tracking or refresh the current version.
    expect(screen.queryByRole("button", { name: "开启持续跟踪" })).toBeNull();
    expect(screen.queryByRole("button", { name: "立即检查更新" })).toBeNull();
    const filingLinks = screen.getAllByRole("link", { name: "SEC 披露目录" });
    expect(filingLinks[0]!.getAttribute("href")).toMatch(/^https:\/\/www\.sec\.gov\/Archives\/edgar\/data\//);

    fireEvent.click(screen.getByRole("button", { name: "查看当前真实判断" }));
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
    expect(screen.getByText("JPM · 仍因持仓跟踪")).toBeTruthy();
    const coverage = screen.getByTestId("continuous-coverage");
    expect(coverage.hasAttribute("open")).toBe(true);
    expect(coverage.textContent).toContain("JPM 报价 · 报价过期");
    expect(coverage.textContent).toContain("报价日 2026-01-09");
    expect(coverage.textContent).toContain("JPM 披露 · 获取失败");
    expect(coverage.textContent).toContain("最近成功 暂无成功记录");
    expect(await screen.findByText(/这周才确认的理由/)).toBeTruthy();
    expect(screen.getByText("已持仓（比例待补充）")).toBeTruthy();
    expect(screen.getByText(/Dividend data unavailable/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "接受判断更新" }));
    await waitFor(() =>
      expect(fetchSpy).toHaveBeenCalledWith(
        expect.stringContaining("/continuous/snapshots/csnp_t1/proposals/prop_1/decide"),
        expect.anything(),
      ),
    );
    fireEvent.click(screen.getByRole("button", { name: "更多对比操作" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "开启持续跟踪" }));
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

    fireEvent.click(screen.getByRole("button", { name: "更多对比操作" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "立即检查更新" }));
    await waitFor(() =>
      expect(fetchSpy).toHaveBeenCalledWith(
        expect.stringContaining("/continuous/check-now"),
        expect.anything(),
      ),
    );

    fireEvent.click(screen.getByRole("button", { name: "更多对比操作" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "模拟调价试算" }));
    fireEvent.change(await screen.findByLabelText("模拟目标价（USD）"), { target: { value: "145.50" } });
    fireEvent.click(screen.getByRole("button", { name: "试算" }));
    await waitFor(() =>
      expect(fetchSpy).toHaveBeenCalledWith(
        expect.stringContaining("/continuous/reprice"),
        expect.anything(),
      ),
    );

    fireEvent.click(screen.getByRole("button", { name: "补充参考价" }));
    fireEvent.change(screen.getByLabelText("NVDA 手动参考价"), { target: { value: "138.25" } });
    fireEvent.click(screen.getByRole("button", { name: "试算" }));
    await waitFor(() => {
      const calls = fetchSpy.mock.calls.filter(([u]) => String(u).includes("/continuous/check-now"));
      expect(calls.length).toBeGreaterThanOrEqual(2);
      expect(String(calls[calls.length - 1]?.[1]?.body ?? "")).toContain("138.25");
    });
  });
});


describe("aligned comparison publication", () => {
  const initial = makeSnapshot({ snapshot_id: "aligned", comparison_status: "complete" });
  const waiting = makeSnapshot({
    snapshot_id: "awaiting-peer",
    trigger_kind: "filing_update",
    as_of: "2025-11-06T16:30:00-05:00",
    parent_snapshot_id: initial.snapshot_id,
    comparison_status: "pending",
    comparison_issues: ["BAC 等待目标交易日的报价。"],
    ranking_scope: "unavailable",
    last_valid_comparison: {
      snapshot_id: initial.snapshot_id, price_date: "2025-11-05", symbols: ["BAC", "JPM"],
      ranking_groups: [["BAC"], ["JPM"]], horizon_months: 12, currency: "USD",
      split_basis: "unadjusted", dividend_basis: "trailing_4q_declared_dps",
    },
    update_diff: {
      parent_snapshot_id: initial.snapshot_id, trigger_kind: "filing_update",
      conclusion_changed: true, ranking_changed: false,
      old_ranking: [], new_ranking: [], affected_symbols: ["JPM"], reused_symbols: ["BAC"],
      report_period_mismatch_notes: [], metric_changes: [], assumption_impacts: [],
      dual_price_decompositions: [], explanation: "本轮缺少同日报价", check_status: "checked_changed",
    },
  });

  function show(snapshots: ContinuousResearchSnapshot[], selectedSnapshotId: string | null = null) {
    storeSession();
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse({ positions: [] })));
    const history: ContinuousTopicHistoryView = {
      topic_id: "topic_1", tracking_status: "tracked", snapshots,
      latest_snapshot: snapshots[snapshots.length - 1]!,
    };
    const onSelect = vi.fn();
    wrap(<ContinuousComparisonView topicId="topic_1" history={history}
      selectedSnapshotId={selectedSnapshotId} onSelectSnapshot={onSelect} />);
    return onSelect;
  }

  it("shows the issue and a link to the previous comparison without promoting old positions or thresholds", () => {
    const onSelect = show([initial, waiting]);
    const coverage = screen.getByTestId("comparison-coverage");
    expect(coverage.textContent).toContain("BAC 等待目标交易日的报价");
    expect(coverage.textContent).toContain("上次有效比较 · 2025-11-05 · BAC > JPM");
    expect(screen.getByTestId("snapshot-diff-banner").textContent).toContain("暂不能比较情景回报次序");
    expect(screen.queryByText(/排序维持|触发结论翻转条件/)).toBeNull();
    expect(screen.getByTestId("candidate-card-BAC").textContent).not.toContain("#1");
    fireEvent.click(within(coverage).getByRole("button", { name: "查看上次有效比较" }));
    expect(onSelect).toHaveBeenCalledWith("aligned");
  });

  it("distinguishes the immediate parent from the last comparable baseline", () => {
    const ready = makeSnapshot({
      snapshot_id: "new-aligned", trigger_kind: "price_update", parent_snapshot_id: waiting.snapshot_id,
      comparison_status: "complete", ranking_order: ["JPM", "BAC"],
      update_diff: { ...waiting.update_diff!, parent_snapshot_id: waiting.snapshot_id,
        trigger_kind: "price_update", comparison_baseline_id: initial.snapshot_id,
        old_ranking: ["BAC", "JPM"], new_ranking: ["JPM", "BAC"], ranking_changed: true },
    });
    const onSelect = show([initial, waiting, ready]);
    const banner = screen.getByTestId("snapshot-diff-banner");
    expect(banner.textContent).toContain("情景次序已变化（BAC > JPM → JPM > BAC）");
    expect(banner.textContent).toContain("排序与上次完整比较核对");
    const lineage = within(screen.getByTestId("snapshot-lineage"));
    fireEvent.click(lineage.getByText("查看比较基准"));
    fireEvent.click(lineage.getByText("查看直接上一版"));
    expect(onSelect).toHaveBeenNthCalledWith(1, "aligned");
    expect(onSelect).toHaveBeenNthCalledWith(2, "awaiting-peer");
  });

  it("links a pinned event to the latest research without guessing a missing historical comparison", () => {
    const latest = makeSnapshot({ snapshot_id: "newer" });
    const onSelect = show([waiting, latest], waiting.snapshot_id);
    expect(screen.queryByText("查看上次有效比较")).toBeNull();
    expect(screen.getByTestId("comparison-coverage").textContent).toContain("历史版本暂不可用");
    fireEvent.click(screen.getByRole("button", { name: "查看最新研究" }));
    expect(onSelect).toHaveBeenCalledWith(null);
  });

  it("labels first availability independently of changes in membership", () => {
    const ready = makeSnapshot({ comparison_status: "complete", update_diff: {
      ...waiting.update_diff!, comparison_became_available: true, new_ranking: ["BAC", "JPM"],
    } });
    show([ready]);
    expect(screen.getByTestId("snapshot-diff-banner").textContent).toContain("首次可以比较");
    expect(screen.queryByText(/排序维持|排序已变化/)).toBeNull();
  });
});
