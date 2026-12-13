import type { ResearchV2 } from "@foresightnine/contracts";
import { useSourceText } from "../../api/queries";
import { currentCalculations } from "../../lib/answerBody";
import { calcChecks } from "../../lib/copy";
import { formatQuantity } from "../../lib/format";
import { turnContent } from "../../lib/research";
import { MEDIA, useMedia } from "../../ui/media";
import { Panel } from "../../ui/Panel";
import { calculationTitle } from "./Conversation";
import { useTopicView } from "./context";

function FactExcerpt({ fact }: { fact: ResearchV2.ResearchFact }) {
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
  return <div className="calc-input">
    <strong>{[fact.label, fact.period && !fact.label.includes(fact.period) ? fact.period : null].filter(Boolean).join(" · ")} · <span className="fact-amount">{amount.value} {amount.unit}</span></strong>
    <div className="meta">{source?.is_simulated ? "模拟资料 · " : ""}{view.sourceTitle(fact.source_id)}</div>
    {!source ? <p>此版本无法核对来源。</p>
      : !allowed ? <p>该来源未授权展示原文。</p>
      : text.isLoading ? <p role="status">正在读取原文…</p>
      : valid ? <>
        <blockquote><mark>{body.slice(start, end)}</mark></blockquote>
        <button type="button" className="link" onClick={() => view.openPanel({ kind: "reader", sourceId: fact.source_id, range: [start, end] })}>定位到原文</button>
      </> : text.isError ? <p>暂时无法读取原文。<button className="link" onClick={() => void text.refetch()}>重试</button></p>
      : <p>原文暂时无法核对，或版本与定位不匹配。</p>}
  </div>;
}

/** Render only the inputs referenced by the selected turn in the displayed version. */
export function CalculationPanel({ turnId, calculationId, onClose, paired, togglePair }: {
  paired: boolean; togglePair: () => void;
  turnId: string; calculationId?: string | undefined; onClose: () => void;
}) {
  const view = useTopicView();
  const canPair = useMedia(MEDIA.pairable);
  const turn = view.turns.find(item => item.turn_id === turnId);
  const items = turn ? turnContent(view.content, turn) : null;
  const facts = new Map(view.content.facts?.map(fact => [fact.fact_id, fact]));
  const current = new Set(currentCalculations(view.content.calculations ?? []).map(calc => calc.calculation_id));
  const calculations = items?.calculations.filter(calc => !calculationId || calc.calculation_id === calculationId);
  return <Panel title="计算与原文" onClose={onClose} detents reading="calculation"
    inlineId={"calculation-" + turnId} paired={paired}
    tabs={canPair ? <button type="button" className="link pair-proof" aria-pressed={paired}
      onClick={togglePair}>{paired ? "原位查看" : "并排查看"}</button> : null}>
    {!calculations?.length ? <p>此版本没有对应计算。</p> : calculations.map(calc => {
      const value = formatQuantity(calc.value, calc.unit, calc.currency);
      return <section className="calc-proof" key={calc.calculation_id}>
        <h3>{calculationTitle(calc)}</h3>
        {!current.has(calc.calculation_id) ? <div className="flag">已有更新的计算</div> : null}
        {calc.legacy_unit_warning || calc.result_status === "mismatch" ? <strong className="flag">结果待复核</strong> : null}
        <strong>{value.value} {value.unit}</strong>
        <p className="expression">{calc.expression}</p>
        {calcChecks(calc).map(check => <span key={check.label} className={`role light ${check.tone}`}>{check.label}</span>)}
        {!calc.inputs.length ? <p className="meta">本项计算未记录可定位的输入原文。</p> : null}
        {calc.inputs.map((input, i) => {
          const fact = facts.get(input.fact_id);
          return fact ? <FactExcerpt key={i} fact={fact} /> :
            <p className="meta" key={i}>{input.period} {input.value} · 缺少可定位的原文</p>;
        })}
      </section>;
    })}
    <button type="button" className="link" onClick={() => view.openPanel({ kind: "record", tab: "numbers", turnKey: turnId })}>全部数字与计算记录</button>
  </Panel>;
}
