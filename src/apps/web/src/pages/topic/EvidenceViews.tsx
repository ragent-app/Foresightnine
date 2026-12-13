import { Icon } from "../../ui/icons";
import { Fragment, useContext, useId, useMemo, useState } from "react";
import type { ResearchV2 } from "@foresightnine/contracts";
import type { CoverageDocument, CoverageMapView, CoverageRow, ReconciliationCell, ReconciliationRow, ReconciliationView, TurnAttributionView } from "../../api/types";
import { ATTRIBUTION_NOTE_LABEL, COVERAGE_STATUS_TONE, RECONCILIATION_BADGE_LABEL, SOURCE_CLASS_LABEL } from "../../lib/copy";
import { formatInteger, formatNumberString } from "../../lib/format";
import { parseAttributions, parseCoverageMap, parseReconciliation } from "../../lib/research";
import { safeExternalHref } from "../../lib/markdownSafety";
import { SiteIcon, SourceMark } from "../../ui/SiteIcon";
import { Info } from "lucide-react";
import { TopicContext } from "./context";

const BADGE_TONE: Readonly<Record<string, string>> = {
  single_source: "neutral",
  consistent: "support",
  rounding_only: "neutral",
  differs_minor: "review",
  differs_material: "error",
};

/** 数据截至: one line per category that has data, with a staleness badge against the research clock. */
export function stalenessLabel(row: CoverageRow): { text: string; stale: boolean } | null {
  if (row.is_stale === true) {
    const days = row.trading_days_behind;
    return { text: days !== null && days > 0 ? `已落后 ${formatInteger(days)} 个交易日` : "数据已过期", stale: true };
  }
  if (row.days_behind_clock !== null && row.days_behind_clock > 0) {
    return { text: `早 ${formatInteger(row.days_behind_clock)} 天`, stale: false };
  }
  return null;
}

// Keep the source's recorded calendar day, independent of the browser's time zone.
function sourceDate(value: string) {
  return value.match(/^\d{4}-\d{2}-\d{2}(?=T| |$)/)?.[0] ?? value;
}

function sourceTime(value: string, includeDate = false) {
  // Keep the original offset and precision; do not move a publication into a different day.
  return value.replace(/^(\d{4}-\d{2}-\d{2})T([\d:.]+)(Z|[+-]\d{2}:\d{2})$/, (_, day, time, offset) =>
    `${includeDate ? day + " " : ""}${time} UTC${offset === "Z" || offset === "+00:00" ? "" : offset}`);
}

function useSourceInfo(cell: ReconciliationCell) {
  const view = useContext(TopicContext);
  const source = view?.sources.get(cell.source_id);
  const canDisplay = source?.permissions?.display !== false;
  const url = canDisplay ? safeExternalHref(source?.url) : null;
  const host = cell.host?.trim().toLowerCase() || url?.host;
  const kind = SOURCE_CLASS_LABEL[cell.source_class] ?? cell.source_class;
  const link = url && host && url.host.replace(/^www\./, "") === host.replace(/^www\./, "") ? url.href : null;
  return { view, source, kind, host, link, canDisplay };
}

function SourceDetails({ cell, id }: { cell: ReconciliationCell; id: string }) {
  const { view, source, kind, host, link, canDisplay } = useSourceInfo(cell);
  const label = host || (canDisplay && source?.title) || kind;
  return (
    <div className="ev-origin" id={id}>
      {canDisplay && cell.quotation_excerpt && <blockquote>{cell.quotation_excerpt}</blockquote>}
      <div className="ev-byline">
        <span>{label}</span>
        {cell.as_of && sourceDate(cell.as_of) !== cell.as_of && <span>数据截至 <time title={cell.as_of} dateTime={cell.as_of}>{sourceTime(cell.as_of)}</time></span>}
        {cell.published_at && (cell.as_of || sourceDate(cell.published_at) !== cell.published_at) && <span>发布于 <time title={cell.published_at} dateTime={cell.published_at}>{sourceTime(cell.published_at, !!cell.as_of)}</time></span>}
      </div>
      {link && <a className="link" href={link} target="_blank" rel="noopener noreferrer">打开来源网页</a>}
      {source && canDisplay && <button type="button" className="link" onClick={() => {
        const fact = view?.content.facts?.find(f => f.fact_id === cell.fact_id && f.source_id === cell.source_id);
        view?.openPanel({kind:"reader", sourceId:cell.source_id, range:fact ? [fact.character_start, fact.character_end] : null});
      }}>查看原文</button>}
    </div>
  );
}

// Preserve the recorded decimal and scale exactly. Only a separate currency code
// gets a secondary type style, never a multiplier or a unit from the quotation.
function MetricValue({ value }: { value: string }) {
  const parts = /^([+−-]?[\d,.]+)( [A-Z]{3})$/.exec(value);
  return <b>{parts ? <>{parts[1]}<span>{parts[2]}</span></> : value || "—"}</b>;
}

// Only headline the recorded pair. A normalized difference can use a different
// scale than a quoted value (e.g. millions), so verify the displayed decimals too.
function differenceLabel(row: ReconciliationRow) {
  const diff = row.difference;
  if (row.status !== "differs" || !diff || row.cells.length !== 2 || !/[1-9]/.test(diff.abs)) return null;
  const [a, b] = diff.between.map(id => row.cells.find(c => c.fact_id === id));
  if (!a || !b) return null;
  if (diff.unit === "percentage_points") return formatNumberString(diff.abs) + " 个百分点";
  const currencyValue = /^([+-]?\d+(?:\.\d+)?) ([A-Z]{3})$/;
  const left = currencyValue.exec(a.display_value);
  const right = currencyValue.exec(b.display_value);
  if (diff.unit || !left || !right || left[2] !== right[2]) return null;
  const precision = (n: string) => n.split(".")[1]?.length ?? 0;
  const digits = Math.max(precision(left[1]!), precision(right[1]!), precision(diff.abs));
  const scaled = (n: string) => BigInt(n.replace(".", "") + "0".repeat(digits - precision(n)));
  const delta = scaled(left[1]!) - scaled(right[1]!);
  if (scaled(diff.abs) !== (delta < 0n ? -delta : delta)) return null;
  const amount = digits === 2 && precision(diff.abs) < 2
    ? diff.abs + (diff.abs.includes(".") ? "0" : ".00") : diff.abs;
  return formatNumberString(amount) + " " + (left[2] === "USD" ? "美元" : left[2]);
}

function SourceValue({ cell, active, panelId, toggle }: {
  cell: ReconciliationCell; active: boolean; panelId: string; toggle: () => void;
}) {
  const { host, kind } = useSourceInfo(cell);
  const date = cell.as_of || cell.published_at;
  return (
    <button type="button" className="ev-source" title={host || kind} aria-expanded={active}
      aria-controls={active ? panelId : undefined} onClick={toggle}>
      <span className="ev-identity">
        {host && <SourceMark host={host} />}
        <span>{kind}{cell.is_reference && <span className="ev-ref-label"> · 参考</span>}</span>
      </span>
      {date && <span className="ev-when">{cell.as_of ? "截至" : "发布于"} <time dateTime={date}>{sourceDate(date)}</time></span>}
      <MetricValue value={cell.display_value} />
      <Icon name="down" size={16} aria-hidden="true" />
      {cell.low_ocr_confidence && <span className="role light review">OCR 置信度低</span>}
    </button>
  );
}

function ReconRow({ row, first }: { row: ReconciliationRow; first: boolean }) {
  const [selected, setSelected] = useState<number | null>(null);
  const panelId = useId();
  const tone = BADGE_TONE[row.badge] ?? "neutral";
  const refKind = row.reference?.source_class;
  const reference = row.cells.find(cell => cell.is_reference);
  const amount = differenceLabel(row);
  const verdict = row.badge === "single_source" ? "仅单一来源，未交叉核实" : RECONCILIATION_BADGE_LABEL[row.badge] ?? row.badge;
  const count = formatInteger(row.independent_source_count);
  const showCount = row.badge !== "single_source" && (row.independent_source_count < 2 || row.independent_source_count !== row.cells.length);
  const mixedDates = row.cells.some(cell => cell.as_of) && row.cells.some(cell => !cell.as_of && cell.published_at);
  return (
    <tr>
      <th scope="row">
        <div className="ev-metric">
          <span className="ev-title">{row.title.zh || row.title.en}{amount && <>相差 <span className={tone}>{amount}</span></>}</span>
          {!amount && <span className={`role light ${tone}`}>{verdict}</span>}
        </div>
        {amount && mixedDates && <p className="ev-hint">请核实两项数据是否同期。</p>}
        <details className="ev-method">
          <summary title="核对说明" aria-label="核对说明"><Info size={20} aria-hidden="true" /></summary>
          <p>{count} 个独立来源{amount && <> · {verdict}</>}{reference && row.reference?.value && <> · 参考值 {row.reference.value}</>}</p>
          {first && <p>只对照已记录且可匹配的数值。差异可能来自口径或模型解释，原始数值不变。</p>}
        </details>
      </th>
      <td className="ev-values">
        {!reference && row.reference?.value && <div className="ev-reference">
          参考值 <MetricValue value={row.reference.value} />
          {refKind && <span> · {SOURCE_CLASS_LABEL[refKind] ?? refKind}</span>}
        </div>}
        {row.cells.length ? <div className="ev-cells">
          {row.cells.map((cell, idx) => (
            <Fragment key={`${cell.fact_id}-${idx}`}>
              <SourceValue cell={cell} active={selected === idx} panelId={panelId}
                toggle={() => setSelected(selected === idx ? null : idx)} />
              {selected === idx && <SourceDetails cell={cell} id={panelId} />}
            </Fragment>
          ))}
        </div> : <span className="meta">未记录来源数值</span>}
        {showCount && <div className="ev-count">{count} 个独立来源</div>}
      </td>
    </tr>
  );
}

const priority = { differs_material:0, differs_minor:1, single_source:2, rounding_only:3, consistent:4 };

export function ReconciliationTable({ view }: { view: ReconciliationView }) {
  const rows = [...view.rows].sort((a,b) => priority[a.badge]-priority[b.badge]);
  return (
    <div className="ev-comparison">
      <table className="ev-table" aria-label="多来源口径核对">
        <thead className="sr-only"><tr>
          <th scope="col">指标</th>
          <th scope="col">各来源数值</th>
        </tr></thead>
        <tbody>{rows.map((row, index) => <ReconRow first={index === 0} key={row.row_id} row={row} />)}</tbody>
      </table>
    </div>
  );
}

function docPagesNote(doc: CoverageDocument): string[] {
  const parts: string[] = [];
  const pages = doc.pages;
  if (!pages) return parts;
  const needsOcr = (pages.by_status["needs_ocr"] ?? 0) + (pages.by_status["text_partial"] ?? 0);
  if (needsOcr > 0) parts.push(`${formatInteger(needsOcr)} 页待 OCR`);
  if (pages.unread_text_pages > 0) parts.push(`${formatInteger(pages.unread_text_pages)} 页文字未读`);
  if (pages.ocr_low_confidence_pages.length > 0) parts.push(`OCR 低置信度页：${pages.ocr_low_confidence_pages.slice(0, 8).join("、")}`);
  return parts;
}

const SOURCE_ORIGINS: Record<string, string> = { regulatory_filing: "监管披露", verified_issuer: "已确认发行人", issuer_candidate_unverified: "可能为发行人网站（未确认）", website_unverified: "网站来源（身份未确认）", data_provider: "数据服务", user_upload: "用户上传", unknown: "来源身份未知" };
const INGESTION: Record<string, string> = { user_supplied: "用户提供", official: "官方来源", market_data: "行情数据" };
const METHODS: Record<string, string> = {
  web_html: "网页",
  web_pdf: "网页 PDF",
  user_pdf: "上传 PDF",
  user_html: "上传网页",
  user_pptx: "上传 PPTX",
  user_docx: "上传 DOCX",
  user_text: "上传文本/字幕",
  user_supplied: "用户输入",
  official_html: "官方网页",
  sec_filing_html: "监管文件",
  sec_earnings_release: "SEC 业绩新闻稿",
  sec_filing_table: "SEC 财报表格",
  sec_filing_sections: "SEC 章节拆解",
  sec_material_events: "SEC 重大事件",
  market_data: "行情接口",
  historical_prices: "历史价格",
  sec_companyfacts: "监管结构化财务数据",
  sec_companyconcept: "监管结构化财务数据",
  structured_financials: "结构化财务数据",
  fmp_consensus: "一致预期（BYOK）",
  fmp_transcript: "电话会纪要（BYOK）",
  peer_relative_valuation: "同业相对估值",
  governance_capital_audit: "治理与资本审计",
  call_qa_verification: "电话会 Q&A 核验",
};
const PERMISSIONS: Record<string, string> = { store: "保存", model_input: "模型使用", display: "展示", export: "导出" };

// Only reveal user-opened details, never move the page for an automatic warning.
function revealCheck(event: React.MouseEvent<HTMLElement>) {
  const details = event.currentTarget.closest("details");
  if (!details || details.open) return;
  requestAnimationFrame(() => {
    if (details.isConnected && details.open) details.scrollIntoView?.({ block: "nearest" });
  });
}

// Saved coverage contains a row for every possible category. Only suppress
// the server's boilerplate, never an instrument-specific exception on that row.
function coverageForDisplay(raw: unknown): CoverageMapView | null {
  const coverage = parseCoverageMap(raw);
  if (!coverage) return null;
  const rows = coverage.rows.flatMap(row => {
    const notes = [...new Set(row.not_established.map(note => note.trim()).filter(note =>
      note && !(row.status === "not_attempted" &&
        /^No .+ were requested in this run; nothing is established for this category\.$/.test(note))))];
    if (row.status === "not_attempted" && !notes.length && !row.data_as_of && !row.sources_obtained) return [];
    return [{ ...row, not_established: notes }];
  });
  return rows.length || coverage.documents.length ? { ...coverage, rows } : null;
}

// The saved UI payload exposes sentences, not the underlying reason codes.
// Keep unfamiliar warnings verbatim and the technical reasons available.
function CoverageNote({ text }: { text: string }) {
  const unknownDates = text.match(/^Publication dates are unknown for (\d+) source\(s\);/);
  if (unknownDates) return <span className="why">{unknownDates[1]} 份资料的发布日期不明</span>;
  const unread = text.match(/^(\d+) acquired source\(s\) were never read;/);
  if (unread) return <span className="why">{unread[1]} 份资料尚未阅读</span>;
  const price = text.match(/^No exchange price data for (.+?): .+; its prices in this run come from news or other non-exchange sources\.$/);
  const failures = text.match(/^(\d+) access\(es\) for .+ failed \(/);
  const explanation = price ? `${price[1]} 的报价来自非交易所来源`
    : failures ? `${failures[1]} 次资料获取失败`
    : /^No .+ could be obtained \(.+; reasons: /.test(text) ? "查看获取原因" : null;
  return explanation
    ? <details className="why reader-hash"><summary>{explanation}</summary>{text}</details>
    : <span className="why">{text}</span>;
}

function CoverageMapBlock({ coverage, standalone }: { coverage: CoverageMapView; standalone: boolean }) {
  const { rows, documents: docs, clock_date: clock } = coverage;
  if (!docs.length && !rows.length) return null;
  const dated = rows.some(row => row.data_as_of);
  const stale = rows.some(row => row.data_as_of && row.is_stale);
  const gaps = rows.filter(row => row.not_established.length || COVERAGE_STATUS_TONE[row.status] === "review");
  const issues = docs.some(doc => docPagesNote(doc).length > 0 ||
    doc.origin?.endsWith("_unverified") || (doc.permissions && Object.values(doc.permissions).includes(false)));
  const warning = stale ? "数据已过期" : gaps.length ? `${gaps.length} 类有缺口` : issues ? "资料待检查" : null;
  const single = rows.length === 1 ? rows[0] : null;
  if (single?.status === "obtained" && single.data_as_of && !docs.length && !warning && !stalenessLabel(single) &&
      (!clock || clock === single.data_as_of)) {
    return <div className="ev-date-only">
      <span>{single.label.zh || single.category}</span>
      <time dateTime={single.data_as_of}>截至 {single.data_as_of}</time>
    </div>;
  }
  return (
    <details className="ev-coverage" data-single={single ? "" : undefined} open={standalone || !!warning}>
      <summary onClick={revealCheck}>
        <strong>{dated ? "资料与日期" : "资料覆盖"}</strong>
        {warning && <span data-warning>{warning}</span>}
      </summary>
      {dated && clock && rows.some(row => row.data_as_of && row.data_as_of !== clock) && <p className="ev-clock">研究日 {clock}</p>}
      {rows.length > 0 && <ul className="ev-asof" aria-label={dated ? "数据截至" : "各类资料"}>
        {rows.map(row => {
          const age = row.data_as_of && stalenessLabel(row);
          const tone = COVERAGE_STATUS_TONE[row.status] ?? "neutral";
          return (
            <li key={row.category}>
              <span className="ev-asof-k">{row.label.zh || row.category}</span>
              {row.data_as_of && <time dateTime={row.data_as_of}>{row.data_as_of}</time>}
              {age && <span className="ev-age" data-stale={age.stale || undefined} data-testid="staleness">{age.text}</span>}
              {row.status !== "not_attempted" && (!row.data_as_of || row.status !== "obtained") &&
                <span className={`role light ${tone}`}>{row.status_label.zh || row.status}</span>}
              {row.not_established.map(statement => <CoverageNote key={statement} text={statement} />)}
            </li>
          );
        })}
      </ul>}
      {docs.length > 0 && <CoverageDocuments docs={docs} />}
    </details>
  );
}

function documentInfo(doc: CoverageDocument) {
  const permissions = Object.entries(doc.permissions ?? {});
  return {
    identity: [SOURCE_ORIGINS[doc.origin ?? "unknown"] ?? "来源身份未知", ...docPagesNote(doc)].join(" · "),
    restricted: permissions.filter(([, allowed]) => !allowed).map(([key]) => PERMISSIONS[key] ?? key).join("、"),
    details: [
      doc.ingestion_kind && INGESTION[doc.ingestion_kind],
      doc.retrieval_method && METHODS[doc.retrieval_method],
      doc.permissions && "权限：" + (permissions.filter(([, allowed]) => allowed).map(([key]) => PERMISSIONS[key] ?? key).join("、") || "无"),
    ].filter(Boolean).join(" · "),
  };
}

function DocumentInfo({ info }: { info: ReturnType<typeof documentInfo> }) {
  return <>
    <span className="meta">{info.identity}</span>
    {(info.details || info.restricted) && <details className="reader-hash">
      <summary>资料详情</summary>
      {info.details && <span className="meta">{info.details}</span>}
      {info.restricted && <div className="meta">不可{info.restricted}</div>}
    </details>}
  </>;
}

function CoverageDocuments({ docs }: { docs: CoverageDocument[] }) {
  // A batch from the same provider often has identical origin and rights.
  // Keep per-document exceptions, especially OCR and permission differences.
  const info = docs.map(documentInfo);
  const first = info[0]!;
  const shared = docs.length > 1 && info.every(item => item.identity === first.identity &&
    item.restricted === first.restricted && item.details === first.details) && !docs.some(doc => docPagesNote(doc).length);
  const titles = <ul className="ev-docs" aria-label="来源身份与覆盖">
    {docs.map((doc, index) => <li key={doc.source_id}>
      <span className="ev-title">{doc.title || doc.source_id}</span>
      {!shared && <DocumentInfo info={info[index]!} />}
    </li>)}
  </ul>;
  return shared ? <div className="ev-shared">
    <DocumentInfo info={first} />
    <details><summary>{docs.length} 份原始资料</summary>{titles}</details>
  </div> : titles;
}

export function AttributionLine({ items }: { items: readonly TurnAttributionView[] }) {
  if (items.length === 0) return null;
  return (
    <p className="note ev-attribution">
      <span aria-label={ATTRIBUTION_NOTE_LABEL}>新闻线索</span>
      {items.map(item => {
        const url = safeExternalHref(item.url);
        const suffix = item.url && ` (${item.url})`;
        const name = (suffix && item.text.endsWith(suffix) ? item.text.slice(0, -suffix.length) : item.text)
          .replace(/^Source:\s*/i, "").trim();
        return url ? <a className="link" key={item.id} href={url.href} target="_blank" rel="noopener noreferrer">
          <SiteIcon host={url.host} />{name || url.host}
        </a> : <span key={item.id}>{item.text}</span>;
      })}
    </p>
  );
}

/** One sentence on what was searched; the individual searches are one tap away. */
function counterEvidence(value: unknown) {
  if (!value || typeof value !== "object") return null;
  const data = value as Record<string, unknown>;
  const attempts = Array.isArray(data.attempts) ? data.attempts.filter((a): a is Record<string, unknown> => !!a && typeof a === "object") : [];
  const findings = Array.isArray(data.linked_findings) ? data.linked_findings.filter((a): a is Record<string, unknown> => !!a && typeof a === "object") : [];
  if (!attempts.length && !findings.length) return null;
  return { attempts, findings };
}

function CounterEvidenceView({ value }: { value: unknown }) {
  const data = counterEvidence(value);
  if (!data) return null;
  const { attempts, findings } = data;
  const external = attempts.filter((a) => a.scope === "external").length;
  const internal = attempts.filter((a) => a.scope === "document").length;
  const other = attempts.length - external - internal;
  const searched = [external ? `外部搜索 ${external} 次` : "", internal ? `文内搜索 ${internal} 次` : "", other ? `其他搜索 ${other} 次` : ""].filter(Boolean).join("、");
  return (
    <details className="ev-counter" open={findings.length > 0}>
      <summary onClick={revealCheck}>
        <strong>{findings.length ? "相反证据" : "暂未发现反证"}</strong>
        {findings.length > 0 && <span data-warning>{findings.length} 条待核实</span>}
      </summary>
      <div className="ev-block">
        <p>{searched ? `${searched}，` : ""}{findings.length ? `找到 ${findings.length} 条可能的反证。` : "未发现反证，但仍不能排除相反的证据。"}</p>
        {findings.length > 0 && <ul>{findings.map((f, index) => <li key={index}><blockquote>{String(f.quotation ?? "")}</blockquote><span className="note">来源独立性未核实</span></li>)}</ul>}
        {attempts.length > 0 && <ul>{attempts.map((a, index) => <li key={index}>{String(a.hypothesis ?? a.target ?? "")}</li>)}</ul>}
      </div>
    </details>
  );
}

/** A single coverage disclosure needs no enclosing "核查" disclosure. */
export function evidenceSection(turn: ResearchV2.ResearchTurn) {
  if (parseReconciliation(turn.reconciliation) || counterEvidence(turn.counter_evidence)) return "checks";
  return coverageForDisplay(turn.coverage_map) ? "coverage" : null;
}

/** One line worth reading next to the answer: stale data or a material mismatch between sources. */
export function evidenceAlert(turn: ResearchV2.ResearchTurn): string | null {
  const coverage = parseCoverageMap(turn.coverage_map);
  const reconciliation = parseReconciliation(turn.reconciliation);
  const stale = coverage?.rows.some((row) => row.data_as_of && stalenessLabel(row)?.stale) ?? false;
  const differs = reconciliation?.rows.some((row) => row.badge === "differs_material") ?? false;
  if (stale && differs) return "部分数据已过期，且不同来源的数字有明显差异。";
  if (stale) return "部分数据已过期。";
  if (differs) return "不同来源的数字有明显差异。";
  return null;
}

/** 数据截至、口径核对表、覆盖与缺口地图和来源署名，来自一轮研究保存的确定性视图。 */
export function EvidenceViews({ turn, attribution = true, coverageOnly = false }: { turn: ResearchV2.ResearchTurn; attribution?: boolean; coverageOnly?: boolean }) {
  const reconciliation = useMemo(() => parseReconciliation(turn.reconciliation), [turn.reconciliation]);
  const coverage = useMemo(() => coverageForDisplay(turn.coverage_map), [turn.coverage_map]);
  const attributions = useMemo(() => parseAttributions(turn.attributions), [turn.attributions]);
  if (!reconciliation && !coverage && !counterEvidence(turn.counter_evidence) && (!attribution || attributions.length === 0)) return null;
  return (
    <div className="ev-views">
      {reconciliation && <ReconciliationTable view={reconciliation} />}
      <div className="ev-checks">
        {coverage && <CoverageMapBlock coverage={coverage} standalone={!reconciliation && !coverageOnly} />}
        <CounterEvidenceView value={turn.counter_evidence} />
      </div>
      {attribution ? <AttributionLine items={attributions} /> : null}
    </div>
  );
}
