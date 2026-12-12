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

  it("switches metrics locally and keeps missing data distinct from zero", () => {
    calls.compare.mockReset();
    calls.compare.mockImplementationOnce((_request, callbacks) => callbacks.onSuccess({
      primary_symbol: "AAPL",
      companies: ["AAPL", "MSFT", "NVDA"].map((symbol, index) => ({
        symbol, ranks: {}, vs_median: {}, quality_light: "green",
        market_cap_usd: ["1000000000", "2500000000", "2000000000"][index],
        ttm_revenue_yoy_pct: ["0", "-5", null][index],
        ttm_roic_pct: ["22", null, null][index],
      })),
      peer_medians: {}, comparability_warnings: [], cache_hits: 0, cache_misses: 3,
    }));
    render(<MemoryRouter initialEntries={["/compare?primary=AAPL&peers=MSFT,NVDA"]}><ComparePage /></MemoryRouter>);
    expect(screen.queryByLabelText("移除 NVDA")).toBeNull();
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
