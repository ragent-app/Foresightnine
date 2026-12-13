import { DocumentLink } from "./DocumentLink";
import { Icon } from "../../ui/icons";
import type { ResearchV2 } from "@foresightnine/contracts";
import { useSourceText } from "../../api/queries";
import { answerBody, currentCalculations } from "../../lib/answerBody";
import { calcChecks } from "../../lib/copy";
import { formatQuantity } from "../../lib/format";
import { turnContent } from "../../lib/research";

import { Panel } from "../../ui/Panel";
import { calculationTitle } from "./Conversation";
import { useTopicView } from "./context";

function factMeasure(fact: ResearchV2.ResearchFact) {
  return fact.period && fact.label.endsWith("（" + fact.period + "）")
    ? fact.label.slice(0, -fact.period.length - 2) : fact.label;
}

function FactExcerpt({ fact, shared, byPeriod, commonPeriod }: {
  fact: ResearchV2.ResearchFact; shared: boolean; byPeriod: boolean; commonPeriod: boolean;
}) {
  const view = useTopicView();
  const source = view.sources.get(fact.source_id);
  const allowed = source?.permissions?.display === true;
  const text = useSourceText(view.topicId, view.version.version_id, fact.source_id, allowed);
  const { character_start: start, character_end: end } = fact.location;
  const body = text.data?.text;
  const valid = allowed && !text.isError && body && source.content_sha256 && text.data?.content_sha256 === source.content_sha256
    && text.data.source_id === fact.source_id && text.data.permissions?.display !== false
    && Number.isInteger(start) && Number.isInteger(end) && start >= 0 && end > start && end <= body.length
    && (!fact.quotation || body.slice(start, end) === fact.quotation);
  const amount = formatQuantity(fact.value, fact.unit, fact.currency);
  const open = () => view.openPanel({ kind: "reader", sourceId: fact.source_id, range: [start, end] });
  const label = [fact.label, fact.period && !fact.label.includes(fact.period) ? fact.period : null].filter(Boolean).join(" · ");
  const name = byPeriod ? fact.period : commonPeriod ? factMeasure(fact) : label;
  const row = <><span>{name}</span><b>{amount.value} {amount.unit}</b></>;
  return <div className="calc-input">
    {valid && shared ? <button type="button" className="calc-fact" aria-label={`${label} ${amount.value} ${amount.unit}，定位原文`} onClick={open}>
      {row}<Icon name="chev" size={16} aria-hidden />
    </button> : <div className="calc-fact">{row}</div>}
    {!shared && <DocumentLink id={fact.source_id} title={view.sourceTitle(fact.source_id)} onOpen={valid ? open : undefined} />}
    {!source ? <p>此版本无法核对来源。</p>
      : !allowed ? <p>该来源未授权展示原文。</p>
      : text.isLoading ? <p role="status">正在读取原文…</p>
      : valid ? (!shared && <blockquote><mark>{body.slice(start, end)}</mark></blockquote>) : text.isError ? <p>暂时无法读取原文。<button className="link" onClick={() => void text.refetch()}>重试</button></p>
      : <p>原文暂时无法核对，或版本与定位不匹配。</p>}
  </div>;
}

/** Render only the inputs referenced by the selected turn in the displayed version. */
export function CalculationPanel({ turnId, calculationId, onClose }: {
  turnId: string; calculationId?: string | undefined; onClose: () => void;
}) {
  const view = useTopicView();

  const turn = view.turns.find(item => item.turn_id === turnId);
  const items = turn ? turnContent(view.content, turn) : null;
  const report = turn ? answerBody(turn)?.text ?? "" : "";
  const facts = new Map(view.content.facts?.map(fact => [fact.fact_id, fact]));
  const current = new Set(currentCalculations(view.content.calculations ?? []).map(calc => calc.calculation_id));
  const calculations = items?.calculations.filter(calc => !calculationId || calc.calculation_id === calculationId);
  // Keep the report order within each group. Never infer or convert a disputed unit.
  const rank = (calc: ResearchV2.ResearchCalculation) =>
    calc.legacy_unit_warning || calc.result_status === "mismatch" ? 0 : 1;
  calculations?.sort((a, b) => rank(a) - rank(b));
  return <Panel title="计算与原文" onClose={onClose} detents reading="calculation" bodyClassName="proof-detail">
    {!calculations?.length ? <p>此版本没有对应计算。</p> : calculations.map(calc => {
      const value = formatQuantity(calc.value, calc.unit, calc.currency);
      // Only quote an explicitly written value from this turn. Numeric equality
      // alone does not establish which calculation the writer used.
      const mention = calc.legacy_unit_warning === "percentage_difference_requires_recalculation"
        ? Array.from(report.matchAll(/(?<![\d.,+−-])([+−-]?\d+(?:\.\d+)?)\s*(?:pp\b|个百分点|percentage points?\b)/gi))
          .find(match => match[1]?.replace("−", "-") === String(calc.value))?.[0]
        : null;
      const checks = calcChecks(calc).filter(check => check.tone === "review");
      const inputs = calc.inputs.map(input => facts.get(input.fact_id));
      const first = inputs[0];
      const sharedId = first && inputs.length > 1 && inputs.every(f => f?.source_id === first.source_id)
        ? first.source_id : null;
      const measure = first && factMeasure(first);
      const title = calculationTitle(calc);
      const commonPeriod = Boolean(first?.period && title.endsWith(" · " + first.period)
        && inputs.every(f => f?.period === first.period));
      const byPeriod = Boolean(measure && calc.formula_id === "difference" && inputs.length === 2 &&
        first?.period !== inputs[1]?.period && inputs.every(f => f?.period && factMeasure(f) === measure));
      return <section className="calc-proof" key={calc.calculation_id}>
        <h3>{byPeriod ? measure + "变化" : title}</h3>
        {!current.has(calc.calculation_id) ? <div className="flag">已有更新的计算</div> : null}
        {calc.legacy_unit_warning || calc.result_status === "mismatch" ? <div className="proof-issue">
          <strong>{[mention ? "单位不一致" : calc.legacy_unit_warning ? "单位待核验" : "计算结果待核验",
            ...checks.map(check => check.label)].join(" · ")}</strong>
          {mention && <div className="proof-values">
            <div>报告 <b>{mention}</b></div>
            <div>记录 <b>{value.value} {value.unit}</b></div>
          </div>}
          {!mention && <p>{calc.legacy_unit_warning ? "请对照原文确认计算单位。" : "复算结果与记录不同，请核对原文。"}</p>}
          {!mention && <span>原记录</span>}
        </div> : null}
        {!mention && <strong>{value.value} {value.unit}</strong>}
        {!calc.legacy_unit_warning && calc.result_status !== "mismatch" && checks.length > 0 &&
          <div className="calc-warning">{checks.map(check => check.label).join(" · ")}</div>}
        {!calc.inputs.length ? <p className="meta">本项计算未记录可定位的输入原文。</p> : null}
        <div className="calc-evidence">
          {calc.inputs.map((input, i) => {
            const fact = inputs[i];
            return fact ? <FactExcerpt key={i} fact={fact} shared={!!sharedId} byPeriod={byPeriod} commonPeriod={commonPeriod} /> :
              <p className="meta" key={i}>{input.period} {input.value} · 缺少可定位的原文</p>;
          })}
          {sharedId && <DocumentLink id={sharedId} title={view.sourceTitle(sharedId)}
            onOpen={view.sources.get(sharedId)?.permissions.display ?
              () => view.openPanel({ kind:"reader", sourceId:sharedId, range:null }) : undefined} />}
        </div>
        {calc.expression && <details className="calc-method">
          <summary>计算式</summary>
          <p className="expression">{calc.expression}</p>
          {mention && <p>两期比率相减，差额用百分点（pp）表示。</p>}
        </details>}
      </section>;
    })}
    <button type="button" className="link" onClick={() => view.openPanel({ kind: "record", tab: "numbers", turnKey: turnId })}>全部数字与计算记录</button>
  </Panel>;
}
