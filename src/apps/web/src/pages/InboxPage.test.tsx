import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { expect, it, vi } from "vitest";
import { jsonResponse, storeSession } from "../test/fixtures";
import { InboxPage } from "./InboxPage";

it("distinguishes a failed monitor from a successful empty response and supports retry", async () => {
  storeSession();
  let unavailable = true;
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
    const path = new URL(String(input)).pathname;
    if (path.endsWith("/health")) {
      if (unavailable) return jsonResponse({}, { status: 503 });
      return jsonResponse({ enabled_subscriptions: 3, healthy_count: 3, unread_inbox_count: 0, last_checked_at: "2026-01-01T00:00:00Z" });
    }
    return jsonResponse(path.endsWith("/inbox") ? { items: [], total_count: 0, unread_count: 0 } : []);
  }));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><MemoryRouter><InboxPage /></MemoryRouter></QueryClientProvider>);
  const health = within(screen.getByRole("region", { name: "监控健康状态" }));
  expect((await health.findByRole("alert")).textContent).toContain("待复核数量未知");
  expect(health.queryByText("0")).toBeNull();
  unavailable = false;
  fireEvent.click(health.getByRole("button", { name: "重试" }));
  expect(await health.findByText(/最近检查/)).toBeTruthy();
  expect(health.getByText("3")).toBeTruthy();
  expect(health.queryByRole("alert")).toBeNull();
  expect(await screen.findByText("目前没有需要显示的变化。")).toBeTruthy();
});

it("groups one filing, leaves the two decisions separate and links each revision to its own snapshot", async () => {
  storeSession();
  const time = "2026-01-01T00:00:00Z";
  const items = ["value", "cash"].map(id => ({
    inbox_item_id: id, symbol: "AAA", cik: "01", source_channel: "earnings_delta", accession: "one",
    pending_proposal_count: id === "cash" ? 0 : null,
    topic_id: id, snapshot_id: id + "-now", parent_snapshot_id: id + "-parent", topic_question: id,
    headline: id + " changed", summary: "公告修订", review_state: "unread", impact_level: "medium",
    affected_pillars: [], linked_claim_ids: [], created_at: time, updated_at: time,
    prior_revisions: [{ snapshot_id: id + "-before", updated_at: time, review_state: "read" }],
  }));
  const decisions: [string, unknown][] = [];
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(input)).pathname;
    if (path.endsWith("/health")) return jsonResponse({
      enabled_subscriptions: 1, healthy_count: 0, degraded_count: 1, unread_inbox_count: 2,
      subscriptions: [{ enabled: true, source_checks: [{ symbol: "AAA", provider: "SEC", kind: "ownership",
        status: "missing", checked_at: time, gap_since: time, gap_until: "2026-02-12T17:00:00Z" }] }],
    });
    if (path.endsWith("/decide")) {
      decisions.push([path, JSON.parse(String(init?.body))]);
      items[0]!.review_state = "read";
      return jsonResponse({ item: items[0] });
    }
    return jsonResponse(path.endsWith("/inbox") ? { items, total_count: items.length, unread_count: 2 } : []);
  }));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><MemoryRouter><InboxPage /></MemoryRouter></QueryClientProvider>);
  expect(await screen.findByText(/同一份披露影响 2 项研究/)).toBeTruthy();
  expect(await screen.findByText(/需另补历史资料/)).toBeTruthy();
  const cards = screen.getAllByRole("article");
  for (const [i, card] of cards.entries()) {
    const topic = items[i]!.topic_id;
    const view = within(card);
    fireEvent.click(view.getByText("查看影响与复核"));
    expect(Boolean(view.queryByText(/待确认数量未知/))).toBe(topic === "value");
    expect(view.queryByText(/当前没有待决定|标为已读只改变/)).toBeNull();
    expect(view.getByText(/查看对应对比快照/).getAttribute("href")).toBe(`/research/${topic}?snapshot=${topic}-now`);
    expect(view.getByText(/查看更正前版本/).getAttribute("href")).toBe(`/research/${topic}?snapshot=${topic}-before`);
  }
  fireEvent.click(within(cards[0]!).getByText("标为已读"));
  expect(await within(cards[0]!).findByText("已读", {selector: ".inbox-state"})).toBeTruthy();
  expect(decisions).toEqual([["/v2/research/inbox/value/decide", { action: "mark_read", expected_snapshot_id: "value-now" }]]);
  expect(within(cards[1]!).getByText("标为已读")).toBeTruthy();
});

it("routes a read decision and an illustrative comparison to distinct destinations", async () => {
  storeSession();
  const requests: string[] = [];
  const item = {inbox_item_id:"ev", symbol:"ALP", topic_id:"t",snapshot_id:"v2",source_channel:"peer_relative",
    review_state:"read",event_thread_key:"e",impact_level:"medium",pending_proposal_count:1,headline:"新比较",
    summary:"情景翻转",affected_pillars:[],linked_claim_ids:["c"],created_at:"2026-10-20T00:00:00Z",
    scorecard_diff:{judgments:[{judgment_id:"j", version_id:"v2", symbol:"ALP", statement:"经营判断沿用", reason:"仅报价变化", review_required:false}],
      scenario_comparison:{scope:"illustrative",candidate:"BET",alternative:"ALP",spread_pp:"2.50",
      horizon_months:12,price_date:"2026-10-20",driver:"ALP",invalid_if:"同日价格发生变化时重算。"}}};
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
    const url = new URL(String(input));
    requests.push(url.pathname+url.search);
    if (url.pathname.endsWith("/health")) return jsonResponse({enabled_subscriptions:1,healthy_count:1,unread_inbox_count:0,pending_decision_count:1,subscriptions:[]});
    return jsonResponse(url.pathname.endsWith("/inbox") ? {items:[item],total_count:1,unread_count:0,pending_decision_count:1} : []);
  }));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><MemoryRouter><InboxPage /></MemoryRouter></QueryClientProvider>);
  fireEvent.click(await screen.findByRole("button", {name:/待我决定.*1/}));
  const row = within(await screen.findByRole("article"));
  expect(row.getByText("2.50 个百分点").closest("summary")).toBeTruthy();
  fireEvent.click(row.getByText("查看影响与复核"));
  expect(requests.some(r => r.includes("pending_decision=true"))).toBe(true);
  expect(row.getByText("查看建议").getAttribute("href")).toBe("/research/t?snapshot=v2#snapshot-proposals");
  expect(row.getByText("查看判断版本与依据").getAttribute("href")).toBe("/research/t?snapshot=v2");
  expect(row.getByText(/不代表投资优势或推荐度变化/)).toBeTruthy();
  expect(row.getByText(/领先 2.50 个百分点/)).toBeTruthy();
  expect(row.getByText("查看本次比较").getAttribute("href")).toBe("/research/t?snapshot=v2");
  expect(row.getByText("管理持续跟踪").getAttribute("href")).toBe("/research/t#topic-tracking");
  expect(row.queryByText("标为已读")).toBeNull();
});

it("shares status only between consecutive matching updates and keeps critical risks explicit", async () => {
  storeSession();
  const items = ["unread", "unread", "read", "unread", "unread", "unread"].map((review_state, i) => ({
    inbox_item_id: String(i), topic_id: "topic", headline: "更新 " + i, summary: "新证据",
    impact_level: i < 4 ? "high" : "critical", review_state, source_channel: "v1_events",
    affected_pillars: [], linked_claim_ids: [], created_at: "2026-01-02T00:00:00Z",
  }));
  const writes: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(input)).pathname;
    if (init?.method && init.method !== "GET") writes.push(path);
    if (path.endsWith("/health")) return jsonResponse({ enabled_subscriptions: 1, healthy_count: 1, unread_inbox_count: 5 });
    return jsonResponse(path.endsWith("/inbox") ? { items, total_count: 6, unread_count: 5 } : []);
  }));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><MemoryRouter><InboxPage /></MemoryRouter></QueryClientProvider>);
  expect(await screen.findByText("高影响 · 未读 · 2 条")).toBeTruthy();
  const cards = screen.getAllByRole("article");
  expect(cards.map(card => card.dataset.grouped === "true")).toEqual([true, true, false, false, false, false]);
  expect(within(cards[0]!).getByText("未读").classList.contains("sr-only")).toBe(true);
  expect(within(cards[2]!).getByText("已读", { selector: ".inbox-state" })).toBeTruthy();
  const summary = cards[0]!.querySelector("summary")!;
  expect(summary.textContent).not.toContain("新证据");
  expect(cards[0]!.closest(".event-run")!.querySelector(".event-group")!.textContent).toContain("2026-01-02");
  fireEvent.click(summary);
  expect(cards[0]!.closest(".event-run")!.querySelector(".event-shared")!.textContent).toBe("新证据");
  expect(writes).toEqual([]);
});

it("keeps distinct questions, dates, summaries and symbols even when headlines match", async () => {
  storeSession();
  const items = ["AAA", "BBB"].map((symbol, idx) => ({
    symbol, inbox_item_id: symbol, headline: "公告修订", topic_question: "研究 " + symbol, summary: "影响 " + symbol,
    review_state: "unread", impact_level: "high", source_channel: "v1_events", affected_pillars: [], linked_claim_ids: [],
    created_at: `2026-01-0${idx + 1}T00:00:00Z`,
  }));
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
    const path = new URL(String(input)).pathname;
    if (path.endsWith("/health")) return jsonResponse({ enabled_subscriptions: 2, healthy_count: 2, unread_inbox_count: 2 });
    return jsonResponse(path.endsWith("/inbox") ? { items, total_count: 2, unread_count: 2 } : []);
  }));
  render(<QueryClientProvider client={new QueryClient()}><MemoryRouter><InboxPage /></MemoryRouter></QueryClientProvider>);
  const cards = await screen.findAllByRole("article");
  items.forEach(({ symbol, summary, topic_question, created_at }, idx) => {
    const preview = within(cards[idx]!.querySelector("summary")!);
    expect(preview.getByText(symbol)).toBeTruthy();
    expect(preview.getByText(created_at.slice(0, 10))).toBeTruthy();
    expect(preview.getByText(summary)).toBeTruthy();
    expect(preview.getByText(topic_question)).toBeTruthy();
  });
});

it("shows actual spending changes before opening and never substitutes zero for an unknown exposure", async () => {
  storeSession();
  const row = {inbox_item_id:"s",symbol:"ALP",source_channel:"supply_chain_readthrough",
    headline:"客户调整支出指引",summary:"影响范围尚未确认",affected_pillars:["growth"],direction:"mixed",
    impact_level:"high",review_state:"unread",created_at:"2026-12-01T00:00:00Z",linked_claim_ids:[],
    signal_envelope:{grounding_status:"needs_review"},scorecard_diff:{supply_chain_readthrough:{
      active:true,kind:"guidance",previous_amount:"120",current_amount:"0",currency:"USD",unit:"million",
    }}};
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
    const path = new URL(String(input)).pathname;
    if (path.endsWith("/health")) return jsonResponse({enabled_subscriptions:1,healthy_count:1,unread_inbox_count:1});
    return jsonResponse(path.endsWith("/inbox") ? {items:[row],total_count:1,unread_count:1} : []);
  }));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><MemoryRouter><InboxPage /></MemoryRouter></QueryClientProvider>);
  const card = await screen.findByRole("article");
  const summary = card.querySelector("summary")!;
  expect(summary.textContent).toContain("120 → 0");
  expect(summary.textContent).toContain("证据待复核");
  fireEvent.click(summary);
  expect(card.textContent).toContain("比例未知");
  expect(card.textContent).not.toContain("实盘持仓 0%");
});

it("applies draft filters together and does not fetch on edit or cancellation", async () => {
  storeSession();
  const searches: URLSearchParams[] = [];
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
    const url = new URL(String(input));
    if (url.pathname.endsWith("/health")) return jsonResponse({enabled_subscriptions:1});
    if (!url.pathname.endsWith("/inbox")) return jsonResponse([]);
    searches.push(url.searchParams);
    return jsonResponse({items:[],total_count:0,unread_count:0});
  }));
  const client = new QueryClient({defaultOptions:{queries:{retry:false}}});
  render(<QueryClientProvider client={client}><MemoryRouter><InboxPage /></MemoryRouter></QueryClientProvider>);
  await screen.findByText("目前没有需要显示的变化。");
  const filter = screen.getByRole("button", {name:"筛选"});
  fireEvent.click(filter);
  fireEvent.change(screen.getByLabelText("按代码筛选"), {target:{value:"discard"}});
  fireEvent.click(screen.getByRole("button", {name:"取消"}));
  fireEvent.click(filter);
  expect((screen.getByLabelText("按代码筛选") as HTMLInputElement).value).toBe("");
  fireEvent.change(screen.getByLabelText("按代码筛选"), {target:{value:" aapl "}});
  fireEvent.change(screen.getByLabelText("复核状态"), {target:{value:"unread"}});
  expect(searches).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", {name:"应用"}));
  await screen.findByText("清除筛选");
  expect(searches).toHaveLength(2);
  expect(searches[1]?.get("symbol")).toBe("AAPL");
  expect(searches[1]?.get("review_state")).toBe("unread");
});
