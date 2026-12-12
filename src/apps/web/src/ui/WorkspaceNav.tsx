import { Bell, ChartColumnIncreasing, ChevronRight, Ellipsis, Layers, MessageCircle, Settings, SquarePen } from "lucide-react";
import { Link, useLocation } from "react-router-dom";
import { useRadarHealth } from "../api/radar";

const destinations = [
  { to: "/research", title: "新研究", short: "研究", icon: MessageCircle },
  { to: "/inbox", title: "更新", short: "更新", icon: Bell },
  { to: "/more", title: "更多", short: "更多", icon: Ellipsis },
];
const tools = [
  { to: "/compare", title: "同业横评", icon: ChartColumnIncreasing },
  { to: "/portfolio", title: "我的资产", icon: Layers },
  { to: "/settings", title: "设置", icon: Settings },
];

export function MorePage() {
  return <div className="prefs tools-index">
    <h1>更多</h1>
    {tools.map(({ to, title, icon: Glyph }) =>
      <Link className="tool-row" key={to} to={to}>
        <Glyph size={21} aria-hidden="true" /><span className="grow">{title}</span><ChevronRight size={18} aria-hidden="true" />
      </Link>)}
  </div>;
}

export function WorkspaceNav({ mobile = false }: { mobile?: boolean }) {
  const health = useRadarHealth();
  const count = health.data?.unread_inbox_count;
  const { pathname } = useLocation();
  const current = tools.some(tool => tool.to === pathname) ? "/more" : pathname;
  return <nav className={mobile ? "bottom-nav" : "workspace-nav"} aria-label={mobile ? "底部导航" : "工作区"}>
    {destinations.map(({ to, title, short, icon }) => {
      const Glyph = !mobile && to === "/research" ? SquarePen : icon;
      return <Link key={to} to={to} aria-current={current === to ? "page" : undefined}>
        <span className="nav-glyph"><Glyph size={21} strokeWidth={1.75} aria-hidden="true" /></span>
        {mobile ? short : title}
        {to === "/inbox" && (health.isError || (current !== to && count)) ?
          <span className="side-inbox-badge" aria-label={health.isError ? "监控状态未知" : count + " 条待复核"}>{health.isError ? "!" : count}</span> : null}
      </Link>;
    })}
  </nav>;
}
