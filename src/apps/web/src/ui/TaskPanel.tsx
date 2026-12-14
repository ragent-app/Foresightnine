import { useId, type FormEvent, type ReactNode } from "react";
import { Panel } from "./Panel";

/** One bounded task, with a paired cancel/commit and native form validation. */
export function TaskPanel({ title, action, onClose, onSubmit, disabled, busy, children }: {
  title: string;
  action: string;
  onClose: () => void;
  onSubmit: (event: FormEvent<HTMLFormElement>) => void;
  disabled?: boolean;
  busy?: boolean;
  children: ReactNode;
}) {
  const id = useId();
  return <Panel title={title} onClose={onClose}
    commit={<button type="submit" className="btn primary" form={id} disabled={disabled || busy}>{busy ? "处理中…" : action}</button>}>
    <form id={id} className="task-editor" aria-busy={busy} onSubmit={event => {
      event.preventDefault();
      if (!disabled && !busy) onSubmit(event);
    }}>
      {children}
    </form>
  </Panel>;
}
