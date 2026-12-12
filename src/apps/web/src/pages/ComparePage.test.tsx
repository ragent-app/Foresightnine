import { render, screen } from "@testing-library/react";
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
});
