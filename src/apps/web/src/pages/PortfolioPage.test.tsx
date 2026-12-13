import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import type { PortfolioExposureResponse, PortfolioSnapshotResponse } from "../api/portfolio";
import { jsonResponse, storeSession } from "../test/fixtures";
import { PortfolioPage } from "./PortfolioPage";

function wrap(ui: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}

const SAMPLE_SNAP: PortfolioSnapshotResponse = {
  account_id: "acct_1",
  mode: "real",
  version: 2,
  recorded_at: "2026-12-01T00:00:00Z",
  effective_at: "2026-12-01T00:00:00Z",
  input_weight_pct: "65",
  unallocated_pct: "35",
  positions: [
    {
      security_id: "US:ALFA",
      symbol: "ALFA",
      issuer_id: "0000000001",
      company_name: "Alpha Semiconductor",
      weight_pct: "45",
      is_watchlist: false,
      holding_thesis: "Leading foundry supplier",
    },
    {
      security_id: "US:UNKN",
      symbol: "UNKN",
      issuer_id: "0000000003",
      company_name: "Unknown Co",
      weight_pct: "20",
      is_watchlist: false,
      holding_thesis: null,
    },
  ],
};

const SAMPLE_EXPOSURE: PortfolioExposureResponse = {
  account_id: "acct_1",
  mode: "real",
  has_snapshot: true,
  as_of: "2026-12-01T00:00:00Z",
  portfolio_version: 2,
  input_weight_pct: "65",
  checked_pct: "45",
  unknown_pct: "20",
  unallocated_pct: "35",
  red_flag_pct: "30",
  factor_exposures: [
    {
      factor_id: "fac_cust2_capex",
      weight_pct: "45",
      affected_security_ids: ["US:ALFA"],
      readthrough: {
        signal_id: "supply_123",
        version: 1,
        active: true,
        supplier_cik: "0000000001",
        supplier_symbol: "ALFA",
        customer_cik: "0000000002",
        customer_symbol: "NVDA",
        product: "storage units",
        purpose: "storage units",
        kind: "guidance",
        period_start: "2023-01-01",
        period_end: "2023-12-31",
        previous_amount: "100",
        current_amount: "120",
        change: "20",
        change_percent: "20.00",
        currency: "USD",
        unit: "million",
        factor_id: "fac_cust2_capex",
        recorded_at: "2023-04-01T17:00:00Z",
        effective_at: "2023-04-01T17:00:00Z",
        limitations: ["purchase_share_unknown", "profit_impact_unknown", "price_impact_unknown"],
        evidence_quotes: [
          {
            evidence_id: "ev_rel_1",
            role: "relationship",
            cik: "0000000002",
            accession: "0000000002-23-000001",
            form: "10-K",
            filed_date: "2023-01-02",
            source_url: "https://www.sec.gov/Archives/edgar/data/2/000000000223000001/annual.htm",
            start: 0,
            end: 45,
            quote: "We use suppliers such as Alpha to produce our storage units.",
          },
        ],
      },
    },
  ],
  positions: [],
};

describe("PortfolioPage", () => {
  it("renders KPI exposure, expands supply-chain quotes, toggles simulation mode, and saves holdings", async () => {
    storeSession();
    const fetchSpy = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/v2/research/portfolio/exposure")) {
        if (url.includes("mode=simulation")) {
          return jsonResponse({ ...SAMPLE_EXPOSURE, mode: "simulation", factor_exposures: [] });
        }
        return jsonResponse(SAMPLE_EXPOSURE);
      }
      if (url.includes("/v2/research/portfolio") && (!init?.method || init.method === "GET")) {
        if (url.includes("mode=simulation")) return jsonResponse(null);
        return jsonResponse(SAMPLE_SNAP);
      }
      if (url.includes("/v2/research/portfolio") && init?.method === "PUT") {
        expect(String(init.body ?? "")).toContain('"expected_version":2');
        return jsonResponse({ ...SAMPLE_SNAP, version: 3 });
      }
      return jsonResponse({});
    });
    vi.stubGlobal("fetch", fetchSpy);

    wrap(<PortfolioPage />);

    await waitFor(() => expect(screen.getByTestId("factor-card-fac_cust2_capex")).toBeTruthy());
    expect(screen.getByTestId("factor-card-fac_cust2_capex").textContent).toContain("45%");
    expect(screen.getByText("重大风险持仓占比").parentElement?.textContent).toContain("30%");

    fireEvent.click(screen.getByRole("button", { name: /展开双端原文证据/ }));
    expect(screen.getByTestId("factor-evidence-fac_cust2_capex").textContent).toContain(
      "We use suppliers such as Alpha to produce our storage units.",
    );

    expect(screen.queryByRole("button", { name: "保存组合版本" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "编辑名单" }));
    fireEvent.click(screen.getByRole("button", { name: /添加标的/ }));
    expect(screen.queryByLabelText("第 3 行权重")).toBeNull();
    fireEvent.change(screen.getByLabelText("第 3 行持有状态"), { target: { value: "held" } });
    expect(screen.getByLabelText("第 3 行权重")).toBeTruthy();
    const status = screen.getByLabelText("第 1 行持有状态");
    fireEvent.change(screen.getByLabelText("第 1 行权重"), { target: { value: "0" } });
    fireEvent.change(status, {target: {value:"watchlist"}});
    expect(screen.getByText(/保存后将移除 0%/)).toBeTruthy();
    fireEvent.change(status, {target: {value:"held"}});
    expect((screen.getByLabelText("第 1 行权重") as HTMLInputElement).value).toBe("0");
    fireEvent.click(screen.getByRole("button", { name: "第 1 行更多操作" }));
    fireEvent.click(screen.getByRole("menuitem", { name: /^移除 / }));
    fireEvent.click(screen.getByRole("button", {name:/撤销移除/}));
    expect((screen.getByLabelText("第 1 行权重") as HTMLInputElement).value).toBe("0");
    fireEvent.change(screen.getByLabelText("第 2 行持有状态"), {target: {value:"watchlist"}});
    // Save real portfolio with optimistic expected_version
    fireEvent.click(screen.getByRole("button", { name: "保存组合版本" }));
    await waitFor(() =>
      expect(fetchSpy).toHaveBeenCalledWith(
        expect.stringContaining("/v2/research/portfolio"),
        expect.objectContaining({ method: "PUT" }),
      ),
    );

    const put = fetchSpy.mock.calls.find(([, options]) => options?.method === "PUT")!;
    expect(JSON.parse(String(put[1]?.body)).positions).toMatchObject([
      {weight_pct: "0", is_watchlist: false}, {weight_pct: null, is_watchlist: true},
    ]);

    // Switch to simulation mode and verify isolation banner
    fireEvent.click(screen.getByRole("button", { name: "模拟演练（已隔离）" }));
    await waitFor(() => expect(screen.getByTestId("simulation-mode-banner")).toBeTruthy());
  });
});
