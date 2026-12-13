import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { DEFAULT_PERMISSIONS } from "../../lib/sources";
import { DEFAULT_OPTIONS } from "./options";
import { ResearchSettingsPanel } from "./ResearchSettingsPanel";

it("explains explicit exclusions without promising retrieval, including zero search budget", () => {
  render(<ResearchSettingsPanel mode="topic" options={DEFAULT_OPTIONS} asOfIso={null} scope=""
    sources={[{ status:"available", source_id:"s1", title:"年报", kind:"user_supplied", is_simulated:false,
      published_at:null, event_at:null, revised_at:null, obtained_at:"2026-06-30T00:00:00Z", content_sha256:"",
      retrieval_method:"user_html", pdf_text_order:null, derived_from_source_id:null, verification:"unknown",
      permissions:DEFAULT_PERMISSIONS }]} onApply={vi.fn()} onClose={vi.fn()} />);
  fireEvent.click(screen.getByRole("checkbox", { name:"年报" }));
  expect(screen.getByText(/仅搜索线索，不自动获取原文/)).toBeTruthy();
  expect((screen.getByRole("switch", { name:"自动获取官方资料" }) as HTMLInputElement).checked).toBe(true);
  fireEvent.click(screen.getByRole("switch", { name:"联网搜索" }));
  expect(screen.getByText(/本轮不会自动取材/)).toBeTruthy();
  fireEvent.click(screen.getByRole("switch", { name:"联网搜索" }));
  fireEvent.click(screen.getByText("预算（可选）"));
  fireEvent.change(screen.getByLabelText("搜索次数上限"), { target:{ value:"0" } });
  expect(screen.getByText(/本轮不会自动取材/)).toBeTruthy();
});
