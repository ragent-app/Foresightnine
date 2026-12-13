import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { ComparePage } from "./ComparePage";

const calls = vi.hoisted(() => ({ compare: vi.fn(), toast: vi.fn() }));
vi.mock("../api/continuous", () => ({ useLaunchContinuousTopic: () => ({ mutate: vi.fn(), isPending: false }) }));
vi.mock("../ui/toast", () => ({ showToast: calls.toast }));
vi.mock("../api/peers", () => ({
  usePeerSuggest: () => ({ data: undefined }),
  usePeerCompare: () => ({ mutate: calls.compare, reset: vi.fn(), isPending: false }),
  usePeerAttributionBrief: () => ({ mutate: vi.fn(), reset: vi.fn() }),
  usePeerRelativeWatch: () => ({ mutate: vi.fn() }),
  useCreatePeerGroup: () => ({ mutate: vi.fn() }),
  useDeletePeerGroup: () => ({ mutate: vi.fn() }),
}));

describe("ComparePage", () => {
  it("keeps all URL tickers visible and rejects more than six", () => {
    render(<MemoryRouter initialEntries={["/compare?primary=AAPL&peers=MSFT,NVDA,AMD,JPM,BAC,META"]}><ComparePage /></MemoryRouter>);
    expect(screen.getByLabelText("移除 META")).toBeTruthy();
    expect(calls.compare).not.toHaveBeenCalled();
    expect(calls.toast).toHaveBeenCalledWith(expect.stringContaining("最多选择 6 家"), { tone: "error" });
  });

  it("compares like periods and treats a missing or incomparable observation differently from zero", () => {
    calls.compare.mockReset();
    calls.compare.mockImplementationOnce((_request, callbacks) => callbacks.onSuccess({
      primary_symbol:"AAPL", peer_medians:{ttm_revenue_yoy_pct:"1.85"}, comparability_warnings:[],
      peer_metric_sample_counts:{ttm_revenue_yoy_pct:4},
      companies:["AAPL","MSFT","NVDA","AMD","TSM"].map((symbol, i) => ({
        symbol, ranks:{}, vs_median:{}, quality_light:"green", currency:"USD", accounting_standard:"US-GAAP",
        period_basis:i === 4 ? "FY" : "TTM", market_cap_usd:i > 1 ? null : String((i+1)*1e9),
        ttm_revenue_yoy_pct:["-8.2","3.7","0",null,"-8.2"][i],
      })),
    }));
    render(<MemoryRouter initialEntries={["/compare?primary=AAPL&peers=MSFT,NVDA,AMD,TSM"]}><ComparePage /></MemoryRouter>);
    const choice = screen.getByLabelText("选择对照");
    expect(screen.getByText("MSFT 是 AAPL 的 2 倍")).toBeTruthy();
    expect(screen.getByText("MSFT 高出 11.9 个百分点")).toBeTruthy();
    fireEvent.change(choice,{target:{value:"NVDA"}});
    expect(screen.getByText("NVDA 高出 8.2 个百分点")).toBeTruthy();
    fireEvent.change(choice,{target:{value:"AMD"}});
    expect(screen.getByText("没有可直接比较的指标")).toBeTruthy();
    fireEvent.change(choice,{target:{value:"TSM"}});
    expect(screen.getByText("财务口径不同，仅列原值")).toBeTruthy();
    expect(screen.queryByText("两者相同")).toBeNull();
    fireEvent.change(choice,{target:{value:""}});
    expect(screen.getByText("中位数 高出 10.05 个百分点")).toBeTruthy();
    expect(calls.compare).toHaveBeenCalledTimes(1);
  });

  it("switches metrics locally and keeps missing data distinct from zero", () => {
    calls.compare.mockReset();
    calls.compare.mockImplementationOnce((_request, callbacks) => callbacks.onSuccess({
      primary_symbol: "AAPL",
      companies: ["AAPL", "MSFT", "NVDA"].map((symbol, index) => ({
        symbol, ranks: {}, vs_median: {}, quality_light: "green",
        currency: index === 1 ? "EUR" : "USD", accounting_standard:"GAAP", period_basis:"TTM",
        price_usd: index === 0 ? "0" : null,
        market_cap_usd: ["1000000000", "2500000000", "2000000000"][index],
        ttm_revenue_yoy_pct: ["0", "-5", null][index],
        ttm_roic_pct: ["22", null, null][index],
      })),
      peer_medians: {}, comparability_warnings: [], cache_hits: 0, cache_misses: 3,
    }));
    render(<MemoryRouter initialEntries={["/compare?primary=AAPL&peers=MSFT,NVDA"]}><ComparePage /></MemoryRouter>);
    expect(screen.queryByLabelText("移除 NVDA")).toBeNull();
    const table = within(screen.getByRole("table"));
    expect(table.getByText("TTM · GAAP/EUR")).toBeTruthy();
    expect(table.getAllByText("无行情")).toHaveLength(2);
    expect(table.getByText("$0")).toBeTruthy();
    expect(table.getByText("0.00%")).toBeTruthy();
    const visible = table.getAllByRole("row").length;
    fireEvent.click(screen.getByRole("button", { name: "显示全部指标" }));
    expect(table.getAllByRole("row").length).toBeGreaterThan(visible);
    fireEvent.click(screen.getByRole("button", { name: "仅看有数据的指标" }));
    expect(table.getAllByRole("row")).toHaveLength(visible);
    fireEvent.click(screen.getByText("图表对比"));
    const chart = within(screen.getByRole("figure"));
    const select = chart.getByLabelText("图表指标");
    expect(chart.getAllByRole("option")).toHaveLength(2);
    expect(chart.getByText("0.00%")).toBeTruthy();
    expect(chart.getByText("—")).toBeTruthy();
    expect(chart.getByText("-5.00%")).toBeTruthy();
    fireEvent.change(select, { target: { value: "market_cap_usd" } });
    expect(chart.getByText("$2.5B")).toBeTruthy();
    expect(calls.compare).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByText("修改公司"));
    fireEvent.click(screen.getByLabelText("移除 NVDA"));
    expect(screen.queryByRole("figure")).toBeNull();
  });
});
