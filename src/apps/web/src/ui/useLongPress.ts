import { useCallback, useEffect, useRef, type MouseEvent, type PointerEvent } from "react";

const MOVE_TOLERANCE = 10;

/** Only arm the gesture on the link itself. Events from a portalled menu must
 * never start another hold or be swallowed as the link's compatibility click. */
export function useLongPress(onLongPress: () => void, delay = 450) {
  const press = useRef<{ x: number; y: number; timer: number; listeners: AbortController } | null>(null);
  const fired = useRef(false);
  const clear = useCallback(() => {
    if (!press.current) return;
    window.clearTimeout(press.current.timer);
    press.current.listeners.abort();
    press.current = null;
  }, []);

  useEffect(() => clear, [clear]);

  return {
    onPointerDown: (event: PointerEvent) => {
      clear();
      fired.current = false;
      if (event.pointerType === "mouse" || !event.isPrimary || event.button !== 0) return;
      const listeners = new AbortController();
      const options = { capture: true, passive: true, signal: listeners.signal };
      // Observe only during the hold, even if another finger lands on a different row.
      window.addEventListener("pointerdown", clear, options);
      window.addEventListener("scroll", clear, options);
      window.addEventListener("blur", clear, options);
      const timer = window.setTimeout(() => {
        clear();
        fired.current = true;
        onLongPress();
        navigator.vibrate?.(10);
      }, delay);
      press.current = { x: event.clientX, y: event.clientY, timer, listeners };
    },
    onPointerMove: (event: PointerEvent) => {
      const start = press.current;
      if (start && Math.hypot(event.clientX - start.x, event.clientY - start.y) > MOVE_TOLERANCE) clear();
    },
    onPointerUp: clear,
    onPointerCancel: clear,
    onPointerLeave: clear,
    onClickCapture: (event: MouseEvent) => {
      if (!fired.current || event.detail === 0) return;
      fired.current = false;
      event.preventDefault();
      event.stopPropagation();
    },
  };
}
