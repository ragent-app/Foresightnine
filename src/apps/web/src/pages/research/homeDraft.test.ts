import { describe, expect, it } from "vitest";
import { clearSession, HOME_DRAFT_KEY } from "../../auth/session";
import { makeSession, storeSession } from "../../test/fixtures";
import { freshDraft, hasResearchDraft, readDraft, saveDraft } from "./homeDraft";

describe("research drafts", () => {
  it("restores the exact task including zero budgets and an empty source selection only for this session", () => {
    const session = storeSession();
    const draft = freshDraft();
    draft.question = "对比两家公司";
    draft.options = { ...draft.options, selectedSourceIds: [], budget: { ...draft.options.budget, modelCalls: "0" } };
    draft.staged = [{ source_id: "s1", title: "报告" }];
    draft.months = "18";
    saveDraft(draft);
    expect(readDraft()).toEqual(draft);
    expect(sessionStorage.getItem(HOME_DRAFT_KEY)).not.toContain(session.access_token);
    storeSession(makeSession({ session_id: "different" }));
    expect(readDraft()).toEqual(freshDraft());
    storeSession(makeSession({ account: { ...session.account, account_id: "other" } }));
    expect(readDraft()).toEqual(freshDraft());
    clearSession("signed_out");
    expect(sessionStorage.getItem(HOME_DRAFT_KEY)).toBeNull();
  });

  it("ignores an invalid draft and clears the saved draft on completion", () => {
    storeSession();
    sessionStorage.setItem(HOME_DRAFT_KEY, "{");
    expect(readDraft()).toEqual(freshDraft());
    saveDraft({ ...freshDraft(), question: "test" });
    saveDraft(null);
    expect(sessionStorage.getItem(HOME_DRAFT_KEY)).toBeNull();
  });
});

describe("new research", () => {
  it("recognizes a blank draft after a session round trip", () => {
    expect(hasResearchDraft(JSON.parse(JSON.stringify(freshDraft())))).toBe(false);
  });

  it("requires confirmation for non-text changes, even explicit zero and empty selections", () => {
    const draft = freshDraft();
    const {options} = draft;
    for (const fields of [
      { staged: [{source_id:"id", title:"10-K"}] }, { topic: {scope:"", asOf:"2026-01-01"} },
      { prices:"AAPL 180" }, { months:"6" }, { symbols:"MSFT" }, { autoTrack:true },
      { options: {...options, selectedSourceIds: []} },
      { options: {...options, budget: {...options.budget, searchCalls:"0"}} },
      { options: {...options, discover:"off" as const} },
    ]) expect(hasResearchDraft({...draft, ...fields})).toBe(true);
  });
});
