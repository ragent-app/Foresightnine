import * as Dialog from "@radix-ui/react-dialog";
import { createContext, useContext, useLayoutEffect, useEffect, useId, useRef, useState, type ReactNode, type SyntheticEvent } from "react";
import { createPortal } from "react-dom";
import { Icon } from "./icons";
import { MEDIA, useMedia } from "./media";

/**
 * Level-2 panel, spec §3.2.
 * - Research evidence uses the reserved reading gutter, or an inline slot on a tablet.
 * - Other tools use the original push inspector from 952px.
 * - 900–951: floating glass dialog over content with a faint scrim.
 * - <900: bottom sheet; `detents` adds the 58% / 92% heights toggled by the grabber.
 *
 * Radix Dialog.Overlay is deliberately not used: it mounts react-remove-scroll, which injects a
 * <style> element that the deployed CSP (style-src 'self') blocks. The page never scrolls the
 * body, so the scrim below is enough.
 */
export interface PanelProps {
  title: string;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
  footerClassName?: string;
  tabs?: ReactNode;
  detents?: boolean;
  expanded?: boolean;
  bodyClassName?: string;
  reading?: "calculation" | "source";
  inlineId?: string;
  onEscape?: (() => void) | undefined;
  paired?: boolean;
}

function isEditable(target: EventTarget | null): boolean {
  return target instanceof HTMLElement && (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName));
}

// A reader replaces the calculation panel in one commit. Retain the original
// trigger and its reading position across that swap and breakpoint changes.
interface FocusSession {
  trigger: HTMLElement;
  scroll: Element | null;
  turn: HTMLElement | null;
  top: number;
  calculationScroll?: number;
}
const FocusContext = createContext<React.MutableRefObject<FocusSession | null> | null>(null);

export function PanelSession({ children }: { children: ReactNode }) {
  const origin = useRef<FocusSession | null>(null);
  return <FocusContext.Provider value={origin}>{children}</FocusContext.Provider>;
}

export function Panel(props: PanelProps) {
  const local = useRef<FocusSession | null>(null);
  const origin = useContext(FocusContext) ?? local;
  useLayoutEffect(() => {
    const trigger = document.activeElement;
    if (!origin.current && trigger instanceof HTMLElement && trigger !== document.body) {
      origin.current = {
        trigger, scroll: trigger.closest(".scroll"), turn: trigger.closest(".turn"),
        top: trigger.getBoundingClientRect().top,
      };
    }
    return () => {
      requestAnimationFrame(() => {
        if (!origin.current || document.querySelector("[data-panel]")) return;
        const { trigger, scroll, turn, top } = origin.current;
        origin.current = null;
        if (document.querySelector('[role="alertdialog"]')) return;
        if (!trigger.isConnected) {
          if (turn?.isConnected) turn.focus();
          else scroll?.querySelector<HTMLElement>(".large-title h1")?.focus();
          return;
        }
        trigger.focus({ preventScroll: true });
        if (!scroll) return;
        const align = () => {
          if (document.activeElement === trigger) scroll.scrollTop += trigger.getBoundingClientRect().top - top;
        };
        align();
        // Closing an inspector can also restore the history column.
        const resizing = [scroll.closest(".main"), scroll.closest(".app")]
          .flatMap(element => element?.getAnimations?.() ?? []);
        if (resizing.length) void Promise.allSettled(resizing.map(a => a.finished)).then(align);
      });
    };
  }, [origin]);
  const inspector = useMedia(MEDIA.inspector);
  const wideReading = useMedia(MEDIA.reading);
  if (props.expanded || !inspector) return <SheetPanel {...props} />;
  if (props.reading && !wideReading && !props.paired) {
    const slot = props.inlineId && document.getElementById(props.inlineId);
    return slot ? <InspectorPanel {...props} target={slot} /> : <SheetPanel {...props} />;
  }
  return <InspectorPanel {...props} />;
}

function PanelHeader({ title, onClose, titleId, closeRef, grabber }: {
  title: string; onClose: () => void; titleId?: string; closeRef: React.RefObject<HTMLButtonElement>; grabber?: ReactNode;
}) {
  return (
    <header>
      {grabber}
      <h2 id={titleId} title={title}>{title}</h2>
      <button ref={closeRef} type="button" className="icon-btn close" onClick={onClose} aria-label="关闭">
        <Icon name="close" size={16} />
      </button>
    </header>
  );
}

function PanelInner({ children, footer, footerClassName, tabs, bodyClassName, reading }: PanelProps) {
  const session = useContext(FocusContext);
  const body = useRef<HTMLDivElement>(null);
  // The source reader replaces the calculation. Restore the precise row on return.
  useLayoutEffect(() => {
    const element = body.current;
    const origin = session?.current;
    if (reading !== "calculation" || !element || !origin) return;
    if (origin.calculationScroll !== undefined) element.scrollTop = origin.calculationScroll;
  }, [reading, session]);
  // A click can navigate away before the browser dispatches the final scroll event.
  const rememberPosition = reading === "calculation" ? (event: SyntheticEvent<HTMLDivElement>) => {
    if (session?.current) session.current.calculationScroll = event.currentTarget.scrollTop;
  } : undefined;
  return (
    <>
      {tabs}
      <div ref={body} className={`body${bodyClassName ? ` ${bodyClassName}` : ""}`}
        onScroll={rememberPosition} onClickCapture={rememberPosition}>{children}</div>
      {footer ? <div className={`foot${footerClassName ? ` ${footerClassName}` : ""}`}>{footer}</div> : null}
    </>
  );
}

function InspectorPanel(props: PanelProps & { target?: HTMLElement }) {
  const { title, onClose } = props;
  const closeRef = useRef<HTMLButtonElement>(null);
  const titleId = useId();
  const onCloseRef = useRef(onClose);
  onCloseRef.current = props.onEscape ?? onClose;

  useEffect(() => {
    closeRef.current?.focus({ preventScroll: true });
    const slot = props.target;
    const scroll = slot?.closest(".scroll");
    if (slot && scroll) {
      const hidden = slot.getBoundingClientRect().top + 156 - scroll.getBoundingClientRect().bottom;
      if (hidden > 0) scroll.scrollTop += hidden;
    }
  }, [props.target]);

  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || event.defaultPrevented) return;
      // Let an open popover or menu consume Escape first.
      if (document.querySelector('[data-radix-popper-content-wrapper], [role="dialog"], [role="alertdialog"]')) return;
      onCloseRef.current();
    };
    document.addEventListener("keydown", handler);
    return () => document.removeEventListener("keydown", handler);
  }, []);

  return createPortal(
    <aside className="panel" role="complementary" aria-labelledby={titleId} data-panel={props.target ? "inline" : "inspector"} data-reading={props.reading} data-paired={props.paired || undefined}>
      <PanelHeader title={title} onClose={onClose} titleId={titleId} closeRef={closeRef} />
      <PanelInner {...props} />
    </aside>,
    props.target ?? document.body,
  );
}

function SheetPanel(props: PanelProps) {
  const { title, onClose, detents } = props;
  const narrow = !useMedia(MEDIA.wide);
  const closeRef = useRef<HTMLButtonElement>(null);
  const [large, setLarge] = useState(false);
  const detentClass = narrow && detents ? (large ? " large" : " medium") : "";

  return (
    <Dialog.Root open onOpenChange={(open) => { if (!open) onClose(); }}>
      <Dialog.Portal>
        <div className="scrim" aria-hidden="true" />
        <Dialog.Content
          className={`panel${detentClass}`}
          aria-describedby={undefined}
          onEscapeKeyDown={event => {
            if (!props.reading && !props.onEscape) return;
            event.preventDefault();
            (props.onEscape ?? onClose)();
          }}
          onKeyDown={event => {
            // A second Escape can reach the new calculation before Radix has
            // registered its layer. Never consume a key already handled above.
            if (!props.reading || event.defaultPrevented || event.key !== "Escape" ||
              event.nativeEvent.isComposing || event.repeat || event.target !== closeRef.current) return;
            event.preventDefault();
            (props.onEscape ?? onClose)();
          }}
          data-panel={narrow ? "sheet" : "overlay"}
          onOpenAutoFocus={(event) => {
            event.preventDefault();
            closeRef.current?.focus({ preventScroll: true });
          }}
          onCloseAutoFocus={event => event.preventDefault()}
        >
          <header>
            {narrow && detents ? (
              <button type="button" className="grabber" onClick={() => setLarge((value) => !value)} aria-label={large ? "收起面板" : "展开面板"} />
            ) : null}
            <Dialog.Title asChild><h2 title={title}>{title}</h2></Dialog.Title>
            <Dialog.Close asChild>
              <button ref={closeRef} type="button" className="icon-btn close" aria-label="关闭">
                <Icon name="close" size={16} />
              </button>
            </Dialog.Close>
          </header>
          <PanelInner {...props} />
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

/** J/K style shortcuts that only fire while no text field has focus. */
export function useKeyShortcut(keys: Record<string, () => void>, enabled = true): void {
  const ref = useRef(keys);
  ref.current = keys;
  useEffect(() => {
    if (!enabled) return undefined;
    const handler = (event: KeyboardEvent) => {
      if (event.metaKey || event.ctrlKey || event.altKey || isEditable(event.target)) return;
      const action = ref.current[event.key.toLowerCase()];
      if (action) {
        event.preventDefault();
        action();
      }
    };
    document.addEventListener("keydown", handler);
    return () => document.removeEventListener("keydown", handler);
  }, [enabled]);
}
