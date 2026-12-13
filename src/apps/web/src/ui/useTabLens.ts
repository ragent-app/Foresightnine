import { lensCutout, refractionMap } from "./tabOptics";
import { useLayoutEffect, useRef } from "react";

/** The route owns selection. Pressing and dragging only preview a destination.
 * Animate in tab widths so resizing never invalidates a pending spring. */
export function useTabLens(index: number) {
  const bar = useRef<HTMLElement>(null);
  const active = useRef(index);
  const retarget = useRef<() => void>();
  useLayoutEffect(() => {
    active.current = index;
    retarget.current?.();
  }, [index]);

  useLayoutEffect(() => {
    const nav = bar.current;
    if (!nav || typeof window.matchMedia !== "function") return;
    const tabs = Array.from(nav.querySelectorAll("a"));
    const reduced = matchMedia("(prefers-reduced-motion: reduce)");
    let x = active.current, velocity = 0, goal = x;
    let lift = 0, liftVelocity = 0, frame = 0, last = 0;
    let press: { id: number; x: number; dragging: boolean } | null = null;
    const clamp = (value: number) => Math.max(0, Math.min(tabs.length - 1, value));
    let pitch = 0, height = 0;
    const paint = () => {
      // Limit the stretch on a fast jump across several destinations.
      const stretch = Math.min(.105, Math.abs(velocity) * .006);
      const sx = 1 + lift * .09 + stretch;
      const sy = 1 + lift * .13 - stretch * .6;
      nav.style.setProperty("--tab-position", String(x));
      nav.style.setProperty("--lens-width", String(sx));
      nav.style.setProperty("--lens-height", String(sy));
      nav.style.setProperty("--glass-cut", lensCutout(pitch, height, x, sx, sy));
      // Counter the translation and stretch so the glyphs stay registered
      // with the stationary tabs. Enlarge each icon about its own centre.
      nav.style.setProperty("--lens-optics", `scale(${1 / sx},${1 / sy})`);
      nav.style.setProperty("--glyph-zoom", String(1 + lift * .09));
    };
    const tick = (now: number) => {
      frame = 0;
      const raised = press && !reduced.matches ? 1 : 0;
      // Substeps keep the spring stable at both 60 and 120 Hz. Retargeting
      // preserves velocity, including on a second tap before settling.
      let elapsed = Math.min(.04, (now - last) / 1000);
      last = now;
      while (elapsed > 0) {
        const dt = Math.min(elapsed, 1 / 240);
        velocity += (625 * (goal - x) - 40 * velocity) * dt;
        liftVelocity += (900 * (raised - lift) - 40 * liftVelocity) * dt;
        x += velocity * dt;
        lift += liftVelocity * dt;
        elapsed -= dt;
      }
      if (reduced.matches || (Math.abs(goal - x) + Math.abs(raised - lift) < .001 &&
        Math.abs(velocity) + Math.abs(liftVelocity) < .02)) {
        x = goal;
        lift = raised;
        velocity = liftVelocity = 0;
      } else frame = requestAnimationFrame(tick);
      paint();
    };
    function move(to: number) {
      goal = clamp(to);
      if (reduced.matches) {
        cancelAnimationFrame(frame);
        tick(performance.now());
      } else if (!frame) {
        last = performance.now();
        frame = requestAnimationFrame(tick);
      }
    }
    const reset = () => {
      press = null;
      nav.removeAttribute("data-pressed");
      move(active.current);
    };
    const position = (event: PointerEvent) => {
      const first = tabs[0]!.getBoundingClientRect();
      return (event.clientX - first.left) / first.width - .5;
    };
    const down = (event: PointerEvent) => {
      if (!event.isPrimary || event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      const link = (event.target as Element).closest("a");
      if (!link) return;
      press = {id:event.pointerId, x:event.clientX, dragging:false};
      nav.setAttribute("data-pressed", "");
      move(tabs.indexOf(link));
    };
    const drag = (event: PointerEvent) => {
      if (!press || press.id !== event.pointerId) return;
      if (!press.dragging) {
        if (Math.abs(event.clientX - press.x) < 6) return;
        press.dragging = true;
        nav.setPointerCapture(event.pointerId);
      }
      move(position(event));
    };
    const release = (event: PointerEvent) => {
      if (!press || press.id !== event.pointerId) return;
      const { dragging } = press;
      const rect = nav.getBoundingClientRect();
      reset();
      if (dragging && event.type === "pointerup" && event.clientY >= rect.top && event.clientY <= rect.bottom &&
        event.clientX >= rect.left && event.clientX <= rect.right) {
        // Capture retargets the native click to the bar. Activate the real
        // link so draft guards and router history still run exactly once.
        tabs[clamp(Math.round(position(event)))]?.click();
      }
    };
    const measure = () => {
      const first = tabs[0]!.getBoundingClientRect();
      if (!first.width || (pitch === first.width && height === first.height)) return;
      pitch = first.width;
      height = first.height;
      paint();
      nav.style.setProperty("--tab-pitch", pitch + "px");
      const image = refractionMap(pitch + 8, height);
      if (image) {
        // Percentages can resolve against the transformed strip's overflow
        // rather than the lens in Chromium. Use local, unscaled CSS pixels.
        nav.querySelectorAll("feImage").forEach(map => {
          map.setAttribute("width", String(pitch + 8));
          map.setAttribute("height", String(height));
          map.setAttribute("href", image);
        });
        nav.setAttribute("data-optics", "");
      }
    };
    retarget.current = reset;
    measure();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(measure);
    observer?.observe(tabs[0]!);
    nav.addEventListener("pointerdown", down);
    nav.addEventListener("pointermove", drag);
    window.addEventListener("pointerup", release);
    window.addEventListener("pointercancel", release);
    window.addEventListener("blur", reset);
    reduced.addEventListener("change", reset);
    return () => {
      observer?.disconnect();
      retarget.current = undefined;
      cancelAnimationFrame(frame);
      nav.removeEventListener("pointerdown", down);
      nav.removeEventListener("pointermove", drag);
      window.removeEventListener("pointerup", release);
      window.removeEventListener("pointercancel", release);
      window.removeEventListener("blur", reset);
      reduced.removeEventListener("change", reset);
    };
  }, []);
  return bar;
}
