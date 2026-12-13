import { useEffect, useState } from "react";
import { hasResearchDraft, readDraft } from "../pages/research/homeDraft";
import { Navigate, useLocation } from "react-router-dom";
import { completeOAuthCallback } from "../auth/oauth";
import { useSession } from "../auth/session";
import { contextualSection, landingStrategy, lastSection, saveReturnPath, takeReturnPath, type LandingSection } from "./landing";

type CallbackOutcome = Awaited<ReturnType<typeof completeOAuthCallback>>;
let callbackPromise: Promise<CallbackOutcome> | null = null;
function runCallbackOnce(): Promise<CallbackOutcome> {
  callbackPromise ??= completeOAuthCallback();
  return callbackPromise;
}

function Landing({ accountId, search }: { accountId: string; search: string }) {
  const strategy = landingStrategy(search) === "contextual" && hasResearchDraft(readDraft()) ? "research" : landingStrategy(search);
  const [section, setSection] = useState<LandingSection | null>(strategy === "contextual" ? null : strategy);
  const [incomplete, setIncomplete] = useState(false);
  useEffect(() => {
    if (strategy !== "contextual") return;
    let active = true;
    const timer = window.setTimeout(() => {
      if (!active) return;
      active = false;
      setIncomplete(true);
      setSection(lastSection(accountId));
    }, 3000);
    void contextualSection(accountId, () => {
      if (active) setIncomplete(true);
    }).then((result) => {
      if (!active) return;
      active = false;
      window.clearTimeout(timer);
      setSection(result);
    });
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [accountId, strategy]);
  if (section === null) return <p role="status">正在读取研究和更新状态…</p>;
  return <Navigate to={section === "updates" ? "/inbox" : "/research"} state={incomplete ? { landingNotice: true } : null} replace />;
}

export function RootRedirect() {
  const session = useSession();
  const location = useLocation();
  const [outcome, setOutcome] = useState<CallbackOutcome | null>(null);
  const [returnPath, setReturnPath] = useState("/research");
  useEffect(() => {
    let active = true;
    void runCallbackOnce().then((result) => {
      if (!active) return;
      if (result === "signed_in") {
        setReturnPath(takeReturnPath());
        callbackPromise = Promise.resolve("none");
      }
      setOutcome(result);
    });
    return () => { active = false; };
  }, []);
  if (outcome === null) return null;
  if (outcome === "signed_in") {
    const destination = new URL(returnPath, window.location.origin);
    if (destination.pathname === "/") {
      return session ? <Landing accountId={session.account.account_id} search={destination.search} /> : null;
    }
    return <Navigate to={returnPath} replace />;
  }
  if (outcome === "failed") return <Navigate to="/login?oauth=failed" replace />;
  if (session) return <Landing accountId={session.account.account_id} search={location.search} />;
  if (location.pathname === "/") saveReturnPath(`${location.pathname}${location.search}${location.hash}`);
  return <Navigate to="/login" replace />;
}
