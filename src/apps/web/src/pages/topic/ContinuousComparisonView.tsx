import { useMedia } from "../../ui/media";
import { Panel } from "../../ui/Panel";
import { Icon } from "../../ui/icons";
import { Menu } from "../../ui/Menu";
import { SourceMark } from "../../ui/SiteIcon";
import { DocumentLink } from "./DocumentLink";
import { AskBubble } from "./Conversation";
import { extent, MetricBar } from "../../ui/MetricBar";
import { HoldingCondition } from "./HoldingCondition";
import { useEffect, useId, useState } from "react";
import { DeclarationEvidence } from "./DeclarationEvidence";
import { TaskPanel } from "../../ui/TaskPanel";
import { ContinuousTaskTools } from "./ContinuousTaskTools";
import {
  exportContinuousSnapshotMarkdown,
  type CandidateAssessment,
  type ContinuousResearchSnapshot,
  type ContinuousTopicHistoryView,
  type RecommendationTier,
  type SignalAssessment,
  useCheckContinuousNow,
  useContinuousProposalDecision,
  useContinuousTrackingMutation,
  useRepriceContinuousSnapshot,
} from "../../api/continuous";
import { usePortfolio } from "../../api/portfolio";
import { saveBlob } from "../../lib/download";
import { showToast } from "../../ui/toast";
import { describeError } from "../research/errors";

const JUDGMENT_STATUS: Record<NonNullable<ContinuousResearchSnapshot["judgments"]>[number]["status"], string> = {
  established: "已建立", weakened: "受到削弱", reinforced: "得到支持", unresolved: "尚待核实", unchanged: "沿用", watch: "持续观察",
};

const TIER_LABELS: Readonly<Record<RecommendationTier, { label: string }>> = {
  prefer: { label: "优先考虑" },
  conditional: { label: "有条件考虑" },
  low_appeal: { label: "吸引力较低" },
  needs_verification: { label: "待核实" },
};

const PROPOSAL_STATUS_LABELS: Readonly<Record<string, string>> = {
  pending: "待确认",
  superseded: "旧依据已变化，此建议已失效",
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
  return snapshot.update_diff?.comparison_baseline_id ?? snapshot.parent_snapshot_id ?? snapshot.update_diff?.parent_snapshot_id;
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

function rankable(snapshot: ContinuousResearchSnapshot): boolean {
  return snapshot.comparison_status !== "pending" && snapshot.comparison_status !== "not_applicable"
    && snapshot.ranking_scope !== "unavailable" && snapshot.ranking_order.length >= 2;
}

function partial(snapshot: ContinuousResearchSnapshot): boolean {
  return snapshot.comparison_status === "partial" || snapshot.ranking_scope === "partial";
}

function snapshotRanking(snapshot: ContinuousResearchSnapshot): string {
  if (!rankable(snapshot)) return "待核实";
  const title = partial(snapshot) ? "局部可比，全组待核实 " : "";
  return title + rankingText(snapshot.ranking_groups, snapshot.ranking_order);
}

function rankingChange(snapshot: ContinuousResearchSnapshot, failed: boolean): string {
  const diff = snapshot.update_diff;
  if (!diff || snapshot.comparison_status === "not_applicable" || snapshot.candidates.length < 2) return "";
  if (failed) return "本轮核查未完成，请查看各来源状态。";
  if (partial(snapshot)) return "本轮仅部分公司可比，暂不判断全组名次变化。";
  if (!rankable(snapshot)) return "本轮暂不能比较情景回报次序。";
  if (diff.comparison_became_available) return "本轮资料已齐，首次可以比较情景回报。";
  if (diff.comparison_scope_changed) return "候选范围或比较口径已变化，本轮单独展示。";
  if (diff.old_ranking.length < 2 || diff.new_ranking.length < 2) return "缺少上次可比结果。";
  const before = rankingText(diff.old_ranking_groups, diff.old_ranking);
  const now = rankingText(diff.new_ranking_groups, diff.new_ranking);
  return `${snapshot.is_simulated ? "模拟" : ""}情景次序${diff.ranking_changed ? "已变化" : "维持"}（${before} → ${now}）`;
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
  revenue_ttm_usd: "近十二个月营收（美元）",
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
  function evidenceLinks(ids: string[]) {
    const unknown = ids.filter(id => !sourceTitles?.get(id));
    return <>
      {ids.map(id => sourceTitles?.get(id) ?
        <DocumentLink key={id} id={id} title={sourceTitles.get(id)!} onOpen={onOpenEvidence && (() => onOpenEvidence(id))} /> : null)}
      {unknown.length > 0 && <details className="reading-note"><summary>资料编号</summary>{unknown.join("、")}</details>}
    </>;
  }
  const phone = useMedia("(max-width: 599px)");
  const [exporting, setExporting] = useState(false);
  const formId = useId();
  const [simOpen, setSimOpen] = useState(false);
  const [simSymbol, setSimSymbol] = useState("");
  const [simPrice, setSimPrice] = useState("");
  const [manualSymbol, setManualSymbol] = useState("");
  const [manualPrice, setManualPrice] = useState("");
  const [editor, setEditor] = useState<"append" | "verify" | null>(null);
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

  useEffect(() => {
    if (window.location.hash === "#topic-tracking") {
      document.getElementById("topic-tracking")?.scrollIntoView?.({ block: "center" });
    }
    if (window.location.hash === "#snapshot-proposals") {
      document.getElementById("snapshot-proposals")?.scrollIntoView?.({ block: "start" });
    }
  }, [topicId, selectedSnapshotId, history.latest_snapshot_id]);

  // Never submit an open editor against a newly selected research version.
  useEffect(() => {
    setEditor(null);
    setManualSymbol("");
  }, [topicId, selectedSnapshotId, latest?.snapshot_id]);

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
  const recorded = active.pending_proposals ?? [];
  const unknownProposals = active.pending_proposals == null && (isHistoricalPinned || history.pending_proposals == null);
  const proposals = isHistoricalPinned || !history.pending_proposals ? recorded : [
    ...history.pending_proposals, ...recorded.filter(p => p.status !== "pending"),
  ];
  const pendingCount = proposals.filter((proposal) => proposal.status === "pending").length;
  const isTracked = history.tracking_status === "tracked";
  const trackingLimited = history.tracking_companies?.some(company => company.status !== "active");
  const valuation = !active.task || active.task.goal === "valuation";
  const firstDate = active.candidates[0]?.reference_price?.price_date;
  const sharedPriceDate = firstDate && active.candidates.length > 1 && active.candidates.every(candidate =>
    candidate.reference_price?.price_date === firstDate && candidate.reference_price.price_usd != null
  ) ? firstDate : null;
  const paired = phone && active.candidates.length === 2;
  const priceCell = (candidate: CandidateAssessment) => {
    const anchor = candidate.reference_price;
    const stale = !isHistoricalPinned && history.source_checks?.some(row =>
      row.kind === "price" && row.symbol === candidate.symbol && row.status !== "ok");
    return <>
      {metric(anchor?.price_usd, "$")}
      {(anchor?.is_simulated || stale || (!sharedPriceDate && anchor?.price_date)) && <small>
        {anchor?.is_simulated ? "模拟 " : stale ? "上次有效 " : ""}{!sharedPriceDate && anchor?.price_date}
      </small>}
    </>;
  };
  const multiCompany = valuation && active.candidates.length > 1 && active.comparison_status !== "not_applicable";
  const failed = (isHistoricalPinned ? active.update_diff?.check_status : history.latest_check_status) === "check_failed";
  const last = active.last_valid_comparison;
  const lastVersion = last && last.snapshot_id !== active.snapshot_id
    ? history.snapshots.find(s => s.snapshot_id === last.snapshot_id && !s.is_simulated && s.topic_id === active.topic_id)
    : undefined;
  const priorId = active.parent_snapshot_id ?? active.update_diff?.parent_snapshot_id;
  const skippedPrior = active.update_diff?.comparison_baseline_id && priorId && priorId !== parentId;
  const showRanks = multiCompany && rankable(active) && !failed;
  const judgments = active.judgments ?? [];
  const triggers = active.flip_conditions.filter(f => f.kind !== "price_threshold"
    || (showRanks && !partial(active) && !active.is_simulated));
  const scenarioColumns = [{label:"基准回报", read:baseScenario}, {label:"下行回报", read:downsideScenario}];
  const returnCell = (value: string | null | undefined) => <>
    <b>{metric(value, "", "%")}</b>
    <MetricBar raw={value} scale={returnScale} tone="signed" />
  </>;
  const sourceList = [...(sourceTitles ?? [])].filter(([id]) =>
    !active.task?.controls?.selected_source_ids || active.task.controls.selected_source_ids.includes(id));
  const current = !isHistoricalPinned && !active.is_simulated;
  const canAppend = current && active.candidates.length < 6 && !active.task?.stop_reason;
  const canVerify = current && sourceList.length > 0 && active.candidates.length > 0;
  const activeSimSymbol = active.candidates.some(c => c.symbol === simSymbol) ? simSymbol : active.candidates[0]?.symbol || "";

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
            showToast("研究已更新");
            onSelectSnapshot(null);
          }
        },
        onError: (err) => showToast(describeError(err), { tone: "error" }),
      },
    );
  };

  const handleTracking = () => toggleTracking.mutate(!isTracked, {
    onSuccess: (res) =>
      showToast(
        res.companies?.some(c => c.status !== "active" && c.status !== "disabled") ? "已记录跟踪要求，部分覆盖待核实" : res.tracking_status === "tracked"
          ? `已开启持续跟踪（${res.subscription_ids.length} 家公司）`
          : "已暂停持续跟踪",
      ),
    onError: (err) => showToast(describeError(err), { tone: "error" }),
  });

  const handleSimulatedReprice = (e: React.FormEvent) => {
    e.preventDefault();
    const pxNum = Number(simPrice);
    if (!activeSimSymbol || !Number.isFinite(pxNum) || pxNum <= 0) {
      showToast("请输入有效的正数模拟目标价", { tone: "error" });
      return;
    }
    const cleanPrice = pxNum.toFixed(2);
    const reference = active.candidates.find(c => c.symbol === activeSimSymbol)?.reference_price;
    repriceMutation.mutate(
      {
        parent_snapshot_id: active.snapshot_id,
        as_of: active.as_of,
        is_simulated: true,
        prices: {
          [activeSimSymbol]: {
            symbol: activeSimSymbol,
            price_usd: cleanPrice,
            price_date: reference?.price_date ?? active.as_of.slice(0, 10),
            exchange: reference?.exchange ?? "NYSE",
            provider: "simulated_control",
            license_scope: "dev_personal_non_commercial",
            is_simulated: true,
            split_basis: reference?.provider === "manual_input" && reference.split_basis === "unknown"
              ? "manual_reference" : reference?.split_basis ?? "split_adjusted_unadjusted_div",
            dividend_basis: reference?.dividend_basis ?? "trailing_4q_declared_dps",
            price_disclosure_order: reference?.price_disclosure_order ?? "disclosure_order_unknown",
            status: "current_close",
            source_ref: `sim_ui:${activeSimSymbol}:${cleanPrice}`,
            exportable: true,
          },
        },
      },
      {
        onSuccess: (repriced) => {
          showToast(`已完成 ${activeSimSymbol} 模拟调价试算（与真实证据隔离）`);
          setSimOpen(false);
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
      {active.question && <AskBubble text={active.question} />}
      {history.latest_check_status === "check_failed" ? (
        <div
          className="callout simulation-callout"
          role="alert"
          data-testid="check-failed-banner"
        >
          当前主题检查未完成（{history.latest_check_error || "原因未提供"}）。当前判断截至 {latest.as_of.slice(0, 10)}，缺失数据未当作新证据。
          {history.last_successful_check_at ? `（最后成功核查：${history.last_successful_check_at}）` : ""}。
        </div>
      ) : null}

      {isHistoricalPinned ? (
        <div
          className="callout history-callout"
          role="status"
          data-testid="pinned-snapshot-banner"
        >
          <span>
            {active.is_simulated && "模拟对照 · "}锁定至 {active.as_of.slice(0, 10)} · 不引用后续披露
          </span>
          {currentReal ? <button type="button" className="btn" onClick={() => onSelectSnapshot(null)}>查看最新研究</button> : null}
        </div>
      ) : null}

      <div
        className="snapshot-header"
      >
        <div className="decision-head">
          <div className="decision-heading" id="topic-tracking">
            <strong>{valuation ? active.candidates.length === 1 ? "公司投资价值研究" : "投资价值对比" : active.task?.goal === "facts" ? "披露事实核查" : "分红安全性研究"}</strong>
            <Menu label="更多对比操作" triggerClassName="icon-btn tool" trigger={<Icon name="more" />} items={[
              ...(!isHistoricalPinned && !active.is_simulated ? [
                { key: "check", label: checkNow.isPending ? "检查中…" : "立即检查更新",
                  disabled: checkNow.isPending || Boolean(active.task?.stop_reason), onSelect: handleCheckNow },
                { key: "tracking", label: isTracked ? trackingLimited ? "暂停跟踪（覆盖不完整）" : "暂停跟踪" : "开启持续跟踪",
                  disabled: toggleTracking.isPending || (!isTracked && Boolean(active.task?.stop_reason)), onSelect: handleTracking },
              ] : []),
              ...(valuation && !active.task?.stop_reason ? [{
                key: "simulate", label: "模拟调价试算", afterClose: true,
                onSelect: () => {
                  repriceMutation.reset();
                  setSimPrice("");
                  setSimSymbol(active.candidates[0]?.symbol ?? "");
                  setSimOpen(true);
                },
              }] : []),
              ...(canAppend ? [{ key: "append", label: "追加公司", afterClose: true, onSelect: () => setEditor("append") }] : []),
              ...(canVerify ? [{ key: "verify", label: "核查新闻", afterClose: true, onSelect: () => setEditor("verify") }] : []),
              { key: "export", label: exporting ? "导出中…" : active.exportable ? "导出本版研究" : "部分资料限制导出",
                disabled: exporting || !active.exportable, onSelect: () => void handleExport() },
            ]} />
          </div>
          {multiCompany && <strong className="decision-order">{failed ? "本轮核查未完成" : `情景排序 ${snapshotRanking(active)}`}</strong>}
          {active.is_simulated ? (
            <span
              data-testid="simulated-badge"
              className="simulation-label"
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
          <label className="snapshot-choice" hidden={newestFirst.length < 2}>
            <span>研究版本</span>
            <select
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
        {valuation && active.candidates.length > 0 ? (
          <div className="decision-summary">
            {active.comparability_warnings.length > 0 && <p className="basis-alert">公司间存在口径差异，请核对比较依据。</p>}
            <table aria-label="持有期情景回报对比" className={paired ? "scenario-pair" : "scenario-list"}>
              <caption>
                <span>{active.horizon_months} 个月 · {active.currency}</span>
                {sharedPriceDate && <span>报价 {sharedPriceDate}</span>}
              </caption>
              {paired ? <>
                <thead><tr>
                  <th scope="col"><span className="sr-only">公司</span></th>
                  {active.candidates.map(c => <th scope="col" key={c.symbol}>{c.symbol}
                    <small>{TIER_LABELS[c.recommendation_tier].label}</small>
                  </th>)}
                </tr></thead>
                <tbody>
                  <tr><th scope="row">参考价</th>
                    {active.candidates.map(c => <td key={c.symbol}>{priceCell(c)}</td>)}
                  </tr>
                  {scenarioColumns.map(({label, read}) => <tr key={label}>
                    <th scope="row">{label}</th>
                    {active.candidates.map(c => <td key={c.symbol}>{returnCell(read(c)?.total_return_pct)}</td>)}
                  </tr>)}
                </tbody>
              </> : <>
                <thead><tr><th>公司</th><th>参考价</th>{scenarioColumns.map(({label}) => <th key={label}>{label}</th>)}</tr></thead>
                <tbody>
                  {active.candidates.map(candidate => <tr key={candidate.symbol}>
                    <th scope="row">{candidate.symbol}<small>{TIER_LABELS[candidate.recommendation_tier].label}</small></th>
                    <td><span className="scenario-label" aria-hidden="true">参考价 </span>{priceCell(candidate)}</td>
                    {scenarioColumns.map(({label, read}) => <td key={label}>
                      <span className="scenario-label" aria-hidden="true">{label}</span>
                      {returnCell(read(candidate)?.total_return_pct)}
                    </td>)}
                  </tr>)}
                </tbody>
              </>}
            </table>
            <p>回报为估算值，排序取决于假设，不构成投资建议。</p>
          </div>
        ) : null}
        {valuation && !active.is_simulated && active.update_diff?.signal_assessment ?
          <SignalReview signal={active.update_diff.signal_assessment} /> : null}
        {active.update_diff?.cumulative_decompositions?.length ? (
          <div className="snapshot-diff" data-testid="comparison-contributions">
            <strong>自上次完整比较以来</strong>
            {active.update_diff.primary_driver_symbol ? <div>影响相对排序的主要公司为 {active.update_diff.primary_driver_symbol}。</div> : null}
            {active.update_diff.cumulative_decompositions.map(row =>
              <div key={row.symbol}>{row.symbol} · {row.unresolved_reason
                ? row.unresolved_reason === "valuation_method_changed" ? "估值口径变化，暂停比较变化方向"
                  : row.unresolved_reason === "assumption_replaced_by_evidence" ? "已补入原先缺失的依据，不能直接归因于经营变化"
                  : "输入暂时无法复算，保留未知"
                : <>经营 {metric(row.fundamental_effect_pp, "", " 个百分点")}，假设 {metric(row.assumption_effect_pp, "", " 个百分点")}，价格 {metric(row.price_effect_pp, "", " 个百分点")}</>}</div>)}
          </div>
        ) : null}
        {multiCompany && (active.comparison_issues?.length || (last && last.snapshot_id !== active.snapshot_id)) ? (
          <div className="snapshot-diff" data-testid="comparison-coverage">
            {active.comparison_issues?.map(issue => <div key={issue}>{issue}</div>)}
            {last && last.snapshot_id !== active.snapshot_id ? (
              <div>
                上次有效比较 · {last.price_date} · {rankingText(last.ranking_groups, [])}{" "}
                {lastVersion
                  ? <button type="button" className="btn" onClick={() => onSelectSnapshot(lastVersion.snapshot_id)}>查看上次有效比较</button>
                  : <span>历史版本暂不可用</span>}
              </div>
            ) : null}
          </div>
        ) : null}
        {active.update_diff ? (
          <div
            data-testid="snapshot-diff-banner"
            className="snapshot-diff change-note"
          >
            <div className="change-title">
              更新摘要
            </div>
            <div className="change-summary">
              {parent ? (
                <strong>
                  {sharesBaseline ? "本次模拟和当前真实更新都" : active.is_simulated ? "本次模拟" : "本次更新"}
                  以 {snapshotLabel(parent, `${parent.as_of.slice(0, 10)} 的${snapshotKind(parent)}`)}为起点。
                </strong>
              ) : null}
              {multiCompany ? rankingChange(active, failed) : null}
              {skippedPrior ? <div>排序与上次完整比较核对。下方的逐项变化对照直接上一版。</div> : null}
            </div>
            <details className="change-details">
              <summary>查看变化依据与假设</summary>
              <p>{active.update_diff.explanation}</p>
            {active.update_diff.metric_changes.length > 0 ? (
              <div className="change-detail">
                <strong>事实变化</strong>
                <ul className="reading-points">
                  {active.update_diff.metric_changes.map((change, idx) => (
                    <li key={`${change.symbol}-${change.metric_name}-${idx}`}>
                      {change.symbol} · {change.metric_name}：{metric(change.old_value)} → {metric(change.new_value)} {change.unit}
                      {change.impact_note ? `；${change.impact_note}` : ""}{evidenceLinks(change.source_ids?.length ? change.source_ids : change.source_id ? [change.source_id] : [])}
                    </li>
                  ))}
                </ul>
              </div>
            ) : <div className="change-detail">本次未提供逐项事实变化。</div>}
            {active.update_diff.assumption_impacts.length > 0 ? (
              <div className="change-detail"><strong>假设影响：</strong>{active.update_diff.assumption_impacts.join("；")}</div>
            ) : null}
            {active.update_diff.reused_symbols.length > 0 ? (
              <div className="reading-note">
                沿用上期经营资料的公司：{active.update_diff.reused_symbols.join("、")}
              </div>
            ) : null}
            {active.update_diff.dual_price_decompositions.length > 0 ? (
              <div className="change-detail">
                本条更新对基准情景回报的影响（pp 为百分点）
                {active.update_diff.dual_price_decompositions.map((d) => (
                  <span key={d.symbol} className="change-figure">
                    <strong>{d.symbol}</strong> 基本面贡献{" "}
                    {metric(d.fundamental_effect_pp, "", "pp")}{d.assumption_effect_pp != null ? " / 假设 " + d.assumption_effect_pp + "pp" : ""} / 股价变动 {metric(d.price_effect_pp, "", "pp")}
                    （旧价下排行 {d.ranking_at_old_price.length >= 2 && showRanks && !partial(active)
                      ? rankingText(d.ranking_groups_at_old_price, d.ranking_at_old_price) : "待核实"}）
                  </span>
                ))}
              </div>
            ) : null}
            </details>
            {active.update_diff.report_period_mismatch_notes.map((note, idx) => (
              <div key={idx} className="reading-warning">
                ⚠ {note}
              </div>
            ))}
          </div>
        ) : null}

        {judgments.length > 0 ? <section aria-label="本版研究判断" className="snapshot-diff">
          <strong>本版研究判断</strong>
          {active.is_simulated ? <p>本次仅作试算，真实判断保持原版。</p> : null}
          {judgments.map(judgment => <article key={judgment.judgment_id} className="judgment-entry">
            <strong>{judgment.symbol} · {JUDGMENT_STATUS[judgment.status] ?? judgment.status}</strong>
            {judgment.recommendation_status === "needs_verification" ? <div className="meta">
              {judgment.calculation_status === "available" ? "可做情景试算" : "暂不能试算"}
              {active.candidates.length > 1 ? judgment.comparison_scope === "complete" ? " · 全组可比" :
                judgment.comparison_scope === "partial" ? " · 仅部分可比" : " · 未纳入比较" : ""} · 推荐度待核实
            </div> : null}
            <p className="judgment-text">{judgment.statement}</p>
            {judgment.review_required ? <div>需要复核</div> : null}
            {judgment.assumptions?.length ? <div>相关假设：{judgment.assumptions.join("；")}</div> : null}
            {judgment.reason && judgment.reason !== judgment.statement && <div>{judgment.reason}</div>}
            <div>反证：{judgment.counter_evidence.length ? judgment.counter_evidence.join("；") : "本判断尚未列出反证证据"}</div>
            {judgment.gaps.length > 0 && <div className="reading-warning">待核实：{judgment.gaps.join("；")}</div>}
            {judgment.watch_conditions.length > 0 && <div>观察条件：{judgment.watch_conditions.join("；")}</div>}
            <details className="judgment-evidence">
              <summary>判断依据与版本</summary>
              {judgment.prior_statement && judgment.prior_statement !== judgment.statement && <div>上一版：{judgment.prior_statement}</div>}
              <div>证据：{judgment.evidence_refs.length ? judgment.evidence_refs.map((id, index) => <span key={id}>
              {index ? "、" : ""}{onOpenEvidence && sourceTitles?.has(id)
                ? <DocumentLink id={id} title={sourceTitles.get(id)!} onOpen={() => onOpenEvidence(id)} /> : id}
            </span>) : "未提供引用"}</div>
            {judgment.operating_version_id && judgment.operating_version_id !== judgment.version_id &&
              history.snapshots.some(s => s.snapshot_id === judgment.operating_version_id) ?
              <button type="button" className="btn plain" onClick={() => onSelectSnapshot(judgment.operating_version_id ?? null)}>查看经营依据的原版</button> : null}
            <div className="meta">版本 {judgment.version_id}{judgment.previous_version_id ? <> · 上一版 {judgment.previous_version_id}{history.snapshots.some(s => s.snapshot_id === judgment.previous_version_id) ?
              <button className="btn" type="button" onClick={() => onSelectSnapshot(judgment.previous_version_id ?? null)}>查看上一版</button> : "（不可用）"}</> : null}</div>
            </details>
          </article>)}
        </section> : null}
        {active.candidates.some(c => c.strongest_counterpoint) ? <details className="decision-risks" open>
          <summary>风险提示（证据待核实）</summary>
          {active.candidates.map(c => c.strongest_counterpoint ?
            <p key={c.symbol}><strong>{c.symbol}</strong>　{c.strongest_counterpoint}</p> : null)}
        </details> : null}
      </div>

      {simOpen && (
        <Panel title="模拟调价" onClose={() => setSimOpen(false)}
          commit={<button type="submit" form={formId} className="btn primary"
            disabled={repriceMutation.isPending || !activeSimSymbol || !(Number(simPrice) > 0)}>
            {repriceMutation.isPending ? "计算中…" : "试算"}
          </button>}>
          <form id={formId} onSubmit={handleSimulatedReprice} data-testid="simulated-reprice-form" className="model-form">
            <div className="model-group">
              <div className="field">
                <label htmlFor={formId+"-company"}>公司</label>
                <select id={formId+"-company"} aria-label="模拟调价标的" value={activeSimSymbol}
                  onChange={e => { setSimSymbol(e.target.value); setSimPrice(""); }}>
                  {active.candidates.map(c => <option key={c.symbol} value={c.symbol}>{c.symbol}</option>)}
                </select>
              </div>
              <div className="field">
                <label htmlFor={formId+"-target"}>目标价（USD）</label>
                <input id={formId+"-target"} type="number" inputMode="decimal" required step="0.01" min="0.01"
                  aria-label="模拟目标价（USD）" placeholder="输入价格" value={simPrice} onChange={e => setSimPrice(e.target.value)} />
              </div>
            </div>
            {repriceMutation.error && <p className="err" role="alert">{describeError(repriceMutation.error)}</p>}
          </form>
        </Panel>
      )}

      {active.goal_results?.some(row => row.goal !== "valuation" || row.citations.length || active.task?.source_ids.length) ?
        <section aria-label="逐项研究结果" className="review-group">
          {active.goal_results.map(row => <details key={row.symbol + row.goal}
            open={row.goal !== "valuation" || row.citations.length > 0} className="review-entry">
            <summary>{row.symbol} · {{ valuation: "投资价值", facts: "事实核查", dividend_safety: "分红安全性" }[row.goal]}
              {row.gaps.length ? " · 仍有待核实项" : ""}</summary>
            {row.findings.map(value => <div key={value}>{value}</div>)}
            {row.counter_evidence.map(value => <div key={value}>反证 · {value}</div>)}
            {row.gaps.map(gap => <div key={gap} className="meta">待核实 · {verificationReason(EVIDENCE_LABELS[gap] ?? gap)}</div>)}
            {row.citations.map(ref => <div key={ref.source_id + ref.character_start}>
              {onOpenEvidence && sourceTitles?.has(ref.source_id)
                ? <DocumentLink id={ref.source_id} title={sourceTitles.get(ref.source_id)!} onOpen={() => onOpenEvidence(ref.source_id)} /> : "用户资料"}
              {" · "}{ref.period_end} · {EVIDENCE_LABELS[ref.metric] ?? ref.metric} {ref.value} · 字符 {ref.character_start}–{ref.character_end}
            </div>)}
          </details>)}
        </section> : null}
      {unknownProposals && <p className="note">待确认数量暂时无法获取。</p>}
      {pendingCount > 0 && <div className="proposal-count">
        <a href="#snapshot-proposals">有 {pendingCount} 项待确认，查看建议</a>
      </div>}

      {active.comparability_warnings.length > 0 ? (
        <div className="reading-warning">
          {active.comparability_warnings.filter((w) => !active.update_diff?.report_period_mismatch_notes.includes(w) && !active.comparison_issues?.includes(w)).map((w, idx) => (
            <div key={idx}>⚠ {w.replaceAll("bank_total_return_v1", "银行总回报模型").replaceAll("corp_fcf_total_return_v1", "企业自由现金流模型")}</div>
          ))}
        </div>
      ) : null}

      <div
        className="candidate-grid"
      >
        {active.candidates.map((cand) => {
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
              className="candidate"
            >
              <div className="candidate-head">
                <strong>
                  {cand.symbol} · {cand.company_name}
                </strong>
                <div className="candidate-labels">
                  {heldPos ? (
                    <span
                      className={heldPos.is_watchlist ? "watch-label" : "holding-label"}
                    >
                      {heldPos.is_watchlist ? "自选观察" : heldPos.weight_pct == null ? "已持仓（比例待补充）" : Number(heldPos.weight_pct) === 0 ? "零仓位" : `已持仓 ${heldPos.weight_pct}%`}
                    </span>
                  ) : null}
                  {valuation ? <span className="valuation-label" data-tier={cand.recommendation_tier}>{tier.label}</span> : null}
                </div>
              </div>
              {heldPos?.holding_thesis ? (
                <div className="holding-note">
                  持仓备注 · {heldPos.holding_thesis}
                  {hasHolding && !isHistoricalPinned && !active.is_simulated ?
                    <HoldingCondition topicId={topicId} symbol={cand.symbol} note={heldPos.holding_thesis}
                      conditionState={history.holding_conditions?.find(c => c.claim_id === "holding_rule_" + cand.symbol)} /> : null}
                </div>
              ) : null}
              {heldPos && hasHolding && (priceChange || factChanges.length > 0) ? (
                <div role="status" data-testid={`holding-review-${cand.symbol}`} className="candidate-review">
                  持仓复核：{priceChange ? `参考价 $${priceChange.old_price_usd} → $${priceChange.new_price_usd}；请复核价格与估值是否仍支持持有。` : ""}
                  {factChanges.length > 0 ? ` 经营数据变化：${factChanges.map((change) => `${change.metric_name} ${metric(change.old_value)} → ${metric(change.new_value)} ${change.unit}`).join("；")}；请复核相关前提。` : priceChange ? " 本次未列出该标的经营数据变化。" : ""}
                  {heldPos.holding_thesis && " 已确认条件另行复核。"}
                  {heldPos.weight_pct == null ? " 持仓比例未知，未量化其组合暴露。" : ""}
                </div>
              ) : null}
              <div className="filing-reference">
                <span>{cand.fact_bundle.period_label} · {cand.fact_bundle.form_type}</span>
                {filingIndexUrl(cand.cik, cand.fact_bundle.accession) ? (
                  <a className="document-link" aria-label="SEC 披露目录" href={filingIndexUrl(cand.cik, cand.fact_bundle.accession)!} target="_blank" rel="noopener noreferrer"><SourceMark host="www.sec.gov" />SEC 披露目录</a>
                ) : null}
                {cand.reused_from_snapshot_id ? (
                  <span className="candidate-link">
                    沿用此前披露
                  </span>
                ) : null}
              </div>
              {cand.fact_bundle.historical_reconstruction && <div className="reading-warning">历史回放按截止日筛选，无法确认当时是否已取得资料。</div>}
              {valuation ? <div className="candidate-value">
                {!isHistoricalPinned && history.source_checks?.some(row => row.kind === "price" && row.symbol === cand.symbol && row.status !== "ok") && cand.reference_price?.price_usd
                  ? "上次有效价格（本次不可用）" : "参考价："}
                {cand.reference_price?.price_usd
                  ? `$${cand.reference_price.price_usd} (${cand.reference_price.price_date ?? active.as_of.slice(0, 10)})`
                  : "缺失"}
                {cand.reference_price?.is_simulated ? " [模拟]" : ""}
              </div> : null}
              {cand.verification_reasons?.length ? <details open>
                <summary>为什么待核实</summary>
                {cand.valuation_basis ? <div>估值依据 · {cand.valuation_basis}</div> : null}
                {cand.verification_reasons.map(reason => <div key={reason}>{verificationReason(reason)}</div>)}
                {cand.verification_next_steps?.map(step => <div key={step}>{step}</div>)}
                {Object.values(cand.assumption_provenance ?? {}).some(v => v.startsWith("illustrative")) ?
                  <div>含示例假设，只用来比较情景。</div> : null}
              </details> : null}
              {cand.fact_bundle.valuation_model === "unknown" ? <div>尚无法确定行业及适用的估值方法。</div> :
                cand.fact_bundle.valuation_model === "corp_fcf_total_return_v1" ? (
                <CompanyFigures rows={[
                  ["FCF/股", metric(cand.fact_bundle.fcf_per_share_ttm_usd, "$")],
                  ["EPS", metric(cand.fact_bundle.eps_ttm_usd, "$")],
                  ["营收同比", metric(cand.fact_bundle.revenue_yoy_pct, "", "%")],
                  ["营业利润率", metric(cand.fact_bundle.operating_margin_pct, "", "%")],
                  ["ROIC", metric(cand.fact_bundle.roic_pct, "", "%")],
                ]} />
              ) : (
                <CompanyFigures rows={[
                  ["TBVPS", metric(cand.fact_bundle.tbvps_reported_usd ?? cand.fact_bundle.tbvps_xbrl_std_usd, "$")],
                  ["ROTCE", metric(cand.fact_bundle.rotce_pct, "", "%")],
                  ["CET1", metric(cand.fact_bundle.cet1_pct, "", "%")],
                ]} />
              )}
              {onOpenEvidence && (cand.fact_bundle.source_ids ?? []).map(id => sourceTitles?.has(id) ?
                <DocumentLink key={id} id={id} title={sourceTitles.get(id)!} onOpen={() => onOpenEvidence(id)} /> : null)}
              <details className="candidate-detail">
                <summary>披露与获取记录</summary>
                {cand.fact_bundle.accession && <div>披露编号 {cand.fact_bundle.accession}</div>}
                <div>获取于 {cand.fact_bundle.obtained_at}</div>
                {cand.fact_bundle.source_cached_at && <div>部分资料缓存于 {cand.fact_bundle.source_cached_at}</div>}
                {cand.reused_from_snapshot_id && <div>沿用版本 {cand.reused_from_snapshot_id}</div>}
              </details>
              <DeclarationEvidence bundle={cand.fact_bundle} />
              {Object.entries(cand.fact_bundle.metric_provenance ?? {}).some(([key]) => EVIDENCE_LABELS[key] && cand.fact_bundle[key as keyof typeof cand.fact_bundle] != null) ? (
                <details className="candidate-detail">
                  <summary>查看依据</summary>
                  {Object.entries(cand.fact_bundle.metric_provenance ?? {}).filter(([key]) => EVIDENCE_LABELS[key] && cand.fact_bundle[key as keyof typeof cand.fact_bundle] != null).map(([key, evidence]) => {
                    const sourceUrl = filingSourceUrl(cand.cik, evidence.accession, evidence.url);
                    const accessions = (evidence.accessions ?? "").split(",").map((value) => value.trim()).filter(Boolean);
                    return <div key={key} className="candidate-detail">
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
                          {url ? <a className="document-link" aria-label={`SEC 申报目录 ${accession}`} href={url} target="_blank" rel="noopener noreferrer"><SourceMark host="www.sec.gov" />SEC 申报目录 {accession}</a> : <span>申报编号未核实：{accession}</span>}
                        </div>;
                      })}
                      {sourceUrl ? <a href={sourceUrl} target="_blank" rel="noopener noreferrer">打开 SEC 原始披露</a> : !accessions.length && !evidence.events_json ? <span>原文链接未核实；请使用上方 SEC 披露目录。</span> : null}
                    </div>;
                  })}
                </details>
              ) : null}
              {!valuation ? (cand.missing_inputs.length ? <p>仍需核实 · {cand.missing_inputs.join("、")}</p> : null) : bSc ? (
                <div className="candidate-value">
                  {active.horizon_months}m 基准总回报：<strong>{bSc.total_return_pct}%</strong>（目标价 $
                  {bSc.ending_price_usd} + 分红 ${bSc.period_cash_dividends_per_share_usd}
                  {dSc ? `，下行情景 ${dSc.total_return_pct}%` : ""}）
                </div>
              ) : (
                <div className="reading-error">
                  待补齐输入：{cand.missing_inputs.join("、") || "参考价/情景参数"}
                </div>
              )}
              {valuation && !isHistoricalPinned && !active.task?.stop_reason && (!cand.reference_price?.price_usd || cand.missing_inputs.includes("reference_price_usd")) ? (
                <>
                  <button type="button" className="link" disabled={checkNow.isPending}
                    onClick={() => { setManualSymbol(cand.symbol); setManualPrice(""); checkNow.reset(); }}>补充参考价</button>
                  {manualSymbol === cand.symbol && <TaskPanel title={cand.symbol + " · 参考价"} action="试算"
                    busy={checkNow.isPending} disabled={!Number.isFinite(Number(manualPrice)) || Number(manualPrice) <= 0}
                    onClose={() => setManualSymbol("")} onSubmit={() => {
                      checkNow.mutate({ manual_prices: { [cand.symbol]: Number(manualPrice).toFixed(2) } }, {
                        onSuccess: (result) => {
                          setManualSymbol("");
                          onSelectSnapshot(result.snapshot.snapshot_id);
                          showToast("已用手填价格试算，真实判断保持不变");
                        },
                      });
                    }}>
                    <div className="task-group">
                      <label>参考价（USD）<input type="number" step="0.01" min="0.01"
                        aria-label={`${cand.symbol} 手动参考价`} value={manualPrice} onChange={e => setManualPrice(e.target.value)} /></label>
                    </div>
                    <p className="meta">手填价格仅用于模拟，真实判断保持不变。</p>
                    {checkNow.error && <div role="alert">{describeError(checkNow.error)}</div>}
                  </TaskPanel>}
                </>
              ) : null}
              {cand.decisive_reasons.length > 0 ? (
                <div className="candidate-reason">判断依据：{cand.decisive_reasons.join("；")}</div>
              ) : <div className="candidate-reason">未提供判断依据。</div>}
            </article>
          );
        })}
      </div>

      <ContinuousTaskTools key={active.snapshot_id} snapshot={active} history={history}
        current={current} sourceList={sourceList} onClose={() => setEditor(null)}
        editor={editor === "append" ? canAppend ? editor : null : canVerify ? editor : null} sourceTitles={sourceTitles} onOpenEvidence={onOpenEvidence}
        onReturn={() => onSelectSnapshot(null)} />

      {triggers.length > 0 ? (
        <div className="review-group">
          <div className="section-title">{triggers.some(f => f.kind === "price_threshold") ? "情景次序变化条件" : "补充依据后复核"}</div>
          <ul className="reading-points">
            {triggers.map((f) => (
              <li key={f.condition_id}>
                <strong>{f.target_symbol}</strong>: {f.description} → {f.effect_summary}
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {proposals.length > 0 ? (
        <div id="snapshot-proposals" tabIndex={-1} className="review-group">
          <div className="section-title">判断修改建议</div>
          {proposals.map((prop) => (
            <div
              key={prop.proposal_id}
              data-testid={`proposal-${prop.proposal_id}`}
              className="proposal"
            >
              <div className="proposal-label">
                <strong>{prop.symbol}</strong> · 状态：<code>{PROPOSAL_STATUS_LABELS[prop.status] ?? prop.status}</code>
              </div>
              <div className="proposal-original">原判断：{prop.old_statement}</div>
              <div className="proposal-revision">建议更新：{prop.proposed_statement}</div>
              <div className="reading-note">依据：{prop.rationale}</div>
              {prop.prior_decision_snapshot_id && prop.prior_decision ? <div>
                这项依据已更正，原决定保留。{" "}
                <button type="button" className="btn" onClick={() => onSelectSnapshot(prop.prior_decision_snapshot_id!)}>
                  查看原决定 · {PROPOSAL_STATUS_LABELS[prop.prior_decision]}</button>
              </div> : null}
              {prop.evidence_refs.length > 0 ? evidenceLinks(prop.evidence_refs) : <div className="reading-note">未提供证据引用。</div>}
              {decideProposal.error ? <div role="alert">{describeError(decideProposal.error)}</div> : null}
              {prop.status === "superseded" || (isHistoricalPinned && prop.status === "pending") ?
                <button className="btn" onClick={() => onSelectSnapshot(null)}>查看当前判断及有效待办</button> : null}
              {!isHistoricalPinned && prop.status === "pending" && !active.is_simulated ? (
                <div className="action-line">
                  <button
                    type="button"
                    className="btn primary"
                    disabled={decideProposal.isPending}
                    onClick={() =>
                      decideProposal.mutate(
                        { snapshotId: prop.snapshot_id ?? active.snapshot_id, proposalId: prop.proposal_id, decision: "accept" },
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
                        { snapshotId: prop.snapshot_id ?? active.snapshot_id, proposalId: prop.proposal_id, decision: "keep_dissent" },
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
                        { snapshotId: prop.snapshot_id ?? active.snapshot_id, proposalId: prop.proposal_id, decision: "reject" },
                        { onSuccess: () => showToast("已拒绝该条修改建议") },
                      )
                    }
                  >
                    拒绝
                  </button>
                  <button type="button" className="btn" disabled={decideProposal.isPending}
                    onClick={() => decideProposal.mutate(
                      { snapshotId: prop.snapshot_id ?? active.snapshot_id, proposalId: prop.proposal_id, decision: "defer" },
                      { onSuccess: () => showToast("已暂缓，仍可在待我决定中处理。") })}>
                    暂缓决定
                  </button>
                </div>
              ) : null}
            </div>
          ))}
        </div>
      ) : null}
      <details key={"lineage-" + active.snapshot_id} className="lineage" data-testid="snapshot-lineage">
        <summary>版本与比较基准</summary>
        {!snapshotLabel(active).endsWith(` · ${active.snapshot_id}`) && <div className="meta">快照编号 <code>{active.snapshot_id}</code></div>}
        <div><strong>当前查看：</strong>{snapshotLabel(active)}</div>
        <div>
          <strong>比较基准：</strong>
          {parent ? <>{snapshotLabel(parent)} <button type="button" className="btn" onClick={() => onSelectSnapshot(parent.snapshot_id)}>查看比较基准</button></>
            : parentId ? <>版本 {parentId} 当前不可用</>
            : active.trigger_kind === "initial_t0" ? "初次研究，无比较基准" : "未提供比较基准"}
        </div>
        {skippedPrior && priorId && history.snapshots.some(s => s.snapshot_id === priorId) ? (
          <button type="button" className="btn" onClick={() => onSelectSnapshot(priorId)}>查看直接上一版</button>
        ) : null}
        <div>
          <strong>当前真实判断：</strong>
          {currentReal ? <>{snapshotLabel(currentReal)}{valuation && currentReal.candidates.length > 1
            ? history.latest_check_status === "check_failed" ? " · 核查未完成" : ` · 情景次序 ${snapshotRanking(currentReal)}` : ""}
            {currentReal.snapshot_id !== active.snapshot_id ? (
              <button type="button" className="btn" onClick={() => onSelectSnapshot(null)}>
                查看当前真实判断
              </button>
            ) : null}</>
            : "暂无可用的真实研究"}
        </div>
      </details>

    </section>
  );
}


function CompanyFigures({rows}: {rows: [string, string][]}) {
  return <dl className="company-figures">
    {rows.map(([name,value]) => <div key={name}><dt>{name}</dt>{" "}<dd>{value}</dd></div>)}
  </dl>;
}

function verificationReason(reason: string) {
  const labels: Record<string, string> = {
    independent_method_validation_missing: "估值方法尚未通过独立样本验证。",
    assumptions_and_downside_unverified: "关键假设和下行情景仍需验证。",
    comparison_incomplete: "部分公司的比较依据不完整。",
    counter_evidence_missing: "尚未取得可核实的反证。",
  };
  return labels[reason] ?? (reason.startsWith("missing_input:") ? "缺少 " + (EVIDENCE_LABELS[reason.slice(14)] ?? reason.slice(14)) : reason);
}

function SignalReview({signal}: { signal: SignalAssessment }) {
  if (signal.status !== "evaluated") {
    return <details className="meta">
      <summary>异动核查{signal.status === "disabled" ? "尚未启用" : "资料不足"}</summary>
      <div>需要获准的同期行情、市场与行业基准及经过独立验证的阈值。当前无法判断波动是否异常。</div>
    </details>;
  }
  const impact = signal.portfolio_impact;
  return <details open={signal.company_review?.status === "triggered" || impact?.route === "threshold_met"}>
    <summary>本次异动核查 · {signal.security_id}</summary>
    <div>相对自身历史波动 · {signal.b?.status === "triggered" ? "出现异常" : signal.b?.status === "not_triggered" ? "未触发" : "待核实"}</div>
    <div>相对市场和行业 · {signal.company_review?.status === "triggered" ? "出现偏离，需核查公司证据" :
      signal.company_review?.status === "not_triggered" ? "未触发" : "待核实"}</div>
    <div>组合影响 · {impact ? {unknown: "同期持仓或计算依据不足", summary: "仅列入摘要", threshold_met: "达到影响阈值", no_candidate: "未触发持仓核查"}[impact.route] : "未知"}
      {impact?.contribution != null ? " · " + (impact.contribution * 100).toFixed(2) + " 个百分点" : ""}</div>
    {signal.replay_id ? <div className="meta">核查记录 · {signal.replay_id}</div> : null}
  </details>;
}
