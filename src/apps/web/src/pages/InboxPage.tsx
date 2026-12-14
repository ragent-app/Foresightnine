import { Menu } from "../ui/Menu";
import { Panel } from "../ui/Panel";
import { TaskPanel } from "../ui/TaskPanel";
import { Icon } from "../ui/icons";
import { createPortal } from "react-dom";
import { useMedia } from "../ui/media";
import { SourceCoverage } from "./SourceCoverage";
import { SupplyQuote } from "./SupplyQuote";
import { formatDateTimeWithOffset } from "../lib/format";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { checkCallAuditFilings } from "../api/callVerification";
import {
  pollRadarSweepOperation,
  useChangeInbox,
  useRadarHealth,
  useRadarSubscriptions,
  useRadarMutations,
  type ChangeInboxItem,
} from "../api/radar";
import { describeError } from "./research/errors";
import { useInboxMemory } from "../ui/AppLayout";
import { showToast } from "../ui/toast";

const IMPACT_LABELS: Record<string, string> = {
  critical: "重大风险 / 关键",
  high: "高影响",
  medium: "中等影响",
  low: "低影响",
};

const PILLAR_LABELS: Record<string, string> = {
  growth: "增长",
  margin: "利润率",
  cash_quality: "现金流质量",
  capital_allocation: "资本配置",
  valuation: "估值",
  risk: "风险治理",
};

const STATE_LABELS: Record<string, string> = {
  unread: "未读",
  pending: "待我决定",
  read: "已读",
  accepted: "已确认升级",
  dismissed_with_note: "已保留原判断",
};

const CHANNEL_LABELS: Record<string, string> = {
  v1_events: "SEC 重大事件",
  peer_relative: "同业估值偏离",
  governance_audit: "治理与资本配置",
  call_commitment_verify: "电话会承诺核验",
  supply_chain_readthrough: "供应链影响",
  earnings_delta: "财报变化",
};

function eventDate(item: ChangeInboxItem) {
  return eventTime(item).slice(0, 10);
}

function eventTime(item: ChangeInboxItem) {
  const value = item.disclosed_at || item.created_at;
  return value.length === 10 ? value : formatDateTimeWithOffset(value) || value;
}

function InboxCard({
  item,
  reader,
  grouped,
  sharedSummary,
  sharedContext,
  showQuestion,
  onDecide,
  busy,
}: {
  item: ChangeInboxItem;
  reader: { node: HTMLElement | null; active: boolean; select: () => void } | null;
  grouped: boolean;
  sharedSummary: boolean;
  sharedContext: boolean;
  showQuestion: boolean;
  onDecide: (action: "accept" | "keep_original" | "mark_read", note?: string) => void;
  busy: boolean;
}) {
  const { current: { expanded } } = useInboxMemory();
  const [reviewing, setReviewing] = useState(false);
  const changesLedger = item.has_confirmed_ledger || (item.topic_id && item.has_confirmed_ledger !== false && item.source_channel !== "call_commitment_verify");
  const [noteOpen, setNoteOpen] = useState(false);
  const [note, setNote] = useState("");
  const [quotesOpen, setQuotesOpen] = useState(false);
  const [v3aOpen, setV3aOpen] = useState(false);
  const [scOpen, setScOpen] = useState(false);
  const quotes = item.signal_envelope?.verbatim_quotes ?? [];
  const opportunity = item.scorecard_diff?.scenario_comparison as {
    candidate: string; alternative: string; price_date: string; horizon_months: number; spread_pp: string;
    driver: string; invalid_if: string;
  } | undefined;
  const scDiff =
    item.scorecard_diff && typeof item.scorecard_diff.supply_chain_readthrough === "object" && item.scorecard_diff.supply_chain_readthrough !== null
      ? (item.scorecard_diff.supply_chain_readthrough as {
          active?: boolean;
          kind?: string;
          previous_amount?: string;
          current_amount?: string;
          currency?: string;
          unit?: string;
          affected_weight_pct?: string;
          affected_security_ids?: string[];
          affected_holding_theses?: string[];
          portfolio_url?: string;
          evidence_quotes?: { role: string; accession: string; source_url: string; start: number; end: number; quote: string }[];
        })
      : null;
  const v3aDiff =
    item.scorecard_diff && typeof item.scorecard_diff.v3a_call_collision === "object" && item.scorecard_diff.v3a_call_collision !== null
      ? (item.scorecard_diff.v3a_call_collision as {
          headline?: string;
          badge_summary?: string;
          call_audit_url?: string | null;
          top_findings?: { severity?: string; title?: string; ledger_evidence?: string }[];
        })
      : null;
  const v3aAuditUrl =
    v3aDiff?.call_audit_url ||
    (item.topic_id && item.source_channel === "call_commitment_verify"
      ? `/research/${encodeURIComponent(item.topic_id)}?panel=call-audit`
      : null);

  const question = item.topic_question !== item.headline ? item.topic_question : null;
  const spendChange = scDiff && scDiff.active !== false && scDiff.previous_amount != null &&
    scDiff.current_amount != null && scDiff.currency && scDiff.unit
    ? <span className="event-delta">{scDiff.kind === "guidance" ? "客户支出指引" : "客户支出"}{" "}
        <b>{scDiff.previous_amount} → {scDiff.current_amount}</b> {scDiff.currency} {scDiff.unit}
      </span> : null;
  const exposure = scDiff?.affected_weight_pct == null ? "比例未知" : scDiff.affected_weight_pct + "%";
  const impact = [
    ...item.affected_pillars.map(p => PILLAR_LABELS[p]).filter(Boolean),
    ({positive:"正面影响",negative:"负面影响",mixed:"影响不一",neutral:""})[item.direction],
  ].filter(Boolean).join(" · ");
  const review = item.signal_envelope?.grounding_status === "needs_review" ||
    item.signal_envelope?.fail_safe_triggered || item.signal_envelope?.evidence_completeness === "insufficient_in_excerpt";
  const preview = <>
          <span className="sr-only">查看影响与复核</span>
          <span className="event-title">
            <span className="inbox-headline">{!sharedContext && item.symbol && !item.headline.includes(item.symbol)
              ? <span className="event-symbol">{item.symbol} </span> : null}{item.headline}</span>
            <span className={`${grouped ? "sr-only" : "inbox-impact"} impact-${item.impact_level}`}>
              {IMPACT_LABELS[item.impact_level] ?? item.impact_level}
            </span>
          </span>
          {opportunity?.candidate && opportunity.alternative && opportunity.spread_pp != null &&
            <span className="event-delta">基准情景 · {opportunity.candidate} 对 {opportunity.alternative} <b>{opportunity.spread_pp} 个百分点</b></span>}
          {spendChange}
          {scDiff?.active === false && <span className="event-impact">已撤回 · 风险解除</span>}
          {impact && !spendChange && scDiff?.active !== false && <span className="event-impact">{impact}</span>}
          {review && <span className="flag">证据待复核</span>}
          {showQuestion && question && <span className="inbox-summary">{question}</span>}
          {!sharedSummary && item.summary !== item.headline && <span className="inbox-summary">{item.summary}</span>}
          <span className={sharedContext ? "sr-only" : "inbox-card-head"}>
            <time className="inbox-date" dateTime={item.disclosed_at || item.created_at}>
              {eventDate(item)}
            </time>
            <span className={`${grouped ? "sr-only" : "inbox-state"} state-${item.review_state}`}>
              {STATE_LABELS[item.review_state] ?? item.review_state}
              {item.resulting_ledger_version ? ` · v${item.resulting_ledger_version}` : ""}
            </span>
          </span>
          {item.snapshot_id && item.pending_proposal_count ? <span className="flag">{item.pending_proposal_count} 项待确认</span> : null}
  </>;
  const body = <>
        {(reader || !showQuestion) && question && <p className="meta">{question}</p>}
        {reader && item.summary !== item.headline && <p className="event-lead">{item.summary}</p>}
        <div className="event-context">
          <div className="inbox-card-head event-byline">
            {CHANNEL_LABELS[item.source_channel] && <span className="inbox-channel">{CHANNEL_LABELS[item.source_channel]}</span>}
            <time className="inbox-date" dateTime={item.disclosed_at || item.created_at}>
              {item.disclosed_at ? "披露" : "收录"} {reader ? eventTime(item) : eventTime(item).slice(10).trim() || eventDate(item)}
            </time>
          </div>
          <div className="event-tools">
            {item.review_state === "unread" ? (
              <button
                type="button"
                className="icon-btn" title="标为已读" aria-label="标为已读"
                disabled={busy}
                onClick={() => onDecide("mark_read")}
              >
                <Icon name="readMail" size={20} /><span className="sr-only">标为已读</span>
              </button>
            ) : null}
            {item.topic_id ? (
              <Link
                className="inbox-link-btn" state={{ fromInbox: true }}
                to={
                  item.snapshot_id
                    ? `/research/${encodeURIComponent(item.topic_id)}?snapshot=${encodeURIComponent(item.snapshot_id)}${(item.pending_proposal_count ?? 0) > 0 ? "#snapshot-proposals" : ""}`
                    : (v3aAuditUrl ?? `/research/${encodeURIComponent(item.topic_id)}`)
                }
              >
                {item.source_channel === "call_commitment_verify"
                  ? "查看核验面板"
                  : item.snapshot_id
                    ? (item.pending_proposal_count ?? 0) > 0 ? "查看建议" : "查看对应对比快照"
                    : "查看依据"}
                <Icon name="chev" size={15} />
              </Link>
            ) : null}
          </div>
        </div>
        {item.snapshot_id ? (
          <div className="revision-links">
            {item.pending_proposal_count == null && <span>待确认数量未知，请查看对应版本。</span>}
            {item.topic_id ? <Link state={{ fromInbox: true }} to={`/research/${encodeURIComponent(item.topic_id)}`}>查看最新研究</Link> : null}
            {item.prior_revisions?.map(old => item.topic_id ? <div key={old.snapshot_id}>
              <Link state={{ fromInbox: true }} to={`/research/${encodeURIComponent(item.topic_id)}?snapshot=${encodeURIComponent(old.snapshot_id)}`}>
                查看更正前版本 · {formatDateTimeWithOffset(old.updated_at)}
              </Link>{" "}{STATE_LABELS[old.review_state]} {old.user_decision_note}
            </div> : null)}
            {item.topic_id && item.parent_snapshot_id ? (
              <> <Link state={{ fromInbox: true }} to={`/research/${encodeURIComponent(item.topic_id)}?snapshot=${encodeURIComponent(item.parent_snapshot_id)}`}>查看原判断与依据 <Icon name="chev" size={15} /></Link></>
            ) : null}
          </div>
        ) : null}
        {Array.isArray(item.scorecard_diff?.judgments) && item.scorecard_diff.judgments.length > 0 ? <div className="inbox-quotes-wrap">
          <strong>受影响的研究判断</strong>
          {(item.scorecard_diff.judgments as { judgment_id: string; symbol: string; statement: string; reason: string; review_required: boolean }[]).map(judgment =>
            <div key={judgment.judgment_id}>{judgment.symbol} · {judgment.statement}；{judgment.reason}{judgment.review_required ? " · 需要复核" : ""}</div>)}
          {item.topic_id && item.snapshot_id ? <Link state={{ fromInbox: true }} to={`/research/${encodeURIComponent(item.topic_id)}?snapshot=${encodeURIComponent(item.snapshot_id)}`}>查看判断版本与依据</Link> : null}
        </div> : null}
        {opportunity && item.topic_id && item.snapshot_id ? <div className="inbox-quotes-wrap">
          <strong>情景回报次序变化 · {opportunity.candidate} 与 {opportunity.alternative}</strong>
          <div>按 {opportunity.price_date} 的报价，在 {opportunity.horizon_months} 个月基准情景下，
            {opportunity.candidate} 领先 {opportunity.spread_pp} 个百分点。主要变化来自 {opportunity.driver}。</div>
          <div>{opportunity.invalid_if} 这只反映给定假设下的情景次序，不代表投资优势或推荐度变化。</div>
          <Link state={{ fromInbox: true }} to={`/research/${encodeURIComponent(item.topic_id)}?snapshot=${encodeURIComponent(item.snapshot_id)}`}>
            查看本次比较</Link>{" · "}
          <Link state={{ fromInbox: true }} to={`/research/${encodeURIComponent(item.topic_id)}#topic-tracking`}>管理持续跟踪</Link>
        </div> : null}
        {item.source_channel === "peer_relative" && typeof item.scorecard_diff?.compare_url === "string" ? (
          <div className="inbox-quotes-wrap">
            <Link className="peer-coord-link" to={String(item.scorecard_diff.compare_url)}>
              打开同业估值矩阵 <Icon name="chev" size={15} />
            </Link>
          </div>
        ) : null}

        {v3aDiff ? (
          <div className="inbox-quotes-wrap">
            <div className="v3a-inbox-strip">
              <button
                type="button"
                className="inbox-link-btn"
                onClick={() => setV3aOpen((v) => !v)}
              >
                {v3aOpen ? "收起电话会核验明细" : `查看电话会核验明细${v3aDiff.badge_summary ? `（${v3aDiff.badge_summary}）` : ""}`}
              </button>
              {v3aAuditUrl ? (
                <Link className="peer-coord-link" to={v3aAuditUrl}>
                  打开电话会核验面板 <Icon name="chev" size={15} />
                </Link>
              ) : null}
            </div>
            {v3aOpen && v3aDiff.top_findings && v3aDiff.top_findings.length > 0 ? (
              <ul className="inbox-quotes-list">
                {v3aDiff.top_findings.map((f, idx) => (
                  <li key={`v3a-f-${idx}`} className="inbox-quote-item">
                    <strong>{f.title}</strong>
                    {f.ledger_evidence ? <div className="quote-warn-note">{f.ledger_evidence}</div> : null}
                  </li>
                ))}
              </ul>
            ) : null}
          </div>
        ) : null}

        {scDiff ? (
          <div className="inbox-quotes-wrap" data-testid="sc-inbox-details">
            <div className="v3a-inbox-strip">
              <span className="inbox-pillar-chip">
                {scDiff.active === false
                  ? `已撤回 / 风险解除（涉及 ${exposure}）`
                  : `影响实盘持仓 ${exposure}（${(scDiff.affected_security_ids ?? []).join("、")}）`}
              </span>
              {scDiff.evidence_quotes && scDiff.evidence_quotes.length > 0 ? (
                <button
                  type="button"
                  className="inbox-link-btn"
                  onClick={() => setScOpen((v) => !v)}
                >
                  {scOpen ? "收起原文" : `查看原文（${scDiff.evidence_quotes.length} 条）`}
                </button>
              ) : null}
              <Link className="peer-coord-link" to={scDiff.portfolio_url || "/portfolio"}>
                查看组合敞口 <Icon name="chev" size={15} />
              </Link>
            </div>
            {scDiff.affected_holding_theses && scDiff.affected_holding_theses.length > 0 ? (
              <div className="quote-warn-note">
                关联持有理由：{scDiff.affected_holding_theses.join("；")}
              </div>
            ) : null}
            {scOpen && scDiff.evidence_quotes && scDiff.evidence_quotes.length > 0 ? (
              <ul className="inbox-quotes-list">
                {scDiff.evidence_quotes.map((q, idx) => <li key={idx} className="inbox-quote-item">
                  <SupplyQuote quote={q} />
                </li>)}
              </ul>
            ) : null}
          </div>
        ) : null}

        {(reader || scDiff || item.affected_pillars.some(p => !PILLAR_LABELS[p])) && item.affected_pillars.length > 0 ? (
          <div className="inbox-pillars">
            {item.affected_pillars.map((p) => (
              <span key={p} className="inbox-pillar-chip">
                {PILLAR_LABELS[p] ?? p}
              </span>
            ))}
          </div>
        ) : null}

        {item.skeptic_dissent ? (
          <div className="skeptic-callout">
            <strong>反方意见</strong>
            <span>{item.skeptic_dissent}</span>
          </div>
        ) : null}

        {quotes.length > 0 ? (
          <div className="inbox-quotes-wrap">
            <button
              type="button"
              className="inbox-link-btn"
              onClick={() => setQuotesOpen((v) => !v)}
            >
              {quotesOpen ? "收起原文引文" : `查看原文引文（${quotes.length} 条）`}
            </button>
            {quotesOpen ? (
              <ul className="inbox-quotes-list">
                {quotes.map((q, idx) => (
                  <li key={`${q.source_id}-${idx}`} className="inbox-quote-item">
                    <span className={`quote-verify ${q.verified ? "ok" : "warn"}`}>
                      {q.verified ? "原文已核验" : "待核验"}
                    </span>
                    <blockquote>“{q.quotation}”</blockquote>
                    {q.quote_context_warning ? (
                      <div className="quote-warn-note">语境提示：{q.quote_context_warning}</div>
                    ) : null}
                  </li>
                ))}
              </ul>
            ) : null}
          </div>
        ) : null}

        {item.user_decision_note ? (
          <div className="inbox-decision-note">我的复核备注：{item.user_decision_note}</div>
        ) : null}

        {reviewing && <div className="inbox-note-form">
          <p>确认后会根据这条变化更新判断并保留原版本。请先查看依据，核对受影响的假设。</p>
          <button type="button" className="btn primary" disabled={busy} onClick={() => {
            setReviewing(false);
            onDecide("accept");
          }}>确认更新判断</button>
          <button type="button" className="btn plain" onClick={() => setReviewing(false)}>取消</button>
        </div>}
        {noteOpen ? (
          <div className="inbox-note-form">
            <input
              type="text"
              className="inbox-input"
              value={note}
              onChange={(e) => setNote(e.target.value)}
              placeholder="填写保留原判断的原因或修订备注（可选）"
            />
            <button
              type="button"
              className="btn"
              disabled={busy}
              onClick={() => {
                onDecide("keep_original", note);
                setNoteOpen(false);
                setNote("");
              }}
            >
              确认保留原判断
            </button>
            <button type="button" className="btn plain" onClick={() => setNoteOpen(false)}>
              取消
            </button>
          </div>
        ) : null}

        <div className="inbox-actions">
          {!item.snapshot_id && item.review_state !== "accepted" ? (
            <button
              type="button"
              className="btn primary"
              disabled={busy}
              onClick={() => { if (changesLedger) { setNoteOpen(false); setReviewing(true); } else onDecide("accept"); }}
            >
              {changesLedger ? "更新判断" : item.topic_id && item.source_channel === "call_commitment_verify" ? "知晓并查看核验" : "确认知晓"}
            </button>
          ) : null}
          {!item.snapshot_id && item.review_state !== "dismissed_with_note" ? (
            <button
              type="button"
              className="btn"
              disabled={busy}
              onClick={() => { setReviewing(false); setNoteOpen((v) => !v); }}
            >
              保留原判断
            </button>
          ) : null}
        </div>
  </>;
  return (
    <article data-grouped={grouped || undefined} className={`inbox-card${item.review_state === "unread" ? " unread" : ""}`}>
      {reader ? <>
        <button type="button" className="event-row" aria-current={reader.active || undefined}
          aria-controls="inbox-reader" onClick={reader.select}>{preview}</button>
        {reader.active && reader.node && createPortal(
          <div className="inbox-reading" key={item.inbox_item_id}>
            <div className="inbox-card-head">{[item.symbol, IMPACT_LABELS[item.impact_level], STATE_LABELS[item.review_state]].filter(Boolean).join(" · ")}</div>
            <h2>{item.headline}</h2>
            {spendChange}
            {review && <span className="flag">证据待复核</span>}
            {body}
          </div>, reader.node)}
      </> : <details className="event-detail" open={expanded.has(item.inbox_item_id)} onToggle={event => {
        if (event.currentTarget.open) expanded.add(item.inbox_item_id);
        else expanded.delete(item.inbox_item_id);
      }}>
        <summary className="event-row">{preview}</summary>
        {body}
      </details>}
    </article>
  );
}

function groupDisclosures(items: ChangeInboxItem[]) {
  const groups = new Map<string, ChangeInboxItem[]>();
  for (const item of items) {
    const key = item.snapshot_id && item.topic_id && item.accession && item.source_channel === "earnings_delta"
      ? `filing-${item.cik}-${item.accession}` : item.inbox_item_id;
    const group = groups.get(key);
    if (group) group.push(item);
    else groups.set(key, [item]);
  }
  const disclosures = Array.from(groups, ([key, rows]) => ({
    key, rows, section: rows.some(i => i.pending_proposal_count) ? "待我决定" :
      rows.some(i => ["critical", "high"].includes(i.impact_level)) ? "重要变化" : "日常摘要",
  })).sort((a,b) => ["待我决定","重要变化","日常摘要"].indexOf(a.section) - ["待我决定","重要变化","日常摘要"].indexOf(b.section));
  // Preserve disclosure and decision groups. Only consecutive, equivalent rows may share a label.
  const runs: { label: string; section: string; items: typeof disclosures }[] = [];
  for (const group of disclosures) {
    const item = group.rows[0]!;
    const label = group.rows.length === 1 && !item.pending_proposal_count && !item.resulting_ledger_version &&
      item.impact_level !== "critical" && (item.review_state === "read" || item.review_state === "unread")
      ? (IMPACT_LABELS[item.impact_level] ?? item.impact_level) + " · " + STATE_LABELS[item.review_state]
      : "";
    const previous = runs.at(-1);
    if (label && previous?.label === label && previous.section === group.section) previous.items.push(group);
    else runs.push({ label, section: group.section, items: [group] });
  }
  return runs;

}

export function InboxPage() {
  const navigate = useNavigate();
  const memory = useInboxMemory();
  const listRef = useRef<HTMLDivElement>(null);
  const split = useMedia("(min-width: 1120px)");
  const [reader, setReader] = useState<HTMLElement | null>(null);
  const [selected, select] = useState(memory.current.selected);
  const [stateFilter, setStateFilter] = useState(memory.current.state);
  const [impactFilter, setImpactFilter] = useState(memory.current.impact);
  const [symbolFilter, setSymbolFilter] = useState(memory.current.symbol);
  const [manage, setManage] = useState(false);
  const [removing, setRemoving] = useState(false);
  const subscriptionInput = useRef<HTMLInputElement>(null);
  const [draft, setDraft] = useState<{state: string; impact: string; symbol: string} | null>(null);
  const filtered = stateFilter !== "all" || impactFilter !== "all" || Boolean(symbolFilter.trim());
  const [newSymbol, setNewSymbol] = useState("");
  const [activeSweepOp, setActiveSweepOp] = useState<string | null>(null);
  const v3aCheckedRef = useRef(false);

  const health = useRadarHealth();
  const subs = useRadarSubscriptions();
  const inbox = useChangeInbox({
    state: stateFilter,
    impact: impactFilter,
    symbol: symbolFilter,
  });
  const mutations = useRadarMutations();
  const loaded = Boolean(inbox.data);
  const active = inbox.data?.items.find(item => item.inbox_item_id === selected) ?? inbox.data?.items[0];
  const showReader = split && Boolean(active);
  useLayoutEffect(() => {
    if (reader) reader.scrollTop = 0;
  }, [reader, active?.inbox_item_id]);
  useLayoutEffect(() => {
    const scroll = listRef.current?.closest(".tool-scroll");
    if (!scroll || !loaded) return;
    // Removing the mobile navigation increases the scroller height and clamps
    // scrollTop before route cleanup. Remember the position while it is visible.
    const remember = () => { memory.current.top = scroll.scrollTop; };
    scroll.scrollTop = memory.current.top;
    scroll.addEventListener("scroll", remember, { passive: true });
    return () => scroll.removeEventListener("scroll", remember);
  }, [memory, loaded]);
  useEffect(() => {
    Object.assign(memory.current, { state: stateFilter, impact: impactFilter, symbol: symbolFilter });
  }, [memory, stateFilter, impactFilter, symbolFilter]);

  // Opportunistic 30m-cooldown V3a delayed-10-Q check when visiting /inbox with active call_commitment_verify subscriptions
  useEffect(() => {
    if (v3aCheckedRef.current || !subs.data || subs.data.length === 0) return;
    const hasCallSub = subs.data.some(
      (s) => s.enabled && Array.isArray(s.watched_channels) && s.watched_channels.includes("call_commitment_verify"),
    );
    if (!hasCallSub) return;
    v3aCheckedRef.current = true;
    const storageKey = "v3a_inbox_check_filings_at";
    try {
      const prev = Number(window.sessionStorage.getItem(storageKey) || "0");
      if (Number.isFinite(prev) && Date.now() - prev < 30 * 60 * 1000) return;
      window.sessionStorage.setItem(storageKey, String(Date.now()));
    } catch {
      // sessionStorage unavailable
    }
    void checkCallAuditFilings({})
      .then((res) => {
        if (res.triggered_ciks.length > 0) {
          showToast(`检测到 ${res.triggered_ciks.length} 家关注公司的新 10-Q/10-K，已更新电话会承诺核验。`);
          void inbox.refetch();
          void health.refetch();
        }
      })
      .catch(() => undefined);
  }, [subs.data, inbox, health]);

  useEffect(() => {
    if (!activeSweepOp) return;
    let cancelled = false;
    const timer = window.setInterval(async () => {
      try {
        const res = await pollRadarSweepOperation(activeSweepOp);
        if (cancelled) return;
        if (res.operation.status === "completed") {
          setActiveSweepOp(null);
          const created = res.sweep?.inbox_items_created ?? 0;
          const revised = res.sweep?.inbox_items_updated ?? 0;
          const failed = res.sweep?.topic_delivery?.failed ?? 0;
          const degraded = (res.sweep?.degraded_count ?? 0) + (res.sweep?.error_count ?? 0);
          const note = failed ? `，${failed} 项研究更新失败` : "";
          const status = degraded ? `，${degraded} 家公司监控有缺口` : "";
          showToast(`巡检结束，新增 ${created} 条，更正 ${revised} 条${note}${status}。`);
          void health.refetch();
          void subs.refetch();
          void inbox.refetch();
        } else if (res.operation.status === "failed") {
          setActiveSweepOp(null);
          showToast(`巡检失败：${res.error?.message ?? "请稍后重试"}`, { tone: "error" });
        }
      } catch {
        // transient poll error ignored until next tick
      }
    }, 4000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [activeSweepOp, health, subs, inbox]);

  const handleAddSub = () => {
    const trimmed = newSymbol.trim().toUpperCase();
    if (!trimmed || mutations.createSubscription.isPending) return;
    const isCik = /^\d+$/.test(trimmed);
    mutations.createSubscription.mutate(
      isCik ? { cik: trimmed } : { symbol: trimmed },
      {
        onSuccess: (created) => {
          setNewSymbol("");
          showToast(`已开启 ${created.symbol ?? created.cik} 的 SEC 披露跟踪`);
        },
        onError: (err) => showToast(describeError(err), { tone: "error" }),
      },
    );
  };

  const handleCheckNow = () => {
    mutations.checkNow.mutate(
      {},
      {
        onSuccess: (op) => {
          setActiveSweepOp(op.operation_id);
          showToast("已开始检查最新披露，有重要变化时会加入收件箱。");
        },
        onError: (err) => showToast(describeError(err), { tone: "error" }),
      },
    );
  };

  const hasErrors = (health.data?.error_count ?? 0) > 0 || (health.data?.degraded_count ?? 0) > 0;

  const showHealth = hasErrors || !inbox.data?.items.length;

  return (
    <div className="inbox-page updates" ref={listRef}>
      <header className="inbox-header">
        <h1 className="inbox-title">更新</h1>
        <div className="inbox-header-actions bar-cluster material">
          <button type="button" className="icon-btn" aria-label="筛选" title="筛选" aria-expanded={!!draft} onClick={() => setDraft({state: stateFilter, impact: impactFilter, symbol: symbolFilter})}><Icon name="filter" size={20} /></button>
          <button type="button" className="icon-btn" aria-label="管理监控" title="管理监控" aria-expanded={manage} onClick={() => setManage(!manage)}><Icon name="bell" size={20} /></button>
        </div>
      </header>
      <section className={`radar-health-bar${hasErrors ? " has-warning" : ""}`} aria-label="监控健康状态">
        {health.isError ? (
          <div className="inline-error" role="alert">暂时无法确认是否有更新，待复核数量未知。
            <button className="btn" onClick={() => void health.refetch()}>重试</button>
          </div>
        ) : !health.data ? <span role="status">正在检查监控状态…</span> : (
          <div className="radar-health-stats">
            {(showHealth || !health.data.enabled_subscriptions) && <span>正在跟踪 <strong>{health.data.enabled_subscriptions}</strong> 家公司</span>}
            {hasErrors && <span>正常 {health.data.healthy_count}</span>}
            {health.data.degraded_count > 0 ? <span className="health-warn">部分降级 {health.data.degraded_count}</span> : null}
            {health.data.error_count > 0 ? <span className="health-err">监控故障 {health.data.error_count}</span> : null}
            {(stateFilter === "pending" || (inbox.data?.pending_decision_count ?? health.data.pending_decision_count ?? 0) > 0) && <button type="button" className="link" aria-pressed={stateFilter === "pending"}
              onClick={() => setStateFilter(stateFilter === "pending" ? "all" : "pending")}>
              待我决定 <strong>{inbox.data?.pending_decision_count ?? health.data.pending_decision_count ?? "—"}</strong></button>}
            {showHealth && health.data.last_checked_at ? <span>最近检查 {formatDateTimeWithOffset(health.data.last_checked_at)}</span> : null}
          </div>
        )}
      </section>

      <SourceCoverage inbox checks={health.data?.subscriptions?.flatMap(sub => sub.enabled ? sub.source_checks ?? [] : []) ?? []} />
      {subs.isError ? <div className="inline-error" role="alert">监控列表未能加载。<button className="btn" onClick={() => void subs.refetch()}>重试</button></div> : null}
      {manage && <Panel expanded title="管理监控" onClose={() => { setManage(false); setRemoving(false); }}
        headerAction={!!subs.data?.length && <button className="link monitor-edit" type="button"
          onClick={() => setRemoving(!removing)}>{removing ? "完成" : "编辑"}</button>}>
        <div className="task-editor">
          <form className="radar-add-form" onSubmit={e => { e.preventDefault(); handleAddSub(); }}>
            <input type="text" className="inbox-input" value={newSymbol}
              onChange={e => setNewSymbol(e.target.value)} placeholder="美股代码或 CIK"
              ref={subscriptionInput} aria-label="添加监控公司" />
            <button type="submit" className="link" disabled={mutations.createSubscription.isPending || !newSymbol.trim()}>添加</button>
          </form>
          {subs.isError && <button className="link" onClick={() => void subs.refetch()}>重新加载监控列表</button>}
          {!!subs.data?.length && <section className="monitor-list" aria-label="已订阅公司">
            {subs.data.map(s => {
              const name = s.symbol ?? s.cik;
              const busy = mutations.patchSubscription.isPending || mutations.deleteSubscription.isPending;
              return <div key={s.subscription_id} className="monitor-row">
                <div><strong>{name}</strong>
                  {s.health_status !== "healthy" && s.enabled && <div className="health-warn">
                    {s.last_error ? <details>
                      <summary>{s.health_status === "degraded" ? "部分披露待补查" : "监控异常"}</summary>
                      {s.last_error}
                    </details> : s.health_status === "degraded" ? "部分披露待补查" : "监控异常"}
                  </div>}
                </div>
                {removing ? <Menu triggerClassName="link" trigger="移除" label={`移除监控 ${name}`}
                  items={[{key: "remove", label: `移除 ${name}`, destructive: true, disabled: busy,
                    onSelect: () => mutations.deleteSubscription.mutate(s.subscription_id, {
                      onSuccess: () => { if (subs.data?.length === 1) setRemoving(false); },
                    })}]} /> :
                  <label className="switch">
                    <input role="switch" type="checkbox" aria-label={`监控 ${name}`} checked={s.enabled} disabled={busy}
                      onChange={() => mutations.patchSubscription.mutate({id: s.subscription_id, patch: {enabled: !s.enabled}})} />
                    <span />
                  </label>}
              </div>;
            })}
          </section>}
          {mutations.patchSubscription.error && <p role="alert">{describeError(mutations.patchSubscription.error)}</p>}
          {mutations.deleteSubscription.error && <p role="alert">{describeError(mutations.deleteSubscription.error)}</p>}
          <div>
            <button type="button" className="link" disabled={mutations.checkNow.isPending || Boolean(activeSweepOp)}
              onClick={handleCheckNow}>{activeSweepOp || mutations.checkNow.isPending ? "正在检查…" : "检查最新披露"}</button>
            {health.data?.last_checked_at && <div className="meta">最近检查 {formatDateTimeWithOffset(health.data.last_checked_at)}</div>}
          </div>
        </div>
      </Panel>}
      {filtered ? <div className="filter-summary">
        {[STATE_LABELS[stateFilter], IMPACT_LABELS[impactFilter], symbolFilter.trim()].filter(Boolean).join(" · ")}
        <button className="link" onClick={() => { setStateFilter("all"); setImpactFilter("all"); setSymbolFilter(""); }}>清除筛选</button>
      </div> : null}
      {draft && <TaskPanel title="筛选更新" action="应用" onClose={() => setDraft(null)} onSubmit={() => {
        setStateFilter(draft.state);
        setImpactFilter(draft.impact);
        setSymbolFilter(draft.symbol.trim().toUpperCase());
        setDraft(null);
      }}>
        <div className="task-group">
          <label>复核状态<select aria-label="复核状态" value={draft.state} onChange={e => setDraft({...draft, state: e.target.value})}>
              <option value="all">全部</option>
              <option value="pending">待我决定（含已读）</option>
              <option value="unread">仅未读</option>
              <option value="accepted">已确认升级</option>
              <option value="dismissed_with_note">已保留原判断</option>
              <option value="read">已读</option>
          </select></label>
          <label>影响级别<select aria-label="影响级别" value={draft.impact} onChange={e => setDraft({...draft, impact: e.target.value})}>
              <option value="all">全部</option>
              <option value="critical">关键 / 重大风险</option>
              <option value="high">高影响</option>
              <option value="medium">中等影响</option>
              <option value="low">低影响</option>
          </select></label>
          <label>股票代码<input type="search" aria-label="按代码筛选" value={draft.symbol} placeholder="全部"
            onChange={e => setDraft({...draft, symbol: e.target.value})} /></label>
        </div>
      </TaskPanel>}

      <div className="inbox-collection" data-split={showReader || undefined}>
      <section className="inbox-list" aria-label="变化条目">
        {inbox.isLoading ? <div className="inbox-empty">正在加载变化收件箱…</div> : null}
        {inbox.isError ? <div className="inbox-empty" role="alert">收件箱加载失败。<button className="btn" onClick={() => void inbox.refetch()}>重新加载</button></div> : null}
        {!inbox.isError && inbox.data && inbox.data.items.length === 0 ? (
          <div className="inbox-empty">
            {health.isError || subs.isError || hasErrors ? "当前列表为空，部分监控状态尚未核实。"
              : !health.data ? "正在核对监控状态…"
              : stateFilter !== "all" || impactFilter !== "all" || symbolFilter.trim() ? "没有符合当前筛选条件的记录。"
              : !health.data.enabled_subscriptions ? <>还没有开启监控。
                {!manage && <button type="button" className="btn primary" onClick={() => {
                  setManage(true);
                  requestAnimationFrame(() => subscriptionInput.current?.focus());
                }}>添加监控公司</button>}</>
              : "目前没有需要显示的变化。"}
          </div>
        ) : null}
        {groupDisclosures(inbox.data?.items ?? []).map(({ label, items, section }, index, groups) => {
          const grouped = items.length > 1;
          const first = items[0]!.rows[0]!;
          const sharedSummary = grouped && !!first.summary &&
            items.every(({ rows }) => rows.every(row => row.summary === first.summary && row.headline !== first.summary));
          const sharedContext = grouped && items.every(({ rows }) => {
            const entry = rows[0]!;
            return entry.symbol === first.symbol && Boolean(entry.disclosed_at) === Boolean(first.disclosed_at) &&
              eventDate(entry) === eventDate(first);
          });
          const headlines = new Set(items.map(group => group.rows[0]!.headline));
          return <div key={items[0]!.key} className="event-run">
            {section !== groups[index - 1]?.section && <h2 className="inbox-headline">{section}</h2>}
            {grouped && <div className="event-group">
              <span>{first.impact_level === "high" ? STATE_LABELS[first.review_state] : label} {items.length} 条</span>
              {sharedContext && <span>{[first.symbol, eventDate(first)].filter(Boolean).join(" · ")}</span>}
            </div>}
            {sharedSummary
              ? <p className="event-shared">{first.summary}</p> : null}
            <div className={grouped ? "event-group-items" : undefined}>
              {items.map(({ key, rows }) => {
                const cards = rows.map(item => (
                  <InboxCard
                    key={item.inbox_item_id}
                    item={item}
                    grouped={grouped}
                    sharedSummary={sharedSummary}
                    sharedContext={sharedContext}
                    showQuestion={rows.length > 1 || headlines.size < items.length}
                    reader={showReader ? {
                      node: reader,
                      active: item.inbox_item_id === active?.inbox_item_id,
                      select: () => {
                        memory.current.selected = item.inbox_item_id;
                        select(item.inbox_item_id);
                      },
                    } : null}
                    busy={mutations.decideInboxItem.isPending}
                    onDecide={(action, user_note) => {
                      const v3aObj =
                        item.scorecard_diff && typeof item.scorecard_diff.v3a_call_collision === "object" && item.scorecard_diff.v3a_call_collision !== null
                          ? (item.scorecard_diff.v3a_call_collision as { call_audit_url?: string | null })
                          : null;
                      const targetAuditUrl =
                        v3aObj?.call_audit_url ||
                        (item.topic_id && item.source_channel === "call_commitment_verify"
                          ? `/research/${encodeURIComponent(item.topic_id)}?panel=call-audit`
                          : null);
                      mutations.decideInboxItem.mutate(
                        {
                          inboxItemId: item.inbox_item_id,
                          action,
                          ...(item.snapshot_id ? { expected_snapshot_id: item.snapshot_id } : { expected_version: item.expected_version ?? 0, expected_item_updated_at: item.updated_at }),
                          ...(user_note !== undefined ? { user_note } : {}),
                        },
                        {
                          onSuccess: (res) => {
                            showToast(
                              res.new_ledger
                                ? `已确认并将假设台账升级至 v${res.new_ledger.version}`
                                : "已更新复核状态",
                            );
                            if (
                              action === "accept" &&
                              !item.has_confirmed_ledger &&
                              item.source_channel === "call_commitment_verify" &&
                              targetAuditUrl
                            ) {
                              navigate(targetAuditUrl);
                            }
                          },
                          onError: (err) => showToast(describeError(err), { tone: "error" }),
                        },
                      );
                    }}
                  />
                ));
                return <div key={key}>
                  {rows.length < 2 ? cards[0] : <details open className="event-detail">
                  <summary>{rows[0]?.symbol} · 同一份披露影响 {rows.length} 项研究</summary>
                  {cards}
                </details>}</div>;
              })}
            </div>
          </div>;
        })}
      </section>
      {showReader && <section id="inbox-reader" ref={setReader} aria-label="更新详情" tabIndex={0} />}
      </div>
    </div>
  );
}
