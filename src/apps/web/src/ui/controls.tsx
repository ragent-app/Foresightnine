import { useState, type ReactNode } from "react";
import { Icon } from "./icons";

export interface SegmentOption<T extends string> {
  value: T;
  label: string;
  icon?: ReactNode;
  disabled?: boolean;
}

/** Segmented control used both as a choice (aria-pressed) and as panel tabs (role tab). */
export function Segmented<T extends string>({ options, value, onChange, label, inline, asTabs }: {
  options: SegmentOption<T>[];
  value: T;
  onChange: (value: T) => void;
  label: string;
  inline?: boolean;
  asTabs?: boolean;
}) {
  return (
    <div className={`seg${inline ? " inline" : ""}`} role={asTabs ? "tablist" : "group"} aria-label={label}
      onKeyDown={event => {
        if (!asTabs) return;
        const choices = [...event.currentTarget.querySelectorAll<HTMLButtonElement>("button:enabled")];
        const current = choices.indexOf(event.target as HTMLButtonElement);
        const next = {ArrowRight: current + 1, ArrowLeft: current - 1, Home: 0, End: choices.length - 1}[event.key];
        if (next === undefined || current < 0) return;
        event.preventDefault();
        const target = choices[(choices.length + next) % choices.length];
        target?.focus();
        target?.click();
      }}>
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          disabled={option.disabled}
          {...(asTabs ? { role: "tab", tabIndex: option.value === value ? 0 : -1, "aria-selected": option.value === value } : { "aria-pressed": option.value === value })}
          onClick={() => onChange(option.value)}
        >
          {option.icon}{option.label}
        </button>
      ))}
    </div>
  );
}

/** Keep native keyboard editing and date picker, with a localized idle value. */
export function OptionalDate({ empty = "未设置", ...props }: {
  id: string; type: "date" | "datetime-local"; value: string; disabled?: boolean; empty?: string;
  onChange: (event: React.ChangeEvent<HTMLInputElement>) => void;
}) {
  return <span className="date-entry">
    <input {...props} onClick={e => {
      if (!props.value) {
        try { e.currentTarget.showPicker?.(); } catch { /* Native editing remains available. */ }
      }
    }} />
    {!props.value && <span aria-hidden="true">{empty}</span>}
  </span>;
}

export function Disclosure({ summary, children, defaultOpen }: { summary: string; children: ReactNode; defaultOpen?: boolean }) {
  return (
    <details className="more" open={defaultOpen}>
      <summary>{summary}</summary>
      <div className="inner">{children}</div>
    </details>
  );
}

export function Token({ label, onRemove, removeLabel }: { label: string; onRemove: () => void; removeLabel: string }) {
  const [expanded, setExpanded] = useState(false);
  return (
    <span className="token">
      {label.length > 14 ? <button type="button" className="token-title" aria-expanded={expanded} title={label}
        onClick={() => setExpanded(!expanded)}>{label}</button> : <span title={label}>{label}</span>}
      <button type="button" onClick={event => {
        const token = event.currentTarget.parentElement;
        const sibling = token?.nextElementSibling ?? token?.previousElementSibling;
        const target = sibling?.querySelector<HTMLButtonElement>("button:last-child") ?? token?.closest(".composer")?.querySelector("textarea");
        onRemove();
        target?.focus();
      }} aria-label={removeLabel}>
        <Icon name="close" size={12} />
      </button>
    </span>
  );
}

export function StatusDot({ tone }: { tone: "running" | "done" | "partial" | "failed" | "none" }) {
  return <span className={`dot${tone === "none" ? "" : ` ${tone}`}`} aria-hidden="true" />;
}
