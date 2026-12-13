import { useContext } from "react";
import { safeExternalHref } from "../../lib/markdownSafety";
import { SourceMark } from "../../ui/SiteIcon";
import { Icon } from "../../ui/icons";
import { TopicContext } from "./context";

/** Preserve the snapshot and reader target, even when the original was a web page. */
export function DocumentLink({ id, title, hint, onOpen }: { id: string; title: string; hint?: string; onOpen?: (() => void) | undefined }) {
  const view = useContext(TopicContext);
  const source = view?.sources.get(id);
  const site = safeExternalHref(source?.url);
  const content = <>
    {site ? <SourceMark host={site.host} /> : <Icon name="file" size={18} aria-hidden />}
    <span>{source?.is_simulated && !title.includes("模拟") ? "模拟 · " : ""}{title}</span>
  </>;
  return onOpen ? <button type="button" className="document-link" title={hint} onClick={onOpen}>{content}</button>
    : <span className="document-link">{content}</span>;
}
