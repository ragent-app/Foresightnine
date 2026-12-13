import { NavigationRow } from "../ui/WorkspaceNav";
import { useLayoutEffect, useRef } from "react";
import { ChevronLeft, Database, Monitor, SlidersHorizontal, UserRound } from "lucide-react";
import { Link, useSearchParams } from "react-router-dom";
import { useMedia } from "../ui/media";
import { Appearance } from "../ui/Appearance";
import { NetworkBanner, Toolbar } from "../ui/Toolbar";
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
  const split = useMedia("(min-width: 1060px)");
  const section = sections.find(item => item.value === params.get("tab")) ?? (split ? sections[0] : undefined);
  const listPosition = useRef(0);
  const scroll = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const node = scroll.current;
    if (!node || section) return;
    node.scrollTop = listPosition.current;
    return () => { listPosition.current = node.scrollTop; };
  }, [section]);
  return <>
    <Toolbar scrolled={false} />
    <NetworkBanner />
    <div ref={scroll} className="scroll" key={section?.value ?? "index"} data-page="SettingsPage">
      <div className={split ? "settings-split" : undefined}>
        {split || !section ? <nav className="prefs tools-index" aria-label="设置目录">
          <h1>设置</h1>
          <div className="tool-list">
            {sections.map(({ value, label, icon }) =>
              <NavigationRow key={value} to={"?tab=" + value} title={label} icon={icon} current={section?.value === value} />)}
          </div>
        </nav> : null}
        {section ? <div className="prefs">
          {split ? <h2>{section.label}</h2> : <>
            <Link className="back-link" to="/settings"><ChevronLeft size={20} />设置</Link>
            <h1>{section.label}</h1>
          </>}
          <section.component />
        </div> : null}
      </div>
    </div>
  </>;
}
