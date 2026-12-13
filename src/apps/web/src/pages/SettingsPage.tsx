import { NavigationRow } from "../ui/WorkspaceNav";
import { useLayoutEffect, useRef } from "react";
import { ChevronLeft, Database, Monitor, SlidersHorizontal, UserRound } from "lucide-react";
import { Link, useSearchParams } from "react-router-dom";
import { useLayout } from "../ui/AppLayout";
import { MEDIA, useMedia } from "../ui/media";
import { Appearance } from "../ui/Appearance";
import { NetworkBanner } from "../ui/Toolbar";
import { AccountSection } from "./settings/AccountSection";
import { DataSection } from "./settings/DataSection";
import { ModelSection } from "./settings/ModelSection";

const sections = [
  { value: "account", label: "账户与使用量", icon: UserRound, component: AccountSection },
  { value: "appearance", label: "外观与显示", icon: Monitor, component: Appearance },
  { value: "model", label: "研究模型", icon: SlidersHorizontal, component: ModelSection },
  { value: "data", label: "数据来源", icon: Database, component: DataSection },
];

export function SettingsPage() {
  const [params] = useSearchParams();
  const split = useMedia(MEDIA.wide);
  const { settingsReturn = "/research" } = useLayout();
  const section = sections.find(item => item.value === params.get("tab")) ?? (split ? sections[0] : undefined);
  const listPosition = useRef(0);
  const scroll = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const node = scroll.current;
    if (!node || section) return;
    node.scrollTop = listPosition.current;
    return () => { listPosition.current = node.scrollTop; };
  }, [section]);
  const entries = (items: typeof sections) => <div className="tool-list">
    {items.map(({ value, label, icon }) =>
      <NavigationRow key={value} to={"?tab=" + value} title={label} icon={icon} current={section?.value === value} />)}
  </div>;
  return <>
    {!split ? <header className="toolbar settings-stack">
      <Link className="bar-cluster material" to={section ? "/settings" : settingsReturn} replace aria-label={section ? "返回设置" : "返回工作区"}><ChevronLeft size={24} /></Link>
      <div className="tb-title" aria-hidden="true">{section?.label ?? "设置"}</div>
    </header> : null}
    <NetworkBanner />
    <div ref={scroll} className="scroll" key={section?.value ?? "index"} data-page="SettingsPage">
      <div className={split ? "settings-split" : "settings-stack-content"}>
        {split || !section ? <nav className="prefs tools-index" aria-label="设置目录">
          {split && <Link className="workspace-return" to={settingsReturn}><ChevronLeft size={18} />返回工作区</Link>}
          <h1>设置</h1>
          <section>{entries(sections.slice(0,2))}</section>
          <section><h2 className="settings-group-title">研究偏好</h2>{entries(sections.slice(2))}</section>
        </nav> : null}
        {section ? <div className="prefs settings-content">
          {split ? <h2>{section.label}</h2> : <h1>{section.label}</h1>}
          <section.component />
        </div> : null}
      </div>
    </div>
  </>;
}
