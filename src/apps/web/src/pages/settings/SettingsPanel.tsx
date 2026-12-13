import { useEffect, useState, type ReactNode } from "react";
import { useBlocker } from "react-router-dom";
import { ConfirmDialog } from "../../ui/ConfirmDialog";
import { Panel, type PanelProps } from "../../ui/Panel";

/** Keep the editor mounted while the user decides. Never persist keys as drafts. */
export function SettingsPanel({ children, footer, onClose, ...rest }: Omit<PanelProps, "footer"> & {
  footer: (cancel: () => void) => ReactNode;
}) {
  const [edited, setEdited] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const blocker = useBlocker(edited);
  useEffect(() => {
    if (!edited) return;
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ""; };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [edited]);

  const cancel = () => edited ? setConfirming(true) : onClose();
  return <>
    <Panel {...rest} onClose={cancel} footer={footer(cancel)}>
      <div onChangeCapture={() => setEdited(true)} onClickCapture={event => {
        if ((event.target as Element).closest("[role=radio], [aria-pressed]")) setEdited(true);
      }}>{children}</div>
    </Panel>
    {confirming || blocker.state === "blocked" ? <ConfirmDialog
      title="放弃未保存的修改？" description="取消后可继续编辑，当前设置仍然生效。"
      onCancel={() => { setConfirming(false); blocker.reset?.(); }}
      actions={[{ key: "discard", label: "放弃修改", tone: "danger", onSelect: () => {
        if (blocker.state === "blocked") blocker.proceed();
        else onClose();
      } }]} /> : null}
  </>;
}
