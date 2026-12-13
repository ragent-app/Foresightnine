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

const calls = vi.hoisted(() => ({ launch: vi.fn(), create: vi.fn(), pending: false }));
vi.mock("../api/continuous", () => ({ useLaunchContinuousTopic: () => ({ mutate: calls.launch, isPending: false }) }));
vi.mock("../api/queries", () => ({ useCreateResearch: () => ({ mutate: calls.create, isPending: calls.pending }) }));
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

function openMode(label: string) {
  fireEvent.focus(screen.getByLabelText("研究问题"));
  fireEvent.click(screen.getByRole("button", { name: "研究方式" }));
  fireEvent.click(screen.getByRole("menuitem", { name: label }));
}
function applyRange() {
  fireEvent.click(screen.getByRole("button", { name: "应用" }));
}

describe("HomePage continuous entry", () => {
  it("keeps the original question separate from typing during a slow creation", () => {
    calls.create.mockClear();
    const page = () => <MemoryRouter><HomePage /></MemoryRouter>;
    const { rerender } = render(page());
    const input = screen.getByLabelText("研究问题") as HTMLTextAreaElement;
    fireEvent.change(input, { target: { value: "最近有什么财经新闻？" } });
    fireEvent.click(screen.getByRole("button", { name: "开始研究" }));
    try {
      calls.pending = true;
      rerender(page());
      expect(screen.getByLabelText("追问")).toBe(input);
      expect(document.querySelector(".pending-request .ask")?.textContent).toBe("最近有什么财经新闻？");
      fireEvent.change(input, { target: { value: "再核对日期" } });
      fireEvent.keyDown(input, { key: "Enter" });
      expect(calls.create).toHaveBeenCalledTimes(1);
      expect(document.querySelectorAll(".composer .bar button")).toHaveLength(2);
    } finally {
      calls.pending = false;
    }
    // If navigation did not happen, the user decides whether to combine the drafts.
    rerender(page());
    expect(input.value).toBe("最近有什么财经新闻？");
    fireEvent.click(screen.getByRole("button", { name: "合并到问题" }));
    expect(input.value).toBe("最近有什么财经新闻？\n再核对日期");
    expect(calls.create).toHaveBeenCalledTimes(1);
  });

  it("submits the same task from the question and professional form with identical inputs", () => {
    calls.launch.mockClear();
    render(<MemoryRouter><HomePage /></MemoryRouter>);
    openMode("研究设置");
    fireEvent.click(screen.getByRole("button", { name: "保存设置" }));
    fireEvent.click(screen.getByRole("button", { name: "添加资料" }));
    fireEvent.click(screen.getByRole("button", { name: "加入资料" }));
    const question = "JPM 和 BAC 未来 24 个月哪个更有投资价值？";
    fireEvent.change(screen.getByLabelText("研究问题"), { target: { value: question } });
    fireEvent.click(screen.getByRole("button", { name: "开始研究" }));
    fireEvent.click(screen.getByText(/JPM · BAC · 24 个月/));
    fireEvent.change(screen.getByLabelText(/输入 1–6 个美股代码/), { target: { value: "JPM, BAC" } });
    fireEvent.change(screen.getByLabelText(/持有期（月）/), { target: { value: "24" } });
    applyRange();
    fireEvent.click(screen.getByRole("button", { name: "开始研究" }));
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
    openMode("研究设置");
    fireEvent.click(screen.getByRole("button", { name: "保存设置" }));
    fireEvent.click(screen.getByRole("button", { name: "添加资料" }));
    fireEvent.click(screen.getByRole("button", { name: "加入资料" }));
    fireEvent.change(screen.getByLabelText("研究问题"), { target: { value: "JPM 的分红是否安全？" } });
    fireEvent.click(screen.getByText(/JPM · 默认 12 个月/));
    fireEvent.click(screen.getByLabelText("持续追踪这些公司的披露与价格变化"));
    applyRange();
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

describe("single research composer", () => {
  it("ignores IME confirmation, Shift+Enter and held Enter keys", () => {
    calls.create.mockClear();
    render(<MemoryRouter><HomePage /></MemoryRouter>);
    const question = screen.getByLabelText("研究问题");
    fireEvent.change(question, { target: { value: "分析上季度的利润" } });
    fireEvent.keyDown(question, { key: "Enter", isComposing: true });
    fireEvent.keyDown(question, { key: "Enter", keyCode: 229 });
    fireEvent.keyDown(question, { key: "Enter", shiftKey: true });
    fireEvent.keyDown(question, { key: "Enter", repeat: true });
    expect(calls.create).not.toHaveBeenCalled();
    fireEvent.keyDown(question, { key: "Enter" });
    expect(calls.create).toHaveBeenCalledTimes(1);
  });

  it("routes Enter and the only submit button through the same validated fields", () => {
    calls.launch.mockClear();
    render(<MemoryRouter><HomePage /></MemoryRouter>);
    const question = screen.getByLabelText("研究问题");
    const text = "MSFT 和 AAPL 未来 2 年哪家更值得投资？";
    fireEvent.change(question, { target: { value: text } });
    expect(screen.queryByLabelText("持有期（月）")).toBeNull();
    fireEvent.click(screen.getByText("MSFT · AAPL · 24 个月 · 标准"));
    const symbols = screen.getByLabelText(/输入 1–6 个美股代码/) as HTMLInputElement;
    const months = screen.getByLabelText("持有期（月）") as HTMLInputElement;
    expect(symbols.value).toBe("MSFT, AAPL");
    expect(months.value).toBe("24");
    fireEvent.change(symbols, { target: { value: "JPM, BAC" } });
    applyRange();
    expect(screen.getByRole("alert").textContent).toContain("不一致");
    expect(calls.launch).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText("恢复识别结果"));
    fireEvent.change(months, { target: { value: "12" } });
    applyRange();
    expect(screen.getByRole("alert").textContent).toContain("不一致");
    fireEvent.change(months, { target: { value: "24" } });
    applyRange();
    fireEvent.change(question, { target: { value: "MSFT 和 AAPL 未来 3 年哪个值得投资？" } });
    fireEvent.keyDown(question, { key: "Enter" });
    expect(screen.getByRole("alert").textContent).toContain("不一致");
    fireEvent.click(screen.getByRole("button", { name: "开始研究" }));
    expect(calls.launch).not.toHaveBeenCalled();
    fireEvent.change(question, { target: { value: text } });
    fireEvent.keyDown(question, { key: "Enter" });
    expect(calls.launch).toHaveBeenCalledTimes(1);
    expect(calls.launch.mock.calls[0]![0]).toMatchObject({ symbols: ["MSFT", "AAPL"], horizon_months: 24, question: text });
  });

  it("lets a user opt out of ticker detection without losing the question", () => {
    calls.launch.mockClear();
    calls.create.mockClear();
    render(<MemoryRouter><HomePage /></MemoryRouter>);
    const text = "MSFT 的股息是否安全？";
    fireEvent.change(screen.getByLabelText("研究问题"), { target: { value: text } });
    fireEvent.click(screen.getByText(/MSFT · 默认/));
    fireEvent.click(screen.getByText("只研究原问题"));
    expect(screen.queryByLabelText("持有期（月）")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "开始研究" }));
    expect(calls.launch).not.toHaveBeenCalled();
    expect(calls.create.mock.calls[0]![0].input.question).toBe(text);
  });

  it("does not preselect example companies or silently discard a price for a different company", () => {
    calls.launch.mockClear();
    render(<MemoryRouter><HomePage /></MemoryRouter>);
    openMode("多股研究");
    const symbols = screen.getByLabelText(/输入 1–6 个美股代码/) as HTMLInputElement;
    expect(symbols.value).toBe("");
    fireEvent.change(symbols, { target: { value: "AAPL, MSFT" } });
    const prices = screen.getByLabelText("参考价");
    fireEvent.change(prices, { target: { value: "JPM:100" } });
    applyRange();
    expect(screen.getByRole("alert").textContent).toContain("参考价");
    expect(calls.launch).not.toHaveBeenCalled();
    fireEvent.change(prices, { target: { value: "AAPL:100" } });
    applyRange();
    fireEvent.click(screen.getByRole("button", { name: "开始研究" }));
    expect(calls.launch.mock.calls[0]![0]).toMatchObject({ manual_prices: { AAPL: "100" }, auto_track: false });
  });
});
