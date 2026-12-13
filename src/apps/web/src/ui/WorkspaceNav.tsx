
import { Bell, ChartColumnIncreasing, ChevronRight, Ellipsis, Layers, Search, Settings } from "lucide-react";
import { Link, useLocation } from "react-router-dom";
import { useRadarHealth } from "../api/radar";

const destinations = [
  { to: "/research", title: "研究", icon: Search },
  { to: "/inbox", title: "更新", icon: Bell },
  { to: "/more", title: "更多", icon: Ellipsis },
];
const tools = [
  { to: "/compare", title: "同业横评", icon: ChartColumnIncreasing },
  { to: "/portfolio", title: "我的资产", icon: Layers },
  { to: "/settings", title: "设置", icon: Settings },
];

const desktopDestinations = [destinations[1]!, ...tools.filter(item => item.to !== "/settings")];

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

  const current = mobile && tools.some(tool => tool.to === pathname) ? "/more" : pathname;
  return <nav className={mobile ? "bottom-nav material" : "workspace-nav"} aria-label={mobile ? "底部导航" : "工作区"}>
    {(mobile ? destinations : desktopDestinations).map(({ to, title, icon: Glyph }) => {
      const link = <Link key={to} to={to} aria-current={current === to ? "page" : undefined}>
        <span className="nav-glyph"><Glyph size={21} strokeWidth={1.75} aria-hidden="true" /></span>
        <span className="destination-label">{title}</span>
        {to === "/inbox" && (health.isError || (current !== to && count)) ?
          <span className="side-inbox-badge" data-alert={health.isError || pending > 0 || undefined} aria-label={health.isError ? "监控状态未知" : count + (pending ? " 项待决定" : " 条未读")}>{health.isError ? "!" : count}</span> : null}
      </Link>;
      return link;
    })}
  </nav>;
}
