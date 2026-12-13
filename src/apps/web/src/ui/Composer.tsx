import { forwardRef, useImperativeHandle, useLayoutEffect, useRef, useState, type DragEvent, type ReactNode } from "react";
import { Menu } from "./Menu";
import { Token } from "./controls";
import { Icon } from "./icons";
import { keyboardInset, useMedia } from "./media";

export interface ComposerToken {
  attachment?: boolean;
  key: string;
  label: string;
  removeLabel: string;
  onRemove: () => void;
}

export interface ComposerHandle {
  focus: () => void;
}

interface ComposerProps {
  fromBottom?: number | undefined;
  controls?: ReactNode;
  children?: ReactNode;
  variant: "home" | "dock";
  value: string;
  onChange: (value: string) => void;
  onSubmit: () => void;
  onOpenSettings: () => void;
  label: string;
  placeholder: string;
  submitLabel: string;
  disabled?: boolean;
  busy?: boolean;
  canSubmit: boolean;
  tokens?: ComposerToken[];
  error?: ReactNode;
  /** Opens the add-sources panel; omitted hides the button. */
  onAddSources?: () => void;
  addDisabled?: boolean;
  /** Files dropped onto the composer go to the add-sources panel. */
  onDropFiles?: (files: File[]) => void;

}

function resizeInput(element: HTMLTextAreaElement) {
  element.style.height = "auto";
  // Keep the empty one-row field at its native line height. A placeholder
  // can extend scrollHeight by one pixel on fractional grid coordinates.
  if (element.value) element.style.height = `${element.scrollHeight}px`;
}

/**
 * Enter sends on desktop. On touch keyboards it adds a line, like Shift+Enter.
 * The send button turns solid only once there is something to send.
 * “+” and dropped files open the add-sources panel (M3).
 */
export const Composer = forwardRef<ComposerHandle, ComposerProps>(function Composer(props, ref) {
  const { variant, value, onChange, onSubmit, onOpenSettings, label, placeholder, submitLabel, disabled, busy, canSubmit, tokens = [], error, onAddSources, addDisabled, onDropFiles } = props;
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  useLayoutEffect(() => {
    const element = textareaRef.current?.closest(".composer");
    const bottom = props.fromBottom;
    if (!element?.animate || !bottom || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const distance = bottom - element.getBoundingClientRect().bottom;
    if (Math.abs(distance) > window.innerHeight * .65) return;
    const move = element.animate([{ transform: "translateY(" + distance + "px)" }, { transform: "none" }],
      { duration: 220, easing: "cubic-bezier(.2,.7,.3,1)" });
    return () => move.cancel();
  }, [props.fromBottom]);
  const composingUntil = useRef(0);
  const contextRef = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (error && contextRef.current) contextRef.current.scrollTop = 0;
  }, [error]);
  const [showTokens, setShowTokens] = useState(false);
  const files = tokens.filter(token => token.attachment);
  const shownTokens = files.length > 2 && !showTokens ? tokens.filter(token => !token.attachment) : tokens;
  const [dragging, setDragging] = useState(false);
  const touchKeyboard = useMedia("(pointer: coarse) and (hover: none)");
  const [keyboardOpen, setKeyboardOpen] = useState(false);
  useLayoutEffect(() => {
    const input = textareaRef.current;
    if (!input || variant !== "home" || !navigator.maxTouchPoints) return;
    const viewport = window.visualViewport;
    let width = window.innerWidth;
    let restingHeight = window.innerHeight;
    let open = false;
    const sync = () => {
      if (viewport && viewport.scale !== 1) return;
      const focused = document.activeElement === input;
      // Android resizes the layout viewport too. Compare against the height
      // before typing, not just the gap between the two current viewports.
      if (width !== window.innerWidth || (!focused && !open)) {
        width = window.innerWidth;
        restingHeight = window.innerHeight;
      }
      const visibleHeight = Math.min(window.innerHeight, viewport?.height ?? window.innerHeight);
      // Ignore address-bar movement. Keep the controls still between pointer
      // down (textarea loses focus) and click on an action in the composer.
      open = (focused || open) && restingHeight - visibleHeight >= keyboardInset;
      setKeyboardOpen(open);
    };
    input.addEventListener("focus", sync);
    window.addEventListener("resize", sync);
    viewport?.addEventListener("resize", sync);
    return () => {
      input.removeEventListener("focus", sync);
      window.removeEventListener("resize", sync);
      viewport?.removeEventListener("resize", sync);
    };
  }, [variant]);
  const acceptsDrop = Boolean(onDropFiles) && !addDisabled;
  const hasFiles = (event: DragEvent) => Array.from(event.dataTransfer.types).includes("Files");
  const dropHandlers = acceptsDrop ? {
    onDragOver: (event: DragEvent<HTMLDivElement>) => { if (!hasFiles(event)) return; event.preventDefault(); setDragging(true); },
    onDragLeave: (event: DragEvent<HTMLDivElement>) => { if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setDragging(false); },
    onDrop: (event: DragEvent<HTMLDivElement>) => {
      if (!hasFiles(event)) return;
      event.preventDefault();
      setDragging(false);
      onDropFiles?.(Array.from(event.dataTransfer.files));
    },
  } : {};
  useImperativeHandle(ref, () => ({ focus: () => textareaRef.current?.focus() }), []);

  // Auto-grow through the CSSOM (allowed by the CSP, unlike style attributes in markup).
  useLayoutEffect(() => {
    if (textareaRef.current) resizeInput(textareaRef.current);
  }, [value]);

  // Rewrap a draft when the available width changes, without reacting to our own height writes.
  useLayoutEffect(() => {
    const element = textareaRef.current;
    if (!element || typeof ResizeObserver === "undefined") return;
    let width = element.clientWidth;
    const observer = new ResizeObserver(() => {
      if (element.clientWidth === width) return;
      width = element.clientWidth;
      resizeInput(element);
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const ready = canSubmit && !disabled && !busy;
  const submit = () => {
    if (ready) onSubmit();
  };

  const addButton = variant === "dock" && onAddSources && !(busy && addDisabled) ? (
    <Menu label="追问工具" triggerClassName="icon-btn" align="start" trigger={<Icon name="plus" size={21} />}
      items={[
        { key: "add", label: "添加资料", icon: "plus", onSelect: onAddSources, disabled: !!addDisabled },
        { key: "settings", label: "研究设置", icon: "tune", onSelect: onOpenSettings },
      ]} />
  ) : onAddSources ? (
    <button type="button" className="icon-btn" onClick={onAddSources} disabled={addDisabled} aria-label="添加资料" title="添加资料">
      <Icon name="plus" size={21} />
    </button>
  ) : null;
  const settingsButton = (
    <button type="button" className="icon-btn" onClick={onOpenSettings} aria-label="研究设置" title="研究设置">
      <Icon name="tune" />
    </button>
  );
  // Files and selected comparison topics can start a study without a question.
  const hasContent = !!value.trim() || (variant === "home" && canSubmit);
  const sendButton = hasContent && (
    <button type="button" className={`icon-btn send${ready ? " ready" : ""}`} onClick={submit} disabled={!ready} aria-label={submitLabel} title={touchKeyboard ? submitLabel : `${submitLabel}（Enter）`}>
      <Icon name="send" size={21} />
    </button>
  );
  const textarea = (
    <textarea
      ref={textareaRef}
      rows={1}
      enterKeyHint={touchKeyboard ? "enter" : "send"}
      value={value}
      disabled={disabled}
      aria-label={label}
      placeholder={placeholder}
      onChange={(event) => onChange(event.target.value)}
      onCompositionEnd={() => { composingUntil.current = performance.now() + 40; }}
      onKeyDown={(event) => {
        if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing || event.keyCode === 229) return;
        if (touchKeyboard && !event.ctrlKey && !event.metaKey) return;
        event.preventDefault();
        if (!event.repeat && performance.now() >= composingUntil.current) submit();
      }}
    />
  );

  return (
    <div
      data-empty={!hasContent || undefined}
      data-soft-keyboard={keyboardOpen || undefined}
      className={`composer material composer-${variant}${dragging ? " dragover" : ""}`}
      onClick={(event) => {
        if (event.target === event.currentTarget) textareaRef.current?.focus();
      }}
      {...dropHandlers}
    >
      {tokens.length || props.children || error ? (
        <div className="composer-context" ref={contextRef}>
          {error ? <div className="error" role="alert">{error}</div> : null}
          {files.length > 2 && (
            <button type="button" className="link token-count" aria-expanded={showTokens}
              onClick={() => setShowTokens(!showTokens)}>{showTokens ? "收起" : "展开"}已选资料（{files.length}）</button>
          )}
          {shownTokens.length > 0 && (
            <div className="tokens">
              {shownTokens.map((token) => <Token key={token.key} label={token.label} removeLabel={token.removeLabel} onRemove={token.onRemove} />)}
            </div>
          )}
          {props.children}
        </div>
      ) : null}
      {textarea}
      <div className="bar" role="group" aria-label="输入工具">
        {addButton}
        {props.controls ?? (variant === "dock" && onAddSources ? null : settingsButton)}
        {sendButton}
      </div>
    </div>
  );
});
