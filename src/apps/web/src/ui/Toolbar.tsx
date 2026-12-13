import { Icon } from "./icons";
import { useSyncExternalStore, type ReactNode } from "react";
import { WifiOff, CircleAlert } from "lucide-react";
import { useLocation, useNavigate } from "react-router-dom";
import { MEDIA, useMedia } from "./media";
import { useLayout } from "./AppLayout";


/** The centered title stays in the toolbar through all turns of a conversation. */
export function Toolbar({ title, scrolled, children, onNew, showNew = true, detail }: { onNew?: () => void; showNew?: boolean; detail?: boolean; title?: ReactNode; scrolled: boolean; children?: ReactNode }) {
  const { toggleSide, requestNew } = useLayout();
  const navigate = useNavigate();
  const location = useLocation();
  const leading = (
    <>
      {detail && <button type="button" className="icon-btn" aria-label="返回" title="返回" onClick={() => {
        if (location.state?.fromInbox || location.state?.fromWorkspace) navigate(-1);
        else navigate("/research", { replace: true });
      }}><Icon name="back" size={24} /></button>}
      <button type="button" className="icon-btn when-collapsed" onClick={toggleSide} aria-label="展开侧栏" title="研究历史">
        <Icon name="menu" size={22} />
      </button>
    </>
  );
  return (
    <header className="toolbar" data-detail={detail || undefined} data-scrolled={scrolled || undefined}>
      <div className="bar-cluster material">{leading}</div>
      <div className="tb-title" aria-hidden={!title}>{title}</div>
      <div className="bar-cluster material">
        {!detail && showNew && <button type="button" className="icon-btn when-collapsed" onClick={onNew ?? requestNew} aria-label="新研究" title="新研究">
          <Icon name="compose" size={20} />
        </button>}
        {children}
      </div>
    </header>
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

/** Notices participate in layout after the toolbar and before the scrolling content. */
export function NetworkBanner() {
  const online = useSyncExternalStore(subscribeOnline, () => navigator.onLine, () => true);
  const { state, pathname, search, hash } = useLocation();
  const navigate = useNavigate();
  if (!online) return <div className="net-banner" role="status"><WifiOff size={18} />网络连接已断开，恢复后会自动重试。</div>;
  if (!state?.landingNotice) return null;
  return (
    <div className="net-banner landing-notice">
      <CircleAlert size={18} aria-hidden="true" />
      <span role="status">更新状态暂不完整，已返回上次栏目。</span>
      <button type="button" className="icon-btn" aria-label="关闭更新提示" onClick={() => {
        navigate({pathname, search, hash}, { replace:true, state:{ ...state, landingNotice:false }, preventScrollReset:true });
      }}><Icon name="close" size={17} /></button>
    </div>
  );
}

/** Tool pages share the workbench navigation but own their scrolling surface. */
export function ToolPage({ children }: { children: ReactNode }) {
  const wide = useMedia(MEDIA.wide);
  return <>
    {wide ? <Toolbar scrolled={false} showNew={false} /> : null}
    <NetworkBanner />
    <div className="scroll tool-scroll">{children}</div>
  </>;
}
