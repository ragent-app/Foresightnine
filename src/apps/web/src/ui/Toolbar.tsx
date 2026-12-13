import { useSyncExternalStore, type ReactNode } from "react";
import { ArrowLeft, Menu, SquarePen } from "lucide-react";
import { useLocation, useNavigate } from "react-router-dom";
import { useLayout } from "./AppLayout";


/** The centered title stays in the toolbar through all turns of a conversation. */
export function Toolbar({ title, scrolled, children, onNew, showNew = true, detail }: { onNew?: () => void; showNew?: boolean; detail?: boolean; title?: ReactNode; scrolled: boolean; children?: ReactNode }) {
  const { toggleSide, requestNew, temporaryCollapse } = useLayout();
  const navigate = useNavigate();
  const location = useLocation();
  return (
    <div className={`toolbar${scrolled ? " scrolled" : ""}`}>
      {detail ? (
        <button type="button" className="icon-btn" aria-label="返回" onClick={() => {
          if (location.state?.fromInbox) navigate(-1);
          else navigate("/research");
        }}><ArrowLeft size={22} /></button>
      ) : null}
      {!temporaryCollapse && <button type="button" className={detail ? "icon-btn when-collapsed detail-side" : "icon-btn when-collapsed"} onClick={toggleSide} aria-label="展开侧栏" title="研究历史">
        <Menu size={21} />
      </button>}
      <div className="tb-title" aria-hidden={!title}>{title ?? ""}</div>
      {!detail && showNew ? <button type="button" className="icon-btn when-collapsed" onClick={onNew ?? requestNew} aria-label="新研究" title="新研究">
        <SquarePen size={20} />
      </button> : null}
      {children}
    </div>
  );
}

function subscribeOnline(onChange: () => void) {
  window.addEventListener("online", onChange);
  window.addEventListener("offline", onChange);
  return () => {
    window.removeEventListener("online", onChange);
    window.removeEventListener("offline", onChange);
  };
}

/** Spec §4.9: a thin notice under the toolbar while the browser reports no network. */
export function NetworkBanner() {
  const online = useSyncExternalStore(subscribeOnline, () => navigator.onLine, () => true);
  if (online) return null;
  return <div className="net-banner" role="status">网络连接已断开，恢复后会自动重试。</div>;
}

/** Tool pages share the workbench navigation but own their scrolling surface. */
export function ToolPage({ children }: { children: ReactNode }) {
  const { collapsed } = useLayout();
  return <>
    {collapsed ? <Toolbar scrolled={false} /> : null}
    <NetworkBanner />
    <div className="scroll tool-scroll">{children}</div>
  </>;
}
