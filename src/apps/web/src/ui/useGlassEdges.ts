import { useLayoutEffect, useRef } from "react";

/** Extend the scrollport under floating controls, preserving the first and last
 * readable positions even when the composer grows or a notice appears. */
export function useGlassEdges() {
  const workspace = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const app = workspace.current;
    const main = app?.querySelector("main");
    if (!app || !main || typeof ResizeObserver === "undefined") return;
    let scroll: HTMLElement | null = null;
    let bar: HTMLElement | null = null;
    let dock: HTMLElement | null = null;
    let nav: HTMLElement | null = null;
    const depth = () => {
      const top = scroll?.scrollTop ?? 0;
      const remaining = scroll ? scroll.scrollHeight - scroll.clientHeight - top : 0;
      app.toggleAttribute("data-under-top", top > 2);
      app.toggleAttribute("data-title-pinned", top > 48);
      app.toggleAttribute("data-under-bottom", remaining > 2);
    };
    const measure = () => {
      // Insets can change the margin without resizing the nav border box.
      const tab = nav?.offsetHeight;
      app.style.setProperty("--under-tab", tab ? `calc(${tab}px + var(--tab-gap, 0px))` : "0px");
      app.style.setProperty("--under-bar", (bar?.offsetHeight ?? 0) + "px");
      app.style.setProperty("--under-dock", (dock?.offsetHeight ?? 0) + "px");
      depth();
    };
    const sizes = new ResizeObserver(measure);
    const bind = () => {
      sizes.disconnect();
      scroll?.removeEventListener("scroll", depth);
      scroll = main.querySelector(":scope > .scroll:not([data-page=HomePage])");
      bar = scroll && !main.querySelector(":scope > .net-banner") ? main.querySelector(":scope > .toolbar") : null;
      dock = scroll && main.querySelector(":scope > .dock");
      nav = scroll && app.querySelector(":scope > .bottom-nav");
      for (const node of [bar, dock, nav, scroll, scroll?.firstElementChild]) {
        if (node) sizes.observe(node);
      }
      scroll?.addEventListener("scroll", depth, {passive:true});
      measure();
    };
    const changes = new MutationObserver(bind);
    changes.observe(main, {childList:true});
    changes.observe(app, {childList:true});
    bind();
    return () => {
      changes.disconnect();
      sizes.disconnect();
      scroll?.removeEventListener("scroll", depth);
    };
  }, []);
  return workspace;
}
