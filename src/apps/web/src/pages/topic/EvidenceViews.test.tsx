import type { ResearchV2 } from "@foresightnine/contracts";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { parseCoverageMap, parseReconciliation } from "../../lib/research";
import { toolIcon } from "../../ui/icons";
import { TopicContext, type TopicView } from "./context";
import { EvidenceViews, evidenceAlert, evidenceSection, stalenessLabel } from "./EvidenceViews";
import { ProcessTimeline } from "./ProcessTimeline";

const reconciliation = {
  version: 1,
  counts: { differs: 1, consistent: 1 },
  rows: [
    {
      row_id: "r1", title: { zh: "ANT 收盘价 · 2026-11-19", en: "ANT Close" }, status: "differs", severity: "material", badge: "differs_material",
      independent_source_count: 2, reference: { value: "115.10", source_class: "market_data" },
      cells: [
        { fact_id: "f1", source_id: "s1", source_class: "market_data", host: null, display_value: "115.10 USD", published_at: null, as_of: "2026-11-19", is_reference: true, low_ocr_confidence: false },
        { fact_id: "f2", source_id: "s2", source_class: "news", host: "cbsnews.com", display_value: "114.99 USD", published_at: null, as_of: null, is_reference: false, low_ocr_confidence: false },
      ],
    },
    {
      row_id: "r2", title: { zh: "ANT 开盘价 · 2026-11-19", en: "ANT Open" }, status: "rounding_only", severity: null, badge: "rounding_only",
      independent_source_count: 2, reference: null, cells: [],
    },
  ],
};

const coverage = {
  version: 1, run: { status: "incomplete" }, research_clock: { utc_date: "2026-11-20" },
  rows: [
    { category: "market_prices", label: { zh: "行情价格", en: "Market prices" }, status: "obtained", status_label: { zh: "已取得", en: "Obtained" }, data_as_of: "2026-11-17", is_stale: true, trading_days_behind: 2, days_behind_clock: 3, not_established: ["没有交易所行情：ANT"], sources_obtained: 1 },
    { category: "news_web", label: { zh: "新闻与网页", en: "News and web" }, status: "not_found", status_label: { zh: "未找到", en: "Not found" }, data_as_of: null, is_stale: null, trading_days_behind: null, days_behind_clock: null, not_established: [], sources_obtained: 0 },
  ],
  documents: [
    { source_id: "d1", category: "filings", title: "年报", origin: "regulatory_filing", ingestion_kind: "official", retrieval_method: "sec_filing_html", permissions: { store: true, model_input: true, display: true, export: false }, chars_total: 1000, read_fraction: 0.2, pages: { total: 10, by_status: { text: 8, needs_ocr: 2 }, read: 3, unread_text_pages: 5, unsearched_count: 2, ocr_low_confidence_pages: [4] } },
  ],
};

function turn(extra: Record<string, unknown>): ResearchV2.ResearchTurn {
  return { turn_id: "t1", ...extra } as unknown as ResearchV2.ResearchTurn;
}

describe("EvidenceViews", () => {
  it("does not present an empty verification section as a result", () => {
    const {container} = render(<EvidenceViews turn={turn({counter_evidence:{attempts:[],linked_findings:[]}})} />);
    expect(container.firstChild).toBeNull();
  });

  it("does not count unrequested categories but retains real exceptions on the same row", () => {
    const placeholder = "No market prices were requested in this run; nothing is established for this category.";
    const exception = "No exchange price data for TEST: no exchange price series was obtained for it; its prices in this run come from news or other non-exchange sources.";
    const run = (notes: string[]) => turn({coverage_map:{rows:[{
      category:"market_prices", label:{zh:"行情价格"}, status:"not_attempted", status_label:{zh:"未尝试"},
      not_established:notes,
    }]}});
    expect(evidenceSection(run([placeholder]))).toBeNull();
    const {container,rerender} = render(<EvidenceViews turn={run([placeholder])} />);
    expect(container.firstChild).toBeNull();
    rerender(<EvidenceViews turn={run([placeholder,exception])} />);
    expect(screen.queryByText("未尝试")).toBeNull();
    expect(screen.queryByText(placeholder)).toBeNull();
    expect(screen.getByText("TEST 的报价来自非交易所来源")).toBeTruthy();
    expect(screen.getByText(exception)).toBeTruthy();
  });

  it("keeps permission exceptions attached to the affected document", () => {
    const first = {...coverage.documents[0]!, pages:null};
    const second = {...first,source_id:"d2",title:"季报",permissions:{...first.permissions,export:true}};
    render(<EvidenceViews turn={turn({coverage_map:{rows:[],documents:[first,second]}})} />);
    expect(screen.getByText("不可导出").closest("li")?.textContent).toContain("年报");
    expect(screen.getByText("季报").closest("li")?.textContent).not.toContain("不可导出");
  });

  it("renders data-as-of with staleness, the reconciliation table, the coverage map and the GDELT attribution", () => {
    render(<QueryClientProvider client={new QueryClient({defaultOptions:{queries:{enabled:false}}})}><EvidenceViews turn={turn({ reconciliation: {...reconciliation,rows:[...reconciliation.rows].reverse()}, coverage_map: coverage, attributions: [{ id: "gdelt", text: "Source: The GDELT Project (https://www.gdeltproject.org/)", url: "https://www.gdeltproject.org/" }] })} /></QueryClientProvider>);
    const asOf = screen.getByLabelText("数据截至");
    expect(within(asOf).getByText("2026-11-17")).toBeTruthy();
    expect(within(asOf).getByTestId("staleness").textContent).toBe("已落后 2 个交易日");
    const table = screen.getByRole("table");
    expect(within(table).getAllByRole("rowheader")[0]?.textContent).toContain("差异较大");
    expect(within(table).getByText("仅四舍五入差异")).toBeTruthy();
    expect(within(table).getByText("115.10").textContent).toBe("115.10 USD");
    expect(within(table).getByText("114.99").textContent).toBe("114.99 USD");
    const icon = within(table).getByRole("img",{name:"cbsnews.com"});
    const disclosure = icon.closest("button")!;
    expect(disclosure.textContent).not.toContain("cbsnews.com");
    fireEvent.click(disclosure);
    expect(within(table).getByText("cbsnews.com")).toBeTruthy();
    expect(within(table).queryByRole("link")).toBeNull();
    expect(screen.getByText("没有交易所行情：ANT")).toBeTruthy();
    expect(screen.getByText("未找到")).toBeTruthy();
    expect(screen.getByLabelText("来源身份与覆盖").textContent).toContain("2 页待 OCR");
    expect(screen.getByLabelText("来源身份与覆盖").textContent).toContain("5 页文字未读");
    expect(screen.getByLabelText("来源身份与覆盖").textContent).toContain("监管披露");
    expect(screen.getByLabelText("来源身份与覆盖").textContent).toContain("模型使用");
    const documents = screen.getByLabelText("来源身份与覆盖");
    expect(within(documents).getByText("不可导出").closest("details")?.open).toBe(false);
    expect(within(documents).getByText(/权限：保存/).closest("details")?.open).toBe(false);
    expect(within(table).getAllByText(/只对照已记录/)).toHaveLength(1);
    const link = screen.getByRole("link", { name: "The GDELT Project" });
    expect(link.getAttribute("href")).toBe("https://www.gdeltproject.org/");
    expect(link.getAttribute("rel")).toContain("noopener");
  });

  it("keeps dates available once per category and opens exceptions without an extra tap", () => {
    const row = { ...coverage.rows[0]!, is_stale: false, not_established: [] };
    const comparison = { rows: [reconciliation.rows[1]] };
    const content = (item: typeof row, standalone = false) => (
      <EvidenceViews turn={turn({
        reconciliation: standalone ? null : comparison, coverage_map: { ...coverage, rows:[item], documents:[] },
      })}/>
    );
    const { rerender } = render(content(row));
    const section = () => screen.getByLabelText("数据截至").closest("details")!;
    expect(section().open).toBe(false);
    fireEvent.click(screen.getByText("资料与日期"));
    expect(section().open).toBe(true);
    expect(screen.getAllByText("行情价格")).toHaveLength(1);
    fireEvent.click(screen.getByText("资料与日期"));
    rerender(content({ ...row, is_stale:true }));
    expect(section().open).toBe(true);
    rerender(content(row));
    expect(section().open).toBe(false);
    rerender(content({ ...row, status:"partial" }));
    expect(section().open).toBe(true);
    rerender(content(row, true));
    expect(section().open).toBe(true);
  });

  it("uses the recorded difference only for a matching pair and scale", () => {
    const base = reconciliation.rows[0]!;
    const show = (right: string, abs: string, between = ["f1","f2"], unit: string | null = null) => (
      <EvidenceViews turn={turn({reconciliation:{rows:[{ ...base, difference:{abs,between,unit},
        cells:[base.cells[0],{ ...base.cells[1], host:null, display_value:right }] }]}})} />
    );
    const {rerender} = render(show("114.99 USD", "0.11"));
    expect(screen.getByRole("rowheader").textContent).toContain("相差 0.11 美元");
    expect(screen.getByText("115.10").textContent).toBe("115.10 USD");
    for (const node of [
      show("114.99 EUR","0.11"), show("114.99 USD","110000"), show("114.99 USD","0.11",["f1","missing"]),
      show("114.99 USD","NaN"), show("114.99 USD","0.11",["f1","f2"],"unknown"),
    ]) {
      rerender(node);
      expect(screen.getByRole("rowheader").textContent).not.toContain("相差");
      expect(screen.getByText("差异较大")).toBeTruthy();
    }
  });

  it("distinguishes search attempts, sourced findings, and a single uncorroborated observation", () => {
    const single = { version: 1, rows: [{ row_id: "single", title: { zh: "收盘价", en: "Close" }, status: "single_source", badge: "single_source", independent_source_count: 1, cells: [{ fact_id: "f", source_id: "s", source_class: "market_data", display_value: "97.17 USD", quotation_excerpt: "Close 97.17" }] }] };
    render(<EvidenceViews turn={turn({ reconciliation: single, counter_evidence: { attempts: [{ scope: "external", target: "估值", hypothesis: "需求转弱", status: "completed" }, { scope: "document", target: "估值", hypothesis: "风险", status: "completed", source_id: "s" }], linked_findings: [{ target_claim_id: "c1", source_id: "s2", quotation: "Demand weakened" }] } })} />);
    expect(screen.getByText("外部搜索 1 次、文内搜索 1 次，找到 1 条可能的反证。")).toBeTruthy();
    expect(screen.getByText("Demand weakened")).toBeTruthy();
    expect(screen.getByText("来源独立性未核实")).toBeTruthy();
    expect(screen.getByText("仅单一来源，未交叉核实")).toBeTruthy();
    fireEvent.click(screen.getByText("97.17"));
    expect(screen.getByText("Close 97.17")).toBeTruthy();
  });

  it("renders nothing when a turn has no views and ignores malformed ones", () => {
    const { container } = render(<EvidenceViews turn={turn({ reconciliation: { rows: "x" }, coverage_map: 3, attributions: [] })} />);
    expect(container.textContent).toBe("");
    expect(parseReconciliation({ rows: [{ row_id: "x", status: "bogus" }] })).toBeNull();
    expect(parseCoverageMap({ rows: [{ category: 1 }] })?.rows).toEqual([]);
  });

  it("staleness label falls back to distance from the research clock", () => {
    const base = parseCoverageMap(coverage)!.rows[0]!;
    expect(stalenessLabel({ ...base, is_stale: false, days_behind_clock: 4 })?.text).toBe("早 4 天");
    expect(stalenessLabel({ ...base, is_stale: false, days_behind_clock: 0 })).toBeNull();
  });

  it("does not turn a reporting period into an expiration warning", () => {
    const row = {...coverage.rows[0], category:"filings", is_stale:null, days_behind_clock:64};
    expect(evidenceAlert(turn({coverage_map:{...coverage,rows:[row]}}))).toBeNull();
    expect(evidenceAlert(turn({coverage_map:coverage}))).toBe("部分数据已过期。");
  });

  it("keeps the calendar day and value visible, and resolves the exact source on demand", () => {
    const cell = { ...reconciliation.rows[0]!.cells[1], published_at:"2026-07-02T23:55:00+00:00", quotation_excerpt:"The reported price." };
    const saved = turn({reconciliation:{rows:[{...reconciliation.rows[0],reference:null,cells:[cell]}]}});
    const content = (url:string, display:boolean) => (
      <QueryClientProvider client={new QueryClient({defaultOptions:{queries:{enabled:false}}})}>
        <TopicContext.Provider value={{sources:new Map([["s2",{url,permissions:{display}}]])} as unknown as TopicView}>
          <EvidenceViews turn={saved}/>
        </TopicContext.Provider>
      </QueryClientProvider>
    );
    const {rerender} = render(content("https://www.cbsnews.com/story", true));
    expect(screen.queryByText("参考值")).toBeNull();
    expect(screen.getByText("2026-07-02").getAttribute("datetime")).toBe(cell.published_at);
    const details = screen.getByText("114.99").closest("button")!;
    expect(details.getAttribute("aria-expanded")).toBe("false");
    fireEvent.click(details);
    expect(details.getAttribute("aria-expanded")).toBe("true");
    expect(screen.getByRole("link").getAttribute("href")).toBe("https://www.cbsnews.com/story");
    expect(screen.getByText("The reported price.")).toBeTruthy();
    rerender(content("https://other.example/story",true));
    expect(screen.queryByRole("link")).toBeNull();
    rerender(content("https://www.cbsnews.com/story",false));
    expect(screen.queryByRole("link")).toBeNull();
    expect(screen.queryByText("The reported price.")).toBeNull();
    expect(screen.queryByText("查看原文")).toBeNull();
  });

  it("shows tool icons and the search_library and news_search summaries", () => {
    expect(toolIcon("search_library")).toBe("library");
    expect(toolIcon("news_search")).toBe("news");
    expect(toolIcon("issuer_documents")).toBe("globe");
    expect(toolIcon("extract_statements")).toBe("table");
    render(
      <ProcessTimeline
        events={[
          { index: 0, kind: "tool", name: "search_library", status: "completed", reason: null, rationale: "找营收", denied_count: null,
            summary: { kind: "search_library", query: "revenue", hit_count: 3, source_count: 2, unsearched_pages: 4, complete: false, hits_preview: [{ title: "年报", page: 7 }] } },
          { index: 1, kind: "tool", name: "news_search", status: "completed", reason: null, rationale: "找新闻", denied_count: 0,
            summary: { kind: "news_search", found_count: 5, eligible_count: 4, denied_count: 1, cluster_count: 3, attributions: ["gdelt"], leads_preview: [] } },
        ]}
      />,
    );
    expect(screen.getByText("检索资料库")).toBeTruthy();
    expect(screen.getByText(/命中 3 处 · 覆盖 2 份资料 · 4 页尚未提取文字，未检索/)).toBeTruthy();
    expect(screen.getByText(/归并为 3 组报道/)).toBeTruthy();
    expect(screen.getByRole("link", { name: "The GDELT Project" })).toBeTruthy();
  });
});
