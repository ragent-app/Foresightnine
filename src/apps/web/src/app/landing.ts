import { apiRequest } from "../api/http";
import type { ChangeInboxListResponse, FilingWatchSubscription } from "../api/radar";
import { listTopics } from "../api/research";

export type LandingStrategy = "research" | "updates" | "contextual";
export type LandingSection = "research" | "updates";
const RETURN_KEY = "foresightnine.web.return.v1";
const sectionKey = (accountId: string) => `foresightnine.web.last-section.v1:${encodeURIComponent(accountId)}`;

export function landingStrategy(search: string): LandingStrategy {
  const value = new URLSearchParams(search).get("landing");
  return value === null || value === "contextual" ? "contextual" : value === "updates" ? "updates" : "research";
}
export function rememberSection(accountId: string, section: LandingSection): void {
  try { localStorage.setItem(sectionKey(accountId), section); } catch { /* optional preference */ }
}
export function lastSection(accountId: string): LandingSection {
  try { return localStorage.getItem(sectionKey(accountId)) === "updates" ? "updates" : "research"; } catch { return "research"; }
}
export function saveReturnPath(path: string): void {
  if (!safeReturnPath(path)) return;
  try { sessionStorage.setItem(RETURN_KEY, path); } catch { /* optional */ }
}
export function peekReturnPath(): string {
  try {
    const value = sessionStorage.getItem(RETURN_KEY);
    return safeReturnPath(value) ? value! : "/research";
  } catch { return "/research"; }
}
export function clearReturnPath(): void {
  try { sessionStorage.removeItem(RETURN_KEY); } catch { /* optional */ }
}
export function takeReturnPath(): string {
  try {
    const value = sessionStorage.getItem(RETURN_KEY);
    sessionStorage.removeItem(RETURN_KEY);
    return safeReturnPath(value) ? value! : "/research";
  } catch { return "/research"; }
}
function safeReturnPath(value: string | null): boolean {
  return Boolean(value && value.startsWith("/") && !value.startsWith("//") && !value.startsWith("/login") && !value.startsWith("/oauth/") && !value.includes("\\"));
}

/** Resolve once on entry. Unknown data is never interpreted as an important update. */
export async function contextualSection(accountId: string, onIncomplete?: () => void): Promise<LandingSection> {
  const fallback = lastSection(accountId);
  try {
    const [topics, subscriptions, inbox] = await Promise.all([
      listTopics(),
      apiRequest<FilingWatchSubscription[]>("/v2/research/radar/subscriptions"),
      apiRequest<ChangeInboxListResponse>("/v2/research/inbox"),
    ]);
    if (!topics.length && !subscriptions.some((subscription) => subscription.enabled)) return "research";
    if (inbox.items.some((item) => item.review_state === "unread" && item.snapshot_id && item.impact_level !== "medium" && item.impact_level !== "low" && item.scorecard_diff?.ranking_changed === true)) return "updates";
    // Reading a card does not resolve its separately tracked proposals.
    if ((inbox.pending_decision_count ?? 0) > 0 || inbox.items.some((item) => (item.pending_proposal_count ?? 0) > 0)) return "updates";
    if (inbox.items.some((item) => item.snapshot_id && item.pending_proposal_count == null)) onIncomplete?.();
    return fallback;
  } catch { onIncomplete?.(); return fallback; }
}
