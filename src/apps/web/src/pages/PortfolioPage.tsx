import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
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

export function PortfolioPage() {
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

  useEffect(() => {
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
  }, [portfolioQuery.data, mode]);

  const handleSave = (e: React.FormEvent) => {
    e.preventDefault();
    const cleaned = drafts
      .filter((r) => r.symbol.trim() || r.security_id.trim())
      .map((r): PortfolioPositionInput => {
        const w = r.weight_pct.trim();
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
    const curVer = portfolioQuery.data?.version ?? null;
    saveMutation.mutate(
      {
        mode,
        expected_version: curVer,
        positions: cleaned,
        auto_watch: mode === "real" ? autoWatch : false,
      },
      {
        onSuccess: (saved) => {
          showToast(`已保存${mode === "real" ? "实盘" : "模拟"}组合 v${saved.version}`);
        },
        onError: (err) => {
          if (err instanceof ApiError && err.status === 409) {
            showToast("组合版本已更新，请刷新后重试保存。", { tone: "error" });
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

  const exp = exposureQuery.data;

  return (
    <main className="inbox-page" style={{ maxWidth: 1080, margin: "0 auto", padding: "24px 20px" }}>
      <header style={{ display: "flex", flexWrap: "wrap", gap: 12, alignItems: "center", justifyContent: "space-between", marginBottom: 16 }}>
        <div>
          <h1 style={{ margin: 0, fontSize: 22 }}>资产与风险暴露（V5 供应链读穿）</h1>
          <p style={{ margin: "4px 0 0", fontSize: 13, opacity: 0.8 }}>
            选择自选或已持有；已持有可暂不填写权重，0 表示显式零仓位，基于可核验 SEC 证据复算直接红灯与共同客户支出因子敞口。
          </p>
        </div>
        <div style={{ display: "flex", gap: 8, alignItems: "center" }} role="group" aria-label="组合账户模式">
          <button
            type="button"
            className={mode === "real" ? "btn primary" : "btn"}
            aria-pressed={mode === "real"}
            onClick={() => setMode("real")}
          >
            实盘组合
          </button>
          <button
            type="button"
            className={mode === "simulation" ? "btn primary" : "btn"}
            aria-pressed={mode === "simulation"}
            onClick={() => setMode("simulation")}
          >
            模拟演练（已隔离）
          </button>
          <Link className="btn" to="/inbox">
            查看变化收件箱
          </Link>
        </div>
      </header>

      {mode === "simulation" ? (
        <div
          className="callout"
          role="status"
          data-testid="simulation-mode-banner"
          style={{ marginBottom: 14, padding: 10, borderRadius: 8, background: "rgba(245,158,11,0.12)" }}
        >
          当前处于「模拟演练」组合模式：权重变更与试算严格与真实证据和变化收件箱隔离，不会触发真实监控告警。
        </div>
      ) : null}

      <section
        aria-label="组合暴露汇总"
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))",
          gap: 10,
          marginBottom: 18,
        }}
      >
        {[
          { label: "已配置仓位", val: `${exp?.input_weight_pct ?? portfolioQuery.data?.input_weight_pct ?? "0"}%` },
          { label: "已知权重的剩余比例", val: `${exp?.unallocated_pct ?? portfolioQuery.data?.unallocated_pct ?? "100"}%` },
          { label: "已核验覆盖", val: `${exp?.checked_pct ?? "0"}%` },
          { label: "未核验 / 缺口", val: `${exp?.unknown_pct ?? "0"}%` },
          { label: "直接红灯暴露", val: `${exp?.red_flag_pct ?? "0"}%`, warn: Number(exp?.red_flag_pct ?? 0) > 0 },
        ].map((kpi) => (
          <div
            key={kpi.label}
            style={{
              padding: 12,
              borderRadius: 10,
              border: "1px solid var(--border, #e5e7eb)",
            }}
          >
            <div style={{ fontSize: 12, opacity: 0.75 }}>{kpi.label}</div>
            <div style={{ fontSize: 20, fontWeight: 700, marginTop: 4, color: kpi.warn ? "#dc2626" : "inherit" }}>
              {kpi.val}
            </div>
          </div>
        ))}
      </section>

      {portfolioQuery.data?.positions.some((p) => !p.is_watchlist && p.weight_pct == null) ? (
        <p role="status">存在比例未知的持仓；剩余比例不代表现金，暴露汇总仅包含已填写权重。</p>
      ) : null}

      <section
        aria-label="时点回放控制"
        style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center", marginBottom: 16 }}
      >
        <label style={{ fontSize: 13, display: "flex", alignItems: "center", gap: 6 }}>
          <span>按截止时点回放（可选）：</span>
          <input
            type="text"
            value={asOfInput}
            onChange={(e) => setAsOfInput(e.target.value)}
            placeholder="例如 2024-01-01T00:00:00Z"
            style={{ width: 220 }}
          />
        </label>
        <button type="button" className="btn" onClick={() => setAppliedAsOf(asOfInput.trim() || null)}>
          应用时点回放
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
            当前基于快照 v{exp.portfolio_version}（as_of: {exp.as_of.slice(0, 19)}Z）
          </span>
        ) : null}
      </section>

      <section
        aria-label="持仓与观察名单维护"
        style={{ border: "1px solid var(--border, #e5e7eb)", borderRadius: 12, padding: 16, marginBottom: 18 }}
      >
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}>
          <h2 style={{ margin: 0, fontSize: 16 }}>
            持仓与关注列表 {portfolioQuery.data ? `（当前 v${portfolioQuery.data.version}）` : "（尚未建档）"}
          </h2>
          <button
            type="button"
            className="btn"
            onClick={() => setDrafts((prev) => [...prev, newDraftRow()])}
          >
            + 添加标的
          </button>
        </div>

        <form onSubmit={handleSave}>
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {drafts.map((row, idx) => (
              <div
                key={row.key}
                data-testid={`holding-row-${idx}`}
                style={{
                  display: "grid",
                  gridTemplateColumns: "110px 120px 110px 1fr auto",
                  gap: 8,
                  alignItems: "center",
                }}
              >
                <input
                  type="text"
                  aria-label={`第 ${idx + 1} 行标的`}
                  placeholder="代码 如 NVDA"
                  value={row.symbol}
                  onChange={(e) =>
                    setDrafts((prev) =>
                      prev.map((r) => (r.key === row.key ? { ...r, symbol: e.target.value } : r)),
                    )
                  }
                />
                <select
                  aria-label={`第 ${idx + 1} 行持有状态`}
                  value={row.is_watchlist ? "watchlist" : "held"}
                  onChange={(e) => setDrafts((prev) => prev.map((r) => r.key === row.key
                    ? { ...r, is_watchlist: e.target.value === "watchlist", weight_pct: e.target.value === "watchlist" ? "" : r.weight_pct }
                    : r))}
                >
                  <option value="watchlist">自选观察</option>
                  <option value="held">已持有</option>
                </select>
                <input
                  type="text"
                  aria-label={`第 ${idx + 1} 行权重`}
                  placeholder="权重%（可留空）"
                  disabled={row.is_watchlist}
                  value={row.weight_pct}
                  onChange={(e) =>
                    setDrafts((prev) =>
                      prev.map((r) => (r.key === row.key ? { ...r, weight_pct: e.target.value } : r)),
                    )
                  }
                />
                <input
                  type="text"
                  aria-label={`第 ${idx + 1} 行持有理由`}
                  placeholder="持有理由或关键前提（可选）"
                  value={row.holding_thesis}
                  onChange={(e) =>
                    setDrafts((prev) =>
                      prev.map((r) => (r.key === row.key ? { ...r, holding_thesis: e.target.value } : r)),
                    )
                  }
                />
                <button
                  type="button"
                  className="btn"
                  onClick={() => setDrafts((prev) => (prev.length > 1 ? prev.filter((r) => r.key !== row.key) : [newDraftRow()]))}
                >
                  移除
                </button>
              </div>
            ))}
          </div>

          <div style={{ display: "flex", flexWrap: "wrap", gap: 12, alignItems: "center", marginTop: 12 }}>
            {mode === "real" ? (
              <label style={{ fontSize: 13, display: "flex", alignItems: "center", gap: 6 }}>
                <input
                  type="checkbox"
                  checked={autoWatch}
                  onChange={(e) => setAutoWatch(e.target.checked)}
                />
                <span>保存后自动开启实盘标的雷达与供应链读穿监控</span>
              </label>
            ) : null}
            <button type="submit" className="btn primary" disabled={saveMutation.isPending}>
              {saveMutation.isPending ? "保存中…" : "保存组合版本"}
            </button>
          </div>
        </form>
      </section>

      <section
        aria-label="供应链关联因子敞口"
        style={{ border: "1px solid var(--border, #e5e7eb)", borderRadius: 12, padding: 16, marginBottom: 18 }}
      >
        <h2 style={{ margin: "0 0 10px", fontSize: 16 }}>供应链共同客户因子敞口（V5 读穿）</h2>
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
                  style={{ border: "1px solid var(--border, #e5e7eb)", borderRadius: 10, padding: 12 }}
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
                        <div style={{ fontSize: 12, color: "#b45309", marginTop: 6 }}>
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
      </section>

      <section
        aria-label="扫描客户 10-K 具名供应商"
        style={{ border: "1px solid var(--border, #e5e7eb)", borderRadius: 12, padding: 16 }}
      >
        <h2 style={{ margin: "0 0 8px", fontSize: 16 }}>按客户公司 10-K 扫描具名供应商</h2>
        <form onSubmit={handleScanCustomer} style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
          <input
            type="text"
            aria-label="客户公司代码或 CIK"
            placeholder="输入客户代码（如 NVDA）或 CIK"
            value={scanCustomer}
            onChange={(e) => setScanCustomer(e.target.value)}
            style={{ width: 240 }}
          />
          <button type="submit" className="btn" disabled={scanMutation.isPending}>
            {scanMutation.isPending ? "扫描中…" : "提取具名供应链"}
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
              <div key={rel.relation_id} style={{ marginTop: 6, paddingLeft: 10, borderLeft: "2px solid var(--border, #d1d5db)" }}>
                <strong>
                  {rel.supplier_symbol ?? rel.supplier_name ?? rel.supplier_cik}
                </strong>{" "}
                为 {rel.customer_symbol ?? rel.customer_cik} 提供 {rel.product} — “{rel.evidence.quote}”
              </div>
            ))}
          </div>
        ) : null}
      </section>
    </main>
  );
}
