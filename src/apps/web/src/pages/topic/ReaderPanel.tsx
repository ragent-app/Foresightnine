import { Highlighter, Info } from "lucide-react";
import { Icon } from "../../ui/icons";
import { useEffect, useId, useMemo, useRef, useState, type ReactNode } from "react";
import { ApiError } from "../../api/http";
import { useSourceText } from "../../api/queries";
import { PERMISSION_LABEL, PERMISSION_ORDER, retrievalMethodLabel, SOURCE_KIND_LABEL } from "../../lib/copy";
import { formatDateTime, formatInteger } from "../../lib/format";
import { prefersReducedMotion, useInspector } from "../../ui/media";
import { Panel, useKeyShortcut } from "../../ui/Panel";
import { useTopicView } from "./context";
import { DownloadOriginalButton } from "./RecordPanel";

type Range = readonly [number, number];
const CONTEXT = 2000;
const STEP = 4000;

function inferPageLabel(
  documentPages: { method?: string; pages?: [number, number, string][] } | null | undefined,
  offset: number | null,
): string | null {
  if (offset === null || !documentPages?.pages) return null;
  const isPptx = documentPages.method === "pptx_slides_v1";
  for (let i = 0; i < documentPages.pages.length; i += 1) {
    const entry = documentPages.pages[i];
    if (entry && offset >= entry[0] && offset < entry[1]) return isPptx ? `Slide ${i + 1}` : `第 ${i + 1} 页`;
  }
  return null;
}

/** Keep the current passage distinct even when several citations overlap. */
export function ReaderPanel({
  sourceId,
  range,
  locBadge,
  onBack,
  onClose,
}: {
  sourceId: string;
  range: Range | null;
  locBadge?: string | null;
  onBack?: (() => void) | undefined;
  onClose: () => void;
}) {
  const view = useTopicView();
  const source = view.sources.get(sourceId);
  const canRead = source?.permissions?.display !== false;
  const text = useSourceText(view.topicId, view.version.version_id, sourceId, canRead);
  const forbidden = !canRead || text.data?.permissions?.display === false ||
    (text.error instanceof ApiError && text.error.status === 403);
  const mismatch = Boolean(text.data && (
    (text.data.source_id && text.data.source_id !== sourceId) ||
    (source?.content_sha256 && text.data.content_sha256 !== source.content_sha256)
  ));

  // Every cited span in this source: claim citations and recorded facts, ordered by position.
  const cited = useMemo(() => {
    const seen = new Map<string, Range>();
    for (const claim of view.content.claims ?? []) {
      for (const citation of claim.citations ?? []) {
        if (citation.source_id !== sourceId) continue;
        const span: Range = [citation.location.character_start, citation.location.character_end];
        seen.set(span.join(":"), span);
      }
    }
    for (const fact of view.content.facts ?? []) {
      if (fact.source_id !== sourceId) continue;
      const span: Range = [fact.location.character_start, fact.location.character_end];
      seen.set(span.join(":"), span);
    }
    if (range) seen.set(range.join(":"), range);
    return [...seen.values()].sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  }, [view.content, sourceId, range]);

  const initial = range ? cited.findIndex((span) => span[0] === range[0] && span[1] === range[1]) : -1;
  const infoId = useId();
  const [detailsOpen, setDetailsOpen] = useState(false);
  const [showAll, setShowAll] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const inspector = useInspector();
  const [index, setIndex] = useState(initial);
  const current = index >= 0 ? cited[index] ?? null : null;

  const body = forbidden || mismatch || text.isError ? "" : text.data?.text ?? "";
  const length = body.length;
  const currentOutOfBounds = Boolean(current && length > 0 && (current[0] < 0 || current[1] > length || current[0] >= current[1]));
  const [windowRange, setWindowRange] = useState<Range>([0, 0]);
  useEffect(() => {
    if (!length) return;
    if (current && !currentOutOfBounds) {
      setWindowRange([Math.max(0, current[0] - CONTEXT), Math.min(length, current[1] + CONTEXT)]);
    } else {
      setWindowRange([0, Math.min(length, STEP)]);
    }
  }, [current, currentOutOfBounds, length]);

  // Scroll once per citation change, after the text window containing it has rendered.
  const markRef = useRef<HTMLElement>(null);
  const pendingScroll = useRef(true);
  useEffect(() => { pendingScroll.current = true; }, [current, inspector, expanded, length, detailsOpen]);
  useEffect(() => {
    if (!pendingScroll.current || !markRef.current) return;
    pendingScroll.current = false;
    const scroller = markRef.current.closest(".source-reader");
    if (!scroller) return;
    const mark = markRef.current.getBoundingClientRect();
    const offset = mark.top - scroller.getBoundingClientRect().top;
    if (detailsOpen && offset >= 0 && offset + mark.height <= scroller.clientHeight) return;
    scroller.scrollBy?.({ top: offset - Math.max(12, (scroller.clientHeight - mark.height) / 2),
      behavior: prefersReducedMotion() || detailsOpen ? "instant" : "smooth" });
  });

  const go = (delta: number) => setIndex((value) => Math.min(cited.length - 1, Math.max(0, (value < 0 ? (delta > 0 ? -1 : cited.length) : value) + delta)));
  useKeyShortcut({ j: () => go(1), k: () => go(-1) }, length > 0 && cited.length > 0);

  const [start, end] = windowRange;
  const content: ReactNode[] = [];
  if (length) {
    // Priority-ordered render segments: `current` highlight ALWAYS wins over overlapping background `cited` spans.
    type RenderSeg = { s: number; e: number; isCurrent: boolean; key: string };
    const segments: RenderSeg[] = [];
    const curStart = current && !currentOutOfBounds ? Math.max(start, Math.min(end, current[0])) : null;
    const curEnd = current && !currentOutOfBounds ? Math.max(start, Math.min(end, current[1])) : null;
    const hasActiveCur = curStart !== null && curEnd !== null && curEnd > curStart;
    if (hasActiveCur) {
      segments.push({ s: curStart, e: curEnd, isCurrent: true, key: `on:${current![0]}:${current![1]}` });
    }
    for (const span of showAll ? cited : []) {
      if (current && span[0] === current[0] && span[1] === current[1]) continue;
      const s = Math.max(start, span[0]);
      const e = Math.min(end, span[1]);
      if (e <= s) continue;
      if (hasActiveCur) {
        if (s < curStart && e > curStart) {
          segments.push({ s, e: curStart, isCurrent: false, key: `c:${s}:${curStart}` });
          if (e > curEnd) segments.push({ s: curEnd, e, isCurrent: false, key: `c:${curEnd}:${e}` });
        } else if (s >= curStart && e <= curEnd) {
          continue; // Fully enclosed inside active current mark
        } else if (s < curEnd && e > curEnd) {
          segments.push({ s: curEnd, e, isCurrent: false, key: `c:${curEnd}:${e}` });
        } else {
          segments.push({ s, e, isCurrent: false, key: `c:${s}:${e}` });
        }
      } else {
        segments.push({ s, e, isCurrent: false, key: `c:${s}:${e}` });
      }
    }
    segments.sort((a, b) => a.s - b.s || (a.isCurrent ? -1 : 1));
    let position = start;
    for (const seg of segments) {
      if (seg.e <= position) continue;
      const segStart = Math.max(position, seg.s);
      if (segStart > position) content.push(body.slice(position, segStart));
      content.push(
        <mark key={seg.key} className={seg.isCurrent ? "on" : "cited"} ref={seg.isCurrent ? markRef : undefined}>
          {body.slice(segStart, seg.e)}
        </mark>,
      );
      position = seg.e;
    }
    if (position < end) content.push(body.slice(position, end));
  }

  const sha = text.data?.content_sha256 ?? source?.content_sha256 ?? "";
  const resolvedTitle = source?.title ?? text.data?.title ?? view.sourceTitle(sourceId);
  const effectiveLocBadge = (index === initial ? locBadge : null) ?? inferPageLabel(text.data?.document_pages, current ? current[0] : null);
  const permissions = source?.permissions ?? text.data?.permissions;
  const denied = PERMISSION_ORDER.filter(key => permissions?.[key] === false || text.data?.permissions?.[key] === false);
  const allowed = PERMISSION_ORDER.filter(key => permissions?.[key] && !denied.includes(key));
  const method = source?.retrieval_method ?? text.data?.retrieval_method;
  const origin = source ? SOURCE_KIND_LABEL[source.kind] ?? source.kind : "跨期资料";
  const showSteps = length > 0 && cited.length > 0;
  const toggleLabel = showAll ? "隐藏其他引用" : "显示全部引用";
  const showContext = source?.is_simulated || effectiveLocBadge || currentOutOfBounds || detailsOpen;
  return (
    <Panel
      title={resolvedTitle}
      onClose={onClose}
      reading="source"
      onEscape={onBack}
      expanded={expanded && inspector}
      bodyClassName="source-reader"
      headerAction={<button type="button" className="icon-btn reader-toggle" aria-label="资料详情"
        aria-expanded={detailsOpen} aria-controls={infoId} onClick={() => setDetailsOpen(open => !open)}>
        <Info size={21} aria-hidden />
      </button>}
      tabs={<div className="reader-context" hidden={!showContext}>
        {(source?.is_simulated || effectiveLocBadge) && <div className="reader-status">
          {source?.is_simulated && <span className="flag">模拟数据</span>}
          {effectiveLocBadge && <span>{effectiveLocBadge}</span>}
        </div>}
        <div className="reader-info" id={infoId} hidden={!detailsOpen}>
          <dl>
            <div><dt>来源</dt><dd>{origin}{method && " · " + retrievalMethodLabel(method)}</dd></div>
            {source?.published_at && <div><dt>发布时间</dt><dd>{formatDateTime(source.published_at)}</dd></div>}
            {source?.obtained_at && <div><dt>获取时间</dt><dd>{formatDateTime(source.obtained_at)}</dd></div>}
            {current && <div><dt>当前引文</dt><dd>字符 {current[0]}–{current[1]}</dd></div>}
            {!!length && current && !currentOutOfBounds && <div><dt>引文说明</dt><dd>高亮标出引用位置，原文是否支持结论仍需判断。</dd></div>}
            {denied.length > 0 && <div><dt>使用限制</dt><dd>不可{denied.map(key => PERMISSION_LABEL[key]).join("、")}</dd></div>}
            {allowed.length > 0 && <div><dt>允许</dt><dd>{allowed.map(key => PERMISSION_LABEL[key]).join("、")}</dd></div>}
          </dl>
          {sha && <details className="reader-fingerprint">
            <summary>文件指纹</summary><code>SHA-256 {sha}</code>
          </details>}
          {source && !forbidden && !mismatch && !denied.includes("export") && <DownloadOriginalButton source={source} />}
        </div>
        {currentOutOfBounds && <p className="flag">引文位置超出原文范围，已定位到开头</p>}
      </div>}
      footerClassName="reader-actions"
      footer={(showSteps || onBack || inspector) && <>
        {onBack && <button type="button" className="back-link reader-back" onClick={onBack}><Icon name="back" size={16} />返回计算</button>}
        {showSteps && <div className="reader-steps">
          <button type="button" className="icon-btn" aria-label="上一处" onClick={() => go(-1)} disabled={index === 0} title="上一处（K）"><Icon name="up" size={20} /></button>
          <span className="meta" role="status">{index < 0 ? "共" : (index + 1) + " /"} {cited.length}{index < 0 ? " 处" : ""}</span>
          <button type="button" className="icon-btn" aria-label="下一处" onClick={() => go(1)} disabled={index === cited.length - 1} title="下一处（J）"><Icon name="down" size={20} /></button>
        </div>}
        {showSteps && <button type="button" className="icon-btn" aria-pressed={showAll} aria-label={toggleLabel}
          title={toggleLabel} onClick={() => setShowAll(!showAll)}><Highlighter size={19} aria-hidden="true" /></button>}
        {inspector && <button type="button" className="icon-btn" aria-pressed={expanded}
          aria-label={expanded ? "并排阅读" : "展开阅读"} title={expanded ? "并排阅读" : "展开阅读"}
          onClick={() => setExpanded(!expanded)}><Icon name={expanded ? "inspector" : "maximize"} size={20} /></button>}
      </>}
    >
      {text.isLoading ? <><div className="skeleton line" /><div className="skeleton line" /><div className="skeleton line short" /></> : null}
      {forbidden ? <p className="empty-note">这份资料不允许展示原文。</p> : null}
      {mismatch && !forbidden ? <p className="empty-note" role="alert">原文与当前版本不匹配，无法核对该处引用。</p> : null}
      {text.isError && !forbidden ? <p className="empty-note">原文暂时无法加载。</p> : null}
      {!forbidden && !mismatch && text.isSuccess && !length ? <p className="empty-note">这份资料没有可显示的正文。</p> : null}
      {length ? (
        <>
          {start > 0 ? <button type="button" className="link" onClick={() => setWindowRange([Math.max(0, start - STEP), end])}>加载前文（前面还有 {formatInteger(start)} 字符）</button> : null}
          <div className="reader-text">{content}</div>
          {end < length ? <button type="button" className="link" onClick={() => setWindowRange([start, Math.min(length, end + STEP)])}>加载更多（后面还有 {formatInteger(length - end)} 字符）</button> : null}
        </>
      ) : null}
    </Panel>
  );
}
