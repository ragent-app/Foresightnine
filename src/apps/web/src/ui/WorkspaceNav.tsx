
import { Bell, ChartColumnIncreasing, ChevronRight, Layers, Search, Settings } from "lucide-react";
import { Link, useLocation } from "react-router-dom";
import { useTabLens } from "./useTabLens";
import { useRadarHealth } from "../api/radar";

// Solid silhouettes for compact tabs. Sidebars and settings rows keep line icons.
const tabIcons = {
  research: <path fillRule="evenodd" d="M10 1.5a8.5 8.5 0 1 0 4.61 15.64l5.01 5.01a1.8 1.8 0 0 0 2.55-2.55l-5.01-5.01A8.5 8.5 0 0 0 10 1.5Zm-.2 3a1 1 0 0 1 .08 2A3.5 3.5 0 0 0 6.5 9.88a1 1 0 0 1-2-.08 5.5 5.5 0 0 1 5.3-5.3Z" />,
  inbox: <path d="M10.35 3.1a1.65 1.65 0 0 1 3.3 0 7 7 0 0 1 5.4 6.8c.07 3.04.45 4.3 1.85 6.24.87 1.2.17 2.66-1.38 2.66H4.48c-1.55 0-2.25-1.46-1.38-2.66C4.5 14.2 4.88 12.94 4.95 9.9a7 7 0 0 1 5.4-6.8ZM9.1 20.25h5.8a3 3 0 0 1-5.8 0Z" />,
  compare: <>
    <rect x="2" y="12" width="5.4" height="9.5" rx="1.6" />
    <rect x="9.3" y="7" width="5.4" height="14.5" rx="1.6" />
    <rect x="16.6" y="2" width="5.4" height="19.5" rx="1.6" />
  </>,
  assets: <path d="M10.85 1.8a2.6 2.6 0 0 1 2.3 0l8.6 4.25a1.27 1.27 0 0 1 0 2.3l-8.6 4.25a2.6 2.6 0 0 1-2.3 0l-8.6-4.25a1.27 1.27 0 0 1 0-2.3Zm-8.6 9.1 7.88 3.9a4.2 4.2 0 0 0 3.74 0l7.88-3.9a1.27 1.27 0 0 1 0 2.3l-8.6 4.25a2.6 2.6 0 0 1-2.3 0l-8.6-4.25a1.27 1.27 0 0 1 0-2.3Zm0 4.85 7.88 3.9a4.2 4.2 0 0 0 3.74 0l7.88-3.9a1.27 1.27 0 0 1 0 2.3l-8.6 4.25a2.6 2.6 0 0 1-2.3 0l-8.6-4.25a1.27 1.27 0 0 1 0-2.3Z" />,
};

const research = { tabIcon: tabIcons.research, to: "/research", title: "研究", icon: Search };
const inbox = { tabIcon: tabIcons.inbox, to: "/inbox", title: "更新", icon: Bell };
const compare = { tabIcon: tabIcons.compare, to: "/compare", title: "同业横评", icon: ChartColumnIncreasing };
const assets = { tabIcon: tabIcons.assets, to: "/portfolio", title: "我的资产", icon: Layers };
const settings = { to: "/settings", title: "设置", icon: Settings };
const tools = [compare, assets, settings];
const destinations = [research, inbox, { ...compare, title: "对比" }, { ...assets, title: "资产" }];
const desktopDestinations = [inbox, compare, assets];

// Icons have two optical layers, both independent of the active route.
// Links below remain the only hit targets and accessible labels.
function TabSymbols() {
  return <span className="tab-symbols" aria-hidden="true">
    {destinations.map(({to, tabIcon}) => <span key={to}>
      <svg viewBox="0 0 24 24" fill="currentColor">{tabIcon}</svg>
    </span>)}
  </span>;
}

function TabGlass() {
  return <>
    <svg className="tab-filters" aria-hidden="true" width="0" height="0">
      <defs>
        {/* Icons sit closer to the glass than the backdrop. */}
        {[{ id: "tab-refraction", scale: 8 }, { id: "tab-ink-refraction", scale: 4 }].map(({ id, scale }) =>
          <filter key={id} id={id} x="0" y="0" width="100%" height="100%" colorInterpolationFilters="sRGB">
            <feImage x="0" y="0" preserveAspectRatio="none" result="rim" />
            <feDisplacementMap in="SourceGraphic" in2="rim" scale={scale} xChannelSelector="R" yChannelSelector="G" />
          </filter>
        )}
      </defs>
    </svg>
    <TabSymbols />
    <span className="tab-lens" aria-hidden="true">
      <span className="tab-refraction"><TabSymbols /></span>
    </span>
  </>;
}

export function NavigationRow({ to, title, icon: Glyph, current }: {
  to: string; title: string; icon: typeof Bell; current?: boolean;
}) {
  return (
    <Link className="tool-row" aria-current={current ? "page" : undefined} to={to}>
      <span className="row-icon"><Glyph size={21} aria-hidden="true" /></span>
      <span className="grow">{title}</span>
      <ChevronRight size={17} aria-hidden="true" />
    </Link>
  );
}

export function MorePage() {
  return <div className="prefs tools-index">
    <h1>更多</h1>
    <nav className="tool-list" aria-label="更多工具">
      {tools.map(tool => <NavigationRow key={tool.to} {...tool} />)}
    </nav>
  </div>;
}

export function WorkspaceNav({ mobile = false }: { mobile?: boolean }) {
  const health = useRadarHealth();
  const pending = health.data?.pending_decision_count ?? 0;
  const count = pending || health.data?.unread_inbox_count;
  const { pathname } = useLocation();

  const current = pathname;
  const lens = useTabLens(mobile ? destinations.findIndex(item => item.to === current) : -1);
  return <nav ref={mobile ? lens : undefined} className={mobile ? "bottom-nav material" : "workspace-nav"} aria-label={mobile ? "底部导航" : "工作区"}>
    {mobile && <TabGlass />}
    {(mobile ? destinations : desktopDestinations).map(({ to, title, icon: Glyph }) => {
      return <Link draggable={mobile ? false : undefined} key={to} to={to} aria-current={current === to ? "page" : undefined}>
        <span className="nav-glyph" aria-hidden="true">
          {!mobile && <Glyph size={21} strokeWidth={1.75} />}
        </span>
        <span className="destination-label">{title}</span>
        {to === "/inbox" && (health.isError || (current !== to && count)) ?
          <span className="side-inbox-badge" data-alert={health.isError || pending > 0 || undefined} aria-label={health.isError ? "监控状态未知" : count + (pending ? " 项待决定" : " 条未读")}>{health.isError ? "!" : count}</span> : null}
      </Link>;
    })}
  </nav>;
}
