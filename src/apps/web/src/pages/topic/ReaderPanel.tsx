import { Icon } from "../../ui/icons";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { ApiError } from "../../api/http";
import { useSourceText } from "../../api/queries";
import { PERMISSION_LABEL, VERIFICATION_LABEL } from "../../lib/copy";
import { formatInteger } from "../../lib/format";
import { prefersReducedMotion, useInspector } from "../../ui/media";
import { Panel, useKeyShortcut } from "../../ui/Panel";
import { useTopicView } from "./context";
import { DownloadOriginalButton, Permissions, sourceMeta, sourceSummary, sourceRestrictions } from "./RecordPanel";

type Range = readonly [number, number];
const CONTEXT = 2000;
const STEP = 4000;
const DEFAULT_CHECK = VERIFICATION_LABEL.numeric_and_location_match_semantics_not_verified ?? "";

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
  useEffect(() => { pendingScroll.current = true; }, [current, inspector, expanded, length]);
  useEffect(() => {
    if (!pendingScroll.current || !markRef.current) return;
    pendingScroll.current = false;
    const scroller = markRef.current.closest(".source-reader");
    if (!scroller) return;
    const mark = markRef.current.getBoundingClientRect();
    const offset = mark.top - scroller.getBoundingClientRect().top;
    scroller.scrollBy?.({ top: offset - Math.max(12, (scroller.clientHeight - mark.height) / 2),
      behavior: prefersReducedMotion() ? "auto" : "smooth" });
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
  const fallbackPerms = !source ? text.data?.permissions : undefined;
  const restrictions = source ? sourceRestrictions(source) : fallbackPerms
    ? (["store", "model_input", "display", "export"] as const)
      .filter(k => !fallbackPerms[k]).map(k => `不可${PERMISSION_LABEL[k]}`).join("、") : null;
  return (
    <Panel
      title={resolvedTitle}
      onClose={onClose}
      reading="source"
      onEscape={onBack}
      expanded={expanded && inspector}
      bodyClassName="source-reader"
      tabs={<div className="reader-actions">
        {onBack && <button type="button" className="back-link reader-back" onClick={onBack}>返回计算</button>}
        {length > 0 && cited.length > 0 && <button type="button" className="link" aria-pressed={showAll}
          onClick={() => setShowAll(!showAll)}>{showAll ? "隐藏其他引用" : "显示全部引用"}</button>}
        {inspector && <button type="button" className="link" aria-pressed={expanded}
          onClick={() => setExpanded(!expanded)}>{expanded ? "并排阅读" : "展开阅读"}</button>}
      </div>}
      footerClassName="split"
      footer={
        <div className="actions-row reader-steps">
          <button type="button" className="icon-btn" aria-label="上一处" onClick={() => go(-1)} disabled={!length || cited.length === 0 || index === 0} title="上一处（K）"><Icon name="up" size={20} /></button>
          {length > 0 && cited.length > 0 && <span className="meta" role="status">{index < 0 ? "共" : (index + 1) + " /"} {cited.length}{index < 0 ? " 处" : ""}</span>}
          <button type="button" className="icon-btn" aria-label="下一处" onClick={() => go(1)} disabled={!length || cited.length === 0 || index === cited.length - 1} title="下一处（J）"><Icon name="down" size={20} /></button>
          {source ? <DownloadOriginalButton source={source} /> : null}
        </div>
      }
    >
      <div className="list">
        <div className="item">
          {source ? <span className="meta">{sourceSummary(source)}</span> : text.data?.retrieval_method ? <span className="meta">跨期 / 账号级资料</span> : null}
          {restrictions && <span className="flag">{restrictions}</span>}
          {length > 0 && <span className="meta">
            {effectiveLocBadge ? <><span className="v3a-loc-pill">{effectiveLocBadge}</span>{" "}</> : null}
            {currentOutOfBounds
              ? "引文字符偏移超出当前原文长度，已定位到文档起始处"
              : current
                ? DEFAULT_CHECK
                : `共 ${cited.length} 处引用`}
          </span>}
          {(source || text.data || sha || current) && <details className="reader-hash">
            <summary>资料详情</summary>
            {current && <div>当前引文：字符 {current[0]}–{current[1]}</div>}
            {source ? <span className="meta">{sourceMeta(source)}</span> : text.data?.retrieval_method ? <span className="meta">跨期 / 账号级资料 · {text.data.retrieval_method}</span> : null}
            {source ? <Permissions source={source} /> : fallbackPerms ? (
              <span className="meta">
                {(["store", "model_input", "display", "export"] as const)
                  .map((k) => `${PERMISSION_LABEL[k]}${fallbackPerms[k] ? "允许" : "禁止"}`)
                  .join(" · ")}
              </span>
            ) : null}
            {sha && <div>文件指纹 <span className="mono">sha256 {sha}</span></div>}
          </details>}
        </div>
      </div>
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
