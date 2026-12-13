import { useState } from "react";
import { Link } from "react-router-dom";
import {
  useRadarMutations,
  useRadarSubscriptions,
  useTopicThesisLedger,
  type ThesisClaim,
} from "../../api/radar";
import { describeError } from "../research/errors";
import { showToast } from "../../ui/toast";

export function ThesisLedgerBar({
  topicId,
  symbol,
  cik,
  companyName,
  hasLockedDossier,
}: {
  topicId: string;
  symbol?: string | null;
  cik?: string | null;
  companyName?: string | null;
  hasLockedDossier: boolean;
}) {
  const [expanded, setExpanded] = useState(false);
  const [baseVersion, setBaseVersion] = useState<number | null>(null);
  const [draftEdits, setDraftEdits] = useState<ThesisClaim[] | null>(null);
  const ledger = useTopicThesisLedger(topicId);
  const subs = useRadarSubscriptions(Boolean(cik || symbol));
  const mutations = useRadarMutations();

  const confirmed = ledger.data?.latest_confirmed ?? null;
  const draft = ledger.data?.pending_draft ?? null;
  const activeClaims = draftEdits ?? draft?.claims ?? confirmed?.claims ?? [];

  const matchedSub = subs.data?.find(
    (s) => s.topic_id === topicId || (cik && s.cik === cik) || (symbol && s.symbol === symbol),
  );

  if (!hasLockedDossier && !confirmed && !draft) return null;

  const handleGenerateDraft = () => {
    mutations.generateLedgerDraft.mutate(topicId, {
      onSuccess: (d) => {
        setBaseVersion(confirmed?.version ?? 0);
        setDraftEdits(d.claims);
        setExpanded(true);
        showToast(`已从报告提炼 ${d.claims.length} 条核心假设草案`);
      },
      onError: (err) => showToast(describeError(err), { tone: "error" }),
    });
  };

  const handleConfirm = () => {
    if (activeClaims.length === 0) return;
    mutations.confirmLedger.mutate(
      { topicId, claims: activeClaims, expected_version: baseVersion ?? draft?.parent_version ?? confirmed?.version ?? 0, decision_summary: "用户确认核心假设台账" },
      {
        onSuccess: (saved) => {
          setDraftEdits(null);
          setBaseVersion(null);
          showToast(`已确认第 ${saved.version} 版研究假设`);
        },
        onError: (err) => showToast(describeError(err), { tone: "error" }),
      },
    );
  };

  const handleToggleWatch = () => {
    if (matchedSub) {
      mutations.patchSubscription.mutate(
        { id: matchedSub.subscription_id, patch: { enabled: !matchedSub.enabled } },
        {
          onSuccess: (u) => showToast(u.enabled ? "已恢复 SEC 变化雷达监控" : "已暂停 SEC 变化雷达监控"),
          onError: (err) => showToast(describeError(err), { tone: "error" }),
        },
      );
      return;
    }
    if (!cik && !symbol) return;
    mutations.createSubscription.mutate(
      {
        topic_id: topicId,
        ...(cik != null && { cik }),
        ...(symbol != null && { symbol }),
        ...(companyName != null && { company_name: companyName }),
      },
      {
        onSuccess: () => showToast(`已为 ${symbol ?? cik} 开启 SEC 变化雷达监控`),
        onError: (err) => showToast(describeError(err), { tone: "error" }),
      },
    );
  };

  return (
    <section className="ledger-bar" aria-label="假设台账与持续跟踪">
      <div className="ledger-bar-row">
        <div className="ledger-bar-title">
          <strong>研究假设</strong>
          {draft || draftEdits ? <span className="ledger-ver-pill draft">{draftEdits ? "修改未保存" : "待确认"}</span>
            : confirmed && <span className="ledger-muted">{confirmed.claims.length} 条</span>}
        </div>
        <div className="ledger-bar-actions">
          {!confirmed && !draft ? (
            <button
              type="button"
              className="link"
              disabled={mutations.generateLedgerDraft.isPending}
              onClick={handleGenerateDraft}
            >
              {mutations.generateLedgerDraft.isPending ? "提炼中…" : "提炼假设"}
            </button>
          ) : (
            <button type="button" className="link" aria-expanded={expanded} onClick={() => setExpanded((v) => !v)}>
              {expanded ? "收起" : "查看假设"}
            </button>
          )}
        </div>
      </div>
      <div className="ledger-bar-row">
        <strong>披露更新</strong>
        <div className="ledger-bar-actions">
          {cik || symbol ? (
            <button
              type="button"
              className="link"
              disabled={mutations.createSubscription.isPending || mutations.patchSubscription.isPending}
              onClick={handleToggleWatch}
            >
              {matchedSub?.enabled ? "暂停跟踪" : "跟踪 SEC 披露"}
            </button>
          ) : null}
          {matchedSub && <Link className="inbox-link-btn" to="/inbox">查看更新</Link>}
        </div>
      </div>

      {expanded && activeClaims.length > 0 ? (
        <div className="ledger-drawer">
          {activeClaims.map((claim, idx) => (
            <div key={claim.claim_id} className="ledger-claim-card">
              <div className="ledger-claim-meta">
                <span className="inbox-pillar-chip">{claim.symbol ? `${claim.symbol} · ` : ""}{{growth:"增长",margin:"利润率",cash_quality:"现金流质量",capital_allocation:"资本配置",valuation:"估值",risk:"风险"}[claim.pillar]}</span>
                <span className="ledger-claim-status">{{bull:"看好",bear:"看淡",neutral:"中性",cautious:"谨慎"}[claim.stance]}
                  {claim.status !== "active" && " · " + {strengthened:"增强",weakened:"减弱",invalidated:"已失效",superseded:"已替换"}[claim.status]}</span>
              </div>
              <textarea
                className="ledger-textarea"
                aria-label={`假设 ${idx + 1}`}
                rows={2}
                value={claim.statement}
                onChange={(e) => {
                  const next = activeClaims.map((c, i) => (i === idx ? { ...c, statement: e.target.value } : c));
                  setBaseVersion(prev => prev ?? draft?.parent_version ?? confirmed?.version ?? 0);
                  setDraftEdits(next);
                }}
              />
              <div className="ledger-invalidation">
                <strong>证伪条件：</strong>
                <span>{claim.invalidation_condition}</span>
              </div>
            </div>
          ))}
          {baseVersion !== null && baseVersion !== (confirmed?.version ?? 0) ?
            <div role="alert">判断已更新。请保留需要的文字后重新核对。
              <button type="button" className="btn" onClick={() => { setDraftEdits(null); setBaseVersion(null); }}>放弃本次编辑并读取最新判断</button>
            </div> : null}
          <div className="ledger-drawer-foot">
            <button
              type="button"
              className="btn primary"
              disabled={mutations.confirmLedger.isPending || (baseVersion !== null && baseVersion !== (confirmed?.version ?? 0))}
              onClick={handleConfirm}
            >
              {mutations.confirmLedger.isPending
                ? "保存中…"
                : confirmed
                  ? "确认修改"
                  : "确认假设"}
            </button>
          </div>
        </div>
      ) : null}
    </section>
  );
}
