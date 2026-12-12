import { describe, expect, it, vi } from "vitest";
import { continuousQuestionSymbols } from "./HomePage";

describe("continuous research question routing", () => {
  it("recognizes explicit US tickers for value and dividend safety", () => {
    expect(continuousQuestionSymbols("JPM 和 BAC 哪个更有投资价值？")).toEqual(["JPM", "BAC"]);
    expect(continuousQuestionSymbols("Is $aapl's dividend safe?")).toEqual(["AAPL"]);
    expect(continuousQuestionSymbols("Is MSFT a good investment?")).toEqual(["MSFT"]);
    expect(continuousQuestionSymbols("NVDA 股息是否安全？")).toEqual(["NVDA"]);
  });
  it("keeps fact questions and explicit deep research on the standard route", () => {
    expect(continuousQuestionSymbols("What was NVDA revenue last quarter?")).toBeNull();
    expect(continuousQuestionSymbols("深度研究 NVDA 是否值得投资")).toBeNull();
    expect(continuousQuestionSymbols("Is the dividend safe?")).toBeNull();
    expect(continuousQuestionSymbols("What is AI investment value?")).toBeNull();
  });
  it("retains all codes for an explicit limit error", () => {
    expect(continuousQuestionSymbols("AAPL MSFT NVDA AMD JPM BAC META 哪个有投资价值？")).toHaveLength(7);
  });
});

import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { HomePage } from "./HomePage";

const calls = vi.hoisted(() => ({ launch: vi.fn(), create: vi.fn() }));
vi.mock("../api/continuous", () => ({ useLaunchContinuousTopic: () => ({ mutate: calls.launch, isPending: false }) }));
vi.mock("../api/queries", () => ({ useCreateResearch: () => ({ mutate: calls.create, isPending: false }) }));
vi.mock("../ui/AppLayout", () => ({ useLayout: () => ({ setPanelOpen: vi.fn() }) }));
vi.mock("../ui/Toolbar", () => ({ Toolbar: () => null, NetworkBanner: () => null }));
vi.mock("./research/ResearchSettingsPanel", () => ({
  ResearchSettingsPanel: ({ onApply, onClose }: any) => <button onClick={() => {
    onApply({ discover: "off", autoFetch: "off", depthTier: "standard", selectedSourceIds: [], budget: { modelCalls: "0", searchCalls: "0", totalTokens: "", minutes: "", costUsd: "", inputTokensPerCall: "" } }, { scope: "银行", asOf: "2026-01-02T12:00" });
    onClose();
  }}>保存设置</button>,
}));
vi.mock("./research/AddSourcesPanel", () => ({
  AddSourcesPanel: ({ onAdded, onClose }: any) => <button onClick={() => { onAdded({ source_id: "source-1", title: "报告" }); onClose(); }}>加入资料</button>,
}));

describe("HomePage continuous entry", () => {
  it("submits the same task from the question and professional form with identical inputs", () => {
    calls.launch.mockClear();
    render(<MemoryRouter><HomePage /></MemoryRouter>);
    fireEvent.click(screen.getByRole("button", { name: "研究设置" }));
    fireEvent.click(screen.getByRole("button", { name: "保存设置" }));
    fireEvent.click(screen.getByRole("button", { name: "添加资料" }));
    fireEvent.click(screen.getByRole("button", { name: "加入资料" }));
    const question = "JPM 和 BAC 未来 24 个月哪个更有投资价值？";
    fireEvent.change(screen.getByLabelText("研究问题"), { target: { value: question } });
    fireEvent.click(screen.getByRole("button", { name: "开始研究" }));
    fireEvent.click(screen.getByRole("button", { name: /多股并排对比与持续追踪/ }));
    fireEvent.change(screen.getByLabelText(/输入 1–6 个美股代码/), { target: { value: "JPM, BAC" } });
    fireEvent.change(screen.getByLabelText(/持有期（月）/), { target: { value: "24" } });
    fireEvent.click(screen.getByRole("button", { name: "开始公司研究" }));
    expect(calls.launch).toHaveBeenCalledTimes(2);
    expect(calls.launch.mock.calls[0]![0]).toMatchObject({
      symbols: ["JPM", "BAC"], question, horizon_months: 24, source_ids: ["source-1"],
      controls: { selected_source_ids: [], max_search_calls: 0, max_model_calls: 0 },
    });
    expect(calls.launch.mock.calls[1]![0]).toEqual(calls.launch.mock.calls[0]![0]);
  });
  it("preserves source, scope, cutoff, explicit zero budgets, restrictions and tracking", () => {
    calls.launch.mockClear();
    render(<MemoryRouter><HomePage /></MemoryRouter>);
    fireEvent.click(screen.getByRole("button", { name: "研究设置" }));
    fireEvent.click(screen.getByRole("button", { name: "保存设置" }));
    fireEvent.click(screen.getByRole("button", { name: "添加资料" }));
    fireEvent.click(screen.getByRole("button", { name: "加入资料" }));
    fireEvent.change(screen.getByLabelText("研究问题"), { target: { value: "JPM 的分红是否安全？" } });
    fireEvent.click(screen.getByLabelText("持续追踪这些公司的披露与价格变化"));
    fireEvent.click(screen.getByRole("button", { name: "开始研究" }));
    expect(calls.launch).toHaveBeenCalledWith(expect.objectContaining({
      symbols: ["JPM"], source_ids: ["source-1"], scope: "银行", auto_track: true,
      as_of: new Date("2026-01-02T12:00").toISOString(),
      controls: expect.objectContaining({ discover_sources: false, auto_fetch_official: false, selected_source_ids: [], max_model_calls: 0, max_search_calls: 0 }),
    }), expect.any(Object));
  });
  it("rejects more than six codes without silently truncating", () => {
    calls.launch.mockClear();
    render(<MemoryRouter><HomePage /></MemoryRouter>);
    fireEvent.change(screen.getByLabelText("研究问题"), { target: { value: "AAPL MSFT NVDA AMD JPM BAC META 哪个有投资价值？" } });
    fireEvent.click(screen.getByRole("button", { name: "开始研究" }));
    expect(screen.getByRole("alert").textContent).toContain("一次最多研究 6 家");
    expect(calls.launch).not.toHaveBeenCalled();
  });
});
