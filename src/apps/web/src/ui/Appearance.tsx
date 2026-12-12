import { useState } from "react";
import { Segmented } from "./controls";

const KEY = "foresightnine.web.appearance.v1";
type Theme = "system" | "light" | "dark";
type Density = "regular" | "compact";
type Preference = { theme: Theme; density: Density };

function read(): Preference {
  let saved;
  try { saved = JSON.parse(localStorage.getItem(KEY) ?? "null"); } catch { /* Storage is optional. */ }
  return {
    theme: saved?.theme === "light" || saved?.theme === "dark" ? saved.theme : "system",
    density: saved?.density === "compact" ? "compact" : "regular",
  };
}

function apply({ theme, density }: Preference) {
  const root = document.documentElement;
  if (theme === "system") delete root.dataset.theme;
  else root.dataset.theme = theme;
  root.dataset.density = density;
}

export function initializeAppearance() {
  apply(read());
}

export function Appearance() {
  const [choice, setChoice] = useState(read);
  const save = (patch: Partial<Preference>) => {
    const next = { ...choice, ...patch };
    setChoice(next);
    apply(next);
    try { localStorage.setItem(KEY, JSON.stringify(next)); } catch { /* Keep the in-memory change. */ }
  };
  return <section aria-label="外观" className="appearance">
    <div><strong>外观</strong>
      <Segmented<Theme> inline label="外观主题" options={[
        { value: "system", label: "跟随系统" }, { value: "light", label: "浅色" }, { value: "dark", label: "深色" },
      ]} value={choice.theme} onChange={theme => save({ theme })} />
    </div>
    <div><span>列表与表格密度</span>
      <Segmented<Density> inline label="列表与表格密度" options={[
        { value: "regular", label: "舒适" }, { value: "compact", label: "紧凑" },
      ]} value={choice.density} onChange={density => save({ density })} />
    </div>
  </section>;
}
