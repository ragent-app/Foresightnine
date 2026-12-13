import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { DeclarationEvidence } from "./DeclarationEvidence";

const first = {
  declared_on: "2025-03-25", amount: "0.485", currency: "USD", status: "included",
  url: "https://example.com/board", kind: "issuer_release", payable_on: "2025-04-21",
};
it("shows exact totals, declaration and payment dates, excludes subsequent and special dividends", () => {
  render(<DeclarationEvidence bundle={{ open_gaps: [], metric_provenance: { dividends_per_share_annual_usd: {
    unrounded_usd: "2.015", events_json: JSON.stringify([first,
      { ...first, status: "post_period", url: "javascript:alert(1)" },
      { ...first, status: "special", url: "https://user@site.test/abc" },
    ]),
  } } }} />);
  expect(screen.getByText(/四季合计 \$2.015/)).toBeTruthy();
  expect(screen.getAllByText(/2025-03-25 宣告 \$0.485/)).toHaveLength(3);
  expect(screen.getAllByText(/支付日 2025-04-21/)).toHaveLength(3);
  expect(screen.getByText(/期后宣告，不计入本期/)).toBeTruthy();
  expect(screen.getByText(/特别股息，单列/)).toBeTruthy();
  expect(screen.getByText("董事会公告").getAttribute("href")).toBe(first.url);
});

it("identifies an unresolved quarter and avoids inventing a link on malformed metadata", () => {
  render(<DeclarationEvidence bundle={{ open_gaps: ["declaration_missing:2025-03-30"],
    metric_provenance: { dividend_evidence_pending: { events_json: "corrupt" } } }} />);
  expect(screen.getByText(/截至 2025-03-30 的财季 · 缺本季/)).toBeTruthy();
  expect(screen.getByText(/宣告明细无法核实/)).toBeTruthy();
  expect(screen.queryByRole("link")).toBeNull();
});
