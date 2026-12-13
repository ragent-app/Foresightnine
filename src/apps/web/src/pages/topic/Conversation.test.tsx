import { render, screen } from "@testing-library/react";
import type { ResearchV2 } from "@foresightnine/contracts";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { GapCallout, TurnUsage, leadFigures } from "./Conversation";

it("separates labelled rates without recomputing, reordering or stripping citations", () => {
  const lead = "两期差异很小。\n\n本年约为 **0%**（0 / 100），去年 **-1%**（-1 / 100）。";
  expect(leadFigures(lead)).toMatchObject({value:"0%",comparison:"去年 **-1%**",figures:[
    {value:"0%",formula:"0 / 100"},{value:"-1%",formula:"-1 / 100"},
  ]});
  expect(leadFigures(lead + "[[claim:C1]]")).toBeNull();
  expect(leadFigures("结果。\n\n**1%**（1 / 100）")).toBeNull();
});

const NOW = "2026-11-20T00:00:00Z";

function turn(overrides: Partial<ResearchV2.ResearchTurn> = {}): ResearchV2.ResearchTurn {
  return {
    turn_id: "turn_1", index: 1, question: "问题", question_origin: "user", status: "completed", reason: "submitted",
    started_at: NOW, finished_at: NOW, parent_version_id: "v1", operation_ids: ["op_1"],
    official_fetch_status: "not_requested", search_status: "not_requested", usage: { model_calls: 2, search_calls: 0, total_tokens: 1200 },
    report: "", claim_ids: [], fact_ids: [], calculation_ids: [], gaps: [], events: [], ...overrides,
  };
}

describe("market data key hint", () => {
  it("links to the data settings when the personal market key is missing", () => {
    const gaps = [{ code: "market_data_key_required", message: "x" }] as ResearchV2.ResearchTurn["gaps"];
    render(<MemoryRouter><GapCallout turn={turn({ gaps: gaps! })} actions={null} tone="completed" /></MemoryRouter>);
    const link = screen.getByRole("link", { name: /Twelve Data key/ });
    expect(link.getAttribute("href")).toBe("/settings?tab=data");
  });

  it("shows no hint for other gaps", () => {
    const gaps = [{ code: "no_cited_claims", message: "x" }] as ResearchV2.ResearchTurn["gaps"];
    render(<MemoryRouter><GapCallout turn={turn({ gaps: gaps! })} actions={null} tone="completed" /></MemoryRouter>);
    expect(screen.queryByRole("link")).toBeNull();
  });
});

describe("usage meta", () => {
  it("marks an estimate when some call usage is unknown", () => {
    const usage = { model_calls: 3, search_calls: 0, total_tokens: 755987, usage_status: "partial_unknown" } as const;
    render(<TurnUsage turn={turn({ usage })} />);
    expect(screen.getByText("约 755,987 Token")).toBeTruthy();
    expect(screen.getByText("本轮用量").closest("details")?.open).toBe(true);
    expect(screen.getByText(/部分调用用量未知，已按预留额度计入/)).toBeTruthy();
  });

  it("shows the plain total when complete", () => {
    render(<TurnUsage turn={turn()} />);
    expect(screen.getByText("1,200 Token")).toBeTruthy();
    expect(screen.queryByText(/^约 /)).toBeNull();
  });

  it("keeps confirmed tokens separate from reservations", () => {
    render(<TurnUsage turn={turn({usage: {model_calls: 4, search_calls: 2, total_tokens: 4000,
      reported_tokens: 3000, reserved_estimate_tokens: 1000, unknown_usage_calls: 1}})} />);
    expect(screen.getByText("3,000 Token")).toBeTruthy();
    expect(screen.getByText("1,000 Token")).toBeTruthy();
    expect(screen.queryByText("4,000 Token")).toBeNull();
  });
});
