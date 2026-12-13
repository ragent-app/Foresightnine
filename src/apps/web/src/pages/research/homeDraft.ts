import { HOME_DRAFT_KEY, readSession } from "../../auth/session";
import { DEFAULT_OPTIONS, EMPTY_BUDGET } from "./options";

export function freshDraft() {
  return {
    question: "", topic: { asOf: "", scope: "" }, options: DEFAULT_OPTIONS,
    staged: [] as { source_id: string; title: string }[],
    entry: "auto" as "auto" | "compare" | "question", symbols: null as string | null, months: null as string | null, autoTrack: false, rangeConfirmed: false, prices: "",
  };
}

export type HomeDraft = ReturnType<typeof freshDraft>;

export function readDraft(): HomeDraft {
  const session = readSession();
  if (!session) return freshDraft();
  try {
    const saved = JSON.parse(sessionStorage.getItem(HOME_DRAFT_KEY) ?? "null");
    if (saved?.account !== session.account.account_id || saved?.session !== session.session_id) return freshDraft();
    const draft: HomeDraft = saved.draft;
    const { options, topic } = draft;
    if (![draft.question, draft.prices, topic.asOf, topic.scope,
      ...Object.keys(EMPTY_BUDGET).map(key => options.budget[key as keyof typeof EMPTY_BUDGET])].every(x => typeof x === "string")
      || ![draft.symbols, draft.months].every(value => value === null || typeof value === "string")
      || !["auto", "compare", "question"].includes(draft.entry) || typeof draft.autoTrack !== "boolean" || typeof draft.rangeConfirmed !== "boolean"
      || !Array.isArray(draft.staged) || !draft.staged.every(s => typeof s.source_id === "string" && typeof s.title === "string")
      || !["on", "off"].includes(options.discover) || !["auto", "off"].includes(options.autoFetch)
      || !["standard", "deep_squad"].includes(options.depthTier)
      || !(options.selectedSourceIds === null || (Array.isArray(options.selectedSourceIds) && options.selectedSourceIds.every(id => typeof id === "string")))) return freshDraft();
    return draft;
  } catch {
    return freshDraft();
  }
}

export function saveDraft(draft: HomeDraft | null) {
  const session = readSession();
  if (!session) return;
  try {
    if (draft) sessionStorage.setItem(HOME_DRAFT_KEY, JSON.stringify({
      account: session.account.account_id, session: session.session_id, draft,
    }));
    else sessionStorage.removeItem(HOME_DRAFT_KEY);
  } catch {
    // Private browsing can disable storage. The live form still works.
  }
}

export function hasResearchDraft(draft: HomeDraft): boolean {
  const { options } = draft;
  return Boolean(draft.question || draft.topic.scope || draft.topic.asOf || draft.staged.length ||
    draft.entry !== "auto" || draft.symbols !== null || draft.months !== null || draft.autoTrack || draft.prices ||
    options.discover !== DEFAULT_OPTIONS.discover || options.autoFetch !== DEFAULT_OPTIONS.autoFetch ||
    options.depthTier !== DEFAULT_OPTIONS.depthTier || options.selectedSourceIds !== null ||
    Object.values(options.budget).some(value => value !== ""));
}
