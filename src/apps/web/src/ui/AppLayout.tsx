import { createContext, useCallback, useRef, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { PanelSession } from "./Panel";
import { ConfirmDialog } from "./ConfirmDialog";
import { hasResearchDraft, readDraft } from "../pages/research/homeDraft";
import { useLocation, useNavigate } from "react-router-dom";
import { useSession } from "../auth/session";
import { rememberSection } from "../app/landing";
import { InspectorContext, keyboardInset, MEDIA, useMedia } from "./media";
import { WorkspaceNav } from "./WorkspaceNav";
import { Sidebar } from "./Sidebar";
import { Toasts } from "./toast";

const SIDE_KEY = "foresightnine.web.sidebar.v1";

const emptyInbox = () => ({ state: "all", impact: "all", symbol: "", top: 0, expanded: new Set<string>() });
const InboxMemory = createContext<React.MutableRefObject<ReturnType<typeof emptyInbox>> | null>(null);
export function useInboxMemory() {
  const local = useRef(emptyInbox());
  return useContext(InboxMemory) ?? local;
}

interface LayoutState {
  /** Sidebar collapsed on wide screens. */
  collapsed: boolean;
  toggleSide: () => void;
  homeAction?: React.MutableRefObject<(() => void) | null>;
  requestNew?: () => void;
  startFresh?: boolean;
  setPanelOpen: (open: boolean) => void;
}

const LayoutContext = createContext<LayoutState>({ collapsed: false, toggleSide: () => undefined, setPanelOpen: () => undefined });

export function useLayout(): LayoutState {
  return useContext(LayoutContext);
}

function readCollapsed(): boolean {
  try {
    return localStorage.getItem(SIDE_KEY) === "collapsed";
  } catch {
    return false;
  }
}

export function AppLayout({ children }: { children: ReactNode }) {
  const session = useSession();
  return <Workspace key={session?.account.account_id}><PanelSession>{children}</PanelSession></Workspace>;
}

function Workspace({ children }: { children: ReactNode }) {
  useEffect(() => {
    // Some mobile browsers only resize the visual viewport for the keyboard.
    const viewport = window.visualViewport;
    if (!viewport) return;
    const root = document.documentElement;
    const reset = () => {
      root.style.removeProperty("--visible-height");
      root.style.removeProperty("--visible-top");
      delete root.dataset.keyboard;
    };
    const sync = () => {
      if ((!root.dataset.keyboard && !document.activeElement?.matches("input, textarea, [contenteditable=true]")) || viewport.scale !== 1 || window.innerHeight - viewport.height < keyboardInset) {
        reset();
        return;
      }
      root.style.setProperty("--visible-height", viewport.height + "px");
      root.style.setProperty("--visible-top", viewport.offsetTop + "px");
      root.dataset.keyboard = viewport.height < 420 ? "short" : "open";
    };
    sync();
    viewport.addEventListener("resize", sync);
    viewport.addEventListener("scroll", sync);
    return () => {
      viewport.removeEventListener("resize", sync);
      viewport.removeEventListener("scroll", sync);
      reset();
    };
  }, []);
  const inbox = useRef(emptyInbox());
  const wide = useMedia(MEDIA.wide);
  const useSideNav = useMedia(MEDIA.navigation);
  const inspector = useMedia(MEDIA.inspector);
  const fitsHistory = useMedia(MEDIA.fitsHistory);
  const [collapsed, setCollapsed] = useState(readCollapsed);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [panelOpen, setPanelOpen] = useState(false);
  const location = useLocation();
  const session = useSession();

  const spacious = useMedia(MEDIA.history);
  const [showHistory, setShowHistory] = useState<boolean | null>(null);
  const [editingCollapsed, setEditingCollapsed] = useState<boolean | null>(null);
  const home = location.pathname === "/research";
  // A temporary width change must not persist a sidebar preference or squeeze a draft.
  const narrowHome = wide && home && !spacious;
  const narrowReport = wide && !spacious && location.pathname.startsWith("/research/");
  useEffect(() => {
    if (!home) setEditingCollapsed(null);
    if (!narrowHome && !narrowReport) setShowHistory(null);
    if (!wide) setEditingCollapsed(value => value === null ? null : true);
  }, [home, wide, narrowHome, narrowReport]);
  const preferredCollapsed = narrowHome || narrowReport ? !showHistory : collapsed;
  const sideHidden = home ? editingCollapsed ?? preferredCollapsed : preferredCollapsed;
  const homeAction = useRef<(() => void) | null>(null);
  const [confirmNew, setConfirmNew] = useState(false);
  const navigate = useNavigate();
  const startNew = useCallback(() => {
    setConfirmNew(false);
    // Only the destination can clear a draft. A route blocker may cancel this navigation.
    navigate("/research", { state: { startFresh: true } });
  }, [navigate]);
  const requestNew = useCallback(() => {
    if (homeAction.current) homeAction.current();
    else if (hasResearchDraft(readDraft())) setConfirmNew(true);
    else startNew();
  }, [startNew]);

  const closeDrawer = useCallback(() => setDrawerOpen(false), []);
  useEffect(closeDrawer, [location.key, wide, closeDrawer]);

  const toggleSide = useCallback(() => {
    if (!wide) {
      setDrawerOpen((open) => !open);
      return;
    }
    setEditingCollapsed(null);
    if (narrowHome || narrowReport) {
      setShowHistory(sideHidden);
      return;
    }
    setShowHistory(null);
    setCollapsed(!sideHidden);
    try {
      localStorage.setItem(SIDE_KEY, sideHidden ? "open" : "collapsed");
    } catch {
      // Preference is then kept for this page load only.
    }
  }, [wide, narrowHome, narrowReport, sideHidden]);

  const startFresh = location.state?.startFresh === true;
  const value = useMemo(() => ({
    collapsed: !wide || sideHidden, toggleSide, setPanelOpen, homeAction, requestNew, startFresh,
  }), [wide, sideHidden, toggleSide, requestNew, startFresh]);
  const classes = ["app"];
  if (wide && sideHidden) classes.push("side-collapsed");
  const canDock = inspector && (sideHidden || fitsHistory);
  if (panelOpen && canDock) classes.push("with-panel");

  return (
    <InboxMemory.Provider value={inbox}>
    <LayoutContext.Provider value={value}>
    <InspectorContext.Provider value={canDock}>
      <div className={classes.join(" ")} data-layout="app"
        onFocusCapture={event => {
          if (home && event.target.matches(".composer-home textarea")) {
            setEditingCollapsed(!wide || sideHidden);
          }
        }}
        onBlurCapture={event => {
          if (event.target.matches(".composer-home textarea")) setEditingCollapsed(null);
        }}
        onClickCapture={(event) => {
        if (!session || event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
        const link = (event.target as Element).closest("a");
        if (!link || link.target || link.origin !== window.location.origin) return;
        if (link.pathname === "/research") rememberSection(session.account.account_id, "research");
        if (link.pathname === "/inbox") rememberSection(session.account.account_id, "updates");
      }}>
        {!wide && drawerOpen ? <div className="side-scrim" onClick={closeDrawer} aria-hidden="true" /> : null}
        <Sidebar navigation={useSideNav} drawer={!wide} open={wide ? !sideHidden : drawerOpen} onClose={closeDrawer} onToggle={toggleSide} />
        <main className="main">{location.state?.landingNotice ? <div className="banner warn" role="status">更新状态暂不完整，已按上次使用的栏目进入。你可以继续研究或查看更新。</div> : null}{children}</main>
        {!useSideNav && !location.pathname.startsWith("/research/") ? <WorkspaceNav mobile /> : null}
        {confirmNew ? <ConfirmDialog title="清空草稿？" description="问题、已选资料和本次研究设置都会清空。"
          onCancel={() => setConfirmNew(false)} actions={[{ key: "clear", label: "清空草稿", tone: "danger", onSelect: startNew }]} /> : null}
        <Toasts />
      </div>
    </InspectorContext.Provider>
    </LayoutContext.Provider>
    </InboxMemory.Provider>
  );
}
