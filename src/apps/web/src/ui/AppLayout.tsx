import { createContext, useCallback, useRef, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { useLocation } from "react-router-dom";
import { useSession } from "../auth/session";
import { rememberSection } from "../app/landing";
import { MEDIA, useMedia } from "./media";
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
  /** Pages report an open level-2 panel so the inspector can push content at ≥1280. */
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
  return <Workspace key={session?.account.account_id}>{children}</Workspace>;
}

function Workspace({ children }: { children: ReactNode }) {
  const inbox = useRef(emptyInbox());
  const wide = useMedia(MEDIA.wide);
  const inspector = useMedia(MEDIA.inspector);
  const [collapsed, setCollapsed] = useState(readCollapsed);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [panelOpen, setPanelOpen] = useState(false);
  const location = useLocation();
  const session = useSession();

  const closeDrawer = useCallback(() => setDrawerOpen(false), []);
  useEffect(closeDrawer, [location.key, wide, closeDrawer]);

  const toggleSide = useCallback(() => {
    if (!wide) {
      setDrawerOpen((open) => !open);
      return;
    }
    setCollapsed((value) => {
      const next = !value;
      try {
        localStorage.setItem(SIDE_KEY, next ? "collapsed" : "open");
      } catch {
        // Preference is then kept for this page load only.
      }
      return next;
    });
  }, [wide]);

  const value = useMemo(() => ({ collapsed: wide ? collapsed : true, toggleSide, setPanelOpen }), [wide, collapsed, toggleSide]);
  const classes = ["app"];
  if (wide && collapsed) classes.push("side-collapsed");
  if (panelOpen && inspector) classes.push("with-panel");

  return (
    <InboxMemory.Provider value={inbox}>
    <LayoutContext.Provider value={value}>
      <div className={classes.join(" ")} data-layout="app" onClickCapture={(event) => {
        if (!session || event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
        const link = (event.target as Element).closest("a");
        if (!link || link.target || link.origin !== window.location.origin) return;
        if (link.pathname === "/research") rememberSection(session.account.account_id, "research");
        if (link.pathname === "/inbox") rememberSection(session.account.account_id, "updates");
      }}>
        {!wide && drawerOpen ? <div className="side-scrim" onClick={closeDrawer} aria-hidden="true" /> : null}
        <Sidebar drawer={!wide} open={wide ? !collapsed : drawerOpen} onClose={closeDrawer} onToggle={toggleSide} />
        <main className="main">{location.state?.landingNotice ? <div className="banner warn" role="status">更新状态暂不完整，已按上次使用的栏目进入。你可以继续研究或查看更新。</div> : null}{children}</main>
        {!wide && !location.pathname.startsWith("/research/") ? <WorkspaceNav mobile /> : null}
        <Toasts />
      </div>
    </LayoutContext.Provider>
    </InboxMemory.Provider>
  );
}
