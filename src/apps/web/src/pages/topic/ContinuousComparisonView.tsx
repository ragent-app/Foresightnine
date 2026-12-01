import { useState } from "react";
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
  prefer: { label: "优先配置", color: "#0f766e" },
  conditional: { label: "有条件观察", color: "#b45309" },
  low_appeal: { label: "吸引力偏弱", color: "#6b7280" },
  needs_verification: { label: "待补齐核验", color: "#dc2626" },
};

const PROPOSAL_STATUS_LABELS: Readonly<Record<string, string>> = {
  pending: "待确认",
  accepted: "已接受更新",
  rejected: "已拒绝",
  kept_dissent: "保留原判断（已记异议）",
};

const TRIGGER_LABELS: Readonly<Record<string, string>> = {
  initial_t0: "初始对比 T0",
  candidate_added: "新增标的",
  filing_update: "新披露增量更新",
  price_update: "股价更新",
  news_check: "新闻核查",
  price_control_sim: "模拟调价对照",
};

function baseScenario(candidate: CandidateAssessment) {
  return candidate.scenarios.find((s) => s.scenario_name === "base") ?? null;
}

function downsideScenario(candidate: CandidateAssessment) {
  return candidate.scenarios.find((s) => s.scenario_name === "downside") ?? null;
}

export interface ContinuousComparisonViewProps {
  topicId: string;
  history: ContinuousTopicHistoryView;
  selectedSnapshotId: string | null;
  onSelectSnapshot: (snapshotId: string | null) => void;
}

export function ContinuousComparisonView({
  topicId,
  history,
  selectedSnapshotId,
  onSelectSnapshot,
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
  const realPortfolio = usePortfolio("real");

  if (!history.snapshots.length) return null;

  const latest = history.latest_snapshot ?? history.snapshots[history.snapshots.length - 1];
  if (!latest) return null;
  const active: ContinuousResearchSnapshot =
    (selectedSnapshotId
      ? history.snapshots.find((s) => s.snapshot_id === selectedSnapshotId)
      : null) ?? latest;
  const isHistoricalPinned = active.snapshot_id !== latest.snapshot_id;
  const isTracked = history.tracking_status === "tracked" || active.tracking_status === "tracked";
  const activeSimSymbol = simSymbol || active.candidates[0]?.symbol || "";

  const handleCheckNow = () => {
    checkNow.mutate(
      {},
      {
        onSuccess: (res) => {
          if (res.check_status === "check_failed") {
            showToast(`更新检查失败（已保留原结论）：${res.snapshot.update_diff?.check_error ?? "数据源不可用"}`, { tone: "error" });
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
      style={{
        border: "1px solid var(--border, #e5e7eb)",
        borderRadius: 12,
        padding: 16,
        marginBottom: 16,
        background: "var(--surface-elevated, rgba(255,255,255,0.03))",
      }}
    >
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
        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <strong style={{ fontSize: 15 }}>多标的持仓期对比</strong>
          <span style={{ fontSize: 12, opacity: 0.8 }}>
            期限 {active.horizon_months} 个月 · 计价 {active.currency} · 排序 {active.ranking_order.join(" > ")}
          </span>
          {active.is_simulated ? (
            <span
              data-testid="simulated-badge"
              style={{
                fontSize: 11,
                padding: "2px 8px",
                borderRadius: 999,
                background: "#fef3c7",
                color: "#92400e",
                fontWeight: 600,
              }}
            >
              模拟对照（已隔离）
            </span>
          ) : null}
          {active.reused_operating_research ? (
            <span style={{ fontSize: 11, padding: "2px 8px", borderRadius: 999, background: "#e0f2fe", color: "#075985" }}>
              复用已有经营研究
            </span>
          ) : null}
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
          <label style={{ fontSize: 12, display: "flex", alignItems: "center", gap: 6 }}>
            <span>快照版本</span>
            <select
              aria-label="切换快照版本"
              value={active.snapshot_id}
              onChange={(e) => {
                const nextId = e.target.value;
                onSelectSnapshot(nextId === latest.snapshot_id ? null : nextId);
              }}
            >
              {[...history.snapshots].reverse().map((snap) => {
                const isLatest = snap.snapshot_id === latest.snapshot_id;
                const trig = TRIGGER_LABELS[snap.trigger_kind] ?? snap.trigger_kind;
                return (
                  <option key={snap.snapshot_id} value={snap.snapshot_id}>
                    {isLatest ? `最新 · ` : `历史 · `}
                    {trig} ({snap.as_of.slice(0, 10)})
                    {snap.is_simulated ? " [模拟]" : ""}
                  </option>
                );
              })}
            </select>
          </label>
          <button
            type="button"
            className="btn"
            disabled={checkNow.isPending}
            onClick={handleCheckNow}
          >
            {checkNow.isPending ? "检查中…" : "立即检查更新"}
          </button>
          <button
            type="button"
            className="btn"
            onClick={() => setSimOpen((v) => !v)}
          >
            {simOpen ? "收起模拟试算" : "模拟调价试算"}
          </button>
          <button
            type="button"
            className="btn"
            disabled={toggleTracking.isPending}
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
            border: "1px dashed var(--border, #d1d5db)",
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
            正在查看历史快照 <code>{active.snapshot_id}</code>（截至 {active.as_of.slice(0, 10)}）。下方发起的追问将严格锁定于此快照及其当时资料，不会引用后续新增披露。
          </span>
          <button
            type="button"
            className="btn"
            style={{ marginLeft: 8 }}
            onClick={() => onSelectSnapshot(null)}
          >
            回到最新快照
          </button>
        </div>
      ) : null}

      {history.latest_check_status === "check_failed" && history.latest_check_error ? (
        <div
          className="callout"
          role="alert"
          data-testid="check-failed-banner"
          style={{ marginBottom: 12, padding: 10, borderRadius: 8, background: "rgba(220,38,38,0.1)" }}
        >
          增量检查失败（{history.latest_check_error}），已保留上次成功快照 <code>{latest.snapshot_id}</code>
          {history.last_successful_check_at ? `（最后成功核查：${history.last_successful_check_at}）` : ""}。
        </div>
      ) : null}

      {active.update_diff ? (
        <div
          data-testid="snapshot-diff-banner"
          style={{
            marginBottom: 12,
            padding: 12,
            borderRadius: 8,
            border: "1px solid var(--border, #d1d5db)",
          }}
        >
          <div style={{ fontWeight: 600, marginBottom: 4 }}>
            更新摘要：{active.update_diff.explanation}
          </div>
          {active.update_diff.reused_symbols.length > 0 ? (
            <div style={{ fontSize: 12, opacity: 0.85 }}>
              沿用旧期研究标：{active.update_diff.reused_symbols.join("、")}
            </div>
          ) : null}
          {active.update_diff.report_period_mismatch_notes.map((note, idx) => (
            <div key={idx} style={{ fontSize: 12, color: "#b45309", marginTop: 4 }}>
              ⚠ {note}
            </div>
          ))}
          {active.update_diff.dual_price_decompositions.length > 0 ? (
            <div style={{ fontSize: 12, marginTop: 6 }}>
              双价归因：
              {active.update_diff.dual_price_decompositions.map((d) => (
                <span key={d.symbol} style={{ marginRight: 12 }}>
                  <strong>{d.symbol}</strong> 基本面贡献{" "}
                  {d.fundamental_effect_pp ?? "n/a"}pp / 股价变动 {d.price_effect_pp ?? "n/a"}pp
                  （旧价下排行 {d.ranking_at_old_price.join(" > ")}）
                </span>
              ))}
            </div>
          ) : null}
        </div>
      ) : null}

      {active.comparability_warnings.length > 0 && !active.update_diff ? (
        <div style={{ fontSize: 12, color: "#b45309", marginBottom: 10 }}>
          {active.comparability_warnings.map((w, idx) => (
            <div key={idx}>⚠ {w}</div>
          ))}
        </div>
      ) : null}

      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))",
          gap: 12,
        }}
      >
        {active.candidates.map((cand, idx) => {
          const tier = TIER_LABELS[cand.recommendation_tier];
          const bSc = baseScenario(cand);
          const dSc = downsideScenario(cand);
          const heldPos =
            (realPortfolio.data?.positions ?? []).find(
              (p) => (p.issuer_id && p.issuer_id === cand.cik) || p.symbol.toUpperCase() === cand.symbol.toUpperCase(),
            ) ?? null;
          return (
            <article
              key={cand.symbol}
              data-testid={`candidate-card-${cand.symbol}`}
              style={{
                border: "1px solid var(--border, #e5e7eb)",
                borderRadius: 10,
                padding: 12,
              }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6, marginBottom: 6 }}>
                <strong>
                  #{idx + 1} {cand.symbol} · {cand.company_name}
                </strong>
                <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                  {heldPos ? (
                    <span
                      style={{
                        fontSize: 11,
                        padding: "1px 6px",
                        borderRadius: 999,
                        background: heldPos.is_watchlist ? "rgba(59,130,246,0.12)" : "rgba(16,185,129,0.14)",
                        color: heldPos.is_watchlist ? "#1d4ed8" : "#047857",
                        fontWeight: 600,
                      }}
                    >
                      {heldPos.is_watchlist ? "自选观察" : `已持仓 ${heldPos.weight_pct ?? "0"}%`}
                    </span>
                  ) : null}
                  <span style={{ fontSize: 12, fontWeight: 600, color: tier.color }}>{tier.label}</span>
                </div>
              </div>
              {heldPos?.holding_thesis ? (
                <div style={{ fontSize: 12, color: "#047857", marginBottom: 4 }}>
                  我的持有理由：{heldPos.holding_thesis}
                </div>
              ) : null}
              <div style={{ fontSize: 12, opacity: 0.85, marginBottom: 6 }}>
                披露 {cand.fact_bundle.period_label} · {cand.fact_bundle.form_type} ({cand.fact_bundle.accession})
                {cand.reused_from_snapshot_id ? (
                  <span style={{ marginLeft: 6, color: "#0369a1" }}>
                    [沿用 {cand.reused_from_snapshot_id.slice(0, 10)}]
                  </span>
                ) : null}
              </div>
              <div style={{ fontSize: 13, marginBottom: 6 }}>
                参考价：
                {cand.reference_price?.price_usd
                  ? `$${cand.reference_price.price_usd} (${cand.reference_price.price_date ?? active.as_of.slice(0, 10)})`
                  : "缺失"}
                {cand.reference_price?.is_simulated ? " [模拟]" : ""}
              </div>
              {cand.fact_bundle.valuation_model === "corp_fcf_total_return_v1" ? (
                <div style={{ fontSize: 13, marginBottom: 6 }}>
                  关键指标：FCF/股 ${cand.fact_bundle.fcf_per_share_ttm_usd ?? "n/a"} · EPS $
                  {cand.fact_bundle.eps_ttm_usd ?? "n/a"} · 营收同比{" "}
                  {cand.fact_bundle.revenue_yoy_pct ?? "n/a"}% · ROIC{" "}
                  {cand.fact_bundle.roic_pct ?? "n/a"}%
                </div>
              ) : (
                <div style={{ fontSize: 13, marginBottom: 6 }}>
                  关键指标：TBVPS ${cand.fact_bundle.tbvps_reported_usd ?? cand.fact_bundle.tbvps_xbrl_std_usd ?? "n/a"} ·
                  ROTCE {cand.fact_bundle.rotce_pct ?? "n/a"}% · CET1 {cand.fact_bundle.cet1_pct ?? "n/a"}%
                </div>
              )}
              {bSc ? (
                <div style={{ fontSize: 13, marginBottom: 6 }}>
                  {active.horizon_months}m 基准总回报：<strong>{bSc.total_return_pct}%</strong>（目标价 $
                  {bSc.ending_price_usd} + 分红 ${bSc.period_cash_dividends_per_share_usd}
                  {dSc ? `，下行情景 ${dSc.total_return_pct}%` : ""}）
                </div>
              ) : (
                <div style={{ fontSize: 12, color: "#dc2626", marginBottom: 6 }}>
                  待补齐输入：{cand.missing_inputs.join("、") || "参考价/情景参数"}
                </div>
              )}
              {!cand.reference_price?.price_usd || cand.missing_inputs.includes("reference_price_usd") ? (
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
                    disabled={checkNow.isPending}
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
        <div style={{ marginTop: 12, paddingTop: 10, borderTop: "1px dashed var(--border, #d1d5db)" }}>
          <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 6 }}>待确认判断修改建议</div>
          {active.pending_proposals.map((prop) => (
            <div
              key={prop.proposal_id}
              data-testid={`proposal-${prop.proposal_id}`}
              style={{
                padding: 10,
                borderRadius: 8,
                border: "1px solid var(--border, #e5e7eb)",
                marginBottom: 8,
              }}
            >
              <div style={{ fontSize: 12, marginBottom: 4 }}>
                <strong>{prop.symbol}</strong> · 状态：<code>{PROPOSAL_STATUS_LABELS[prop.status] ?? prop.status}</code>
              </div>
              <div style={{ fontSize: 12, opacity: 0.8 }}>原判断：{prop.old_statement}</div>
              <div style={{ fontSize: 13, margin: "4px 0" }}>建议更新：{prop.proposed_statement}</div>
              <div style={{ fontSize: 12, opacity: 0.85, marginBottom: 6 }}>依据：{prop.rationale}</div>
              {prop.status === "pending" ? (
                <div style={{ display: "flex", gap: 8 }}>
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
                </div>
              ) : null}
            </div>
          ))}
        </div>
      ) : null}
    </section>
  );
}
