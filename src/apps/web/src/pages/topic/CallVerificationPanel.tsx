import { useMemo, useState } from "react";
import { Segmented } from "../../ui/controls";
import {
  formatQuoteLocationBadge,
  type CallDefaultBasis,
  type CallVerificationReport,
  type CollisionFinding,
  type CollisionSeverity,
  type CommitmentStatus,
  type ExpectationComparisonItem,
  type GroundedQuoteRef,
  type LedgerMatchStatus,
  type QaEvasionFinding,
  type VerbalCommitmentRecord,
} from "../../api/callVerification";

export type CallAuditTab = "collisions" | "evasion" | "commitments";

export interface CallVerificationPanelProps {
  report: CallVerificationReport;
  markdown?: string | null;
  busy?: boolean;
  onInspectQuote: (quote: GroundedQuoteRef) => void;
  onToggleMuteCommitment: (commitmentId: string, muted: boolean) => Promise<void>;
  onOverrideAndRerun: (override: { symbol?: string; fiscal_year?: number; fiscal_quarter?: number }) => void;
  onMergeEntityAlias: (targetEntityKey: string, aliasLabel?: string) => Promise<void>;
  onCopyMarkdown: () => void;
  showCorrection: boolean;
  setShowCorrection: (open: boolean) => void;
}

const SEVERITY_META: Record<CollisionSeverity, { label: string; cls: string }> = {
  red: { label: "警示", cls: "peer-light peer-light-red" },
  yellow: { label: "留意", cls: "peer-light peer-light-yellow" },
  green: { label: "印证", cls: "peer-light peer-light-green" },
  info: { label: "线索", cls: "peer-light peer-light-na" },
  not_applicable: { label: "不适用", cls: "peer-light peer-light-na" },
};

const LEDGER_STATUS_LABEL: Record<LedgerMatchStatus, string> = {
  same_period_10q_matched: "本期 10-Q 已核验",
  awaiting_current_10q_using_8k_and_prior_10q: "待本期 10-Q 归档（8-K + 上期 10-Q，已启用自动跟踪）",
  fpi_20f_6k_limited: "FPI 20-F/6-K 有限核验",
  financial_sic_gated: "金融股口径豁免",
  non_sec_entity: "非 SEC 实体（内部一致性 / 跨季承诺核验）",
};

const BASIS_LABEL: Record<CallDefaultBasis, string> = {
  non_gaap: "会议默认 Non-GAAP",
  gaap: "会议默认 GAAP",
  mixed: "会议混合口径",
  unspecified: "未声明默认口径",
};

const COLLISION_KIND_LABEL: Record<string, string> = {
  direct_contradiction: "与披露不符",
  ceo_cfo_divergence: "高管口径分歧",
  internal_walkback: "内部回撤",
  basis_divergence_nongaap_gap: "Non-GAAP/GAAP 调节差",
  period_scope_mismatch: "期间口径差异",
  currency_mismatch: "币种差异",
  filing_10q_omission: "10-Q 新增风险遗漏",
  awaiting_10q: "待 10-Q 核验",
  corroborated: "与披露一致",
  observation_only_insufficient_evidence: "观察线索（证据不足）",
  not_applicable: "不适用",
};

const EVASION_LEVEL_LABEL: Record<QaEvasionFinding["evasion_level"], string> = {
  fully_evasive: "明显回避",
  intermediate: "部分回应",
  direct: "直接回答",
};

const EVASION_SUBTYPE_LABEL: Record<QaEvasionFinding["behavior_subtype"], string> = {
  none: "无回避",
  omission: "略过要点",
  selective_part_omission: "选择性遗漏子问题",
  vagueness_obfuscation: "模糊措辞",
  topic_pivot: "转移话题",
  restatement: "复述原话",
};

const COMMITMENT_STATUS_META: Record<CommitmentStatus, { label: string; cls: string }> = {
  missed: { label: "未兑现", cls: "peer-light peer-light-red" },
  silent_drop_high_risk: { label: "重要承诺未再提及（高风险）", cls: "peer-light peer-light-red" },
  manual_nongaap_review: { label: "待人工核对 Non-GAAP", cls: "peer-light peer-light-yellow" },
  pending_10q: { label: "待 10-Q 验证", cls: "peer-light peer-light-yellow" },
  pending_next_call: { label: "待下季电话会跟踪", cls: "peer-light peer-light-na" },
  met: { label: "已兑现", cls: "peer-light peer-light-green" },
  likely_concluded_or_unasked: { label: "可能已完结/未再被问", cls: "peer-light peer-light-na" },
  muted: { label: "已忽略", cls: "peer-light peer-light-na" },
};

const EXPECTATION_TIER_META: Record<ExpectationComparisonItem["tier"], { label: string; badgeCls: string }> = {
  v25_historical_credibility: { label: "历史指引兑现情况 · SEC 公开披露", badgeCls: "v3a-tier-badge v3a-tier-sec" },
  analyst_cluster_hotspot: { label: "多位分析师关注 · 电话会问答", badgeCls: "v3a-tier-badge v3a-tier-qa" },
  sellside_third_party: { label: "卖方研报预期 · 第三方观点", badgeCls: "v3a-tier-badge v3a-tier-sellside" },
  v3b_byok_consensus: { label: "个人数据源的一致预期", badgeCls: "v3a-tier-badge v3a-tier-byok" },
};

function QuoteButton({
  quote,
  label,
  onInspect,
}: {
  quote: GroundedQuoteRef;
  label?: string;
  onInspect: (quote: GroundedQuoteRef) => void;
}) {
  const loc = formatQuoteLocationBadge(quote);
  return (
    <div className="v3a-quote-block">
      <button
        type="button"
        className="v3a-quote-btn"
        onClick={() => onInspect(quote)}
        title="点击在原文阅读器中定位该引文"
      >
        <span className="v3a-quote-head">
          <span className="v3a-quote-role">{label || "原文"}</span>
          {!quote.verified && <span className="quote-verify warn">待核验</span>}
          {loc ? <span className="v3a-loc-pill">{loc}</span> : null}
        </span>
        <span className="v3a-quote-text">“{quote.quotation}”</span>
      </button>
      {quote.quote_context_warning ? (
        <div className="quote-warn-note">语境提示：{quote.quote_context_warning}</div>
      ) : null}
    </div>
  );
}

// Localize generated headings only. Quotes, report fields and exports stay verbatim.
const metricNames: Record<string, string> = {
  gross_margin: "毛利率", operating_margin: "营业利润率", net_margin: "净利率",
  revenue: "营收", revenue_growth: "营收增速", free_cash_flow: "自由现金流",
  operating_income: "营业利润", net_income: "净利润", capex: "资本支出", eps: "每股收益",
};
export function callHeading(text: string) {
  return text.replace(/\b[a-z][a-z_]*\b/g, key => Object.hasOwn(metricNames, key) ? metricNames[key]! : key);
}

// There is no commitment ID on a finding. Never pair rows by position or ticker.
function linkedCommitment(finding: CollisionFinding, records: VerbalCommitmentRecord[]) {
  if (finding.track !== "track_6_commitments" || !finding.period_badge) return;
  const matches = records.filter(c => c.status === "missed" && c.target_period_key === finding.period_badge &&
    finding.title.split(/[^a-zA-Z0-9_]+/).includes(c.metric_canonical) && c.quote?.verified &&
    finding.quotes.some(q => q.verified && q.source_id === c.quote!.source_id && q.raw_char_start === c.quote!.raw_char_start &&
      q.raw_char_end === c.quote!.raw_char_end && q.quotation === c.quote!.quotation));
  return matches.length === 1 ? matches[0] : undefined;
}

// Keep the reported figures verbatim. Only use a numeric pair with explicit, matching units.
function percentageTarget(item: VerbalCommitmentRecord) {
  if (item.unit !== "%" || !item.actual_value?.match(/^[+-]?\d+(?:\.\d+)?%$/) ||
      (item.scale && item.scale !== "percent") || item.effective_basis === "unknown") return;
  const value = item.operator === "le" ? item.value_high ?? item.value_low : item.value_low;
  if (!value || !/^[+-]?\d+(?:\.\d+)?$/.test(value)) return;
  const number = value.replace(/\.0+$/, "") + "%";
  if (item.operator === "ge") return "≥ " + number;
  if (item.operator === "le") return "≤ " + number;
  if (item.operator === "approx") return "约 " + number;
}

function CommitmentResult({ item }: { item: VerbalCommitmentRecord }) {
  const state = COMMITMENT_STATUS_META[item.status] ?? COMMITMENT_STATUS_META.pending_10q;
  const basis = { gaap: "GAAP", non_gaap: "Non-GAAP", operating_kpi: "经营指标", unknown: "口径待核实" }[item.effective_basis];
  const target = percentageTarget(item);
  const note = item.delta_note?.replace(/(低于承诺下限|高于承诺上限)\s*(\d+)\s*bps\b/gi,
    (_, label, bps) => label + " " + Number(bps) / 100 + " 个百分点");
  return <>
    <header className="pledge-heading">
      <h3>{callHeading(item.kpi_key || item.metric_canonical)}</h3>
      <span className={state.cls}>{state.label}</span>
    </header>
    <div className="v3a-meta-pill">{[item.target_period_key, basis].filter(Boolean).join(" · ")}</div>
    {target ? (
      <dl className="pledge-values">
        <div><dt>承诺</dt><dd>{target}</dd></div>
        <div><dt>实际</dt><dd>{item.actual_value}</dd></div>
      </dl>
    ) : <>
      <p className="v3a-body-text">{item.commitment_text}</p>
      {item.actual_value && <p className="v3a-body-text">实际值 {item.actual_value}</p>}
    </>}
    {note && !note.startsWith("actual=") && <p className="pledge-delta">{note}</p>}
    {item.range_drift_note && <p className="v3a-restatement-note">区间变化 {item.range_drift_note}</p>}
  </>;
}

function CollisionCard({
  finding, commitment, onInspectQuote,
}: {
  finding: CollisionFinding;
  commitment: VerbalCommitmentRecord | undefined;
  onInspectQuote: (quote: GroundedQuoteRef) => void;
}) {
  const sev = SEVERITY_META[finding.severity] ?? SEVERITY_META.info;
  const pair = commitment && percentageTarget(commitment) && finding.severity === "red" ? commitment : null;
  const evidence = <div className="v3a-split-grid">
    <div className="v3a-col-mgmt">
      <div className="v3a-col-label">管理层表述</div>
      <p className="v3a-body-text">{finding.management_statement}</p>
    </div>
    <div className="v3a-col-ledger">
      <div className="v3a-col-label">核对依据</div>
      <p className="v3a-body-text">{finding.ledger_evidence}</p>
    </div>
  </div>;
  return (
    <article className={`v3a-collision-card v3a-sev-${finding.severity}`}>
      {pair ? <CommitmentResult item={pair} /> : <>
        <header className="v3a-card-head">
          <h4 className="v3a-card-title">{callHeading(finding.title)}</h4>
          <span className={sev.cls}>{COLLISION_KIND_LABEL[finding.collision_kind] ?? sev.label}</span>
        </header>
        {(finding.basis_badge || finding.period_badge) && <div className="v3a-meta-pill">
          {[finding.basis_badge, finding.period_badge && !finding.title.includes(finding.period_badge) && finding.period_badge].filter(Boolean).join(" · ")}
        </div>}
        {evidence}
      </>}
      {finding.restated_later && <div className="v3a-restatement-note">
        {finding.restatement_note?.includes("首次归档口径") ? "后续披露有调整，此处采用首次披露值。" : finding.restatement_note || "披露数据后来有过重述。"}
      </div>}
      {finding.skeptic_note && <p className="v3a-compact-skeptic">{finding.skeptic_note}</p>}
      {finding.quotes.map((q, idx) => (
        <QuoteButton key={`${finding.finding_id}-q-${idx}`} quote={q} onInspect={onInspectQuote} />
      ))}
      {(pair || finding.formula_note || finding.restatement_note) && <details className="call-record">
        <summary>核对详情</summary>
        {pair && evidence}
        {finding.restatement_note?.includes("首次归档口径") && <p>{finding.restatement_note}</p>}
        {finding.formula_note && <div className="v3a-formula-note">{finding.formula_note}</div>}
      </details>}
    </article>
  );
}

function EvasionCard({
  item,
  onInspectQuote,
}: {
  item: QaEvasionFinding;
  onInspectQuote: (quote: GroundedQuoteRef) => void;
}) {
  const sev = SEVERITY_META[item.display_severity] ?? SEVERITY_META.info;
  return (
    <article className={`v3a-evasion-card v3a-sev-${item.display_severity}`}>
      <header className="v3a-card-head">
        <span className={sev.cls}>{EVASION_LEVEL_LABEL[item.evasion_level]}</span>
        <span className="v3a-kind-pill">Q{item.exchange_index}</span>
        <span className="v3a-meta-pill">
          {item.analyst_name}
          {item.analyst_firm ? ` (${item.analyst_firm})` : ""} → {item.executive_name}
        </span>
        {item.behavior_subtype !== "none" ? (
          <span className="v3a-meta-pill">{EVASION_SUBTYPE_LABEL[item.behavior_subtype]}</span>
        ) : null}
        {item.followup_count > 0 ? (
          <span className="v3a-meta-pill v3a-warn-pill">追问 {item.followup_count} 次</span>
        ) : null}
        {item.legitimate_confidentiality ? (
          <span className="v3a-meta-pill">因保密未答</span>
        ) : null}
      </header>

      <p className="v3a-body-text">{item.rationale}</p>

      {item.sub_questions.length > 0 ? (
        <div className="v3a-subq-list">
          {item.sub_questions.map((sq, idx) => {
            const missed = item.unanswered_sub_questions.includes(sq);
            return (
              <span key={`${item.finding_id}-sq-${idx}`} className={missed ? "v3a-subq-chip is-missed" : "v3a-subq-chip"}>
                {missed ? "未答：" : "已及："}
                {sq}
              </span>
            );
          })}
        </div>
      ) : null}

      <div className="v3a-split-grid">
        <QuoteButton quote={item.question_quote} label="分析师提问" onInspect={onInspectQuote} />
        <QuoteButton quote={item.answer_quote} label="高管回答" onInspect={onInspectQuote} />
      </div>
    </article>
  );
}

function CommitmentRow({
  item,
  mutingId,
  onInspectQuote,
  onToggleMute,
}: {
  item: VerbalCommitmentRecord;
  mutingId: string | null;
  onInspectQuote: (quote: GroundedQuoteRef) => void;
  onToggleMute: (commitmentId: string, muted: boolean) => Promise<void>;
}) {
  const isBusy = mutingId === item.commitment_id;
  return (
    <article className={`v3a-commitment-card${item.muted ? " is-muted" : ""}`}>
      <CommitmentResult item={item} />
      {item.quote && <QuoteButton quote={item.quote} onInspect={onInspectQuote} />}
      <details className="call-record">
        <summary>承诺详情</summary>
          {item.source_fiscal_period && <p>提出于 {item.source_fiscal_period}</p>}
          {item.verified_against_accession && <p>申报编号 {item.verified_against_accession}</p>}
          {percentageTarget(item) && <p>{item.commitment_text}</p>}
          {item.delta_note && <p>{item.delta_note}</p>}
        <button type="button" className="link" disabled={isBusy} onClick={() => onToggleMute(item.commitment_id, !item.muted)}>
          {isBusy ? "更新中…" : item.muted ? "恢复跟踪" : "忽略"}
        </button>
      </details>
    </article>
  );
}

export function CallVerificationPanel({
  report,
  markdown,
  busy = false,
  onInspectQuote,
  onToggleMuteCommitment,
  onOverrideAndRerun,
  onMergeEntityAlias,
  onCopyMarkdown,
  showCorrection,
  setShowCorrection,
}: CallVerificationPanelProps) {
  const [activeTab, setActiveTab] = useState<CallAuditTab>("collisions");
  const [showCollapsedEvasions, setShowCollapsedEvasions] = useState(false);
  const [overrideSymbol, setOverrideSymbol] = useState(report.symbol ?? "");
  const [overrideFy, setOverrideFy] = useState("");
  const [overrideFq, setOverrideFq] = useState("");
  const [mergeTargetKey, setMergeTargetKey] = useState("");
  const [merging, setMerging] = useState(false);
  const [mutingId, setMutingId] = useState<string | null>(null);

  const visibleEvasions = useMemo(
    () => report.qa_evasions.filter((ev) => !ev.collapsed_by_default),
    [report.qa_evasions],
  );
  const collapsedEvasions = useMemo(
    () => report.qa_evasions.filter((ev) => ev.collapsed_by_default),
    [report.qa_evasions],
  );

  const distSegments = useMemo(() => {
    const direct = report.evasion_distribution.direct ?? 0;
    const intermediate = report.evasion_distribution.intermediate ?? 0;
    const evasive = report.evasion_distribution.fully_evasive ?? 0;
    const total = Math.max(1, direct + intermediate + evasive);
    const wDirect = (direct / total) * 100;
    const wInter = (intermediate / total) * 100;
    const wEv = Math.max(0, 100 - wDirect - wInter);
    return {
      direct,
      intermediate,
      evasive,
      total: direct + intermediate + evasive,
      wDirect,
      wInter,
      wEv,
    };
  }, [report.evasion_distribution]);

  const groupedCommitments = useMemo(() => {
    const flagged: VerbalCommitmentRecord[] = [];
    const pending: VerbalCommitmentRecord[] = [];
    const closed: VerbalCommitmentRecord[] = [];
    for (const c of report.commitments) {
      if (c.muted || c.status === "met" || c.status === "likely_concluded_or_unasked") {
        closed.push(c);
      } else if (c.status === "missed" || c.status === "silent_drop_high_risk" || c.status === "manual_nongaap_review") {
        flagged.push(c);
      } else {
        pending.push(c);
      }
    }
    return { flagged, pending, closed };
  }, [report.commitments]);

  const handleMute = async (commitmentId: string, muted: boolean) => {
    setMutingId(commitmentId);
    try {
      await onToggleMuteCommitment(commitmentId, muted);
    } finally {
      setMutingId(null);
    }
  };

  const handleApplyOverride = () => {
    const fyNum = overrideFy.trim() ? Number(overrideFy.trim()) : undefined;
    const fqNum = overrideFq.trim() ? Number(overrideFq.trim()) : undefined;
    onOverrideAndRerun({
      ...(overrideSymbol.trim() ? { symbol: overrideSymbol.trim().toUpperCase() } : {}),
      ...(fyNum && Number.isInteger(fyNum) ? { fiscal_year: fyNum } : {}),
      ...(fqNum && fqNum >= 1 && fqNum <= 4 ? { fiscal_quarter: fqNum } : {}),
    });
    setShowCorrection(false);
  };

  const handleApplyMerge = async () => {
    const target = mergeTargetKey.trim();
    if (!target || target === report.entity_key) return;
    setMerging(true);
    try {
      await onMergeEntityAlias(target, report.company_name ?? report.symbol ?? undefined);
      setMergeTargetKey("");
      setShowCorrection(false);
    } finally {
      setMerging(false);
    }
  };

  return (
    <div className="v3a-panel" data-testid="call-verification-panel">
      {showCorrection ? (
        <div className="v3a-correction-box" ref={node => {
          if (node && !node.contains(document.activeElement)) node.scrollIntoView?.({ block: "nearest" });
        }}>
          <button type="button" className="link" onClick={() => setShowCorrection(false)}>取消更正</button>
          <div className="v3a-correction-row v3a-period">
            <label className="v3a-field">
              <span>股票代码</span>
              <input
                type="text"
                className="inbox-input v3a-input-sm"
                value={overrideSymbol}
                onChange={(e) => setOverrideSymbol(e.target.value)}
                placeholder="如 NVDA"
              />
            </label>
            <label className="v3a-field">
              <span>财年</span>
              <input
                type="number"
                className="inbox-input v3a-input-xs"
                value={overrideFy}
                onChange={(e) => setOverrideFy(e.target.value)}
                placeholder="2026"
              />
            </label>
            <label className="v3a-field">
              <span>季度（1–4）</span>
              <input
                type="number"
                min={1}
                max={4}
                className="inbox-input v3a-input-xs"
                value={overrideFq}
                onChange={(e) => setOverrideFq(e.target.value)}
                placeholder="3"
              />
            </label>
            <button type="button" className="btn primary peer-coord-btn" disabled={busy} onClick={handleApplyOverride}>
              应用并重新核验
            </button>
          </div>
          {report.entity_key.startsWith("nonsec:") || report.ledger_status === "non_sec_entity" ? (
            <div className="v3a-correction-row">
              <label className="v3a-field v3a-field-grow">
                <span>合并非 SEC 实体别名（当前 {report.entity_key} → 目标实体键）</span>
                <input
                  type="text"
                  className="inbox-input"
                  value={mergeTargetKey}
                  onChange={(e) => setMergeTargetKey(e.target.value)}
                  placeholder="例如 nonsec:HKEX:0700 或 10位CIK"
                />
              </label>
              <button
                type="button"
                className="btn peer-coord-btn"
                disabled={merging || !mergeTargetKey.trim()}
                onClick={() => void handleApplyMerge()}
              >
                {merging ? "合并中…" : "合并历史记录"}
              </button>
            </div>
          ) : null}
        </div>
      ) : null}

      <Segmented<CallAuditTab> asTabs label="电话会核验视图" value={activeTab} onChange={setActiveTab}
        options={[
          {value:"collisions", label:"言行核对"},
          {value:"evasion", label:"问答"},
          {value:"commitments", label:"跨季承诺"},
        ]}
      />

      {report.ledger_status !== "same_period_10q_matched" && <div className="reading-warning">{LEDGER_STATUS_LABEL[report.ledger_status]}</div>}
      {activeTab === "collisions" ? (
        <div className="v3a-tab-body" role="tabpanel" aria-label="言行核对">
          {report.collision_findings.length === 0 ? (
            <p className="v3a-empty">未发现明显冲突或待核实的表述。</p>
          ) : (
            <div className="v3a-card-stack">
              {report.collision_findings.map((finding) => (
                <CollisionCard key={finding.finding_id} finding={finding} commitment={linkedCommitment(finding, report.commitments)} onInspectQuote={onInspectQuote} />
              ))}
            </div>
          )}
        </div>
      ) : null}

      {activeTab === "evasion" ? (
        <div className="v3a-tab-body" role="tabpanel" aria-label="问答">
          <h3 className="v3a-section-title">需留意的问答 · {report.evasion_red_yellow_count} / {report.evasion_total_exchanges} 轮</h3>
          <div className="v3a-dist-card">
            <div className="v3a-dist-head">
              <span className="peer-coord-muted">
                直接回答 {distSegments.direct} · 部分回应 {distSegments.intermediate} · 明显回避 {distSegments.evasive}
                {report.confidentiality_whitelisted_count > 0
                  ? ` · 合规保密豁免 ${report.confidentiality_whitelisted_count}`
                  : ""}
              </span>
            </div>
            <svg
              viewBox="0 0 100 8"
              preserveAspectRatio="none"
              className="v3a-dist-svg"
              role="img"
              aria-label={`直接回答 ${distSegments.direct}，部分回应 ${distSegments.intermediate}，明显回避 ${distSegments.evasive}`}
            >
              <rect x="0" y="0" width={distSegments.wDirect} height="8" className="v3a-dist-direct" />
              <rect x={distSegments.wDirect} y="0" width={distSegments.wInter} height="8" className="v3a-dist-inter" />
              <rect
                x={distSegments.wDirect + distSegments.wInter}
                y="0"
                width={distSegments.wEv}
                height="8"
                className="v3a-dist-evasive"
              />
            </svg>
          </div>

          {report.speaker_baseline_shifts.length > 0 ? (
            <div className="v3a-shift-box">
              <div className="v3a-section-label">高管回应的变化（对照至少两个季度）</div>
              {report.speaker_baseline_shifts.map((shift, idx) => (
                <div key={`${shift.executive_name}-${idx}`} className="v3a-shift-row">
                  <span className={(SEVERITY_META[shift.severity] ?? SEVERITY_META.info).cls}>
                    {(SEVERITY_META[shift.severity] ?? SEVERITY_META.info).label}
                  </span>
                  <strong>{shift.executive_name}</strong>
                  <span>{shift.summary}</span>
                </div>
              ))}
            </div>
          ) : null}

          {visibleEvasions.length === 0 ? (
            <p className="v3a-empty">未发现明显回避或遗漏的提问。</p>
          ) : (
            <div className="v3a-card-stack">
              {visibleEvasions.map((ev) => (
                <EvasionCard key={ev.finding_id} item={ev} onInspectQuote={onInspectQuote} />
              ))}
            </div>
          )}

          {collapsedEvasions.length > 0 ? (
            <div className="v3a-collapsed-wrap">
              <button
                type="button"
                className="btn plain peer-coord-btn"
                onClick={() => setShowCollapsedEvasions((v) => !v)}
              >
                {showCollapsedEvasions
                  ? `收起直接回答与合规保密轮次（${collapsedEvasions.length} 轮）`
                  : `展开直接回答与合规保密轮次（${collapsedEvasions.length} 轮）`}
              </button>
              {showCollapsedEvasions ? (
                <div className="v3a-card-stack">
                  {collapsedEvasions.map((ev) => (
                    <EvasionCard key={ev.finding_id} item={ev} onInspectQuote={onInspectQuote} />
                  ))}
                </div>
              ) : null}
            </div>
          ) : null}
        </div>
      ) : null}

      {activeTab === "commitments" ? (
        <div className="v3a-tab-body" role="tabpanel" aria-label="跨季承诺">
          <div className="v3a-card-stack">
            {[...groupedCommitments.flagged, ...groupedCommitments.pending, ...groupedCommitments.closed].map(item => (
              <CommitmentRow key={item.commitment_id} item={item} mutingId={mutingId}
                onInspectQuote={onInspectQuote} onToggleMute={handleMute} />
            ))}
          </div>
          {report.commitments.length === 0 ? (
            <p className="v3a-empty">还没有可跟踪的承诺。</p>
          ) : null}

          {report.expectation_benchmarks.length > 0 ? (
            <section className="v3a-group">
              <h4 className="v3a-section-label">预期基准</h4>
              <div className="v3a-card-stack">
                {report.expectation_benchmarks.map((eb, idx) => {
                  const meta = EXPECTATION_TIER_META[eb.tier] ?? EXPECTATION_TIER_META.sellside_third_party;
                  return (
                    <article key={`${eb.tier}-${idx}`} className="v3a-expectation-card">
                      <header className="v3a-card-head">
                        <span className={meta.badgeCls}>{meta.label}</span>
                        {eb.sellside_firm ? <span className="v3a-meta-pill">{eb.sellside_firm}</span> : null}
                        {eb.sellside_timing === "pre_earnings_preview" ? (
                          <span className="v3a-meta-pill">绩前前瞻</span>
                        ) : eb.sellside_timing === "post_earnings_review" ? (
                          <span className="v3a-meta-pill">绩后点评</span>
                        ) : null}
                        {eb.tier !== "v25_historical_credibility" && <h4 className="v3a-card-title">{eb.title}</h4>}
                      </header>
                      <p className="v3a-body-text">{eb.summary}</p>
                      {eb.quote ? <QuoteButton quote={eb.quote} onInspect={onInspectQuote} /> : null}
                    </article>
                  );
                })}
              </div>
            </section>
          ) : null}

          {report.skeptic_calibration.length > 0 ? (
            <div className="skeptic-callout">
              <strong>反方意见：</strong>
              <ul className="v3a-bullet-list">
                {report.skeptic_calibration.map((note, idx) => (
                  <li key={`sk-${idx}`}>{note}</li>
                ))}
              </ul>
            </div>
          ) : null}

          {report.open_gaps.length > 0 ? (
            <div className="v3a-gaps-box">
              <strong>尚待核实</strong>
              <ul className="v3a-bullet-list">
                {report.open_gaps.map((gap, idx) => (
                  <li key={`gap-${idx}`}>{gap}</li>
                ))}
              </ul>
            </div>
          ) : null}
        </div>
      ) : null}

      <footer className="v3a-footer">
        <span>已核验引文 {report.verified_quote_count} / {report.total_quote_count}</span>
        {markdown && <button type="button" className="link" aria-label="复制 Markdown 审计简报" onClick={onCopyMarkdown}>复制简报</button>}
        <details className="call-record">
          <summary>会议与核验记录</summary>
          <dl className="usage-facts">
          <div><dt>核验摘要</dt><dd>{callHeading(report.headline)}</dd></div>
          <div><dt>会议口径</dt><dd>{BASIS_LABEL[report.call_default_basis]}</dd></div>
          {report.ledger_status === "same_period_10q_matched" && <div><dt>核对依据</dt><dd>{LEDGER_STATUS_LABEL[report.ledger_status]}</dd></div>}
          {report.fiscal_period_key && <div><dt>财季</dt><dd>{report.fiscal_period_key}</dd></div>}
          {report.call_date && <div><dt>会议日</dt><dd>{report.call_date}</dd></div>}
          <div><dt>规则版本</dt><dd>{report.evaluation_rules_version} ({report.rules_sha256.slice(0, 8)})</dd></div>
          {report.model_id ? <div><dt>模型</dt><dd>{report.model_id}</dd></div> : null}
          {report.total_tokens > 0 ? <div><dt>用量</dt><dd>{report.total_tokens.toLocaleString("zh-CN")} Token</dd></div> : null}
          </dl>
        </details>
        <span className="v3a-disclaimer">{report.text_only_evasion_disclaimer}</span>
      </footer>
    </div>
  );
}
