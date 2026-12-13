import { describe, expect, it } from "vitest";
import { splitLead } from "../pages/topic/Conversation";

describe("splitLead", () => {
  it("keeps the opening paragraph as the lead when nothing is marked", () => {
    expect(splitLead("## T\n\n第一段。\n\n第二段。")).toEqual({ lead: "## T\n\n第一段。", rest: "第二段。" });
  });

  it("keeps qualifications before a marked conclusion", () => {
    const report = "## T\n\n**时间：** 165.05。\n\n**结论：** CEO 复职是直接催化剂。\n\n- 要点\n\n```text\na\n\n\nb\n```";
    const { lead, rest } = splitLead(report);
    expect(lead).toBe("## T\n\n**时间：** 165.05。\n\n**结论：** CEO 复职是直接催化剂。");
    expect(rest).toBe("- 要点\n\n```text\na\n\n\nb\n```");
  });

  it("has no lead when the answer opens with a list", () => {
    const report = "- 只在该前提下成立\n\n**结论：** 不可比";
    expect(splitLead(report)).toEqual({ lead: "", rest: report });
    expect(splitLead("- a\n- b")).toEqual({ lead: "", rest: "- a\n- b" });
  });
});
