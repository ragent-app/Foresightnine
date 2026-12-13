import * as Dialog from "@radix-ui/react-dialog";
import { createContext, useContext, useLayoutEffect, useEffect, useId, useRef, useState, type ReactNode, type SyntheticEvent } from "react";
import { createPortal } from "react-dom";
import { Icon } from "./icons";
import { MEDIA, useInspector, useMedia } from "./media";

/**
 * Level-2 panel, spec §3.2.
 * All details share a dock when the main column fits, otherwise a modal
 * on tablet or a bottom sheet on mobile.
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
  headerAction?: ReactNode;
  /** A bounded editing task uses a modal with paired cancel and submit actions. */
  commit?: ReactNode;
  footerClassName?: string;
  tabs?: ReactNode;
  detents?: boolean;
  expanded?: boolean;
  bodyClassName?: string;
  reading?: "calculation" | "source";
  onEscape?: (() => void) | undefined;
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
    let opening: number | undefined;
    if (!origin.current && trigger instanceof HTMLElement && trigger !== document.body) {
      origin.current = {
        trigger, scroll: trigger.closest(".scroll"), turn: trigger.closest(".turn"),
        top: trigger.getBoundingClientRect().top,
      };
      // A docked inspector changes line wrapping. Keep the source control
      // at the same reading position when the split first takes effect.
      const { scroll, top } = origin.current;
      if (scroll && origin.current.turn) {
        opening = requestAnimationFrame(() => {
          if (trigger.isConnected && scroll.closest(".with-panel")) {
            scroll.scrollTop += trigger.getBoundingClientRect().top - top;
          }
        });
      }
    }
    return () => {
      if (opening !== undefined) cancelAnimationFrame(opening);
      requestAnimationFrame(() => {
        if (!origin.current || document.querySelector("[data-panel]")) return;
        const { trigger, scroll, turn, top } = origin.current;
        origin.current = null;
        // A new tap may have placed the caret before the close frame runs.
        if (isEditable(document.activeElement) || document.querySelector('[role="alertdialog"]')) return;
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
  const inspector = useInspector();
  if (props.commit || props.expanded || !inspector) return <SheetPanel {...props} />;
  return <InspectorPanel {...props} />;
}

function PanelHeader({ title, onClose, titleId, closeRef, headerAction }: {
  title: string; onClose: () => void; titleId?: string; closeRef: React.RefObject<HTMLButtonElement>; headerAction?: ReactNode;
}) {
  return (
    <header>
      <h2 id={titleId} title={title}>{title}</h2>
      {headerAction}
      <button ref={closeRef} type="button" className="icon-btn close" onClick={onClose} aria-label="关闭">
        <Icon name="close" size={20} />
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

function InspectorPanel(props: PanelProps) {
  const { title, onClose } = props;
  const closeRef = useRef<HTMLButtonElement>(null);
  const titleId = useId();
  const onCloseRef = useRef(onClose);
  onCloseRef.current = props.onEscape ?? onClose;

  useEffect(() => {
    closeRef.current?.focus({ preventScroll: true });
  }, []);

  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || event.defaultPrevented) return;
      if (closeRef.current?.closest("[inert]")) return;
      // Let an open popover or menu consume Escape first.
      if (document.querySelector('[data-radix-popper-content-wrapper], [role="dialog"], [role="alertdialog"]')) return;
      onCloseRef.current();
    };
    document.addEventListener("keydown", handler);
    return () => document.removeEventListener("keydown", handler);
  }, []);

  return createPortal(
    <aside className="panel" role="complementary" aria-labelledby={titleId} data-panel="inspector" data-reading={props.reading}>
      <PanelHeader title={title} onClose={onClose} titleId={titleId} closeRef={closeRef} headerAction={props.headerAction} />
      <PanelInner {...props} />
    </aside>,
    document.body,
  );
}

function SheetPanel(props: PanelProps) {
  const { title, onClose, detents } = props;
  const narrow = !useMedia(MEDIA.tablet);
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
          data-editor={props.commit ? true : undefined}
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
            {narrow && <button ref={closeRef} type="button" className="icon-btn close material"
              aria-label={props.commit ? "取消" : "关闭"} onClick={onClose}>
              <Icon name="close" size={20} />
            </button>}
            <Dialog.Title asChild><h2 title={title}>{title}</h2></Dialog.Title>
            {props.headerAction}
            {narrow ? props.commit : !props.commit && (
              <Dialog.Close asChild>
                <button ref={closeRef} type="button" className="icon-btn close" aria-label="关闭">
                  <Icon name="close" size={20} />
                </button>
              </Dialog.Close>
            )}
          </header>
          <PanelInner {...props} />
          {props.commit && !narrow ? <div className="foot">
            <button ref={closeRef} type="button" className="btn plain" onClick={onClose}>取消</button>
            {props.commit}
          </div> : null}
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
