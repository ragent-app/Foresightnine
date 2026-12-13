import { useState } from "react";
import { useRadarMutations, useTopicThesisLedger, type ThesisClaim } from "../../api/radar";
import { describeError } from "../research/errors";
import { showToast } from "../../ui/toast";

const metrics = [
  ["fcf_per_share_ttm_usd", "近十二个月每股自由现金流（美元）"],
  ["dividends_per_share_annual_usd", "年度每股宣告股息（美元）"],
  ["revenue_yoy_pct", "营收同比（%）"],
  ["operating_margin_pct", "营业利润率（%）"],
  ["cet1_buffer_bps", "银行资本缓冲（基点）"],
  ["price_usd", "市场参考价（美元）"],
] as const;
const operators: Record<string, string> = { "<": "低于", "<=": "不高于", ">": "高于", ">=": "不低于" };

export function HoldingCondition({ topicId, symbol, note, conditionState }: {
  topicId: string; symbol: string; note: string; conditionState?: {status: string; reason?: string | null} | undefined;
}) {
  const ledger = useTopicThesisLedger(topicId);
  const { confirmLedger } = useRadarMutations();
  const [base, setBase] = useState<number | null>(null);
  const [metric, setMetric] = useState("");
  const [operator, setOperator] = useState("<");
  const [threshold, setThreshold] = useState("");
  const saved = ledger.data?.latest_confirmed;
  const version = saved?.version ?? 0;
  const id = "holding_rule_" + symbol;
  const existing = saved?.claims.find(c => c.claim_id === id);
  const description = (metrics.find(([key]) => key === metric)?.[1] ?? "") + " " + operators[operator] + " " + threshold;
  const changed = base !== null && base !== version;
  const submit = (remove: boolean) => {
    if (base === null || changed) return;
    const claims = (saved?.claims ?? []).filter(c => c.claim_id !== id);
    const condition: ThesisClaim = {
      claim_id: id, kind: "holding_reason", symbol, pillar: "risk", statement: note, status: "active",
      stance: "neutral", invalidation_condition: description, evidence_refs: [],
      watch_triggers: [{ trigger_id: id + "_trigger", kind: "metric_rule", description,
        metric_key: metric, operator, threshold_decimal: threshold, horizon: "continuous" }],
    };
    if (!remove) claims.push(condition);
    else if (existing) claims.push({ ...existing, status: "superseded", watch_triggers: [] });
    confirmLedger.mutate({ topicId, claims, expected_version: base, decision_summary: remove ? "停用持仓复核条件" : "确认持仓复核条件" }, {
      onSuccess: () => { setBase(null); showToast(remove ? "已停用复核条件" : "已确认复核条件"); },
    });
  };
  const confirmed = existing?.status === "active" && existing.watch_triggers.length > 0;
  return <div style={{fontSize: 13, marginBlock: 8}}>
    {confirmed ? <div>已确认条件 · {existing.invalidation_condition}
      {existing.statement !== note ? <div>资产备注已变更。已确认的原判断仍为“{existing.statement}”。</div> : null}
      {conditionState?.status === "monitoring" ? <div>正在按此条件跟踪</div> :
        <div>条件暂未生效 · {conditionState?.reason ?? "请检查当前主题的跟踪范围和来源状态。"}</div>}
    </div> : <div>持仓备注尚未绑定复核条件。</div>}
    {ledger.isError ? <button className="btn" onClick={() => void ledger.refetch()}>重新读取判断</button> :
      base === null ? <button type="button" className="btn" disabled={!ledger.data} onClick={() => setBase(version)}>
        {confirmed ? "修改复核条件" : "设置复核条件"}
      </button> : <div style={{display:"flex", gap: 8, flexWrap:"wrap", alignItems:"center"}}>
        <select aria-label="复核指标" value={metric} onChange={e => setMetric(e.target.value)}>
          <option value="">选择复核指标</option>
          {metrics.map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </select>
        <select aria-label="复核方向" value={operator} onChange={e => setOperator(e.target.value)}>
          {Object.entries(operators).map(([op, label]) => <option key={op} value={op}>{label}</option>)}
        </select>
        <input type="number" step="any" aria-label="复核阈值" value={threshold} onChange={e => setThreshold(e.target.value)} style={{maxWidth: 100}} />
        <span>按核实后的披露或行情首次跨线复核，缺少可比数据时暂停判断。</span>
        <button className="btn primary" type="button" disabled={changed || !metric || !threshold || !Number.isFinite(Number(threshold)) || confirmLedger.isPending}
          onClick={() => submit(false)}>确认这条理由及条件</button>
        {confirmed ? <button className="btn" type="button" disabled={changed || confirmLedger.isPending} onClick={() => submit(true)}>停用条件</button> : null}
        <button className="btn" type="button" onClick={() => setBase(null)}>取消</button>
        {changed ? <div role="alert">原判断已变更，请取消后重新核对。</div> : null}
        {confirmLedger.error ? <div role="alert">{describeError(confirmLedger.error)}</div> : null}
      </div>}
  </div>;
}
