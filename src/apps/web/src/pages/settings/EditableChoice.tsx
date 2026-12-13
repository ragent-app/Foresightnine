import { Icon } from "../../ui/icons";
import { useEffect, useLayoutEffect, useRef, useState, type InputHTMLAttributes } from "react";

type ChoiceProps = Omit<InputHTMLAttributes<HTMLInputElement>, "onChange" | "value" | "defaultValue"> & {
  id: string;
  label: string;
  options: string[];
  value?: string;
  defaultValue?: string | undefined;
  onValue?: (value: string) => void;
};

/** Keep suggestions inside the sheet's scroll and focus boundaries, including on touch browsers. */
export function EditableChoice({ id, label, options, value, defaultValue, onValue, ...props }: ChoiceProps) {
  const [draft, setDraft] = useState(defaultValue ?? "");
  const text = value ?? draft;
  const [query, setQuery] = useState<string | null>(null);
  const [active, setActive] = useState(-1);
  const root = useRef<HTMLDivElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const matches = [...new Set(options)].filter(item => !query || item.toLowerCase().includes(query.toLowerCase()));
  const open = query !== null && matches.length > 0;
  const listId = id + "-options";
  const update = (next: string) => onValue ? onValue(next) : setDraft(next);
  function show(filter: string | null) {
    setActive(-1);
    setQuery(filter);
  }

  useLayoutEffect(() => {
    if (!open) return;
    const area = root.current?.closest(".body");
    const field = root.current;
    if (!area || !field) return;
    const reveal = () => {
      const bounds = area.getBoundingClientRect();
      const rect = field.getBoundingClientRect();
      const start = rect.top - bounds.top - 6;
      area.scrollTop += Math.min(start, Math.max(0, rect.bottom - bounds.bottom + 6));
    };
    reveal();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(reveal);
    observer.observe(area);
    return () => observer.disconnect();
  }, [open]);
  useLayoutEffect(() => {
    if (list.current) list.current.scrollTop = 0;
  }, [query]);
  useLayoutEffect(() => {
    if (active >= 0) list.current?.querySelectorAll('[role="option"]')[active]?.scrollIntoView?.({block:"nearest"});
  }, [active]);
  useEffect(() => {
    if (query === null) return;
    const outside = (event: PointerEvent) => {
      if (!root.current?.contains(event.target as Node)) show(null);
    };
    // Radix handles Escape on document capture before React's input keydown.
    const escape = (event: KeyboardEvent) => {
      if (!open || event.key !== "Escape" || event.isComposing) return;
      event.preventDefault();
      event.stopPropagation();
      show(null);
    };
    document.addEventListener("pointerdown", outside, true);
    window.addEventListener("keydown", escape, true);
    return () => {
      document.removeEventListener("pointerdown", outside, true);
      window.removeEventListener("keydown", escape, true);
    };
  }, [open, query]);

  return <div className="editable-choice" ref={root}
    onBlur={e => { if (!e.currentTarget.contains(e.relatedTarget)) show(null); }}
    onKeyDown={e => {
      if (props.disabled || e.nativeEvent.isComposing || !matches.length) return;
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        if (!open) setQuery("");
        setActive(e.key === "ArrowDown" ? Math.min(matches.length - 1, active + 1)
          : active < 0 ? matches.length - 1 : Math.max(0, active - 1));
      } else if (open && e.key === "Enter" && e.target instanceof HTMLInputElement) {
        e.preventDefault();
        const option = list.current?.querySelectorAll('[role="option"]')[active];
        if (option instanceof HTMLButtonElement) option.click();
        else show(null);
      }
    }}>
    <div className="choice-entry">
      <input {...props} id={id} value={text} autoComplete="off" autoCapitalize="off" spellCheck={false}
        role="combobox" aria-expanded={open} aria-autocomplete="list" aria-controls={open ? listId : undefined}
        aria-activedescendant={open && matches[active] !== undefined ? listId + "-" + active : undefined}
        onClick={() => { if (!props.disabled && !open) show(""); }}
        onChange={e => { update(e.target.value); show(e.target.value.trim()); }} />
      {options.length > 0 && <button type="button" className="choice-toggle" disabled={props.disabled} aria-expanded={open}
        aria-label={(open ? "收起" : "展开") + label + "列表"} aria-controls={open ? listId : undefined}
        onMouseDown={e => e.preventDefault()} onClick={() => show(open ? null : "")}><Icon name="picker" size={18} /></button>}
    </div>
    {open && <div ref={list} id={listId} role="listbox" aria-label={label + "列表"} className="choice-list">
      {label === "模型" && <div className="meta choice-count" role="presentation">{matches.length} 个模型</div>}
      {matches.map((item, i) => <button key={item} type="button" role="option" disabled={props.disabled} tabIndex={-1} id={listId + "-" + i}
        aria-selected={text === item} data-active={i === active || undefined}
        onMouseDown={e => e.preventDefault()}
        onClick={() => { update(item); show(null); }}>
        <span>{item}</span>{text === item && <Icon name="check" size={17} aria-hidden />}
      </button>)}
    </div>}
  </div>;
}
