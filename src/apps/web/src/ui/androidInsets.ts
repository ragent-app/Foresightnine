import { keyboardInset } from "./media";

/** Some Android standalone windows extend under the three-button bar but
 * report zero safe area. Restrict the fallback to near-full-height windows:
 * a regular browser with toolbars or a resized keyboard already excludes it. */
export function watchAndroidInsets() {
  if (!/Android/i.test(navigator.userAgent)) return;
  const root = document.documentElement;
  const viewport = window.visualViewport;
  const sync = () => {
    if (viewport && viewport.scale !== 1) return;
    const height = window.innerHeight;
    const gap = viewport ? Math.max(0, height - viewport.height - viewport.offsetTop) : 0;
    const reported = parseFloat(getComputedStyle(root).getPropertyValue("--reported-bottom"));
    const nearFullHeight = screen.height >= height && screen.height - height <= 40;
    const fallback = !reported && nearFullHeight && !document.fullscreenElement ? 48 : 0;
    // A large visual gap belongs to the keyboard, handled by AppLayout.
    const inset = gap < keyboardInset ? Math.max(fallback, Math.ceil(gap)) : 0;
    if (inset) root.style.setProperty("--android-bottom", inset + "px");
    else root.style.removeProperty("--android-bottom");
  };
  sync();
  window.addEventListener("resize", sync);
  viewport?.addEventListener("resize", sync);
  document.addEventListener("fullscreenchange", sync);
}
