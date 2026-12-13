import { ResearchSun } from "../../ui/ResearchSun";
import { useTableLayout } from "../../ui/useTableLayout";
import type { ResearchV2 } from "@foresightnine/contracts";
import { useCallback, useId, useMemo, useRef, useState, type ReactNode, type Ref } from "react";
import { Link } from "react-router-dom";
import type { ProgressEvent, RecoveryStatus, ResearchClaim } from "../../api/types";
import { formulaLabel, gapText, isSystemReason, modelPhaseLabel, PENDING_REVIEW_REASON, recoveryReasonLabel, reviewReasonText, toolLabel, turnReasonLabel, VERIFY_NOTE } from "../../lib/copy";
import { displayTurnNumber, formatClock, formatDuration, formatInteger, formatQuantity, turnStamp } from "../../lib/format";
import { answerSummary, claimRole, parseAttributions, parseTurnEvents, partialSummary, ROLE_LABEL, toolStepCount, turnCharts, turnContent, turnDurationMs, unansweredInterruption } from "../../lib/research";
import { Disclosure } from "../../ui/controls";
import { Icon } from "../../ui/icons";
import { ClaimRefContext, extractReferencedChartIds, extractReferencedTableIds, MarkdownContent, type ClaimRefs } from "../../ui/MarkdownContent";
import { useNow } from "../../ui/media";
import { Menu, type MenuEntry } from "../../ui/Menu";
import { showToast } from "../../ui/toast";
import { answerMarkdown, markdownToPlain } from "../../lib/answerCopy";
import { copyText } from "../../lib/clipboard";
import { CitationButton } from "./Citation";
import { AttributionLine, EvidenceViews, evidenceAlert, evidenceSection } from "./EvidenceViews";
import { answerBody, cellText, columnHeader, draftNote, keyCalculations, shortPeriod, tableLayout } from "../../lib/answerBody";
import { ChartCard } from "./charts/ChartCard";
import { LiveDraftPreview, useHasDraft } from "./LiveStreamView";
import { liveStages, sourceHosts } from "../../lib/liveStages";
import { SiteIcons } from "../../ui/SiteIcon";
import { QuestionParts } from "./QuestionParts";
import { ProcessTimeline } from "./ProcessTimeline";
import { LIVE_TURN, useTopicView, type LiveRun } from "./context";

export interface TurnActions {
  recovery: RecoveryStatus | undefined;
  checking: boolean;
  busy: boolean;
  locked: boolean;
  error: string | null;
  onContinue: () => void;
  onDeliver: () => void;
  onAskAgain: () => void;
  onAddSources: () => void;
  /**
   * False when the turn already ends with the model's own submission: re-delivering it
   * republishes the same content (362 acceptance), so it is not offered.
   */
  deliverable: boolean;
}

/** A key number's caption: the formula, then its span (month-day only when the dates share a year). */
export function statCaption(calc: ResearchV2.ResearchCalculation): { name: string; when: string } {
  const periods = [...new Set(calc.inputs.map((input) => input.period).filter((p): p is string => Boolean(p)).map(shortPeriod))];
  const dated = periods.length > 0 && periods.every((period) => /^\d{4}-\d{2}-\d{2}$/.test(period));
  const sameYear = dated && new Set(periods.map((p) => p.slice(0, 4))).size === 1;
  const when = dated ? [...periods].sort().map((p) => (sameYear ? p.slice(5) : p)).join(" → ") : periods.join(" 对 ");
  return { name: formulaLabel(calc.formula_id), when };
}

export function calculationTitle(calc: ResearchV2.ResearchCalculation): string {
  const periods = [...new Set(calc.inputs.map((input) => input.period).filter((p): p is string => Boolean(p)).map(shortPeriod))];
  const name = formulaLabel(calc.formula_id);
  // Dated periods read as a span, earliest first; other labels keep the formula's input order.
  const dated = periods.every((period) => /^\d{4}-\d{2}-\d{2}$/.test(period));
  if (periods.length === 0) return name;
  return dated ? `${name} · ${[...periods].sort().join(" → ")}` : `${name} · ${periods.join(" 对 ")}`;
}

function PartialNotesBlock({ notes }: { notes: string }) {
  const trimmed = notes.trim();
  if (!trimmed) return null;
  const label = "过程与缺口说明（未核实线索与建议，非正式结论）";
  return (
    <Disclosure summary={label} defaultOpen>
      <div className="callout-lite ok" role="note" aria-label={label}>
        <div className="field">
          <MarkdownContent content={trimmed} variant="notes" />
        </div>
      </div>
    </Disclosure>
  );
}

export function TurnStamp({ number, iso }: { number: number; iso: string }) {
  return <div className="stamp">{turnStamp(number, iso)}</div>;
}

async function copyWithToast(text: string, done: string): Promise<boolean> {
  const ok = await copyText(text);
  showToast(ok ? done : "无法访问剪贴板", { tone: ok ? "info" : "error" });
  return ok;
}

/** Keep the verbatim prompt and its tools reachable, including with touch and keyboard. */
export function AskBubble({ text, focusLabel, tools }: { text: string; focusLabel?: string | null; tools?: ReactNode }) {
  return (
    <div className="ask-wrap">
      <div className="ask" tabIndex={0} dir="auto">
        {focusLabel ? <span className="focus-ref">{focusLabel}</span> : null}{text}
      </div>
      <div className="ask-tools">
        {tools}
        <button type="button" className="icon-btn tool" aria-label="复制问题" title="复制问题" onClick={() => void copyWithToast(text, "已复制问题")}>
          <Icon name="copy" size={18} />
        </button>
      </div>
    </div>
  );
}

/** Edit-and-resend in place of the bubble: Ctrl/⌘+Enter sends, Esc cancels. */
export function AskEditor({ initial, onDone }: { initial: string; onDone: (question: string | null) => void }) {
  const [value, setValue] = useState(initial);
  const ready = value.trim().length > 0;
  return (
    <div className="ask-wrap ask-editing">
      <div className="ask-edit">
        <textarea
          aria-label="编辑问题"
          value={value}
          autoFocus
          rows={3}
          onChange={(event) => setValue(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Escape") { event.preventDefault(); onDone(null); }
            if (event.key === "Enter" && (event.metaKey || event.ctrlKey) && !event.nativeEvent.isComposing && ready) { event.preventDefault(); onDone(value.trim()); }
          }}
        />
        <div className="actions-row">
          <button type="button" className="btn plain" onClick={() => onDone(null)}>取消</button>
          <button type="button" className="btn primary" disabled={!ready} onClick={() => onDone(value.trim())}>发送</button>
        </div>
      </div>
    </div>
  );
}

/** Extra answer actions supplied by the page (regenerate, fork); copying is always available. */
export interface AnswerTools {
  primary?: ReactNode;
  menu?: MenuEntry[];
}

function missingParts(turn: ResearchV2.ResearchTurn): string[] {
  return (turn.question_parts ?? [])
    .filter((part) => part.status !== "answered")
    .map((part) => {
      const reason = reviewReasonText(part.reason, part.status);
      if (reason) return `${part.question}：${reason}`;
      return part.status === "partial" ? `${part.question}：只回答了一部分` : part.question;
    });
}

function RecoveryActions({ actions }: { actions: TurnActions }) {
  return (
    <div className="actions">
      <button type="button" className="btn" disabled={actions.locked} onClick={actions.onAskAgain}>重新提问</button>
      <Menu label="更多" trigger="更多" triggerClassName="btn" items={[
        { key: "add", label: "添加资料", icon: "plus", onSelect: actions.onAddSources, disabled: actions.locked },
      ]} />
    </div>
  );
}

/**
 * What is still missing comes first, in plain words; the technical stop reason only shows when the
 * run was cut short (a model that submitted its result is not a reason the user can act on).
 */
export function GapCallout({ turn, actions, tone }: { turn: ResearchV2.ResearchTurn; actions: TurnActions | null; tone: "partial" | "completed" }) {
  const gaps = turn.gaps ?? [];
  const parts = tone === "partial" ? missingParts(turn) : [];
  const needsMarketKey = gaps.some((gap) => gap.code === "market_data_key_required");
  if (turn.lifecycle_status === "completed" || turn.lifecycle_status === "stopped") {
    // Only the writer's own stated limitation reads next to the answer; system gaps and run notes
    // are listed with the missing parts.
    const stated = statedLimit(turn);
    if (!stated && !needsMarketKey) return null;
    return <div className="meta" role="note" aria-label="结论适用范围">
      {stated ? <p>{stated.message}</p> : null}
      {needsMarketKey && <Link className="link" to="/settings?tab=data">前往设置，添加自己的 Twelve Data key</Link>}
    </div>;
  }
  if (tone === "completed" && gaps.length === 0) return null;
  const lines = [...parts, ...gaps.map((gap) => gapText(gap))];
  const shown = lines.slice(0, 3);
  const hidden = lines.length - shown.length;
  const explained = turn.reason !== "submitted" || Boolean(turn.stopping_note?.trim());
  const stopReason = tone === "partial" && explained ? turnReasonLabel(turn.reason, turn.stopping_note) : null;
  const recoveryReason = tone === "partial" && actions?.recovery?.reason
    ? recoveryReasonLabel(actions.recovery.reason)
    : null;
  return (
    <div className="callout" role="note">
      <span className="h">
        <span>{tone === "partial" ? "研究限制" : "仍有缺口"}</span>
        {parts.length > 0 ? <span className="h-count">还差 {parts.length} 项</span> : null}
      </span>
      {shown.length > 0 ? (
        <ul>
          {shown.map((line, index) => <li key={index}>{line}</li>)}
        </ul>
      ) : null}
      {hidden > 0 ? <span className="why">另有 {hidden} 项，在研究记录里查看。</span> : null}
      {needsMarketKey ? (
        <span className="why" data-hint="market-data-key">
          想要行情数据？<Link className="link" to="/settings?tab=data">前往设置，添加自己的 Twelve Data key</Link>
        </span>
      ) : null}
      {stopReason ? <span className="why">{stopReason}</span> : null}
      {recoveryReason ? <span className="why">{recoveryReason}</span> : null}
      {tone === "partial" && actions ? <RecoveryActions actions={actions} /> : null}
    </div>
  );
}

function StatLine({ calculations, turnId }: { calculations: readonly ResearchV2.ResearchCalculation[]; turnId: string }) {
  const view = useTopicView();
  if (calculations.length === 0) return null;
  return (
    <div className="stats">
      {calculations.map((calc) => {
        const quantity = formatQuantity(calc.value, calc.unit, calc.currency);
        return (
          <button key={calc.calculation_id} type="button" className="stat" onClick={() => view.openPanel({ kind: "calculation", turnId, calculationId: calc.calculation_id })}>
            {calc.legacy_unit_warning || calc.result_status === "mismatch" ?
              <b className="metric-warning">待复核</b> :
              <b>{quantity.value}{quantity.unit ? <small> {quantity.unit}</small> : null}</b>}
            <span title={calculationTitle(calc)}>
              <span className="stat-name">{statCaption(calc).name}</span>
              {statCaption(calc).when ? <span className="stat-when">{statCaption(calc).when}</span> : null}
            </span>
          </button>
        );
      })}
    </div>
  );
}

/** Usage and per-attempt accounting; shown in the record panel, not under the answer. */
export function TurnUsage({ turn, calls = [] }: { turn: ResearchV2.ResearchTurn; calls?: Extract<ProgressEvent, { kind: "model" }>[] }) {
  const usage = turn.usage;
  const duration = turnDurationMs(turn);
  const estimated = usage.reported_tokens == null && usage.usage_status === "partial_unknown";
  return (
    <details className="turn-usage" open={estimated || Boolean(usage.unknown_usage_calls)}>
      <summary>
        本轮用量
        {duration != null && duration >= 0 && <span className="meta">用时 {formatDuration(duration)}</span>}
      </summary>
      <dl className="usage-facts">
        <div><dt>模型调用</dt><dd>{formatInteger(usage.model_calls)} 次</dd></div>
        {usage.search_calls > 0 ? <div><dt>搜索</dt><dd>{formatInteger(usage.search_calls)} 次</dd></div> : null}
        <div>
          <dt>{usage.reported_tokens != null ? "已回执用量" : "总用量"}</dt>
          <dd>{estimated && "约 "}{formatInteger(usage.reported_tokens ?? usage.total_tokens)} Token</dd>
        </div>
        {usage.reported_tokens != null && Boolean(usage.unknown_usage_calls) ? <>
          <div><dt>用量未知</dt><dd>{usage.unknown_usage_calls} 次</dd></div>
          {usage.reserved_estimate_tokens != null ?
            <div><dt>预留估算</dt><dd>{formatInteger(usage.reserved_estimate_tokens)} Token</dd></div> : null}
        </> : null}
      </dl>
      {estimated && <p className="note">部分调用用量未知，已按预留额度计入。</p>}
      {calls.length > 0 && <table className="usage-calls" aria-label="各次模型调用">
        <thead><tr><th scope="col">调用</th><th scope="col">输入 Token</th><th scope="col">输出 Token</th></tr></thead>
        <tbody>{calls.map((call, index) => <tr key={index}>
          <th scope="row">{index + 1}{call.settlement === "unknown" && <span className="meta"> · 未结算</span>}</th>
          {call.input_tokens == null && call.output_tokens == null
            ? <td colSpan={2}>{call.usage == null ? "用量未知" : `合计 ${formatInteger(call.usage)}`}</td>
            : <><td>{call.input_tokens == null ? "未知" : formatInteger(call.input_tokens)}</td>
              <td>{call.output_tokens == null ? "未知" : formatInteger(call.output_tokens)}</td></>}
        </tr>)}</tbody>
      </table>}
      {turn.attempts?.length ? (
        <Disclosure summary="每次执行的用量和成果">
          <ol>{turn.attempts.map((attempt, index) => (
            <li key={attempt.operation_id}>
              <strong>{index === 0 ? "首次执行" : `续跑 ${index}`}</strong>
              <p>{attempt.model_calls} 次模型调用 · {attempt.search_calls} 次搜索
              {attempt.elapsed_seconds != null && ` · ${formatDuration(attempt.elapsed_seconds * 1000)}`}
              {attempt.reported_tokens != null && ` · 已回执 ${formatInteger(attempt.reported_tokens)} Token`}
              {Boolean(attempt.unknown_usage_calls) && ` · ${attempt.unknown_usage_calls} 次用量未知`}
              {attempt.reserved_estimate_tokens != null && attempt.reserved_estimate_tokens > 0 && ` · 预留估算 ${formatInteger(attempt.reserved_estimate_tokens)} Token`}
              </p>
              <div>新增事实 {attempt.new_facts} 条、计算 {attempt.new_calculations} 项、主张 {attempt.new_claims} 条，新回答 {attempt.answered_parts} 项。{turnReasonLabel(attempt.reason)}</div>
            </li>
          ))}</ol>
          <p className="note">实际费用未取得供应商账单。</p>
        </Disclosure>
      ) : null}
    </details>
  );
}

function ClaimList({ claims, showRole, className = "claims" }: { claims: readonly ResearchClaim[]; showRole: boolean; className?: string }) {
  const view = useTopicView();
  if (claims.length === 0) return null;
  return (
    <ul className={className}>
      {claims.map((claim) => {
        const role = claimRole(claim);
        const claimId = claim.claim_id ?? "";
        return (
          <li key={claimId || claim.text} id={claimId ? `claim-${claimId}` : undefined}>
            {showRole ? <span className={`role ${role}`}>{ROLE_LABEL[role]}</span> : null}
            <span>
              <MarkdownContent content={claim.text} variant="inline" />
              {(claim.citations ?? []).map((citation, index) => (
                <CitationButton key={index} n={view.citations.numberFor(citation)} citation={citation} claimId={claimId} citationIndex={index} />
              ))}
              {claim.reasoning ? <span className="note">推断依据 · {claim.reasoning}</span> : null}
              {claim.qualification ? <span className="note">适用条件 · {claim.qualification}</span> : null}
              {claim.edited_by_user ? <span className="edited">你修改过</span> : null}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

const LIST_START = /^(\s*[-*+]\s|\s*\d+[.)]\s|\s*>|\s*\||\s*```|\s*~~~|\s*\[\[(chart|table):)/;

/** Keep dates and qualifications before a marked conclusion. Never move prose across a data block. */
export function splitLead(report: string): { lead: string; rest: string } {
  const lines = report.replace(/\r\n?/g, "\n").split("\n");
  let index = 0;
  while (index < lines.length && (lines[index]!.trim() === "" || /^#{1,6}\s/.test(lines[index]!))) index += 1;
  // Paragraph ranges [from, to) after the leading headings; stop at the first fence so code is never split.
  const ranges: [number, number][] = [];
  for (let i = index; i < lines.length && ranges.length < 6;) {
    if (lines[i]!.trim() === "") { i += 1; continue; }
    if (/^\s*(```|~~~)/.test(lines[i]!)) break;
    const from = i;
    while (i < lines.length && lines[i]!.trim() !== "") i += 1;
    ranges.push([from, i]);
  }
  const text = ([from, to]: [number, number]) => lines.slice(from, to).join("\n");
  const prose = (range: [number, number]) => !lines.slice(range[0], range[1]).some((line) => LIST_START.test(line) || /^#{1,6}\s/.test(line));
  let end = 0;
  for (const range of ranges) {
    if (!prose(range)) break;
    const conclusion = CONCLUSION_MARK.test(text(range));
    if (!end || conclusion) end = range[1];
    if (conclusion) break;
  }
  if (!end) return { lead: "", rest: report };
  const lead = lines.slice(0, end).join("\n").trimEnd();
  const rest = lines.slice(end).join("\n").replace(/^\n+/, "");
  return { lead, rest };
}

// A short opening sentence can stand on its own. Insert a paragraph
// break only in plain prose, never inside Markdown or a reference.
function reportOpening(lead: string): string | null {
  const match = /^#{1,6} [^\n]+\n+([\p{L}\p{N} ，、,％%−+-]{6,48}(?:。|\.(?=\s|$)))/u.exec(lead);
  const sentence = match?.[1];
  if (!match || !sentence || (sentence.length > 26 && /\p{Script=Han}/u.test(sentence))) return null;
  // A heading containing a linked source or inline reference is not a plain label.
  if (lead.slice(0, lead.indexOf("\n")).includes("[")) return null;
  const detail = lead.slice(match[0].length);
  // The sentence is the headline in the overview. Keep the original Markdown
  // (including its section title) for copy, records and export.
  if (!detail || detail.startsWith("\n\n")) return sentence + detail;
  if (!/^[ \t]*[\p{L}\p{N}]/u.test(detail)) return null;
  return sentence + "\n\n" + detail.trimStart();
}

// Only separate arithmetic paired explicitly with a reported percentage.
// Leave rich prose, references and the source used for export untouched.
export function leadFigures(opening: string): ({
  text: string;
  figures: { value: string; formula: string }[];
} & ({ value?: never } | {
  value: string;
  estimate: string | undefined;
  basis: string | undefined;
  comparison: string;
  change: string | undefined;
})) | null {
  const lines = opening.split("\n\n");
  const detail = lines[1];
  if (lines.length !== 2 || !detail || /[\[\]<>\n]/.test(detail)) return null;
  const figures: { value: string; formula: string }[] = [];
  const text = detail.replace(/\*\*([+−-]?\d+(?:\.\d+)?[%％])\*\*[ \t]*[（(]([+−-]?[\d,.]+ *\/ *[+−-]?[\d,.]+)[）)]/g,
    (_, value: string, formula: string) => {
      figures.push({value,formula});
      return "**" + value + "**";
    });
  if (figures.length < 2) return null;
  const fallback = { text: lines[0] + "\n\n" + text, figures };
  // Promote a pair only when the writer supplied both labels, amounts and
  // calculations in order. Never invent a date, direction, or change.
  if (figures.length !== 2 || /[\\|]/.test(detail)) return fallback;
  const pair = /^(按[^，。*]{1,20}计算，)?([^，。,*]{1,32}?) *(约)?为? *\*\*([^*]+)\*\*[，,] *([^，。,*]{1,24}?) *(约)?为? *\*\*([^*]+)\*\*(?:[，,] *(.+)|。?)$/.exec(text);
  if (!pair || pair[4] !== figures[0]?.value || pair[7] !== figures[1]?.value) return fallback;
  return {
    ...fallback, text: lines[0] + "\n\n" + pair[2],
    basis: pair[1]?.slice(0,-1), value: figures[0]!.value, estimate: pair[3],
    comparison: pair[5] + (pair[6] ?? "") + " **" + pair[7] + "**",
    change: pair[8],
  };
}

const CONCLUSION_MARK = /^\s*(?:\*\*|__)?\s*(?:核心判断|结论|总结|核心结论|一句话结论|Bottom line|Conclusion|Summary)\s*(?:\*\*|__)?\s*[:：]/i;

function ReviewSection({ label, open, onToggle, children }: {
  label: string; open: boolean; onToggle: () => void; children: ReactNode;
}) {
  const id = useId();
  return (
    <section className="review-section">
      <h3>
        <button type="button" aria-expanded={open} aria-controls={id} onClick={onToggle}>
          {label}<Icon name="chev" size={18} />
        </button>
      </h3>
      <div id={id} className="review-content" hidden={!open}>{children}</div>
    </section>
  );
}

/**
 * Spec v6 answer order: what is missing (partial), the answer's lead, key numbers, the report,
 * counter-evidence, then the expandable records and answer actions.
 */
export function AnswerBlock({ turn, actions, tools, followUps, waiting = false }: { followUps?: ReactNode; turn: ResearchV2.ResearchTurn; actions: TurnActions | null; tools?: AnswerTools | undefined; waiting?: boolean }) {
  const view = useTopicView();
  const items = turnContent(view.content, turn);
  const partial = turn.status === "partial";
  const lifecycle = turn.lifecycle_status;
  const body = answerBody(turn);
  const reportText = body?.text ?? "";
  const issues = items.calculations.filter(calc => calc.legacy_unit_warning || calc.result_status === "mismatch");
  const issueLabel = issues.length > 1 ? issues.length + " 项待核验"
    : issues[0]?.legacy_unit_warning ? "单位待核验" : "复算结果不同";
  const isDraft = body?.kind === "draft";
  // A draft supersedes the reviewed fragments the run kept as notes.
  const partialNotes = partial && !isDraft ? (turn.partial_notes ?? "").trim() : "";
  const events = useMemo(() => parseTurnEvents(turn.events), [turn.events]);
  const parts = turn.question_parts ?? [];
  const [partsOpen, setPartsOpen] = useState(!reportText);
  const checks = useMemo(() => evidenceSection(turn), [turn]);
  const hosts = useMemo(() => sourceHosts(events), [events]);
  const alert = useMemo(() => evidenceAlert(turn), [turn]);
  const attributions = useMemo(() => parseAttributions(turn.attributions), [turn.attributions]);
  const { lead, rest } = useMemo(() => splitLead(reportText), [reportText]);
  const opening = !partial && !isDraft && !waiting && rest ? reportOpening(lead) : null;

  const metrics = opening ? leadFigures(opening) : null;
  const supporting = items.claims.filter((claim) => claimRole(claim) === "support");
  const elevated = items.claims.filter((claim) => claimRole(claim) !== "support");
  const coverageOnly = !supporting.length && checks === "coverage";
  const evidenceOpen = coverageOnly || (view.evidence.get(turn.turn_id) ?? !reportText);
  const hasEvidence = supporting.length > 0 || checks;
  const evidenceLabel = supporting.length ? "依据 " + supporting.length : "核查";

  const claimRefs = useMemo<ClaimRefs>(() => ({
    label: (claimId) => {
      const claim = view.content.claims?.find((item) => item.claim_id === claimId);
      const numbers = [...new Set((claim?.citations ?? []).map((citation) => view.citations.numberFor(citation)))];
      return numbers.length > 0 ? numbers.join(",") : null;
    },
    open: (claimId) => view.gotoClaim(claimId),
  }), [view]);

  const chartsById = useMemo(() => {
    const map = new Map<string, ResearchV2.ResearchChart>();
    for (const chart of view.content.charts ?? []) {
      map.set(chart.chart_id, chart);
    }
    return map;
  }, [view.content.charts]);

  const tablesById = useMemo(() => new Map((view.content.tables ?? []).map((table) => [table.table_id,
    <ResearchTableView key={table.table_id} table={table} />,
  ])), [view.content.tables]);

  const inlineTableIds = useMemo(() => extractReferencedTableIds(reportText), [reportText]);
  const trailingTables = (view.content.tables ?? []).filter((table) =>
    (turn.table_ids ?? []).includes(table.table_id) && !inlineTableIds.has(table.table_id));

  const turnChartList = useMemo(() => turnCharts(view.content, turn), [view.content, turn]);
  const inlineChartIds = useMemo(() => extractReferencedChartIds(reportText), [reportText]);
  const trailingCharts = useMemo(
    () => turnChartList.filter((chart) => !inlineChartIds.has(chart.chart_id)),
    [turnChartList, inlineChartIds],
  );
  const renderChart = useCallback(
    (chart: ResearchV2.ResearchChart) => <ChartCard chart={chart} />,
    [],
  );

  const missing = parts.filter((part) => part.status !== "answered").length;
  const interruption = unansweredInterruption(turn);
  const noAnswer = !body && !items.claims.length && !parts.some(part => part.answer?.trim() || part.references?.length);
  const timeout = partial && noAnswer && !waiting && lifecycle === "completed" && interruption === "provider_timeout";
  const limits = limitLines(turn, timeout, !!interruption && noAnswer);
  const hasLimits = limits.lines.length > 0 || Boolean(limits.notes);
  const showParts = body ? missing > 0 : parts.length > 0;
  const showOutcome = partial && !body && !waiting && (lifecycle === "completed" || lifecycle === "stopped")
    && (missing > 0 || !!interruption);
  const groundedParts = parts.filter(part => part.answer?.trim() && part.references?.length).length;
  const hasResults = groundedParts + items.facts.length + items.calculations.length + items.claims.length > 0;
  const numbersOnly = showOutcome && noAnswer && items.facts.length > 0 && !items.calculations.length;
  const summary = !body && partial && !items.claims.length && !numbersOnly && (!showOutcome || hasResults)
    ? partialSummary({ facts: items.facts.length, calculations: items.calculations.length, claims: 0, groundedParts })
    : null;
  const progress = <>
    <TurnLimits {...limits} />
    {showParts ? <QuestionParts turn={turn} onlyMissing={Boolean(body)} /> : null}
  </>;
  // The record opens where this answer's material is: its numbers, else its sources, else its steps.
  const recordTab = answerSummary(turn, view.content).find((part) => part.tab === "numbers" || part.tab === "sources")?.tab ?? "steps";
  const [copied, setCopied] = useState(false);
  const markdown = () => answerMarkdown(turn, {
    claims: view.content.claims ?? [], turnClaims: items.claims, tables: view.content.tables ?? [], charts: view.content.charts ?? [],
    citations: view.citations, sources: view.sources, sourceTitle: view.sourceTitle,
  });
  const copyAnswer = async () => {
    if (await copyWithToast(markdown(), "已复制回答")) {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    }
  };
  const openRecord = () => view.openPanel({ kind: "record", tab: !numbersOnly && hosts.length > 0 ? "sources" : recordTab, turnKey: turn.turn_id });
  const copyMenu: MenuEntry[] = [
    { key: "plain", label: "复制为纯文本", icon: "copy", onSelect: () => void copyWithToast(markdownToPlain(markdown()), "已复制回答") },
    { key: "question", label: "复制问题", icon: "copy", onSelect: () => void copyWithToast(turn.question, "已复制问题") },
    ...(turn.replaces_turn_id ? [{ key: "previous", label: "查看上一次的回答", icon: "undo" as const, onSelect: () => view.openPanel({ kind: "review" }) }] : []),
    ...(tools?.menu?.length ? ["separator" as const, ...tools.menu] : []),
  ];

  return (
    <div className="answer">
      {showOutcome ? (
        <section className="turn-outcome" aria-label="本轮结果">
          <h3>{timeout ? "模型超时，未生成结论" : lifecycle === "stopped" ? "已停止" : hasResults ? "研究部分完成" : "研究未完成"}</h3>
          {summary ? <p>{summary}</p> : null}
          {progress}
          {followUps}
        </section>
      ) : <AnswerStatus turn={turn} waiting={waiting} draft={isDraft} />}
      {isDraft ? <p className="draft-note" role="note">{draftNote(items.claims.length > 0)}</p> : null}
      <ClaimRefContext.Provider value={claimRefs}>
        <div className="answer-overview">
          {lead ? (
            <div className="report answer-lead" data-statement={opening ? "" : undefined}>
              <MarkdownContent content={metrics?.text ?? opening ?? lead} variant="report" />
              {metrics?.value && <div className="lead-reading">
                <strong>{metrics.estimate && <small>{metrics.estimate}</small>}<span>{metrics.value}</span></strong>
                <MarkdownContent content={metrics.comparison} variant="report" />
                {metrics.change && <MarkdownContent content={metrics.change} variant="report" />}
              </div>}
            </div>
          ) : null}
          {!metrics && !inlineTableIds.size && !trailingTables.length && !/^\s*\|.+\|/m.test(reportText) ?
            <StatLine calculations={keyCalculations(items.calculations, reportText || null)} turnId={turn.turn_id} /> : null}
          {(metrics || items.calculations.length > 0) && <div className="check-numbers">
            {metrics && <details className="lead-workings">
              <summary>计算过程</summary>
              {metrics.value && metrics.basis && <p>{metrics.basis}</p>}
              {metrics.figures.map(({value,formula}, index) =>
                <div key={index}><b>{value}</b><span className="md-ratio">{formula}</span></div>)}
            </details>}
            {items.calculations.length > 0 && <button type="button" className="back-link" onClick={event => {
              event.currentTarget.focus({ preventScroll: true });
              view.openPanel({ kind: "calculation", turnId: turn.turn_id });
            }}>
              {issues.length ? <span className="proof-alert"><Icon name="warning" size={16} aria-hidden="true" />{issueLabel}</span> : "核对计算与原文"} <Icon name="chev" size={15} />
            </button>}
          </div>}
        </div>
        {rest ? (
          <div className={lead ? "report" : "report report-start"}>
            <MarkdownContent
              content={rest}
              variant="report"
              chartsById={chartsById}
              renderChart={renderChart}
              tablesById={tablesById}
            />
          </div>
        ) : null}
      </ClaimRefContext.Provider>
      {summary && !showOutcome ? <p>{summary}</p> : null}
      {trailingCharts.length > 0 ? (
        <div className="turn-charts">
          {trailingCharts.map((chart) => (
            <ChartCard key={chart.chart_id} chart={chart} />
          ))}
        </div>
      ) : null}
      {trailingTables.map((table) => <div className="answer-table" key={table.table_id}>{tablesById.get(table.table_id)}</div>)}
      <ClaimList claims={elevated} showRole className="claims elevated" />
      <GapCallout turn={turn} actions={actions} tone={partial ? "partial" : "completed"} />
      {alert && !evidenceOpen ? <p className="note evidence-alert">{alert}<button type="button" className="link" onClick={() => view.setEvidence(turn.turn_id, true)}>查看核查</button></p> : null}
      {!coverageOnly && <AttributionLine items={attributions} />}
      {!lifecycle && partialNotes ? <PartialNotesBlock notes={partialNotes} /> : null}
      {!showOutcome && (showParts || hasLimits) ? (
        <ReviewSection label={missing ? `还差 ${missing} 项` : showParts ? "问题进展" : "限制"}
          open={partsOpen} onToggle={() => setPartsOpen(open => !open)}>
          {progress}
        </ReviewSection>
      ) : null}
      {coverageOnly ? (
        <section className="review-section coverage-only">
          <AttributionLine items={attributions} />
          <EvidenceViews turn={turn} attribution={false} coverageOnly />
        </section>
      ) : hasEvidence ? (
        <ReviewSection label={evidenceLabel} open={evidenceOpen} onToggle={() => view.setEvidence(turn.turn_id, !evidenceOpen)}>
          {supporting.length > 0 ? (
            <>
              <h4>支持</h4>
              <ClaimList claims={supporting} showRole={false} />
              <p className="note">{VERIFY_NOTE}</p>
            </>
          ) : null}
          {checks && evidenceOpen ? <EvidenceViews turn={turn} attribution={false} /> : null}
        </ReviewSection>
      ) : items.claims.length > 0 ? <p className="note">{VERIFY_NOTE}</p> : null}
      <div className="answer-foot">
        <button type="button" className="foot-btn" onClick={openRecord}>
          {hosts.length > 0 ? <SiteIcons hosts={hosts} /> : null}
          {numbersOnly ? "查看数字" : "本轮记录"}
          <Icon name="chev" size={16} />
        </button>
        <span className="grow" />
        <div className="answer-tools" role="group" aria-label="回答操作">
          {tools?.primary}
          <button type="button" className="icon-btn tool" aria-label="复制回答" title="复制回答（Markdown，含来源）" onClick={() => void copyAnswer()}>
            <Icon name={copied ? "check" : "copy"} size={15} />
          </button>
          <Menu label="更多回答操作" trigger={<Icon name="more" size={19} />} triggerClassName="icon-btn tool" items={copyMenu} />
        </div>
      </div>
      {!showOutcome ? followUps : null}
    </div>
  );
}

/** The writer's own first stated limitation, which reads next to the answer. */
function statedLimit(turn: ResearchV2.ResearchTurn): ResearchV2.ResearchGap | undefined {
  return (turn.gaps ?? []).find((gap) => gap.code === "model_reported" && gap.message.trim() && !isSystemReason(gap.message));
}

function limitLines(turn: ResearchV2.ResearchTurn, timeoutInTitle: boolean, noAnswerToReview: boolean): { lines: string[]; notes: string } {
  if (turn.lifecycle_status !== "completed" && turn.lifecycle_status !== "stopped") return { lines: [], notes: "" };
  const stated = statedLimit(turn);
  const remaining = (turn.gaps ?? []).filter(gap => gap !== stated
    && !(timeoutInTitle && gap.code === "provider_timeout")
    && !(noAnswerToReview && gap.code === "model_reported" && gap.message.trim() === PENDING_REVIEW_REASON));
  const lines = [...new Set(remaining.map(gapText).filter(Boolean))];
  // The server's own progress summary repeats the counts and stop reason already listed.
  const notes = turn.partial_notes?.trim() ?? "";
  return { lines, notes: notes.startsWith("部分结果已保留") ? "" : notes };
}

/** Limits recorded for a turn that ended, listed alongside its missing parts rather than beside the answer. */
function TurnLimits({ lines, notes }: ReturnType<typeof limitLines>) {
  if (lines.length === 0 && !notes) return null;
  return (
    <div className="turn-limits">
      {lines.length === 1 ? <p>{lines[0]}</p> : lines.length > 1 ? <ul>{lines.map((line) => <li key={line}>{line}</li>)}</ul> : null}
      {notes ? <PartialNotesBlock notes={notes} /> : null}
    </div>
  );
}

/** The answer's state in a word or two; a run that ended is not the same as an answer that is complete. */
function AnswerStatus({ turn, waiting, draft }: { turn: ResearchV2.ResearchTurn; waiting: boolean; draft: boolean }) {
  const stopped = turn.lifecycle_status === "stopped" || (!turn.lifecycle_status && String(turn.reason) === "provider_cancelled");
  // A submitted final result with documented limits is complete; a run that stopped short is not.
  const finished = turn.status === "completed" || (turn.lifecycle_status === "completed" && turn.reason === "submitted" && !draft);
  // A finished answer needs no label; a draft says what it is in its own note.
  if (!waiting && !stopped && (finished || draft)) return null;
  const label = waiting ? "等待你的补充" : stopped ? "已停止" : "部分完成";
  return <span className={`meta answer-status${!waiting && !stopped ? " partial" : ""}`}>{label}</span>;
}

function ResearchTableView({ table }: { table: ResearchV2.ResearchTable }) {
  const ref = useRef<HTMLTableElement>(null);
  useTableLayout(ref, table);
  const { rowLabels, columns } = tableLayout(table);
  return (
    <figure className="research-table">
      <figcaption>{table.title}{table.subtitle ? <span className="sub">{table.subtitle}</span> : null}</figcaption>
      <div className="md-table-wrap"><div className="md-table-scroll"><table ref={ref}>
        <thead><tr>{rowLabels ? <th scope="col"></th> : null}{columns.map((column) => <th scope="col" key={column.key}>{columnHeader(column)}</th>)}</tr></thead>
        <tbody>{table.rows.map((row, index) => (
          <tr key={index}>
            {rowLabels ? <th scope="row">{row.label ?? ""}</th> : null}
            {columns.map((column) => {
              const display = row.cells[column.key]?.display_value;
              return <td key={column.key} title={display ?? undefined}>{cellText(display, column.unit)}</td>;
            })}
          </tr>
        ))}</tbody>
      </table></div></div>
    </figure>
  );
}

export function TurnView({ turn, actions, first = false, tools, askTools, editing = false, onEditDone, followUps, waiting = false }: {
  followUps?: ReactNode;
  turn: ResearchV2.ResearchTurn; actions: TurnActions | null; first?: boolean;
  tools?: AnswerTools | undefined; askTools?: ReactNode; editing?: boolean; onEditDone?: (question: string | null) => void; waiting?: boolean;
}) {
  const view = useTopicView();
  const number = displayTurnNumber(turn);
  const focus = turn.focus_citation;
  let focusLabel: string | null = null;
  if (focus) {
    const claim = view.content.claims?.find((item) => item.claim_id === focus.claim_id);
    const citation = claim?.citations?.[focus.citation_index];
    focusLabel = citation ? `深挖引用 ${view.citations.numberFor(citation)}` : "深挖引用";
  }
  // The question is shown as asked; the page title only summarises it. The first turn needs no stamp.
  return (
    <section tabIndex={-1} id={`turn-${turn.turn_id}`} className={first ? "turn turn-first" : "turn"} aria-label={`第 ${number} 轮`}>
      {!first && <span className="sr-only">{turnStamp(number, turn.started_at)}</span>}
      {editing && onEditDone ? (
        <AskEditor initial={turn.question} onDone={onEditDone} />
      ) : (
        <AskBubble text={turn.question} focusLabel={focusLabel} tools={askTools} />
      )}
      {(turn.user_instructions ?? []).map((instruction) => (
        <div className="instruction" key={instruction.instruction_id}><AskBubble text={instruction.text} /><span className="meta">{instructionReceiptLabel(instruction.status)}</span><InstructionDelivery instruction={instruction} /></div>
      ))}
      <AnswerBlock turn={turn} actions={actions} tools={tools} waiting={waiting} followUps={followUps} />
    </section>
  );
}

function instructionReceiptLabel(status: string) {
  if (status === "included") return "已纳入本次研究";
  if (status === "awaiting_receipt") return "模型调用回执待确认";
  return "已收到";
}

function InstructionDelivery({ instruction }: { instruction: ResearchV2.SavedResearchInstruction }) {
  const view = useTopicView();
  const labels: Record<string, string> = { linked_for_review: "已关联依据，待核实", unresolved: "尚未核实", limited: "受资料或权限限制", superseded: "已被后续要求取代", supersession_needs_review: "已定位原文，取代关系待核验" };
  return <div className="meta">
    {instruction.delivery_status ? (labels[instruction.delivery_status] ?? "尚未核实") : "尚未核实"}
    {reviewReasonText(instruction.reason) ? ` · ${reviewReasonText(instruction.reason)}` : null}
    {(instruction.text_locations?.length ?? 0) > 0 ? <details><summary>查看相关原文</summary>{instruction.text_locations!.map((location, index) => <p key={index}>{location.field === "partial_notes" ? "过程说明" : "报告"}{location.instruction_sequence != null ? ` · 指令 ${location.instruction_sequence}` : ""}：{location.excerpt}</p>)}</details> : null}
    {(instruction.references ?? []).map((ref, index) => {
      const id = typeof ref === "string" ? ref : ref.claim_id ?? ref.fact_id ?? ref.calculation_id;
      if (!id) return null;
      const claim = view.content.claims?.find((item) => item.claim_id === id);
      const fact = view.content.facts?.find((item) => item.fact_id === id);
      const calculation = view.content.calculations?.find((item) => item.calculation_id === id);
      if (!claim && !fact && !calculation) return null;
      const label = claim?.text || (fact && view.sources.get(fact.source_id)?.title) || (calculation && calculationTitle(calculation));
      return <button key={`${id}-${index}`} title={id} type="button" className="link" onClick={() => {
        if (claim) view.gotoClaim(id);
        else if (fact) view.openPanel({ kind: "reader", sourceId: fact.source_id, range: [fact.character_start, fact.character_end] });
        else view.openPanel({ kind: "record", tab: "numbers", turnKey: instruction.turn_id });
      }}>查看{claim ? "结论" : fact ? "原文" : "计算"} · {label || index + 1}</button>;
    })}
  </div>;
}

/** A run that stopped before saving any turn (spec §4.3 回答：中断或已取消). */
export function InterruptedTurn({ number, startedAt, question, status, actions, events = [], first = false }: {
  number: number; startedAt: string; question: string; status: "failed" | "cancelled"; actions: TurnActions; events?: ProgressEvent[]; first?: boolean;
}) {
  const reason = actions.recovery?.reason ? recoveryReasonLabel(actions.recovery.reason) : null;
  return (
    <section className={first ? "turn turn-first" : "turn"} aria-label={`第 ${number} 轮`}>
      {!first ? <TurnStamp number={number} iso={startedAt} /> : null}
      {question ? <AskBubble text={question} /> : null}
      <div className="answer">
        <div className="callout error" role="note">
          <span className="h">{status === "cancelled" ? "已停止" : "运行中断"}</span>
          <span>{status === "cancelled" ? "研究已停止。以下显示已保存的进度。" : "这一轮没有完成，也没有保存新的版本。"}</span>
          {reason ? <span className="why">{reason}</span> : null}
          <RecoveryActions actions={actions} />
        </div>
        {events.length > 0 ? <ProcessTimeline events={events} initialTailLimit={3} /> : null}
      </div>
    </section>
  );
}

/**
 * The only place a run's state shows while it works: one line (status, what has been found so far,
 * elapsed time) above the live timeline. Stopping lives in the composer's send button.
 */
export function LiveTurn({ number, startedAt, question, live = null, sectionRef, onDraftGrow, continuing = null, first = false, editedQuestion = null, stopAction, settling = false }: {
  number: number;
  startedAt: string;
  question: string;
  live?: LiveRun | null;
  sectionRef?: Ref<HTMLElement>;
  onDraftGrow?: (() => void) | undefined;
  continuing?: "continue" | "deliver" | "regenerate" | null | undefined;
  first?: boolean;
  /** For edit-and-resend: the edited question, shown since it differs from the answer being replaced. */
  editedQuestion?: string | null;
  /** The run has finished and its saved answer is loading; it will replace this turn in place. */
  settling?: boolean;
  stopAction?: ReactNode;
}) {
  const view = useTopicView();
  const now = useNow(true);
  const progress = live?.progress ?? null;
  const status = progress?.operation_status ?? live?.operation.status ?? "pending";
  const isPending = status === "pending";
  const startIso = progress?.started_at ?? live?.operation.created_at ?? startedAt;
  const startedMs = Date.parse(startIso);
  const elapsed = Number.isNaN(startedMs) ? "" : formatClock(Math.max(0, now - startedMs));
  const events = live?.events ?? [];
  const current = progress?.current ?? null;
  const hasTimeline = events.length > 0 || current !== null;
  // One status line and one line of what is happening; counts, stages and raw output are in the panel.
  const drafting = useHasDraft(live?.stream);
  const stages = useMemo(() => liveStages(events, current), [events, current]);
  const stage = stages.find(item => item.state === "active")?.key;
  const activityTitle = drafting ? "正在撰写报告" : stage ? {
    plan: "正在梳理问题", find: "正在查找资料", read: "正在阅读资料",
    compute: "正在核对数据", write: "正在撰写与核验报告",
  }[stage] : "正在研究";
  const note = useMemo(() => {
    for (const event of [...events].reverse()) if (event.kind === "model" && event.note?.trim()) return event.note.trim();
    return null;
  }, [events]);
  const liveHosts = current?.kind === "tool" ? current.hosts ?? [] : [];
  const activity = drafting || settling ? null
    : current?.kind === "tool" ? (current.rationale?.trim() || [toolLabel(current.name), current.target].filter(Boolean).join("："))
    : current ? note ?? modelPhaseLabel(current.phase, current.retry_attempt)
    : hasTimeline ? note : isPending ? "任务已提交，等待调度开始…" : "正在准备研究上下文…";
  const isContinue = continuing === "continue" || continuing === "deliver" || continuing === "regenerate";
  const statusTitle = settling ? "正在保存结果" : continuing === "regenerate"
    ? (isPending ? "排队中 · 重新生成" : "正在重新生成")
    : continuing === "deliver"
    ? (isPending ? "排队中 · 交付已有成果" : "正在交付已有成果")
    : continuing === "continue"
      ? (isPending ? "排队中 · 继续研究" : "正在继续研究")
      : (isPending ? "排队中" : activityTitle);

  return (
    <section
      ref={sectionRef}
      className={isContinue ? "turn turn-continuation" : first ? "turn turn-first" : "turn"}
      aria-label={continuing === "regenerate" ? `第 ${number} 轮重新生成` : isContinue ? `第 ${number} 轮继续研究` : `第 ${number} 轮`}
      aria-busy="true"
    >
      {!isContinue && !first ? <TurnStamp number={number} iso={startedAt} /> : null}
      {!isContinue && question ? <AskBubble text={question} /> : null}
      {continuing === "regenerate" && editedQuestion ? <AskBubble text={editedQuestion} /> : null}
      {(progress?.instructions ?? []).slice().sort((a, b) => a.sequence - b.sequence).map((instruction) => (
        <div className="instruction" key={instruction.instruction_id}><AskBubble text={instruction.text} /><span className="meta">{instructionReceiptLabel(instruction.status)}</span></div>
      ))}
      <div className="answer live-turn">
        <div className="run-controls" data-settling={settling || undefined}>
        <button
          type="button"
          className="live-head"
          title="查看完整过程"
          disabled={!live}
          onClick={() => view.openPanel({ kind: "record", tab: "steps", turnKey: LIVE_TURN })}
        >
          <ResearchSun />
          <span className="live-turn-title">{statusTitle}</span>
          <span className="grow" />
          {elapsed ? <span className="live-turn-time">{elapsed}</span> : null}
          {live ? <Icon name="chev" size={16} /> : null}
        </button>
        {stopAction}
        </div>
        {activity ? (
          <p className="live-now">
            {liveHosts.length > 0 ? <SiteIcons hosts={liveHosts} /> : null}
            <span className="live-now-text">{activity}</span>
          </p>
        ) : null}
        <LiveDraftPreview stream={live?.stream} onGrow={onDraftGrow} />
      </div>
    </section>
  );
}

export const PendingTurn = LiveTurn;

