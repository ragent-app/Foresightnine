import { extent, MetricBar } from "../../ui/MetricBar";
import { useState } from "react";
import { ContinuousTaskTools } from "./ContinuousTaskTools";
import {
  exportContinuousSnapshotMarkdown,
  type CandidateAssessment,
  type ContinuousResearchSnapshot,
  type ContinuousTopicHistoryView,
  type RecommendationTier,
  useCheckContinuousNow,
  useContinuousProposalDecision,
  useContinuousTrackingMutation,
  useRepriceContinuousSnapshot,
} from "../../api/continuous";
import { usePortfolio } from "../../api/portfolio";
import { saveBlob } from "../../lib/download";
import { showToast } from "../../ui/toast";
import { describeError } from "../research/errors";

const TIER_LABELS: Readonly<Record<RecommendationTier, { label: string; color: string }>> = {
  prefer: { label: "优先考虑", color: "var(--success)" },
  conditional: { label: "有条件考虑", color: "var(--warning)" },
  low_appeal: { label: "吸引力较低", color: "var(--on-variant)" },
  needs_verification: { label: "待核实", color: "var(--error)" },
};

const PROPOSAL_STATUS_LABELS: Readonly<Record<string, string>> = {
  pending: "待确认",
  accepted: "已接受更新",
  rejected: "已拒绝",
  kept_dissent: "保留原判断（已记异议）",
};

const TRIGGER_LABELS: Readonly<Record<string, string>> = {
  initial_t0: "首次研究",
  candidate_added: "新增标的",
  filing_update: "新披露增量更新",
  price_update: "股价更新",
  news_check: "新闻核查",
  price_control_sim: "模拟调价对照",
};

function snapshotKind(snapshot: ContinuousResearchSnapshot): string {
  return snapshot.is_simulated ? "模拟对照" : snapshot.trigger_kind === "initial_t0" ? "初次研究" : "实际更新";
}

function baselineId(snapshot: ContinuousResearchSnapshot) {
  return snapshot.parent_snapshot_id ?? snapshot.update_diff?.parent_snapshot_id;
}

function snapshotLabels(snapshots: ContinuousResearchSnapshot[]) {
  const key = (snapshot: ContinuousResearchSnapshot) =>
    `${snapshotKind(snapshot)} · ${snapshot.as_of.slice(0, 10)}`;
  const seen = new Set<string>();
  const duplicates = new Set<string>();
  for (const snapshot of snapshots) {
    const label = key(snapshot);
    if (seen.has(label)) duplicates.add(label);
    seen.add(label);
  }
  return (snapshot: ContinuousResearchSnapshot, label = key(snapshot)) =>
    duplicates.has(key(snapshot)) ? `${label} · ${snapshot.snapshot_id}` : label;
}

function rankingText(groups: string[][] | undefined, order: string[]): string {
  return groups?.length ? groups.map((group) => group.join(" = ")).join(" > ") : order.join(" > ") || "待核实";
}

function snapshotRanking(snapshot: ContinuousResearchSnapshot): string {
  const scope = snapshot.ranking_scope === "partial" ? "局部可比；全组待核实 " : "";
  return scope + rankingText(snapshot.ranking_groups, snapshot.ranking_order);
}

function baseScenario(candidate: CandidateAssessment) {
  return candidate.scenarios.find((s) => s.scenario_name === "base") ?? null;
}

function downsideScenario(candidate: CandidateAssessment) {
  return candidate.scenarios.find((s) => s.scenario_name === "downside") ?? null;
}

function metric(value: string | null | undefined, prefix = "", suffix = ""): string {
  return value == null || value === "" ? "待核实" : `${prefix}${value}${suffix}`;
}

function filingIndexUrl(cik: string, accession: string): string | null {
  if (!/^\d{1,10}$/.test(cik) || !/^\d{10}-\d{2}-\d{6}$/.test(accession) || Number(cik) === 0) return null;
  return `https://www.sec.gov/Archives/edgar/data/${Number(cik)}/${accession.replaceAll("-", "")}/${accession}-index.html`;
}

function filingSourceUrl(cik: string, accession: string | undefined, raw: string | undefined): string | null {
  if (!raw || !accession || !/^\d{1,10}$/.test(cik) || Number(cik) === 0 || !/^\d{10}-\d{2}-\d{6}$/.test(accession)) return null;
  try {
    const url = new URL(raw);
    const path = `/Archives/edgar/data/${Number(cik)}/${accession.replaceAll("-", "")}/`;
    if (url.protocol !== "https:" || !["www.sec.gov", "sec.gov"].includes(url.hostname) || url.port || url.username || url.password || url.search || url.hash || !url.pathname.startsWith(path)) return null;
    return /^[A-Za-z0-9_.-]+$/.test(url.pathname.slice(path.length)) ? url.href : null;
  } catch {
    return null;
  }
}

const EVIDENCE_LABELS: Readonly<Record<string, string>> = {
  tbvps_reported_usd: "TBVPS（公司披露口径）", tbvps_xbrl_std_usd: "TBVPS（标准化口径）",
  rotce_pct: "ROTCE", cet1_pct: "CET1", dividends_per_share_annual_usd: "全年每股股息",
  fcf_per_share_ttm_usd: "每股自由现金流", eps_ttm_usd: "每股收益", revenue_yoy_pct: "营收同比", operating_margin_pct: "营业利润率", roic_pct: "ROIC",
};

export interface ContinuousComparisonViewProps {
  topicId: string;
  history: ContinuousTopicHistoryView;
  selectedSnapshotId: string | null;
  onSelectSnapshot: (snapshotId: string | null) => void;
  sourceTitles?: ReadonlyMap<string, string>;
  onOpenEvidence?: (id: string) => void;
}

export function ContinuousComparisonView({
  topicId,
  history,
  selectedSnapshotId,
  onSelectSnapshot,
  sourceTitles,
  onOpenEvidence,
}: ContinuousComparisonViewProps) {
  const [exporting, setExporting] = useState(false);
  const [simOpen, setSimOpen] = useState(false);
  const [simSymbol, setSimSymbol] = useState("");
  const [simPrice, setSimPrice] = useState("");
  const [manualPriceDrafts, setManualPriceDrafts] = useState<Record<string, string>>({});
  const decideProposal = useContinuousProposalDecision(topicId);
  const toggleTracking = useContinuousTrackingMutation(topicId);
  const checkNow = useCheckContinuousNow(topicId);
  const repriceMutation = useRepriceContinuousSnapshot(topicId);
  const newestFirst = [...history.snapshots].reverse();
  const designated = history.latest_snapshot ?? newestFirst.find((s) => s.snapshot_id === history.latest_snapshot_id);
  const currentReal = designated && !designated.is_simulated ? designated : newestFirst.find((s) => !s.is_simulated);
  const latest = currentReal ?? newestFirst[0];
  const showCurrentHoldings = Boolean(latest && !latest.is_simulated && (!selectedSnapshotId || selectedSnapshotId === latest.snapshot_id));
  const realPortfolio = usePortfolio("real", showCurrentHoldings);
  const currentPositions = showCurrentHoldings ? realPortfolio.data?.positions ?? [] : [];

  if (!history.snapshots.length) return null;

  if (!latest) return null;
  const active: ContinuousResearchSnapshot =
    (selectedSnapshotId
      ? history.snapshots.find((s) => s.snapshot_id === selectedSnapshotId)
      : null) ?? latest;
  const isHistoricalPinned = active.snapshot_id !== latest.snapshot_id;
  const parentId = baselineId(active);
  const parent = parentId ? history.snapshots.find((snapshot) => snapshot.snapshot_id === parentId) : undefined;
  const snapshotLabel = snapshotLabels(history.snapshots);
  const sharesBaseline = active.is_simulated && parent && currentReal && baselineId(currentReal) === parent.snapshot_id;
  const pendingCount = active.pending_proposals.filter((proposal) => proposal.status === "pending").length;
  const isTracked = history.tracking_status === "tracked";
  const valuation = !active.task || active.task.goal === "valuation";
  const showScopeChange = active.update_diff && (active.update_diff.new_ranking.length !== active.update_diff.old_ranking.length ||
    active.update_diff.old_ranking.some(s => !active.update_diff?.new_ranking.includes(s)));
  const activeSimSymbol = simSymbol || active.candidates[0]?.symbol || "";

  const handleCheckNow = () => {
    checkNow.mutate(
      {},
      {
        onSuccess: (res) => {
          if (res.check_status === "check_failed") {
            showToast(`本次检查未能取得全部资料：${res.snapshot.update_diff?.check_error ?? "数据源不可用"}`, { tone: "error" });
          } else if (res.check_status === "checked_unchanged") {
            showToast("已完成核查：暂未发现新披露或排序变化");
          } else {
            showToast(`已更新至新快照 ${res.snapshot.snapshot_id}`);
            onSelectSnapshot(null);
          }
        },
        onError: (err) => showToast(describeError(err), { tone: "error" }),
      },
    );
  };

  const handleSimulatedReprice = (e: React.FormEvent) => {
    e.preventDefault();
    const pxNum = Number(simPrice);
    if (!activeSimSymbol || !Number.isFinite(pxNum) || pxNum <= 0) {
      showToast("请输入有效的正数模拟目标价", { tone: "error" });
      return;
    }
    const cleanPrice = pxNum.toFixed(2);
    repriceMutation.mutate(
      {
        parent_snapshot_id: active.snapshot_id,
        as_of: active.as_of,
        is_simulated: true,
        prices: {
          [activeSimSymbol]: {
            symbol: activeSimSymbol,
            price_usd: cleanPrice,
            price_date: active.as_of.slice(0, 10),
            exchange: "NYSE",
            provider: "simulated_control",
            license_scope: "dev_personal_non_commercial",
            is_simulated: true,
            split_basis: "split_adjusted_unadjusted_div",
            dividend_basis: "trailing_4q_declared_dps",
            price_disclosure_order: "close_after_disclosure",
            status: "current_close",
            source_ref: `sim_ui:${activeSimSymbol}:${cleanPrice}`,
            exportable: true,
          },
        },
      },
      {
        onSuccess: (repriced) => {
          showToast(`已完成 ${activeSimSymbol} 模拟调价试算（与真实证据隔离）`);
          onSelectSnapshot(repriced.snapshot_id);
        },
        onError: (err) => showToast(describeError(err), { tone: "error" }),
      },
    );
  };

  const returnScale = extent(active.candidates.flatMap(candidate => [
    baseScenario(candidate)?.total_return_pct, downsideScenario(candidate)?.total_return_pct,
  ]));

  const handleExport = async () => {
    setExporting(true);
    try {
      const md = await exportContinuousSnapshotMarkdown(topicId, active.snapshot_id);
      saveBlob(new Blob([md], { type: "text/markdown;charset=utf-8" }), `continuous-${active.snapshot_id}.md`);
      showToast("已导出快照 Markdown 报告");
    } catch (error) {
      showToast(describeError(error), { tone: "error" });
    } finally {
      setExporting(false);
    }
  };

  return (
    <section
      className="continuous-comparison-panel"
      aria-label="持续研究多公司对比视图"
    >
      {history.latest_check_status === "check_failed" ? (
        <div
          className="callout"
          role="alert"
          data-testid="check-failed-banner"
          style={{ marginBottom: 12, padding: 10, borderRadius: 8, background: "rgba(220,38,38,0.1)" }}
        >
          当前主题检查未完成（{history.latest_check_error || "原因未提供"}）。当前判断截至 {latest.as_of.slice(0, 10)}，缺失数据未当作新证据。
          {history.last_successful_check_at ? `（最后成功核查：${history.last_successful_check_at}）` : ""}。
        </div>
      ) : null}

      <div
        style={{
          display: "flex",
          flexWrap: "wrap",
          gap: 8,
          alignItems: "center",
          justifyContent: "space-between",
          marginBottom: 12,
        }}
      >
        <div className="decision-head">
          <strong>{valuation ? active.candidates.length === 1 ? "公司投资价值研究" : "投资价值对比" : active.task?.goal === "facts" ? "披露事实核查" : "分红安全性研究"}</strong>
          <span>
            {valuation ? `期限 ${active.horizon_months} 个月 · 计价 ${active.currency}` : active.question}
            {valuation && active.candidates.length > 1 ? ` · 情景排序 ${snapshotRanking(active)}` : null}
          </span>
          {active.is_simulated ? (
            <span
              data-testid="simulated-badge"
              style={{
                fontSize: 11,
                padding: "2px 8px",
                borderRadius: 999,
                background: "var(--warning-t)",
                color: "var(--warning)",
                fontWeight: 600,
              }}
            >
              模拟对照（已隔离）
            </span>
          ) : null}
          {active.reused_operating_research ? (
            <span className="meta">
              复用已有经营研究
            </span>
          ) : null}
        </div>
        {active.update_diff ? (
          <div
            data-testid="snapshot-diff-banner"
            className="snapshot-diff change-note"
          >
            <div style={{ fontWeight: 600, marginBottom: 4 }}>
              更新摘要
            </div>
            <div style={{ fontSize: 13, marginTop: 6 }}>
              {parent ? (
                <strong>
                  {sharesBaseline ? "本次模拟和当前真实更新都" : active.is_simulated ? "本次模拟" : "本次更新"}
                  以 {snapshotLabel(parent, `${parent.as_of.slice(0, 10)} 的${snapshotKind(parent)}`)}为起点。
                </strong>
              ) : null}
              {valuation ? <>{active.is_simulated ? "模拟" : ""}排序：{showScopeChange ? "可比范围变化" : (isHistoricalPinned ? active.update_diff.check_status : history.latest_check_status) === "check_failed" ? "核查未完成，详见各来源状态" : !active.update_diff.old_ranking.length || !active.update_diff.new_ranking.length ? "待核实" : active.update_diff.ranking_changed ? "已变化" : "维持"}
              {active.update_diff.old_ranking.length && active.update_diff.new_ranking.length ? `（${rankingText(active.update_diff.old_ranking_groups, active.update_diff.old_ranking)} → ${rankingText(active.update_diff.new_ranking_groups, active.update_diff.new_ranking)}）` : ""}</> : null}
            </div>
            <details className="change-details">
              <summary>查看变化依据与假设</summary>
              <p>{active.update_diff.explanation}</p>
            {active.update_diff.metric_changes.length > 0 ? (
              <div style={{ fontSize: 12, marginTop: 6 }}>
                <strong>事实变化</strong>
                <ul style={{ margin: "4px 0", paddingLeft: 18 }}>
                  {active.update_diff.metric_changes.map((change, idx) => (
                    <li key={`${change.symbol}-${change.metric_name}-${idx}`}>
                      {change.symbol} · {change.metric_name}：{metric(change.old_value)} → {metric(change.new_value)} {change.unit}
                      {change.impact_note ? `；${change.impact_note}` : ""}{change.source_id ? `（来源 ${change.source_id}）` : ""}
                    </li>
                  ))}
                </ul>
              </div>
            ) : <div style={{ fontSize: 12, marginTop: 6 }}>本次未提供逐项事实变化。</div>}
            {active.update_diff.assumption_impacts.length > 0 ? (
              <div style={{ fontSize: 12, marginTop: 6 }}><strong>假设影响：</strong>{active.update_diff.assumption_impacts.join("；")}</div>
            ) : null}
            {active.update_diff.reused_symbols.length > 0 ? (
              <div style={{ fontSize: 12, opacity: 0.85 }}>
                沿用上期经营资料的公司：{active.update_diff.reused_symbols.join("、")}
              </div>
            ) : null}
            {active.update_diff.dual_price_decompositions.length > 0 ? (
              <div style={{ fontSize: 12, marginTop: 6 }}>
                经营资料和股价变化对基准情景回报的影响（pp 为百分点）：
                {active.update_diff.dual_price_decompositions.map((d) => (
                  <span key={d.symbol} style={{ marginRight: 12 }}>
                    <strong>{d.symbol}</strong> 基本面贡献{" "}
                    {metric(d.fundamental_effect_pp, "", "pp")} / 股价变动 {metric(d.price_effect_pp, "", "pp")}
                    （旧价下排行 {d.ranking_at_old_price.length ? rankingText(d.ranking_groups_at_old_price, d.ranking_at_old_price) : "待核实"}）
                  </span>
                ))}
              </div>
            ) : null}
            </details>
            {active.update_diff.report_period_mismatch_notes.map((note, idx) => (
              <div key={idx} style={{ fontSize: 12, color: "var(--warning)", marginTop: 4 }}>
                ⚠ {note}
              </div>
            ))}
          </div>
        ) : null}

        {valuation && active.candidates.length > 0 ? (
          <div className="decision-summary">
            {active.comparability_warnings.length > 0 && <p className="basis-alert">公司间存在口径差异，请核对比较依据。</p>}
            <table aria-label="持有期情景回报对比">
              <thead><tr><th>公司</th><th>参考价</th><th>基准回报</th><th>下行回报</th></tr></thead>
              <tbody>
                {active.candidates.map(candidate => {
                  const anchor = candidate.reference_price;
                  const stale = !isHistoricalPinned && history.source_checks?.some(row =>
                    row.kind === "price" && row.symbol === candidate.symbol && row.status !== "ok");
                  return <tr key={candidate.symbol}>
                    <th>{candidate.symbol}<small>{TIER_LABELS[candidate.recommendation_tier].label}</small></th>
                    <td>{metric(anchor?.price_usd, "$")}
                      <small>{anchor?.is_simulated ? "模拟 " : stale ? "上次有效 " : ""}{anchor?.price_date}</small>
                    </td>
                    {[baseScenario(candidate), downsideScenario(candidate)].map((scenario, i) => (
                      <td key={i}>
                        <b>{metric(scenario?.total_return_pct, "", "%")}</b>
                        <MetricBar raw={scenario?.total_return_pct} scale={returnScale} tone="signed" />
                      </td>
                    ))}
                  </tr>;
                })}
              </tbody>
            </table>
            <p>回报按持有期情景估算，可能与实际表现不同。</p>
          </div>
        ) : null}
        {active.candidates.some(c => c.strongest_counterpoint) ? <details className="decision-risks" open>
          <summary>关键反证</summary>
          {active.candidates.map(c => c.strongest_counterpoint ?
            <p key={c.symbol}><strong>{c.symbol}</strong>　{c.strongest_counterpoint}</p> : null)}
        </details> : null}
        <div className="snapshot-actions">
          <label style={{ fontSize: 12, display: "flex", alignItems: "center", gap: 6, maxWidth: "100%" }}>
            <span>快照版本</span>
            <select
              style={{ minWidth: 0, maxWidth: "100%" }}
              aria-label="切换快照版本"
              value={active.snapshot_id}
              onChange={(e) => {
                const nextId = e.target.value;
                onSelectSnapshot(nextId === latest.snapshot_id ? null : nextId);
              }}
            >
              {newestFirst.map((snap) => {
                const isLatest = snap.snapshot_id === latest.snapshot_id;
                const trig = TRIGGER_LABELS[snap.trigger_kind] ?? snap.trigger_kind;
                return (
                  <option key={snap.snapshot_id} value={snap.snapshot_id}>
                    {isLatest ? `最新 · ` : `历史 · `}
                    {snapshotLabel(snap, `${trig} (${snap.as_of.slice(0, 10)})`)}
                    {snap.is_simulated ? " [模拟]" : ""}
                  </option>
                );
              })}
            </select>
          </label>
          <button
            type="button"
            className="btn primary"
            disabled={checkNow.isPending || Boolean(active.task?.stop_reason)}
            onClick={handleCheckNow}
          >
            {checkNow.isPending ? "检查中…" : "立即检查更新"}
          </button>
          <button
            type="button"
            className="btn"
            hidden={!valuation || Boolean(active.task?.stop_reason)}
            onClick={() => setSimOpen((v) => !v)}
          >
            {simOpen ? "收起模拟试算" : "模拟调价试算"}
          </button>
          <button
            type="button"
            className="btn"
            disabled={toggleTracking.isPending || (!isTracked && Boolean(active.task?.stop_reason))}
            onClick={() =>
              toggleTracking.mutate(!isTracked, {
                onSuccess: (res) =>
                  showToast(
                    res.tracking_status === "tracked"
                      ? `已开启持续跟踪（${res.subscription_ids.length} 家公司）`
                      : "已暂停持续跟踪",
                  ),
                onError: (err) => showToast(describeError(err), { tone: "error" }),
              })
            }
          >
            {isTracked ? "已开启持续跟踪" : "开启持续跟踪"}
          </button>
          <button
            type="button"
            className="btn"
            disabled={exporting || !active.exportable}
            title={active.exportable ? "导出当前快照" : "含不可导出受限来源"}
            onClick={() => void handleExport()}
          >
            {exporting ? "导出中…" : active.exportable ? "导出快照" : "来源禁止导出"}
          </button>
        </div>
      </div>

      {simOpen ? (
        <form
          onSubmit={handleSimulatedReprice}
          data-testid="simulated-reprice-form"
          style={{
            display: "flex",
            flexWrap: "wrap",
            gap: 8,
            alignItems: "center",
            marginBottom: 12,
            padding: 10,
            borderRadius: 8,
            background: "var(--warning-t)",
          }}
        >
          <strong style={{ fontSize: 12 }}>模拟调价试算（与真实证据隔离）：</strong>
          <select
            aria-label="模拟调价标的"
            value={activeSimSymbol}
            onChange={(e) => setSimSymbol(e.target.value)}
          >
            {active.candidates.map((c) => (
              <option key={c.symbol} value={c.symbol}>
                {c.symbol}
              </option>
            ))}
          </select>
          <input
            type="number"
            step="0.01"
            min="0.01"
            aria-label="模拟目标价（USD）"
            placeholder="输入目标价如 265.00"
            value={simPrice}
            onChange={(e) => setSimPrice(e.target.value)}
            style={{ width: 150 }}
          />
          <button type="submit" className="btn primary" disabled={repriceMutation.isPending}>
            {repriceMutation.isPending ? "计算中…" : "生成模拟对照"}
          </button>
        </form>
      ) : null}

      {isHistoricalPinned ? (
        <div
          className="callout"
          role="status"
          data-testid="pinned-snapshot-banner"
          style={{ marginBottom: 12, padding: 10, borderRadius: 8, background: "rgba(59,130,246,0.1)" }}
        >
          <span>
            正在查看{active.is_simulated ? "模拟对照" : "历史快照"} <code>{active.snapshot_id}</code>（截至 {active.as_of.slice(0, 10)}）。下方发起的追问将严格锁定于此快照及其当时资料，不会引用后续新增披露。
          </span>
        </div>
      ) : null}

      <ContinuousTaskTools key={active.snapshot_id} snapshot={active} history={history}
        current={!isHistoricalPinned && !active.is_simulated} sourceTitles={sourceTitles} onOpenEvidence={onOpenEvidence}
        onReturn={() => onSelectSnapshot(null)} />
      <div className="proposal-count">
        {pendingCount > 0 ? (
          <a href="#snapshot-proposals">需要你的决定：{pendingCount} 项判断修改建议待确认。</a>
        ) : "当前快照没有待确认的判断修改建议。"}
      </div>

      <details key={"lineage-" + active.snapshot_id} open={isHistoricalPinned || active.is_simulated} className="lineage" data-testid="snapshot-lineage">
        <summary>版本与比较基准</summary>
        <div><strong>当前查看：</strong>{snapshotLabel(active)}</div>
        <div>
          <strong>比较基准：</strong>
          {parent ? <>{snapshotLabel(parent)} <button type="button" className="btn" onClick={() => onSelectSnapshot(parent.snapshot_id)}>查看比较基准</button></>
            : parentId ? <>版本 {parentId} 当前不可用</>
            : active.trigger_kind === "initial_t0" ? "初次研究，无比较基准" : "未提供比较基准"}
        </div>
        <div>
          <strong>当前真实判断：</strong>
          {currentReal ? <>{snapshotLabel(currentReal)}{valuation ? ` · 排序 ${snapshotRanking(currentReal)}` : ""}
            {currentReal.snapshot_id !== active.snapshot_id ? (
              <button type="button" className="btn" style={{ marginLeft: 8 }} onClick={() => onSelectSnapshot(null)}>
                查看当前真实判断
              </button>
            ) : null}</>
            : "暂无可用的真实研究"}
        </div>
      </details>

      {active.comparability_warnings.length > 0 ? (
        <div style={{ fontSize: 12, color: "var(--warning)", marginBottom: 10 }}>
          {active.comparability_warnings.filter((w) => !active.update_diff?.report_period_mismatch_notes.includes(w)).map((w, idx) => (
            <div key={idx}>⚠ {w.replaceAll("bank_total_return_v1", "银行总回报模型").replaceAll("corp_fcf_total_return_v1", "企业自由现金流模型")}</div>
          ))}
        </div>
      ) : null}

      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 280px), 1fr))",
          gap: 12,
        }}
      >
        {active.candidates.map((cand) => {
          const groupIndex = active.ranking_groups?.findIndex((group) => group.includes(cand.symbol));
          const rank = groupIndex != null && groupIndex >= 0 ? active.ranking_groups!.slice(0, groupIndex).reduce((n, group) => n + group.length, 0) : active.ranking_order.indexOf(cand.symbol);
          const tied = groupIndex != null && groupIndex >= 0 && (active.ranking_groups?.[groupIndex]?.length ?? 0) > 1;
          const tier = TIER_LABELS[cand.recommendation_tier];
          const bSc = baseScenario(cand);
          const dSc = downsideScenario(cand);
          const heldPos =
            currentPositions.find(
              (p) => (p.issuer_id && p.issuer_id === cand.cik) || p.symbol.toUpperCase() === cand.symbol.toUpperCase(),
            ) ?? null;
          const hasHolding = Boolean(heldPos && !heldPos.is_watchlist && (heldPos.weight_pct == null || Number(heldPos.weight_pct) > 0));
          const priceChange = active.update_diff?.dual_price_decompositions.find(
            (d) => d.symbol.toUpperCase() === cand.symbol.toUpperCase() && d.old_price_usd != null && d.new_price_usd != null && d.old_price_usd !== d.new_price_usd,
          );
          const factChanges = active.update_diff?.metric_changes.filter(
            (change) => change.symbol.toUpperCase() === cand.symbol.toUpperCase(),
          ) ?? [];
          return (
            <article
              key={cand.symbol}
              data-testid={`candidate-card-${cand.symbol}`}
              style={{
                padding: "16px 0",
              }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6, marginBottom: 6 }}>
                <strong>
                  {rank >= 0 && active.ranking_order.length > 1 ? `${tied ? "并列 " : ""}#${rank + 1} ` : ""}{cand.symbol} · {cand.company_name}
                </strong>
                <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                  {heldPos ? (
                    <span
                      style={{
                        fontSize: 11,
                        padding: "1px 6px",
                        borderRadius: 999,
                        background: heldPos.is_watchlist ? "rgba(59,130,246,0.12)" : "rgba(16,185,129,0.14)",
                        color: heldPos.is_watchlist ? "var(--counter)" : "var(--success)",
                        fontWeight: 600,
                      }}
                    >
                      {heldPos.is_watchlist ? "自选观察" : heldPos.weight_pct == null ? "已持仓（比例待补充）" : Number(heldPos.weight_pct) === 0 ? "零仓位" : `已持仓 ${heldPos.weight_pct}%`}
                    </span>
                  ) : null}
                  {valuation ? <span style={{ fontSize: 12, fontWeight: 600, color: tier.color }}>{tier.label}</span> : null}
                </div>
              </div>
              {heldPos?.holding_thesis ? (
                <div style={{ fontSize: 12, color: "var(--success)", marginBottom: 4 }}>
                  我的持有理由：{heldPos.holding_thesis}
                </div>
              ) : null}
              {heldPos && hasHolding && (priceChange || factChanges.length > 0) ? (
                <div role="status" data-testid={`holding-review-${cand.symbol}`} style={{ fontSize: 12, marginBottom: 6 }}>
                  持仓复核：{priceChange ? `参考价 $${priceChange.old_price_usd} → $${priceChange.new_price_usd}；请复核价格与估值是否仍支持持有。` : ""}
                  {factChanges.length > 0 ? ` 经营数据变化：${factChanges.map((change) => `${change.metric_name} ${metric(change.old_value)} → ${metric(change.new_value)} ${change.unit}`).join("；")}；请复核相关前提。` : priceChange ? " 本次未列出该标的经营数据变化。" : ""}
                  {heldPos.holding_thesis ? " 已确认的持有理由保持不变，是否修改由你决定。" : " 可补充持有理由以便复核。"}
                  {heldPos.weight_pct == null ? " 持仓比例未知，未量化其组合暴露。" : ""}
                </div>
              ) : null}
              <div style={{ fontSize: 12, opacity: 0.85, marginBottom: 6 }}>
                披露 {cand.fact_bundle.period_label} · {cand.fact_bundle.form_type} ({cand.fact_bundle.accession})
                {filingIndexUrl(cand.cik, cand.fact_bundle.accession) ? (
                  <> · <a href={filingIndexUrl(cand.cik, cand.fact_bundle.accession)!} target="_blank" rel="noopener noreferrer">SEC 披露目录</a></>
                ) : null}
                {cand.reused_from_snapshot_id ? (
                  <span style={{ marginLeft: 6, color: "var(--counter)" }}>
                    [沿用 {cand.reused_from_snapshot_id.slice(0, 10)}]
                  </span>
                ) : null}
              </div>
              {onOpenEvidence && (cand.fact_bundle.source_ids ?? []).map(id => sourceTitles?.has(id) ?
                <button type="button" className="btn plain" key={id} style={{ whiteSpace: "normal", maxWidth: "100%" }}
                  onClick={() => onOpenEvidence(id)}>查看原文 · {sourceTitles.get(id)}</button> : null)}
              {valuation ? <div style={{ fontSize: 13, marginBottom: 6 }}>
                {!isHistoricalPinned && history.source_checks?.some(row => row.kind === "price" && row.symbol === cand.symbol && row.status !== "ok") && cand.reference_price?.price_usd
                  ? "上次有效价格（本次不可用）" : "参考价："}
                {cand.reference_price?.price_usd
                  ? `$${cand.reference_price.price_usd} (${cand.reference_price.price_date ?? active.as_of.slice(0, 10)})`
                  : "缺失"}
                {cand.reference_price?.is_simulated ? " [模拟]" : ""}
              </div> : null}
              {cand.fact_bundle.valuation_model === "corp_fcf_total_return_v1" ? (
                <div style={{ fontSize: 13, marginBottom: 6 }}>
                  关键指标：FCF/股 {metric(cand.fact_bundle.fcf_per_share_ttm_usd, "$")} · EPS{" "}
                  {metric(cand.fact_bundle.eps_ttm_usd, "$")} · 营收同比{" "}
                  {metric(cand.fact_bundle.revenue_yoy_pct, "", "%")} · 营业利润率{" "}
                  {metric(cand.fact_bundle.operating_margin_pct, "", "%")} · ROIC{" "}
                  {metric(cand.fact_bundle.roic_pct, "", "%")}
                </div>
              ) : (
                <div style={{ fontSize: 13, marginBottom: 6 }}>
                  关键指标：TBVPS {metric(cand.fact_bundle.tbvps_reported_usd ?? cand.fact_bundle.tbvps_xbrl_std_usd, "$")} ·
                  ROTCE {metric(cand.fact_bundle.rotce_pct, "", "%")} · CET1 {metric(cand.fact_bundle.cet1_pct, "", "%")}
                </div>
              )}
              {Object.entries(cand.fact_bundle.metric_provenance ?? {}).some(([key]) => EVIDENCE_LABELS[key] && cand.fact_bundle[key as keyof typeof cand.fact_bundle] != null) ? (
                <details style={{ fontSize: 12, marginBottom: 8 }}>
                  <summary>查看依据</summary>
                  {Object.entries(cand.fact_bundle.metric_provenance ?? {}).filter(([key]) => EVIDENCE_LABELS[key] && cand.fact_bundle[key as keyof typeof cand.fact_bundle] != null).map(([key, evidence]) => {
                    const sourceUrl = filingSourceUrl(cand.cik, evidence.accession, evidence.url);
                    const accessions = (evidence.accessions ?? "").split(",").map((value) => value.trim()).filter(Boolean);
                    return <div key={key} style={{ marginTop: 6 }}>
                      <strong>{EVIDENCE_LABELS[key]}</strong>{evidence.exhibit ? ` · ${evidence.exhibit}` : ""}
                      {evidence.period_end ? ` · 截至 ${evidence.period_end}` : ""}
                      {evidence.row ? <div>原文行：{evidence.row}</div> : null}
                      {evidence.column ? <div>列：{evidence.column}{evidence.raw_value ? ` · 原值 ${evidence.raw_value}` : ""}</div> : null}
                      {evidence.unit_evidence ? <div>单位依据：{evidence.unit_evidence}</div> : null}
                      {evidence.formula ? <div>公式：{evidence.formula}</div> : null}
                      {evidence.unit ? <div>单位：{evidence.unit}</div> : null}
                      {accessions.map((accession, index) => {
                        const url = filingIndexUrl(cand.cik, accession);
                        return <div key={`${accession}-${index}`}>
                          {url ? <a href={url} target="_blank" rel="noopener noreferrer">SEC 申报目录 {accession}</a> : <span>申报编号未核实：{accession}</span>}
                        </div>;
                      })}
                      {sourceUrl ? <a href={sourceUrl} target="_blank" rel="noopener noreferrer">打开 SEC 原始披露</a> : !accessions.length ? <span>原文链接未核实；请使用上方 SEC 披露目录。</span> : null}
                    </div>;
                  })}
                </details>
              ) : null}
              {!valuation ? (cand.missing_inputs.length ? <p>仍需核实 · {cand.missing_inputs.join("、")}</p> : null) : bSc ? (
                <div style={{ fontSize: 13, marginBottom: 6 }}>
                  {active.horizon_months}m 基准总回报：<strong>{bSc.total_return_pct}%</strong>（目标价 $
                  {bSc.ending_price_usd} + 分红 ${bSc.period_cash_dividends_per_share_usd}
                  {dSc ? `，下行情景 ${dSc.total_return_pct}%` : ""}）
                </div>
              ) : (
                <div style={{ fontSize: 12, color: "var(--error)", marginBottom: 6 }}>
                  待补齐输入：{cand.missing_inputs.join("、") || "参考价/情景参数"}
                </div>
              )}
              {valuation && !isHistoricalPinned && !active.task?.stop_reason && (!cand.reference_price?.price_usd || cand.missing_inputs.includes("reference_price_usd")) ? (
                <div style={{ display: "flex", gap: 6, alignItems: "center", marginBottom: 6, flexWrap: "wrap" }}>
                  <input
                    type="number"
                    step="0.01"
                    min="0.01"
                    aria-label={`${cand.symbol} 手动参考价`}
                    placeholder="输入参考价 USD"
                    value={manualPriceDrafts[cand.symbol] ?? ""}
                    onChange={(e) =>
                      setManualPriceDrafts((prev) => ({ ...prev, [cand.symbol]: e.target.value }))
                    }
                    style={{ width: 130 }}
                  />
                  <button
                    type="button"
                    className="btn"
                    disabled={checkNow.isPending || Boolean(active.task?.stop_reason)}
                    onClick={() => {
                      const raw = (manualPriceDrafts[cand.symbol] ?? "").trim();
                      const val = Number(raw);
                      if (!Number.isFinite(val) || val <= 0) {
                        showToast(`请输入 ${cand.symbol} 的有效正数参考价`, { tone: "error" });
                        return;
                      }
                      checkNow.mutate(
                        { manual_prices: { [cand.symbol]: val.toFixed(2) } },
                        {
                          onSuccess: () => {
                            setManualPriceDrafts((prev) => ({ ...prev, [cand.symbol]: "" }));
                            onSelectSnapshot(null);
                            showToast(`已填入 ${cand.symbol} 参考价并重算`);
                          },
                          onError: (err) => showToast(describeError(err), { tone: "error" }),
                        },
                      );
                    }}
                  >
                    填入参考价并重算
                  </button>
                </div>
              ) : null}
              {cand.decisive_reasons.length > 0 ? (
                <div style={{ fontSize: 12, marginBottom: 4 }}>判断依据：{cand.decisive_reasons.join("；")}</div>
              ) : <div style={{ fontSize: 12, marginBottom: 4 }}>未提供判断依据。</div>}
              {cand.strongest_counterpoint ? (
                <div style={{ fontSize: 12, opacity: 0.9 }}>最强反证：{cand.strongest_counterpoint}</div>
              ) : null}
            </article>
          );
        })}
      </div>

      {active.flip_conditions.length > 0 ? (
        <div style={{ marginTop: 12 }}>
          <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 4 }}>触发结论翻转条件</div>
          <ul style={{ margin: 0, paddingLeft: 18, fontSize: 12 }}>
            {active.flip_conditions.map((f) => (
              <li key={f.condition_id}>
                <strong>{f.target_symbol}</strong>: {f.description} → {f.effect_summary}
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {active.pending_proposals.length > 0 ? (
        <div id="snapshot-proposals" style={{ marginTop: 12, paddingTop: 10 }}>
          <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 6 }}>判断修改建议</div>
          {active.pending_proposals.map((prop) => (
            <div
              key={prop.proposal_id}
              data-testid={`proposal-${prop.proposal_id}`}
              style={{
                padding: 10,
                borderRadius: 8,
                background: "var(--s-low)",
                marginBottom: 8,
              }}
            >
              <div style={{ fontSize: 12, marginBottom: 4 }}>
                <strong>{prop.symbol}</strong> · 状态：<code>{PROPOSAL_STATUS_LABELS[prop.status] ?? prop.status}</code>
              </div>
              <div style={{ fontSize: 12, opacity: 0.8 }}>原判断：{prop.old_statement}</div>
              <div style={{ fontSize: 13, margin: "4px 0" }}>建议更新：{prop.proposed_statement}</div>
              <div style={{ fontSize: 12, opacity: 0.85, marginBottom: 6 }}>依据：{prop.rationale}</div>
              {prop.evidence_refs.length > 0 ? <div style={{ fontSize: 12, marginBottom: 6 }}>证据引用：{prop.evidence_refs.join("、")}</div> : <div style={{ fontSize: 12, marginBottom: 6 }}>未提供证据引用。</div>}
              {decideProposal.error ? <div role="alert">{describeError(decideProposal.error)}</div> : null}
              {prop.status === "pending" && !active.is_simulated ? (
                <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                  <button
                    type="button"
                    className="btn primary"
                    disabled={decideProposal.isPending}
                    onClick={() =>
                      decideProposal.mutate(
                        { snapshotId: active.snapshot_id, proposalId: prop.proposal_id, decision: "accept" },
                        { onSuccess: () => showToast("已接受并更新确认判断") },
                      )
                    }
                  >
                    接受判断更新
                  </button>
                  <button
                    type="button"
                    className="btn"
                    disabled={decideProposal.isPending}
                    onClick={() =>
                      decideProposal.mutate(
                        { snapshotId: active.snapshot_id, proposalId: prop.proposal_id, decision: "keep_dissent" },
                        { onSuccess: () => showToast("已保留原判断并记录异议") },
                      )
                    }
                  >
                    保留原判断
                  </button>
                  <button
                    type="button"
                    className="btn"
                    disabled={decideProposal.isPending}
                    onClick={() =>
                      decideProposal.mutate(
                        { snapshotId: active.snapshot_id, proposalId: prop.proposal_id, decision: "reject" },
                        { onSuccess: () => showToast("已拒绝该条修改建议") },
                      )
                    }
                  >
                    拒绝
                  </button>
                  <button type="button" className="btn" disabled={decideProposal.isPending}
                    onClick={() => showToast("已暂缓，建议保持待确认状态，原判断不变。")}>
                    暂缓决定
                  </button>
                </div>
              ) : null}
            </div>
          ))}
        </div>
      ) : null}
    </section>
  );
}
