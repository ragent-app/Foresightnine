import { X } from "lucide-react";
import { MetricBar } from "../ui/MetricBar";
import { localInputToIso } from "./research/options";
import { formatDateTimeWithOffset } from "../lib/format";
import { useBlocker } from "react-router-dom";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { useState } from "react";
import {
  usePortfolio,
  usePortfolioExposure,
  useSavePortfolio,
  useScanSupplyChain,
  type PortfolioMode,
  type PortfolioPositionInput,
  type SupplyChainEvidenceQuoteView,
  type SupplyChainScanResponse,
} from "../api/portfolio";
import { ApiError } from "../api/http";
import { showToast } from "../ui/toast";
import { describeError } from "./research/errors";

interface DraftRow {
  key: string;
  symbol: string;
  security_id: string;
  issuer_id: string;
  company_name: string;
  weight_pct: string;
  is_watchlist: boolean;
  holding_thesis: string;
}

const ROLE_LABELS: Record<SupplyChainEvidenceQuoteView["role"], string> = {
  relationship: "客户 10-K 关系披露",
  previous_capex: "客户前期 CapEx 证据",
  current_capex: "客户当期 CapEx 证据",
  calendar: "客户财历锚点",
  diagnostic: "诊断规则证据",
};

const LIMITATION_LABELS: Record<string, string> = {
  purchase_share_unknown: "采购份额未知（未从客户总 CapEx 推导具体订单占比）",
  profit_impact_unknown: "利润影响未知（毛利率与转嫁能力需单独核实）",
  price_impact_unknown: "股价影响未知（估值与预期差需单独分析）",
};

function newDraftRow(partial: Partial<DraftRow> = {}): DraftRow {
  return {
    key: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
    symbol: "",
    security_id: "",
    issuer_id: "",
    company_name: "",
    weight_pct: "",
    is_watchlist: true,
    holding_thesis: "",
    ...partial,
  };
}

function LeaveEditor({ saving }: { saving: boolean }) {
  const blocker = useBlocker(({ currentLocation, nextLocation }) => currentLocation.pathname !== nextLocation.pathname);
  if (blocker.state !== "blocked") return null;
  return <ConfirmDialog title={saving ? "组合正在保存" : "放弃未保存的修改？"}
    description={saving ? "请等待保存完成，再离开我的资产。" : "离开后会丢失本次名单和仓位修改。"}
    onCancel={blocker.reset} actions={saving ? [] : [{key: "leave", label: "放弃修改", tone: "danger", onSelect: blocker.proceed}]} />;
}

export function PortfolioPage({ guardNavigation = false }: { guardNavigation?: boolean }) {
  const [mode, setMode] = useState<PortfolioMode>("real");
  const [asOfInput, setAsOfInput] = useState("");
  const [appliedAsOf, setAppliedAsOf] = useState<string | null>(null);
  const [autoWatch, setAutoWatch] = useState(true);
  const [drafts, setDrafts] = useState<DraftRow[]>([]);
  const [expandedFactors, setExpandedFactors] = useState<Record<string, boolean>>({});
  const [scanCustomer, setScanCustomer] = useState("");
  const [scanResult, setScanResult] = useState<SupplyChainScanResponse | null>(null);

  const portfolioQuery = usePortfolio(mode);
  const exposureQuery = usePortfolioExposure(mode, appliedAsOf);
  const saveMutation = useSavePortfolio();
  const scanMutation = useScanSupplyChain();

  const [editing, setEditing] = useState(false);
  const [editVersion, setEditVersion] = useState<number | null>(null);
  const [removed, setRemoved] = useState<{row: DraftRow; index: number}[]>([]);
  const beginEdit = () => {
    setRemoved([]);
    setEditing(true);
    setEditVersion(portfolioQuery.data?.version ?? null);
    const snap = portfolioQuery.data;
    if (!snap) {
      setDrafts([newDraftRow()]);
      return;
    }
    setDrafts(
      snap.positions.length > 0
        ? snap.positions.map((p, idx) =>
            newDraftRow({
              key: `${snap.version}-${p.security_id}-${idx}`,
              symbol: p.symbol,
              security_id: p.security_id,
              issuer_id: p.issuer_id ?? "",
              company_name: p.company_name ?? "",
              weight_pct: p.weight_pct ?? "",
              is_watchlist: p.is_watchlist,
              holding_thesis: p.holding_thesis ?? "",
            }),
          )
        : [newDraftRow()],
    );
  };

  const handleSave = (e: React.FormEvent) => {
    e.preventDefault();
    const cleaned = drafts
      .filter((r) => r.symbol.trim() || r.security_id.trim())
      .map((r): PortfolioPositionInput => {
        const w = r.is_watchlist ? "" : r.weight_pct.trim();
        return {
          symbol: r.symbol.trim().toUpperCase() || null,
          security_id: r.security_id.trim() || null,
          issuer_id: r.issuer_id.trim() || null,
          company_name: r.company_name.trim() || null,
          weight_pct: w === "" ? null : w,
          is_watchlist: r.is_watchlist,
          holding_thesis: r.holding_thesis.trim() || null,
        };
      });
    if (!editing || saveMutation.isPending) return;
    saveMutation.mutate(
      {
        mode,
        expected_version: editVersion,
        positions: cleaned,
        auto_watch: mode === "real" ? autoWatch : false,
      },
      {
        onSuccess: (saved) => {
          setEditing(false);
          showToast(`已保存${mode === "real" ? "实盘" : "模拟"}组合 v${saved.version}`);
        },
        onError: (err) => {
          if (err instanceof ApiError && err.status === 409) {
            showToast("组合版本已变化。已保留你的输入，请核对后重新编辑最新版本。", { tone: "error" });
            void portfolioQuery.refetch();
            return;
          }
          showToast(describeError(err), { tone: "error" });
        },
      },
    );
  };

  const handleScanCustomer = (e: React.FormEvent) => {
    e.preventDefault();
    const raw = scanCustomer.trim();
    if (!raw) {
      showToast("请输入客户公司代码或 CIK", { tone: "error" });
      return;
    }
    const isCik = /^\d+$/.test(raw);
    scanMutation.mutate(
      {
        customer_symbol: isCik ? null : raw.toUpperCase(),
        customer_cik: isCik ? raw : null,
      },
      {
        onSuccess: (res) => {
          setScanResult(res);
          showToast(
            res.relationships.length > 0
              ? `发现 ${res.relationships.length} 条具名供应链披露`
              : "未命中可直接归属的具名供应商条款",
          );
        },
        onError: (err) => showToast(describeError(err), { tone: "error" }),
      },
    );
  };

  const exp = exposureQuery.isError ? undefined : exposureQuery.data;
  const hasPortfolio = Boolean(portfolioQuery.data?.positions.length);
  const showRisk = Boolean(exp?.has_snapshot && (hasPortfolio || appliedAsOf));
  const unavailable = portfolioQuery.isPending || portfolioQuery.isError;

  return (
    <div className="inbox-page assets-page">
      <header className="inbox-header">
        <div>
          <h1>我的资产</h1>
          <p>
            管理关注公司和持仓，了解共同客户与供应链风险。
          </p>
        </div>
        <div style={{ display: "flex", gap: 8, alignItems: "center" }} role="group" aria-label="组合账户模式">
          <button
            type="button"
            className={mode === "real" ? "btn primary" : "btn"}
            aria-pressed={mode === "real"}
            disabled={editing}
            onClick={() => setMode("real")}
          >
            实盘组合
          </button>
          <button
            type="button"
            className={mode === "simulation" ? "btn primary" : "btn"}
            aria-pressed={mode === "simulation"}
            disabled={editing}
            onClick={() => setMode("simulation")}
          >
            模拟演练（已隔离）
          </button>
        </div>
      </header>

      {mode === "simulation" ? (
        <div
          className="callout"
          role="status"
          data-testid="simulation-mode-banner"
          style={{ marginBottom: 14, padding: 10, borderRadius: 8, background: "var(--warning-t)" }}
        >
          当前处于「模拟演练」组合模式：权重变更与试算严格与真实证据和变化收件箱隔离，不会触发真实监控告警。
        </div>
      ) : null}

      {portfolioQuery.isError ? <p role="alert" className="inline-error">暂时无法读取组合。<button className="btn" onClick={() => void portfolioQuery.refetch()}>重试</button></p> : null}
      {portfolioQuery.isPending ? <p role="status">正在读取组合…</p> : null}
      {exposureQuery.isError ? <p role="alert" className="inline-error">风险数据暂不可用。<button className="btn" onClick={() => void exposureQuery.refetch()}>重试</button></p> : null}
      {exposureQuery.isPending && hasPortfolio ? <p role="status">正在读取风险数据…</p> : null}
      {appliedAsOf && exp && !exp.has_snapshot ? <p role="status">所选时间之前没有可用的组合记录。</p> : null}
      {!unavailable && !editing ? <section className="position-list" aria-label="当前资产名单">
        {hasPortfolio ? [true, false].map(watch => {
          const items = portfolioQuery.data!.positions.filter(position => position.is_watchlist === watch);
          return items.length ? <div key={String(watch)}>
            <h2>{watch ? "观察名单" : "已有持仓"}</h2>
            {items.map((item, i) => <div className="position" key={item.security_id + i}>
              <span className="grow"><strong>{item.symbol || item.security_id}</strong> {item.company_name}
                {item.holding_thesis ? <small>{item.holding_thesis}</small> : null}</span>
              {!watch ? <span>{item.weight_pct == null ? "比例未知" : item.weight_pct + "%"}</span> : null}
            </div>)}
          </div> : null;
        }) : <p>关注一家公司的披露，或记录你的持仓。</p>}
        <button className={hasPortfolio ? "btn" : "btn primary"} type="button" onClick={beginEdit}>{hasPortfolio ? "编辑名单" : "添加标的"}</button>
      </section> : null}
      {editing ? <section
        aria-label="持仓与观察名单维护"
        style={{ padding: "10px 0", marginBottom: 18 }}
      >
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}>
          <h2 style={{ margin: 0, fontSize: 16 }}>
            持仓与关注列表 {editVersion != null ? `· 基于版本 ${editVersion}` : ""}
          </h2>
          <button
            type="button"
            className="btn"
            disabled={saveMutation.isPending}
            onClick={() => setDrafts((prev) => [...prev, newDraftRow()])}
          >
            + 添加标的
          </button>
        </div>

        {drafts.some(row => !row.is_watchlist) && <p className="asset-guide" id="weight-hint">权重留空表示未知，填 0 表示零仓位。</p>}
        {editVersion !== (portfolioQuery.data?.version ?? null) ? <p className="inline-error" role="alert">当前记录已更新。请保留需要的修改，取消后重新编辑。</p> : null}
        {guardNavigation ? <LeaveEditor saving={saveMutation.isPending} /> : null}
        <form onSubmit={handleSave}>
          <fieldset className="holding-editor" disabled={saveMutation.isPending}>
            {drafts.map((row, idx) => (
              <div
                key={row.key}
                data-testid={`holding-row-${idx}`}
                className={row.is_watchlist ? "holding-row watch" : "holding-row"}
              >
                <label>股票代码
                <input
                  required={Boolean(row.weight_pct || row.holding_thesis) && !row.security_id}
                  type="text"
                  aria-label={`第 ${idx + 1} 行标的`}
                  placeholder="如 NVDA"
                  value={row.symbol}
                  onChange={(e) =>
                    setDrafts((prev) =>
                      prev.map((r) => (r.key === row.key ? { ...r, symbol: e.target.value, issuer_id: "", security_id: "", company_name: "" } : r)),
                    )
                  }
                />
                </label>
                <label>持有状态
                <select
                  aria-label={`第 ${idx + 1} 行持有状态`}
                  value={row.is_watchlist ? "watchlist" : "held"}
                  onChange={(e) => setDrafts((prev) => prev.map((r) => r.key === row.key
                    ? { ...r, is_watchlist: e.target.value === "watchlist" }
                    : r))}
                >
                  <option value="watchlist">自选观察</option>
                  <option value="held">已持有</option>
                </select>
                </label>
                {!row.is_watchlist ? <label>权重<span className="weight-field"><input
                  inputMode="decimal" aria-describedby="weight-hint"
                  pattern="0*([0-9]{1,2}([.][0-9]+)?|100([.]0+)?|[.][0-9]+)"
                  title="请输入 0 到 100 之间的百分比"
                  type="text"
                  aria-label={`第 ${idx + 1} 行权重`}
                  placeholder="未知"
                  value={row.weight_pct}
                  onChange={(e) =>
                    setDrafts((prev) =>
                      prev.map((r) => (r.key === row.key ? { ...r, weight_pct: e.target.value } : r)),
                    )
                  }
                /><span aria-hidden="true">%</span></span></label> : <span className="no-weight">不适用</span>}
                {row.is_watchlist && !row.symbol.trim() && !row.holding_thesis && !row.security_id ? null : (
                <label className="holding-thesis">{row.is_watchlist ? "观察理由" : "持有理由或关键前提"}
                <input
                  type="text"
                  aria-label={`第 ${idx + 1} 行持有理由`}
                  placeholder="可选"
                  value={row.holding_thesis}
                  onChange={(e) =>
                    setDrafts((prev) =>
                      prev.map((r) => (r.key === row.key ? { ...r, holding_thesis: e.target.value } : r)),
                    )
                  }
                />
                </label>
                )}
                <button type="button" className="btn plain remove-position" aria-label="移除" title={"移除 " + (row.symbol || "此行")} onClick={() => {
                  setRemoved(prev => [...prev, {row, index: idx}]);
                  setDrafts(prev => prev.filter(r => r.key !== row.key));
                }}><X size={17} aria-hidden="true" /></button>
                {row.is_watchlist && row.weight_pct.trim() ? <small role="status">保存后将移除 {row.weight_pct}% 权重，切回已持有可恢复。</small> : null}
              </div>
            ))}
            {removed.length ? <button className="link undo-row" type="button" onClick={() => {
              const {row, index} = removed[removed.length - 1]!;
              setDrafts(prev => [...prev.slice(0, index), row, ...prev.slice(index)]);
              setRemoved(prev => prev.slice(0, -1));
            }}>撤销移除 {removed[removed.length - 1]?.row.symbol}</button> : null}
            {mode === "real" ? (
              <label className="watch-consent">
                <input
                  type="checkbox"
                  checked={autoWatch}
                  onChange={(e) => setAutoWatch(e.target.checked)}
                />
                <span>保存后开启公司披露雷达和供应链监控</span>
              </label>
            ) : null}
            <div className="holding-actions">
            <span className="meta">保存为新版本</span>
            <button type="button" className="btn" disabled={saveMutation.isPending} onClick={() => setEditing(false)}>取消</button>
            <button type="submit" className="btn primary" aria-label={saveMutation.isPending ? "保存中…" : "保存组合版本"} disabled={unavailable || saveMutation.isPending || editVersion !== (portfolioQuery.data?.version ?? null)}>
              {saveMutation.isPending ? "保存中…" : "保存组合"}
            </button>
            </div>
          </fieldset>
        </form>
      </section> : null}

      {appliedAsOf ? <p className="meta">以下为历史风险，截至 {formatDateTimeWithOffset(appliedAsOf)}。名单显示当前记录。</p> : null}
      {showRisk && exp ? <section className="exposure-summary" aria-label="组合暴露汇总">
        {[
          { label: "已配置仓位", val: exp.input_weight_pct },
          { label: "剩余比例", val: exp.unallocated_pct },
          { label: "已核验覆盖", val: exp.checked_pct },
          { label: "未核验 / 缺口", val: exp.unknown_pct },
          { label: "重大风险持仓占比", val: exp.red_flag_pct, warn: Number(exp.red_flag_pct) > 0 },
        ].map((kpi) => (
          <div key={kpi.label}>
            <span>{kpi.label}</span>
            <strong className={kpi.warn ? "risk-number" : undefined}>{kpi.val == null ? "待核实" : kpi.val + "%"}</strong>
            <MetricBar raw={kpi.val} scale={{ min: 0, max: 100 }} tone={kpi.warn ? "risk" : "reference"} />
          </div>
        ))}
      </section> : null}

      {portfolioQuery.data?.positions.some((p) => !p.is_watchlist && p.weight_pct == null) ? (
        <p role="status">存在比例未知的持仓；剩余比例不代表现金，暴露汇总仅包含已填写权重。</p>
      ) : null}

      {hasPortfolio || appliedAsOf || portfolioQuery.data ? <details className="history-risk"><summary>历史风险与版本{exp?.has_snapshot ? " · " + formatDateTimeWithOffset(exp.as_of) : ""}</summary><section
        aria-label="时点回放控制"
        style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center", marginBottom: 16 }}
      >
        <label className="watch-consent">
          <span>历史时点（本地时间）</span>
          <input
            type="datetime-local"
            value={asOfInput}
            onChange={(e) => setAsOfInput(e.target.value)}
            style={{ width: 220 }}
          />
        </label>
        <button type="button" className="btn" disabled={!localInputToIso(asOfInput)} onClick={() => setAppliedAsOf(localInputToIso(asOfInput))}>
          查看历史风险
        </button>
        {appliedAsOf ? (
          <button
            type="button"
            className="btn"
            onClick={() => {
              setAsOfInput("");
              setAppliedAsOf(null);
            }}
          >
            回到当前最新
          </button>
        ) : null}
        {exp?.has_snapshot ? (
          <span style={{ fontSize: 12, opacity: 0.75 }}>
            风险数据截至 {formatDateTimeWithOffset(exp.as_of)} · 版本 {exp.portfolio_version}
          </span>
        ) : null}
      </section></details> : null}

      {showRisk ? <section
        aria-label="供应链关联因子敞口"
        style={{ padding: "10px 0", marginBottom: 18 }}
      >
        <h2 style={{ margin: "0 0 10px", fontSize: 16 }}>共同客户带来的集中风险</h2>
        {!exp || exp.factor_exposures.length === 0 ? (
          <p style={{ margin: 0, fontSize: 13, opacity: 0.78 }}>
            当前时点暂无影响所持有标的的已核验供应链支出因子。未完成双端原文核验的持仓自动归入「未核验 / 缺口」。
          </p>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            {exp.factor_exposures.map((fe) => {
              const rt = fe.readthrough;
              const open = Boolean(expandedFactors[fe.factor_id]);
              return (
                <article
                  key={fe.factor_id}
                  data-testid={`factor-card-${fe.factor_id}`}
                  style={{ padding: "16px 0" }}
                >
                  <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", gap: 8 }}>
                    <strong>
                      受影响组合敞口 {fe.weight_pct}% · 关联标的 {fe.affected_security_ids.join("、")}
                    </strong>
                    {rt ? (
                      <span style={{ fontSize: 12, fontWeight: 600 }}>
                        {rt.customer_symbol ?? rt.customer_cik} → {rt.product} ({rt.kind} 变化{" "}
                        {rt.change_percent ? `${rt.change_percent}%` : rt.change})
                      </span>
                    ) : null}
                  </div>
                  {rt ? (
                    <>
                      <div style={{ fontSize: 13, marginTop: 6 }}>
                        客户支出：{rt.previous_amount} → {rt.current_amount} {rt.currency} {rt.unit}（区间{" "}
                        {rt.period_start} 至 {rt.period_end}）
                      </div>
                      {rt.limitations.length > 0 ? (
                        <div style={{ fontSize: 12, color: "var(--warning)", marginTop: 6 }}>
                          局限提示：{rt.limitations.map((lim) => LIMITATION_LABELS[lim] ?? lim).join("；")}
                        </div>
                      ) : null}
                      <div style={{ marginTop: 8 }}>
                        <button
                          type="button"
                          className="btn"
                          onClick={() =>
                            setExpandedFactors((prev) => ({ ...prev, [fe.factor_id]: !prev[fe.factor_id] }))
                          }
                        >
                          {open ? "收起双端原文证据" : `展开双端原文证据（${rt.evidence_quotes.length} 条）`}
                        </button>
                      </div>
                      {open ? (
                        <ul style={{ margin: "10px 0 0", paddingLeft: 18, fontSize: 12 }} data-testid={`factor-evidence-${fe.factor_id}`}>
                          {rt.evidence_quotes.map((q) => (
                            <li key={`${q.role}-${q.evidence_id}`} style={{ marginBottom: 6 }}>
                              <div>
                                <strong>{ROLE_LABELS[q.role] ?? q.role}</strong> · {q.accession} [{q.start}:{q.end}]{" "}
                                <a href={q.source_url} target="_blank" rel="noreferrer">
                                  SEC 原文 ↗
                                </a>
                              </div>
                              <blockquote style={{ margin: "4px 0", opacity: 0.9 }}>“{q.quote}”</blockquote>
                            </li>
                          ))}
                        </ul>
                      ) : null}
                    </>
                  ) : null}
                </article>
              );
            })}
          </div>
        )}
      </section> : null}

      <details className="scan"><summary>从年报查找供应商</summary><section
        aria-label="扫描客户 10-K 具名供应商"
        style={{ padding: "10px 0" }}
      >

        <form onSubmit={handleScanCustomer} style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
          <input
            type="text"
            aria-label="客户公司代码或 CIK"
            placeholder="客户股票代码或 CIK"
            value={scanCustomer}
            onChange={(e) => setScanCustomer(e.target.value)}
            style={{ width: 240 }}
          />
          <button type="submit" className="btn" disabled={scanMutation.isPending}>
            {scanMutation.isPending ? "扫描中…" : "分析供应商关系"}
          </button>
        </form>
        {scanResult ? (
          <div style={{ marginTop: 10, fontSize: 13 }}>
            <div>
              扫描 {scanResult.customer_symbol ?? scanResult.customer_cik}（{scanResult.accession}）：命中{" "}
              {scanResult.relationships.length} 条关系
              {scanResult.gaps.length > 0 ? ` · 缺口：${scanResult.gaps.join("、")}` : ""}
            </div>
            {scanResult.relationships.map((rel) => (
              <div key={rel.relation_id} style={{ marginTop: 6, paddingLeft: 10 }}>
                <strong>
                  {rel.supplier_symbol ?? rel.supplier_name ?? rel.supplier_cik}
                </strong>{" "}
                为 {rel.customer_symbol ?? rel.customer_cik} 提供 {rel.product} — “{rel.evidence.quote}”
              </div>
            ))}
          </div>
        ) : null}
      </section></details>
    </div>
  );
}
