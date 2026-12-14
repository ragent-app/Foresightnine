import { TaskPanel } from "../../ui/TaskPanel";
import { SourceCoverage } from "../SourceCoverage";
import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  continuousQueryKey, useLaunchContinuousTopic, verifyContinuousNews,
  type ContinuousResearchSnapshot, type ContinuousTopicHistoryView,
} from "../../api/continuous";
import { queryKeys } from "../../api/queries";
import { describeError } from "../research/errors";

const reasonLabels = {
  holding: "持仓", watchlist: "关注名单", explicit: "主动关注", this_topic: "本主题", other_topic: "其他主题",
  disabled: "已手动停用", unresolved: "待建立公司订阅",
};
const attachments: Record<string, string> = {
  restricted: "权限受限", unmatched: "未找到相关段落", after_cutoff: "晚于截止时间", simulated: "模拟资料已隔离", lead: "待核实线索",
};
const newsResults = { lead_only: "仅作线索", duplicate: "已核查，无需重复更新", verified: "已核实披露", corrected: "更正已记录" };

interface Props {
  snapshot: ContinuousResearchSnapshot;
  history: ContinuousTopicHistoryView;
  current: boolean;
  editor: "append" | "verify" | null;
  onClose: () => void;
  sourceList: [string, string][];
  sourceTitles?: ReadonlyMap<string, string> | undefined;
  onOpenEvidence?: ((id: string) => void) | undefined;
  onReturn: () => void;
}

export function ContinuousTaskTools({ snapshot, history, current, editor, onClose, sourceList, sourceTitles, onOpenEvidence, onReturn }: Props) {
  const task = snapshot.task;
  const [ticker, setTicker] = useState("");
  const [symbol, setSymbol] = useState("");
  const [lead, setLead] = useState("");
  const [original, setOriginal] = useState("");
  const append = useLaunchContinuousTopic();
  const client = useQueryClient();
  const topicId = snapshot.topic_id;
  const news = useMutation({
    mutationFn: () => verifyContinuousNews(topicId, {
      source_id: lead, symbol: symbol || snapshot.candidates[0]!.symbol,
      ...(original ? { original_source_id: original } : {}),
    }),
    onSuccess: (result) => {
      if (result.status === "verified" || result.status === "corrected") {
        void client.invalidateQueries({ queryKey: continuousQueryKey(topicId) });
        void client.invalidateQueries({ queryKey: queryKeys.topic(topicId) });
        void client.invalidateQueries({ queryKey: ["radar", "inbox"] });
        onClose();
        onReturn();
      }
    },
  });
  const checks = current ? history.source_checks ?? [] : [];
  const duplicate = snapshot.candidates.some(c => c.symbol === ticker);
  return (
    <div className="task-tools">
      {current && (history.tracking_companies?.length || Object.values(history.tracking_reasons ?? {}).some(items => items.length)) ? (
        <details open={Object.values(history.tracking_reasons ?? {}).some(items => items.includes("unresolved")) || history.tracking_companies?.some(c => (c.status !== "active" && c.status !== "disabled") || !!c.recovery_gap_since || !!c.unrecoverable_gap_until)}>
          <summary>跟踪范围</summary>
          {history.tracking_companies?.map(c => <div key={c.symbol}>
            {c.symbol} · {{ active: "跟踪已生效", partial: "部分数据待补查", disabled: "跟踪未启用",
              pending_identity: "公司身份待核实，跟踪尚未生效", pending_authorization: "取数受限，覆盖尚未生效" }[c.status]}
            {c.requested_interval_minutes ? " · 请求每 " + c.requested_interval_minutes + " 分钟检查" : ""}
            {c.requested_lookback_days ? " · 回查 " + c.requested_lookback_days + " 天" : ""}
            {c.recovery_gap_since ? " · 待补查起点 " + c.recovery_gap_since : ""}
            {c.unrecoverable_gap_until ? " · " + c.unrecoverable_gap_until + " 前的缺口需另补历史资料" : ""}
          </div>)}
          {current && Object.entries(history.tracking_reasons ?? {}).map(([ticker, reasons]) => {
            if (!reasons.length) return null;
            const labels = reasons.map(reason => reasonLabels[reason]).join("、");
            const stopped = reasons.includes("disabled") || reasons.includes("unresolved");
            return <div key={ticker}>{ticker} · {stopped ? labels : history.tracking_status === "tracked"
              ? `跟踪来源为${labels}` : `仍因${labels}跟踪`}</div>;
          })}
        </details>
      ) : null}
      {task ? <details>
        <summary>研究范围与资料记录</summary>
        <div>{task.scope || snapshot.question} · {task.evidence_required.join("、")}</div>
        <div>首次取数请求 {task.requested_symbols.join("、") || "无"} · 模型调用 {task.model_calls} 次 · 搜索 {task.search_calls} 次{task.cache_only ? " · 仅查缓存" : ""}</div>
        {task.attachments.map(a => <div key={a.source_id}>
          {sourceTitles?.has(a.source_id) && onOpenEvidence ?
            <button type="button" className="btn plain" onClick={() => onOpenEvidence(a.source_id)}>{sourceTitles.get(a.source_id)}</button>
            : "附件"} · {attachments[a.status]} {a.symbols.join("、")}
          {a.character_start != null ? `（字符 ${a.character_start}–${a.character_end}）` : ""}
        </div>)}
      </details> : null}
      {task?.stop_reason ? <div role="status">{task.stop_reason} 已保留任务，未开启自动跟踪。</div> : null}
      <SourceCoverage checks={checks} />
      {editor === "append" && <TaskPanel title="追加公司" action="追加并研究" onClose={onClose}
        disabled={!ticker || duplicate} busy={append.isPending} onSubmit={() => {
          append.mutate({ topic_id: topicId, symbols: [ticker] }, {
            onSuccess: () => { setTicker(""); onClose(); onReturn(); },
          });
        }}>
        <div className="task-group">
          <label>美股代码<input value={ticker} maxLength={8} placeholder="例如 MSFT"
            onChange={e => setTicker(e.target.value.trim().toUpperCase())} /></label>
        </div>
        <p className="meta">沿用截至 {snapshot.as_of.slice(0, 10)} 的条件与授权，重新研究所有公司。</p>
        {duplicate && <div role="alert">这家公司已在主题中。</div>}
        {append.error && <div role="alert">{describeError(append.error)}</div>}
      </TaskPanel>}
      {editor === "verify" && <TaskPanel title="核查新闻" action="核查" onClose={onClose}
        disabled={!lead || lead === original} busy={news.isPending} onSubmit={() => news.mutate()}>
        <div className="task-group">
          <label>公司<select aria-label="核查公司" value={symbol || snapshot.candidates[0]?.symbol} onChange={e => { setSymbol(e.target.value); news.reset(); }}>
            {snapshot.candidates.map(c => <option key={c.symbol}>{c.symbol}</option>)}
          </select></label>
          <label className="stacked">新闻线索<select aria-label="新闻线索" value={lead} onChange={e => {
            setLead(e.target.value);
            if (original === e.target.value) setOriginal("");
            news.reset();
          }}>
            <option value="">选择新闻线索</option>
            {sourceList.map(([id, title]) => <option key={id} value={id}>{title}</option>)}
          </select></label>
          <label className="stacked">披露原文<select aria-label="披露原文" value={original} onChange={e => { setOriginal(e.target.value); news.reset(); }}>
            <option value="">尚无披露原文</option>
            {sourceList.map(([id, title]) => <option key={id} value={id} disabled={id === lead}>{title}</option>)}
          </select></label>
        </div>
        {!original && !news.data && <p className="meta">没有披露原文时，新闻仅作线索，原判断保持不变。</p>}
        {news.data && <div role="status">{newsResults[news.data.status]} · {news.data.reason}</div>}
        {news.error && <div role="alert">{describeError(news.error)}</div>}
      </TaskPanel>}
    </div>
  );
}
