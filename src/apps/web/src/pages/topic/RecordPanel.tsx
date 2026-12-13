import type { ResearchV2 } from "@foresightnine/contracts";
import { currentCalculations, shortPeriod } from "../../lib/answerBody";
import { useId, useState } from "react";
import { ApiError } from "../../api/http";
import { useCreateCalculation, useRecalculate, useVersionSources } from "../../api/queries";
import { downloadSourceOriginal, useResearchCapabilities, useSecAvailable, useWebFetchAvailable } from "../../api/sources";
import type { AvailableVersionSource, ResearchClaim } from "../../api/types";
import {
  CALC_NOTE, calcChecks, formatInterimSummary, INVALID_NOTE, LEAD_NOTE, PERMISSION_LABEL, PERMISSION_ORDER, retrievalMethodLabel, SOURCE_KIND_LABEL, VERIFICATION_LABEL,
} from "../../lib/copy";
import { saveBlob } from "../../lib/download";
import { formatDateTime, formatInteger, formatQuantity } from "../../lib/format";
import { FORMULAS, pendingClaimEdits, type ClaimRoleInput, type FormulaId } from "../../lib/review";
import { ineligibility, INELIGIBLE_TEXT, isFetchableUrl } from "../../lib/sources";
import { claimRole, parseTurnEvents, readCoverage, ROLE_LABEL, stepRows, type AnswerTab, type ClaimRole } from "../../lib/research";
import { Disclosure, Segmented } from "../../ui/controls";
import { Icon } from "../../ui/icons";
import { SiteIdentity } from "../../ui/SiteIcon";
import { safeExternalHref } from "../../lib/markdownSafety";
import { Panel } from "../../ui/Panel";
import { describeError } from "../research/errors";
import { calculationTitle, TurnUsage } from "./Conversation";
import { LiveEmptyOrStream } from "./LiveStreamView";
import { ProcessTimeline } from "./ProcessTimeline";
import { CONFLICT_TEXT } from "./ReviewPanel";
import { LIVE_TURN, useTopicView } from "./context";

const TABS: { value: AnswerTab; label: string }[] = [
  { value: "claims", label: "结论" },
  { value: "sources", label: "资料" },
  { value: "numbers", label: "数字" },
  { value: "steps", label: "过程" },
];

export function RecordPanel({ tab, turnKey, onTab, onTurn, onClose }: {
  tab: AnswerTab; turnKey: string | undefined; onTab: (tab: AnswerTab) => void; onTurn: (turnKey: string) => void; onClose: () => void;
}) {
  return (
    <Panel
      bodyClassName="record-content"
      title="研究记录"
      onClose={onClose}
      detents
      tabs={<Segmented asTabs label="研究记录页签" options={TABS} value={tab} onChange={onTab} />}
    >
      {tab === "claims" ? <ClaimsTab /> : null}
      {tab === "sources" ? <SourcesTab /> : null}
      {tab === "numbers" ? <NumbersTab /> : null}
      {tab === "steps" ? <StepsTab turnKey={turnKey} onTurn={onTurn} /> : null}
    </Panel>
  );
}

const ROLE_OPTIONS: { value: ClaimRoleInput; label: string }[] = [
  { value: "support", label: "支持" },
  { value: "counterargument", label: "反方" },
];

function ClaimEditor({ claim, onDone }: { claim: ResearchClaim; onDone: () => void }) {
  const view = useTopicView();
  const id = claim.claim_id!;
  const existing = view.draft.claims?.[id];
  const [text, setText] = useState(existing?.text ?? claim.text);
  const [role, setRole] = useState<ClaimRoleInput>(existing?.role ?? claim.role);
  const textId = useId();
  const empty = !text.trim();
  const commit = () => {
    if (empty) return;
    view.setDraft((draft) => ({ ...draft, claims: { ...draft.claims, [id]: { text, role } } }));
    onDone();
  };
  return (
    <div className="item editing">
      <label className="sr-only" htmlFor={textId}>结论文字</label>
      <textarea id={textId} value={text} maxLength={3000} onChange={(event) => setText(event.target.value)} autoFocus />
      <Segmented inline label="结论角色" options={ROLE_OPTIONS} value={role} onChange={setRole} />
      {(claim.citations ?? []).length > 0 ? <span className="meta">引文保持不变；修改后的结论会标注“你修改过”。</span> : null}
      <div className="actions-row">
        <button type="button" className="btn primary" onClick={commit} disabled={empty}>完成</button>
        <button type="button" className="btn plain" onClick={onDone}>取消</button>
      </div>
    </div>
  );
}

function ClaimsTab() {
  const view = useTopicView();
  const [editing, setEditing] = useState<string | null>(null);
  const claims = view.content.claims ?? [];
  const edits = view.draft.claims ?? {};
  const pending = new Set(pendingClaimEdits(view.version, view.draft));
  if (claims.length === 0) return <p className="empty-note">还没有可引用的结论。</p>;
  const groups: ClaimRole[] = ["support", "counter", "review"];
  const undo = (id: string) => view.setDraft((draft) => {
    const next = { ...draft.claims };
    delete next[id];
    return { ...draft, claims: next };
  });
  return (
    <>
      {pending.size > 0 ? (
        <p className="callout-lite warn" role="note">
          {pending.size} 条修改还没有保存。
          <button type="button" className="link" onClick={() => view.openPanel({ kind: "review" })}>去保存</button>
        </p>
      ) : null}
      {groups.map((role) => {
        // Grouping follows the draft role so an edited claim moves to its new group.
        const list = claims.filter((claim) => {
          const edit = claim.claim_id && pending.has(claim.claim_id) ? edits[claim.claim_id] : undefined;
          return claimRole(edit ? { ...claim, role: edit.role } : claim) === role;
        });
        if (list.length === 0 && role !== "review") return null;
        return (
          <div key={role}>
            <div className="gtitle"><span className={`role ${role}`}>{ROLE_LABEL[role]}</span>{list.length}</div>
            {list.length === 0 ? (
              <p className="note inset">没有与已有结论冲突的新证据。</p>
            ) : (
              <div className="list">
                {list.map((claim) => {
                  const id = claim.claim_id;
                  if (id && editing === id) return <ClaimEditor key={id} claim={claim} onDone={() => setEditing(null)} />;
                  const changed = id ? pending.has(id) : false;
                  const numbers = (claim.citations ?? []).map((citation) => view.citations.numberFor(citation)).filter((n) => n > 0);
                  const turn = view.turnNumber(claim.turn_id);
                  const meta = [turn ? `第 ${turn} 轮` : "你添加", numbers.length ? `引用 ${numbers.join("、")}` : "没有引用", claim.edited_by_user ? "你修改过" : null].filter(Boolean).join(" · ");
                  return (
                    <div key={id ?? claim.text} className="item claim-item">
                      <button type="button" className="claim-go" onClick={() => id && view.gotoClaim(id)}>
                        <span>{changed ? edits[id!]!.text.trim() : claim.text}</span>
                        <span className="meta">{meta}{changed ? <span className="unsaved"> · 未保存</span> : null}</span>
                      </button>
                      {claim.scenario_calculation && !changed ? (
                        <details className="note inset">
                          <summary>情景计算 · {claim.scenario_calculation.display}</summary>
                          <div>{claim.scenario_calculation.formula}: {claim.scenario_calculation.expression} · 四舍五入至 {claim.scenario_calculation.decimal_places} 位</div>
                          {claim.scenario_calculation.operands.map((operand, index) => (
                            <div key={index}>{operand.label}: {operand.value} {operand.unit} {operand.currency} · {operand.period} · {operand.kind === "user" ? `用户输入 ${operand.sequence}` : "假设"} · “{operand.quotation}”</div>
                          ))}
                        </details>
                      ) : null}
                      {id ? (
                        <span className="claim-actions">
                          {changed ? <button type="button" className="link" onClick={() => undo(id)}>撤销</button> : null}
                          <button type="button" className="link" onClick={() => setEditing(id)} disabled={view.locked} title={view.locked ? "本轮研究进行中" : undefined}>编辑</button>
                        </span>
                      ) : null}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        );
      })}
    </>
  );
}

export function Permissions({ source }: { source: AvailableVersionSource }) {
  return (
    <div className="perms">
      {PERMISSION_ORDER.map((key) => {
        const allowed = source.permissions[key];
        return <span key={key} className={allowed ? "" : "no"}>{allowed ? "✓" : "✕"} {PERMISSION_LABEL[key]}</span>;
      })}
    </div>
  );
}

/** One line for the list: what kind of source and when it is from. */
export function sourceSummary(source: AvailableVersionSource): string {
  const date = (source.published_at ? formatDateTime(source.published_at) : formatDateTime(source.obtained_at)).slice(0, 10);
  return [SOURCE_KIND_LABEL[source.kind] ?? source.kind, source.published_at ? `发布 ${date}` : `获取 ${date}`, source.is_simulated ? "模拟数据" : ""]
    .filter(Boolean).join(" · ");
}

/** Only what the reader cannot do with a source is worth a line; full permissions are in its details. */
export function sourceRestrictions(source: AvailableVersionSource): string | null {
  const denied = PERMISSION_ORDER.filter((key) => !source.permissions[key]).map((key) => PERMISSION_LABEL[key]);
  return denied.length ? `不可${denied.join("、")}` : null;
}

export function sourceMeta(source: AvailableVersionSource): string {
  const parts = [SOURCE_KIND_LABEL[source.kind] ?? source.kind, retrievalMethodLabel(source.retrieval_method)];
  if (source.published_at) parts.push(`公开 ${formatDateTime(source.published_at)}`);
  parts.push(`获取 ${formatDateTime(source.obtained_at)}`);
  if (source.is_simulated) parts.push("模拟数据");
  return parts.join(" · ");
}


function CoverageBar({ ranges, total }: { ranges: readonly (readonly [number, number])[]; total: number }) {
  return (
    <div className="cov" role="img" aria-label="已读范围">
      <svg viewBox={`0 0 ${total} 1`} preserveAspectRatio="none" aria-hidden="true">
        {ranges.map(([start, end]) => <rect key={`${start}-${end}`} x={start} y={0} width={Math.max(end - start, total / 400)} height={1} />)}
      </svg>
    </div>
  );
}

export function canDownloadOriginal(source: AvailableVersionSource): boolean {
  return (
    Boolean(source.original_pdf_available || source.original_html_available || source.original_document_available) &&
    source.permissions.display &&
    source.permissions.export
  );
}

/** Downloads the retained PDF, PPTX, DOCX or HTML (needs display and export permission). */
export function DownloadOriginalButton({ source }: { source: AvailableVersionSource }) {
  const [state, setState] = useState<"idle" | "busy" | "error">("idle");
  if (!canDownloadOriginal(source)) return null;
  const download = async () => {
    setState("busy");
    try {
      const { blob, filename } = await downloadSourceOriginal(source.source_id);
      saveBlob(blob, filename);
      setState("idle");
    } catch {
      setState("error");
    }
  };
  const label = source.original_pdf_available
    ? "下载原始 PDF"
    : source.retrieval_method === "user_pptx"
      ? "下载原始 PPTX"
      : source.retrieval_method === "user_docx"
        ? "下载原始 DOCX"
        : source.original_html_available
          ? "下载原始网页"
          : "下载原始文件";
  return (
    <>
      <button type="button" className="btn" onClick={() => void download()} disabled={state === "busy"}>{state === "busy" ? "正在下载…" : label}</button>
      {state === "error" ? <span className="inline-error" role="alert">原件暂时无法下载。</span> : null}
    </>
  );
}

function ReextractButton({ source }: { source: AvailableVersionSource }) {
  const view = useTopicView();
  const [state, setState] = useState<{ busy: boolean; error: string | null }>({ busy: false, error: null });
  const order = source.pdf_text_order === "reading" ? "按版面" : "按阅读顺序";
  const run = async () => {
    setState({ busy: true, error: null });
    try {
      await view.reextractPdf(source);
      setState({ busy: false, error: null });
    } catch (error) {
      setState({ busy: false, error: describeError(error) });
    }
  };
  return (
    <>
      <button type="button" className="btn" onClick={() => void run()} disabled={state.busy || view.locked}>{state.busy ? "正在提取…" : `${order}重新提取`}</button>
      {state.error ? <span className="inline-error" role="alert">{state.error}</span> : null}
    </>
  );
}

function SourcesTab() {
  const view = useTopicView();
  const query = useVersionSources(view.topicId, view.version.version_id);
  const secAvailable = useSecAvailable();
  const webFetchAvailable = useWebFetchAvailable();
  const allowedHosts = useResearchCapabilities().data?.sources?.find((item) => item.name === "official_html_pdf")?.hosts;
  const fetchOptions = { webFetchEnabled: webFetchAvailable, allowedHosts };
  const asOf = view.topic.request.as_of ?? null;
  const candidates = (view.content.source_candidates ?? []).map((row) => ({
    title: typeof row.title === "string" ? row.title : "未命名线索",
    url: typeof row.url === "string" ? row.url : "",
    published: typeof row.published_at === "string" ? row.published_at : null,
  }));
  const known = new Set((query.data ?? []).flatMap((row) => (row.status === "available" && row.url ? [row.url] : [])));
  const rows = query.data ?? [];
  return (
    <>
      <div>
        <div className="gtitle">
          <span className="grow">{rows.length} 份资料</span>
          <button type="button" className="link" onClick={() => view.openPanel({ kind: "add" })} disabled={view.locked} title={view.locked ? "本轮研究进行中，结束后再添加" : undefined}>
            <Icon name="plus" size={18} />添加资料
          </button>
        </div>
        {query.isLoading ? <div className="skeleton line" /> : null}
        {query.isError ? <p className="note inset">资料列表暂时无法加载。</p> : null}
        {query.data && rows.length === 0 ? <p className="note inset">这个研究还没有资料。添加文件、文本或官方网址后，下一轮研究会读取它们。</p> : null}
        {rows.length > 0 ? (
          <div className="list">
            {rows.map((source) => {
              if (source.status !== "available") {
                return <div key={source.source_id} className="item"><span className="title">资料不可用</span><span className="meta mono">{source.source_id}</span></div>;
              }
              const coverage = readCoverage(view.content, source.source_id);
              const reason = ineligibility(source, asOf);
              const site = safeExternalHref(source.url);
              const canReextract = source.retrieval_method === "user_pdf" && Boolean(source.original_pdf_available) && Boolean(source.pdf_text_spacing_warning);
              return (
                <div key={source.source_id} className="item">
                  <div className="source-heading">
                    <span className="title">{site && <SiteIdentity host={site.host} />}{source.title}</span>
                    <button type="button" className="icon-btn" title="打开原文" aria-label="打开原文" aria-description={source.title}
                      onClick={() => view.openPanel({ kind: "reader", sourceId: source.source_id, range: coverage.ranges[0] ?? null })}>
                      <Icon name="read" size={21} />
                    </button>
                  </div>
                  <span className="meta">{sourceSummary(source)}
                    {coverage.totalCharacters && coverage.readCharacters < coverage.totalCharacters
                      ? ` · 已读 ${Math.min(99, Math.round(coverage.readCharacters * 100 / coverage.totalCharacters))}%` : null}
                  </span>
                  {sourceRestrictions(source) ? <span className="flag">{sourceRestrictions(source)}</span> : null}
                  {reason ? <span className="flag">下一轮不会读取：{INELIGIBLE_TEXT[reason]}</span> : null}
                  {source.pdf_text_spacing_warning ? (
                    <span className="flag">
                      {canReextract ? "PDF 提取的文字间距可能有误，可以换一种顺序重新提取。" : "PDF 提取的文字间距可能有误，可对照原始文档或保存后重新上传提取。"}
                    </span>
                  ) : null}
                  <Disclosure summary="详情">
                    <span className="meta">{sourceMeta(source)}</span>
                    <Permissions source={source} />
                    {coverage.totalCharacters ? <CoverageBar ranges={coverage.ranges} total={coverage.totalCharacters} /> : null}
                    <span className="meta">
                      {coverage.totalCharacters !== null ? `已读 ${formatInteger(coverage.readCharacters)} / ${formatInteger(coverage.totalCharacters)} 字符` : `已读 ${formatInteger(coverage.readCharacters)} 字符`}
                      {" · "}{VERIFICATION_LABEL[source.verification] ?? source.verification}
                    </span>
                  </Disclosure>
                  {(canDownloadOriginal(source) || canReextract) && <div className="actions-row">
                    <DownloadOriginalButton source={source} />
                    {canReextract ? <ReextractButton source={source} /> : null}
                  </div>}
                </div>
              );
            })}
          </div>
        ) : null}
      </div>
      {candidates.length > 0 ? (
        <div>
          <div className="gtitle">候选线索 · 未核验</div>
          <div className="list leads">
            {candidates.map((lead, index) => {
              let host = "";
              let web = false;
              try {
                const parsed = new URL(lead.url);
                host = parsed.host;
                web = parsed.protocol === "https:" || parsed.protocol === "http:";
              } catch { host = ""; }
              const acquired = known.has(lead.url);
              const fetchable = !acquired && isFetchableUrl(lead.url, secAvailable, fetchOptions);
              return (
                <div key={`${lead.url}-${index}`} className="lead">
                  <span>{web && host && <SiteIdentity host={host} />}{lead.title}</span>
                  <span className="meta">{[lead.published ? formatDateTime(lead.published).slice(0, 10) : null, acquired ? "已获取" : "未获取"].filter(Boolean).join(" · ")}</span>
                  {!acquired && (fetchable || web) ? (
                    <span className="lead-actions">
                      {fetchable ? (
                        <button type="button" className="link" disabled={view.locked} onClick={() => view.openPanel({ kind: "add", initial: { tab: "url", url: lead.url, title: lead.title } })}>
                          <Icon name="fetch" size={13} />获取原文
                        </button>
                      ) : (
                        <a className="link" href={lead.url} target="_blank" rel="noopener noreferrer"><Icon name="external" size={13} />打开网页</a>
                      )}
                    </span>
                  ) : null}
                </div>
              );
            })}
          </div>
          <p className="note inset">{LEAD_NOTE}{candidates.some((lead) => !isFetchableUrl(lead.url, secAvailable, fetchOptions)) ? " 无法直接获取的网页，可以保存后按文件添加。" : ""}</p>
        </div>
      ) : null}
    </>
  );
}

function factFlags(fact: ResearchV2.ResearchFact): string[] {
  const flags: string[] = [];
  if (fact.currency_quote_missing) flags.push("引文中没有出现币种");
  if (fact.currency_unspecified) flags.push("没有标注币种");
  if (fact.scale_quote_missing) flags.push("引文中没有出现数量单位");
  return flags;
}

function NumbersTab() {
  const view = useTopicView();
  const calculations = view.content.calculations ?? [];
  const facts = view.content.facts ?? [];
  const factById = new Map(facts.map((fact) => [fact.fact_id, fact]));
  const current = new Set(currentCalculations(calculations).map((calc) => calc.calculation_id));
  const openFact = (fact: ResearchV2.ResearchFact) =>
    view.openPanel({ kind: "reader", sourceId: fact.source_id, range: [fact.location.character_start, fact.location.character_end] });
  if (calculations.length === 0 && facts.length === 0) return <p className="empty-note">还没有记录数字。</p>;
  return (
    <>
      {calculations.length > 0 ? (
        <div>
          <div className="gtitle">计算 · {calculations.length}</div>
          <div className="list">
            {[...calculations.map((calc, index) => ({ calc, index }))]
              .sort((a, b) => Number(!current.has(a.calc.calculation_id)) - Number(!current.has(b.calc.calculation_id)))
              .map(({ calc, index }) => {
              const quantity = formatQuantity(calc.value, calc.unit, calc.currency);
              const turn = view.turnNumber(calc.turn_id);
              const superseded = !current.has(calc.calculation_id);
              const problems = calcChecks(calc).filter((check) => check.label === "输入不可核验");
              return (
                <div key={calc.calculation_id} className={superseded ? "item superseded" : "item"}>
                  <div className="line">
                    <div className="grow">
                      {calculationTitle(calc)}
                      <div className="meta">{[turn ? `第 ${turn} 轮` : "你添加", superseded ? "已被后面的计算更正" : ""].filter(Boolean).join(" · ")}</div>
                      {problems.map((check) => <div key={check.label} className="flag">{check.label}</div>)}
                    </div>
                    <div className="right"><div className="value lg">{quantity.value}</div>{quantity.unit ? <div className="meta">{quantity.unit}</div> : null}</div>
                  </div>
                  <Disclosure summary="核对详情">
                    <div className="meta">{calc.expression}</div>
                    <div className="chips">
                      {calc.inputs.map((input) => {
                        const fact = factById.get(input.fact_id);
                        return fact ? (
                          <button key={input.fact_id} type="button" className="fact-ref" onClick={() => openFact(fact)} title={input.fact_id}>
                            {[fact.label, fact.period, formatQuantity(fact.value, fact.unit, fact.currency).value].filter(Boolean).join(" · ")}
                          </button>
                        ) : <span key={input.fact_id} className="meta">{[input.value, input.period].filter(Boolean).join(" · ")}</span>;
                      })}
                      {calcChecks(calc).map((check) => <span key={check.label} className={`role light ${check.tone}`}>{check.label}</span>)}
                    </div>
                  </Disclosure>
                  {calc.legacy_unit_warning ? <RecalculateRow index={index} /> : null}
                </div>
              );
            })}
          </div>
        </div>
      ) : null}
      {facts.length > 0 ? (
        <div>
          <div className="gtitle">数字 · {facts.length}</div>
          <div className="list">
            {facts.map((fact) => {
              const quantity = formatQuantity(fact.value, fact.unit, fact.currency);
              const turn = view.turnNumber(fact.turn_id);
              return (
                <button key={fact.fact_id} type="button" className="item" onClick={() => openFact(fact)}>
                  <div className="line">
                    <div className="grow">
                      {fact.label}
                      <div className="meta">{[fact.period ? shortPeriod(fact.period) : null, turn ? `第 ${turn} 轮` : null].filter(Boolean).join(" · ")}</div>
                      {factFlags(fact).map((flag) => <div key={flag} className="flag">{flag}</div>)}
                    </div>
                    <div className="right"><div className="value">{quantity.value}</div>{quantity.unit ? <div className="meta">{quantity.unit}</div> : null}</div>
                  </div>
                </button>
              );
            })}
          </div>
          <p className="note inset">{CALC_NOTE}</p>
        </div>
      ) : null}
      {facts.length >= 2 ? <NewCalculation facts={facts} /> : null}
    </>
  );
}

function calculationErrorText(error: unknown): string {
  if (error instanceof ApiError && error.status === 409) return CONFLICT_TEXT;
  if (error instanceof ApiError && error.status === 422) {
    if (/requires review|unspecified|not identified/i.test(error.message)) return "所选数字的引文、币种或单位需要先复核，暂时不能计算。";
    if (/missing or ambiguous/i.test(error.message)) return "所选数字在当前版本中不存在。";
    if (/limit/i.test(error.message)) return "这个研究的计算数量已达上限。";
    return "这两个数字不能用这个公式计算。请检查期间、单位和币种。";
  }
  return describeError(error);
}

function RecalculateRow({ index }: { index: number }) {
  const view = useTopicView();
  const recalc = useRecalculate(view.topicId);
  return (
    <>
      <span className="flag">旧版本把百分比之差记成了百分比，需要重新计算。</span>
      <div className="actions-row">
        <button type="button" className="btn" disabled={view.locked || recalc.isPending}
          onClick={() => recalc.mutate({ parentVersionId: view.version.version_id, index }, { onSuccess: () => view.notify("已重新计算，并保存为新版本。") })}>
          {recalc.isPending ? "正在计算…" : "重新计算"}
        </button>
        {recalc.isError ? <span className="inline-error" role="alert">{calculationErrorText(recalc.error)}</span> : null}
      </div>
    </>
  );
}

function factOption(fact: ResearchV2.ResearchFact): string {
  const quantity = formatQuantity(fact.value, fact.unit, fact.currency);
  return `${fact.label} · ${fact.period} · ${quantity.value}${quantity.unit ? ` ${quantity.unit}` : ""}`;
}

/** Spec §4.4 新建计算: the backend computes with recorded facts and saves a new version. */
function NewCalculation({ facts }: { facts: readonly ResearchV2.ResearchFact[] }) {
  const view = useTopicView();
  const create = useCreateCalculation(view.topicId);
  const ids = useId();
  const [formula, setFormula] = useState<FormulaId>("growth_percent");
  const [first, setFirst] = useState("");
  const [second, setSecond] = useState("");
  const spec = FORMULAS.find((item) => item.id === formula)!;
  const same = first !== "" && first === second;
  const ready = first !== "" && second !== "" && !same && !view.locked && !create.isPending;
  const blocked = (fact: ResearchV2.ResearchFact) => fact.verification === "user_edited_value_not_in_quotation";
  const submit = () => {
    if (!ready) return;
    create.mutate({ parent_version_id: view.version.version_id, formula, first_fact_id: first, second_fact_id: second }, {
      onSuccess: (topic) => {
        const latest = topic.versions[topic.versions.length - 1];
        const result = latest?.content.calculations?.[latest.content.calculations.length - 1];
        const quantity = result ? formatQuantity(result.value, result.unit, result.currency) : null;
        view.notify(result && quantity ? `已计算${calculationTitle(result)}：${quantity.value}${quantity.unit ? ` ${quantity.unit}` : ""}。已保存为新版本。` : "已计算并保存为新版本。");
        setFirst("");
        setSecond("");
      },
    });
  };
  const select = (id: string, label: string, value: string, onChange: (value: string) => void) => (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <select id={id} value={value} onChange={(event) => onChange(event.target.value)} disabled={view.locked}>
        <option value="">选择数字</option>
        {facts.map((fact) => <option key={fact.fact_id} value={fact.fact_id} disabled={blocked(fact)}>{factOption(fact)}{blocked(fact) ? "（需复核）" : ""}</option>)}
      </select>
    </div>
  );
  return (
    <Disclosure summary="新建计算">
      <Segmented label="公式" options={FORMULAS.map((item) => ({ value: item.id, label: item.label }))} value={formula} onChange={setFormula} />
      <span className="note">{spec.hint}</span>
      {select(`${ids}-first`, spec.first, first, setFirst)}
      {select(`${ids}-second`, spec.second, second, setSecond)}
      {same ? <span className="inline-error">请选择两个不同的数字。</span> : null}
      <div className="actions-row">
        <button type="button" className="btn primary" onClick={submit} disabled={!ready} title={view.locked ? "本轮研究进行中，结束后再计算" : undefined}>
          {create.isPending ? "正在计算…" : "计算"}
        </button>
      </div>
      {create.isError ? <span className="inline-error" role="alert">{calculationErrorText(create.error)}</span> : null}
      <p className="note">计算由系统按已记录的数字完成，结果会保存为新版本。</p>
    </Disclosure>
  );
}

function StepsTab({ turnKey, onTurn }: { turnKey: string | undefined; onTurn: (turnKey: string) => void }) {
  const view = useTopicView();
  const options = view.turns.map((turn) => ({ value: turn.turn_id, label: `第 ${view.turnNumber(turn.turn_id) ?? "?"} 轮` }));
  if (view.live) options.push({ value: LIVE_TURN, label: "进行中" });
  if (options.length === 0) return <p className="empty-note">还没有研究过程。</p>;
  const selected = options.some((option) => option.value === turnKey) ? turnKey! : options[options.length - 1]!.value;
  const liveSelected = Boolean(selected === LIVE_TURN && view.live);
  const selectedTurn = liveSelected ? undefined : view.turns.find((turn) => turn.turn_id === selected);
  const events = liveSelected ? view.live!.events : parseTurnEvents(selectedTurn?.events);
  // Keep the chronology of failures and substantive notes. Completed calls are itemized under usage.
  const calls = selectedTurn ? stepRows(events.filter(event => event.kind === "model"))
    .flatMap(row => row.kind === "model" ? [row.text] : []) : [];
  const timeline = selectedTurn ? events.filter(event => event.kind !== "model" || event.note?.trim()) : events;
  const current = liveSelected ? view.live!.progress?.current ?? null : null;
  const stream = liveSelected ? view.live!.stream : undefined;
  const interimText = liveSelected ? formatInterimSummary(view.live!.progress?.interim) : "";
  const hasInvalid = events.some((event) => event.kind === "tool" && event.status === "invalid");
  return (
    <>
      {options.length > 1 ? <Segmented label="选择轮次" options={options} value={selected} onChange={onTurn} /> : null}
      {interimText ? <p className="meta pt-interim-bar">{interimText}</p> : null}
      {selectedTurn ? <TurnUsage key={`usage-${selected}`} turn={selectedTurn} calls={calls} /> : null}
      {selectedTurn ? <RequirementReviews turn={selectedTurn} /> : null}
      {timeline.length === 0 && !current ? (
        liveSelected ? (
          <LiveEmptyOrStream stream={stream} idleText="正在等待研究过程输出…" inPanel />
        ) : (
          <p className="empty-note">这一轮还没有记录步骤。</p>
        )
      ) : (
        <ProcessTimeline key={`steps-${selected}`} events={timeline} current={current} live={liveSelected} stream={stream} inPanel />
      )}
      {hasInvalid ? <p className="note inset">{INVALID_NOTE}</p> : null}
    </>
  );
}

const REVIEW_VERDICT: Record<string, string> = {
  supported: "复核认为支持", conditional: "在条件下成立", partial: "依据支持，只回答了一部分", weaker: "仅支持较弱结论",
  contradicted: "与依据冲突", irrelevant: "依据不相关", insufficient: "依据不足",
};

function RequirementReviews({ turn }: { turn: ResearchV2.ResearchTurn }) {
  const view = useTopicView();
  const requirements = turn.requirement_plan ?? [];
  const reviews = turn.semantic_reviews ?? [];
  const history = turn.requirement_plan_history ?? [];
  if (!requirements.length && !reviews.length && !history.length) return null;
  return (
    <section aria-label="问题要求与依据核验">
      <div className="gtitle">问题要求与依据核验</div>
      <p className="note inset">核验意见辅助你检查依据，不能代替对原文和条件的复核。</p>
      {requirements.map((requirement) => (
        <div className="item" key={requirement.requirement_id}>
          <span className="title">{requirement.deliverable}</span>
          <span className="meta">{requirement.priority === "optional" ? "可选" : "核心"} · 版本 {requirement.revision} · {requirement.source.sequence ? `追加要求 ${requirement.source.sequence}` : "原问题"}：{requirement.source.excerpt}</span>
          <p>需要的依据：{requirement.evidence_needed}</p>
          {(requirement.user_conditions ?? []).map((condition, index) => <p key={index}>用户条件：{condition.excerpt}</p>)}
          {(requirement.assumptions ?? []).map((assumption, index) => <p key={index}>研究假设：{assumption}</p>)}
        </div>
      ))}
      {history.length ? <details className="item">
        <summary>查看先前的问题要求</summary>
        {history.map((revision) => revision.map((item) => <p key={`${item.revision}:${item.requirement_id}`}>版本 {item.revision} · {item.deliverable}（{item.source.excerpt}）</p>))}
      </details> : null}
      {reviews.map((review, index) => {
        const claim = (view.content.claims ?? []).find((item) => item.claim_id === review.claim_id);
        const requirement = requirements.find((item) => item.requirement_id === review.requirement_id);
        return (
          <div className="item" key={`${review.review_key}-${index}`}>
            <span className="title">{REVIEW_VERDICT[review.verdict] ?? "待核验"}</span>
            {requirement ? <span className="meta">对应要求：{requirement.deliverable}</span> : <span className="meta">对应要求：{review.requirement_text || turn.question}</span>}
            {claim ? <button type="button" className="link" onClick={() => view.gotoClaim(review.claim_id)}>查看结论：{claim.text}</button> : <span className="meta">结论在当前版本不可见。</span>}
            <p>{review.reason}</p>
            {review.condition ? <p>成立条件：{review.condition}</p> : null}
            {review.evidence.map((raw, evidenceIndex) => {
              const evidence = raw as typeof raw & { kind?: "source" | "user" | "assumption" | "concept"; sequence?: number | null; source_id?: string | null };
              const kind = evidence.kind ?? "source";
              return <div key={evidenceIndex} className="note inset">
                <span>{kind === "user" ? (evidence.sequence ? `用户补充 ${evidence.sequence}` : "原问题") : kind === "assumption" ? "研究假设" : kind === "concept" ? "待核验概念" : "资料原文"}：{evidence.quotation}</span>
                {kind === "source" && evidence.source_id ? <button type="button" className="link" onClick={() => view.openPanel({ kind: "reader", sourceId: evidence.source_id!, range: [evidence.character_start, evidence.character_end] })}>查看原文</button> : null}
              </div>;
            })}
          </div>
        );
      })}
    </section>
  );
}

