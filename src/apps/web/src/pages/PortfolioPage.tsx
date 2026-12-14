import { TaskPanel } from "../ui/TaskPanel";
import { SupplyQuote } from "./SupplyQuote";
import { Icon } from "../ui/icons";
import { OptionalDate, Segmented } from "../ui/controls";
import { Menu } from "../ui/Menu";
import { MetricBar } from "../ui/MetricBar";
import { isoToLocalInput, localInputToIso } from "./research/options";
import { formatDateTimeWithOffset } from "../lib/format";
import { useBlocker } from "react-router-dom";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { useRef, useState } from "react";
import {
  usePortfolio,
  usePortfolioExposure,
  useSavePortfolio,
  useScanSupplyChain,
  type PortfolioMode,
  type PortfolioPositionInput,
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

const limitations: Record<string, string> = {
  purchase_share_unknown: "采购份额",
  profit_impact_unknown: "利润影响",
  price_impact_unknown: "股价影响",
};

function describeLimits(values: string[]) {
  const known = values.filter(value => limitations[value]).map(value => limitations[value]);
  return [known.length ? known.join("、") + "尚不明确" : "", ...values.filter(value => !limitations[value])].filter(Boolean).join("；");
}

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
  const pageRef = useRef<HTMLDivElement>(null);
  const [editor, setEditor] = useState<"scan" | "history" | null>(null);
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
  const [activeRow, setActiveRow] = useState<string | null>(null);
  const beginEdit = () => {
    setActiveRow(null);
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
          setEditor(null);
        },
      },
    );
  };

  const exp = exposureQuery.isError ? undefined : exposureQuery.data;
  const hasPortfolio = Boolean(portfolioQuery.data?.positions.length);
  const showRisk = Boolean(exp?.has_snapshot && (hasPortfolio || appliedAsOf));
  const unavailable = portfolioQuery.isPending || portfolioQuery.isError;

  return (
    <div ref={pageRef} className="inbox-page assets-page">
      <header className="inbox-header">
        <div>
          <h1>我的资产</h1>
        </div>
        <Segmented<PortfolioMode> inline label="组合账户模式" value={mode} onChange={setMode}
          options={[
            { value:"real", label:"实盘组合", disabled:editing },
            { value:"simulation", label:"模拟演练（已隔离）", disabled:editing },
          ]} />
      </header>

      {mode === "simulation" ? (
        <div
          className="callout simulation-callout"
          role="status"
          data-testid="simulation-mode-banner"
        >
          <strong>模拟演练</strong> 不影响真实持仓，不触发真实监控。
        </div>
      ) : null}

      {portfolioQuery.isError ? <p role="alert" className="inline-error">暂时无法读取组合。<button className="btn" onClick={() => void portfolioQuery.refetch()}>重试</button></p> : null}
      {portfolioQuery.isPending ? <p role="status">正在读取组合…</p> : null}
      {exposureQuery.isError ? <p role="alert" className="inline-error">风险数据暂不可用。<button className="btn" onClick={() => void exposureQuery.refetch()}>重试</button></p> : null}
      {exposureQuery.isPending && hasPortfolio ? <p role="status">正在读取风险数据…</p> : null}
      {appliedAsOf && exp && !exp.has_snapshot ? <p role="status">所选时间之前没有可用的组合记录。</p> : null}
      {!editing && <>
      {appliedAsOf && <div className="filter-summary">
        <span>历史风险 · {formatDateTimeWithOffset(appliedAsOf)}，名单仍为当前持仓</span>
        <button className="link" onClick={() => { setAsOfInput(""); setAppliedAsOf(null); }}>回到当前</button>
      </div>}
      {showRisk && exp && !appliedAsOf && <div className="meta">风险数据截至 {formatDateTimeWithOffset(exp.as_of)}</div>}
      {showRisk && exp ? <section className="exposure-summary" aria-label="组合暴露汇总">
        {[
          { label: "重大风险持仓占比", val: exp.red_flag_pct, risk: true, warn: Number(exp.red_flag_pct) > 0 },
          { label: "已配置仓位", val: exp.input_weight_pct },
          { label: "剩余比例", val: exp.unallocated_pct },
          { label: "已核验覆盖", val: exp.checked_pct },
          { label: "尚未核验", val: exp.unknown_pct },
        ].map((kpi) => (
          <div key={kpi.label} className={kpi.risk ? "exposure-risk" : undefined}>
            <span>{kpi.label}</span>
            <strong className={kpi.warn ? "risk-number" : undefined}>{kpi.val == null ? "待核实" : kpi.val + "%"}</strong>
            <MetricBar raw={kpi.val} scale={{ min: 0, max: 100 }} tone={kpi.warn ? "risk" : "reference"} />
          </div>
        ))}
      </section> : null}

      {portfolioQuery.data?.positions.some((p) => !p.is_watchlist && p.weight_pct == null) ? (
        <p role="status">存在比例未知的持仓；剩余比例不代表现金，暴露汇总仅包含已填写权重。</p>
      ) : null}

      </>}
      {!unavailable && !editing ? <section className={hasPortfolio ? "position-list" : "position-list positions-empty"} aria-label="当前资产名单">
        {hasPortfolio ? [false, true].map(watch => {
          const items = portfolioQuery.data!.positions.filter(position => position.is_watchlist === watch);
          return items.length ? <div key={String(watch)}>
            <h2>{watch ? "观察名单" : "已有持仓"}</h2>
            {items.map((item, i) => <div className="position" key={item.security_id + i}>
              <span className="grow"><strong>{item.symbol || item.security_id}</strong> {item.company_name}
                {item.holding_thesis ? <small>{item.holding_thesis}</small> : null}</span>
              {!watch ? <span className="position-weight">{item.weight_pct == null ? "比例未知" : item.weight_pct + "%"}
                <MetricBar raw={item.weight_pct} scale={{ min:0, max:100 }} tone="reference" /></span> : null}
            </div>)}
          </div> : null;
        }) : <div><Icon name="layers" size={28} aria-hidden="true" /><p>关注公司披露，或记录已有持仓。</p></div>}
        <button className={hasPortfolio ? "btn" : "btn primary"} type="button" onClick={beginEdit}>{hasPortfolio ? "编辑名单" : "添加公司"}</button>
      </section> : null}
      {editing ? <section
        aria-label="持仓与观察名单维护"
        className="holding-section"
      >
        <div className="hold-toolbar">
          <button type="button" className="btn plain" disabled={saveMutation.isPending} onClick={() => setEditing(false)}>取消</button>
          <h2>编辑名单</h2>
          <button type="submit" form="edit-holdings" className="btn primary" aria-label={saveMutation.isPending ? "保存中…" : "保存组合版本"} disabled={unavailable || saveMutation.isPending || editVersion !== (portfolioQuery.data?.version ?? null)}>
            {saveMutation.isPending ? "保存中…" : "保存"}
          </button>
        </div>
        {drafts.some(row => !row.is_watchlist) && <span className="sr-only" id="weight-hint">权重留空表示未知，填 0 表示零仓位。</span>}
        {editVersion !== (portfolioQuery.data?.version ?? null) ? <p className="inline-error" role="alert">当前记录已更新。请保留需要的修改，取消后重新编辑。</p> : null}
        {guardNavigation ? <LeaveEditor saving={saveMutation.isPending} /> : null}
        <form id="edit-holdings" onSubmit={handleSave}>
          <fieldset className="holding-editor" disabled={saveMutation.isPending}>
            {drafts.length > 0 && <div className="holding-columns" aria-hidden="true">
              <span>股票代码</span><span>持有状态</span><span>权重</span><span>理由或关键前提</span>
            </div>}
            {drafts.map((row, idx) => (
              <div key={row.key} className="holding-entry">
              {drafts.length > 1 && <button type="button" className="holding-toggle"
                aria-expanded={activeRow === row.key} onClick={() => setActiveRow(activeRow === row.key ? null : row.key)}>
                <b>{row.symbol || "新标的"}</b>
                <span>{row.is_watchlist ? "自选观察" : row.weight_pct.trim() ? row.weight_pct + "%" : "已持有 · 比例未知"}</span>
                <Icon name="down" size={18} />
              </button>}
              <div
                onInvalid={event => {
                  if (event.currentTarget.closest("form")?.querySelector(":invalid:not(fieldset)") === event.target)
                    setActiveRow(row.key);
                }}
                data-testid={`holding-row-${idx}`}
                className={row.is_watchlist ? "holding-row watch" : "holding-row"}
              >
                <label><span className="position-label">股票代码</span>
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
                <label><span className="position-label">持有状态</span>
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
                {!row.is_watchlist ? <label><span className="position-label">权重</span><span className="weight-field"><input
                  inputMode="decimal" aria-describedby="weight-hint"
                  pattern="0*([0-9]{1,2}([.][0-9]+)?|100([.]0+)?|[.][0-9]+)"
                  title="请输入 0 到 100 之间的百分比"
                  type="text"
                  aria-label={`第 ${idx + 1} 行权重`}
                  placeholder="留空为未知"
                  value={row.weight_pct}
                  onChange={(e) =>
                    setDrafts((prev) =>
                      prev.map((r) => (r.key === row.key ? { ...r, weight_pct: e.target.value } : r)),
                    )
                  }
                /><span aria-hidden="true">%</span></span></label> : <span className="no-weight">不适用</span>}
                <details className="holding-thesis">
                <summary aria-label={row.is_watchlist ? "观察理由" : "持有理由"}>
                  <span className="position-label">{row.is_watchlist ? "观察理由" : "持有理由"}</span>
                  <span className="thesis-value">{row.holding_thesis || "添加"}</span>
                </summary>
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
                </details>
                <Menu label={`第 ${idx + 1} 行更多操作`} triggerClassName="btn plain remove-position"
                  trigger={<Icon name="more" size={20} aria-hidden="true" />}
                  items={[{ key: "remove", destructive: true, label: "移除 " + (row.symbol || "此行"), onSelect: () => {
                    setRemoved(prev => [...prev, { row, index: idx }]);
                    setDrafts(prev => prev.filter(r => r.key !== row.key));
                  } }]} />
                {row.is_watchlist && row.weight_pct.trim() ? <small role="status">保存后将移除 {row.weight_pct}% 权重，切回已持有可恢复。</small> : null}
              </div>
              </div>
            ))}
          <div className="holding-actions">
          <button
            type="button"
            className="btn plain add-position"
            disabled={saveMutation.isPending}
            onClick={() => {
              const row = newDraftRow();
              setDrafts(prev => [...prev, row]);
              setActiveRow(row.key);
            }}
          >
            <Icon name="plus" />添加标的
          </button>
            {removed.length ? <button className="link undo-row" type="button" onClick={() => {
              const {row, index} = removed[removed.length - 1]!;
              setDrafts(prev => [...prev.slice(0, index), row, ...prev.slice(index)]);
              setRemoved(prev => prev.slice(0, -1));
            }}>撤销移除 {removed[removed.length - 1]?.row.symbol}</button> : null}
            {mode === "real" ? (
              <label className="watch-consent">
                <span>保存后监控公司披露与供应链</span>
                <span className="switch"><input role="switch"
                  type="checkbox"
                  checked={autoWatch}
                  onChange={(e) => setAutoWatch(e.target.checked)}
                /><span /></span>
              </label>
            ) : null}
          </div>
          </fieldset>
        </form>
        {editVersion != null && <p className="note">基于版本 {editVersion}，另存为新版本</p>}
      </section> : null}

      {!editing && (hasPortfolio || appliedAsOf || portfolioQuery.data) && <section className="history-risk">
        <button type="button" className="asset-action" onClick={() => { setAsOfInput(isoToLocalInput(appliedAsOf)); setEditor("history"); }}>
          查看历史风险<Icon name="chev" size={16} />
        </button>
        {editor === "history" && <TaskPanel title="历史风险" action="查看" onClose={() => setEditor(null)}
          disabled={!localInputToIso(asOfInput)} onSubmit={() => {
            setAppliedAsOf(localInputToIso(asOfInput));
            setEditor(null);
            pageRef.current?.closest(".tool-scroll")?.scrollTo({top:0});
          }}>
          <div className="task-group">
            <label className="stacked">历史时点（本地时间）
              <OptionalDate id="portfolio-asof" type="datetime-local" value={asOfInput}
                onChange={e => setAsOfInput(e.target.value)} />
            </label>
          </div>
          <p className="meta">查看所选时间的风险，持仓名单仍显示当前记录。</p>
        </TaskPanel>}
      </section>}

      {showRisk ? <section
        aria-label="供应链关联因子敞口"
        className="risk-section"
      >
        <h2>共同客户带来的集中风险</h2>
        {!exp || exp.factor_exposures.length === 0 ? (
          <p className="meta">
            还没有足够的披露来确认哪些持仓依赖同一客户。
          </p>
        ) : (
          <div className="exposure-list">
            {exp.factor_exposures.map((fe) => {
              const rt = fe.readthrough;
              const open = Boolean(expandedFactors[fe.factor_id]);
              return (
                <article
                  key={fe.factor_id}
                  data-testid={`factor-card-${fe.factor_id}`}
                  className="exposure-entry"
                >
                  <div className="factor-heading">
                    <div>
                      {rt && <strong>{rt.customer_symbol ?? rt.customer_cik} · {rt.product}</strong>}
                      <div>{fe.affected_security_ids.map(id => portfolioQuery.data?.positions.find(p => p.security_id === id)?.symbol || id).join("、")} 占组合</div>
                    </div>
                    <strong>{fe.weight_pct}%</strong>
                  </div>
                  {rt ? (
                    <>
                      <div className="risk-readout">
                        {rt.kind === "guidance" ? "支出指引" : rt.kind}变化 {rt.change_percent ? rt.change_percent + "%" : rt.change}
                        <div>{rt.previous_amount} → {rt.current_amount} {rt.unit === "million" ? "百万" : rt.unit === "billion" ? "十亿" : rt.unit} {rt.currency}</div>
                        <div className="meta">{rt.period_start} 至 {rt.period_end}</div>
                      </div>
                      {rt.limitations.length > 0 && <div className="risk-limit">{describeLimits(rt.limitations)}</div>}
                      <div className="quote-list">
                        <button
                          type="button"
                          className="link" aria-expanded={open}
                          onClick={() =>
                            setExpandedFactors((prev) => ({ ...prev, [fe.factor_id]: !prev[fe.factor_id] }))
                          }
                        >
                          {open ? "收起原文" : `查看原文（${rt.evidence_quotes.length}）`}
                        </button>
                      </div>
                      {open ? (
                        <ul className="risk-evidence" data-testid={`factor-evidence-${fe.factor_id}`}>
                          {rt.evidence_quotes.map((q) => (
                            <li key={`${q.role}-${q.evidence_id}`}>
                              <SupplyQuote quote={q} />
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

      {!editing && <section className="scan">
        <button className="asset-action" type="button" disabled={scanMutation.isPending} onClick={() => {
          scanMutation.reset();
          setEditor("scan");
        }}>
          {scanMutation.isPending ? "正在查找供应商…" : "从年报查找供应商"}<Icon name="chev" size={16} />
        </button>
        {editor === "scan" && <TaskPanel title="查找供应商" action="查找" onClose={() => setEditor(null)}
          onSubmit={handleScanCustomer} disabled={!scanCustomer.trim()} busy={scanMutation.isPending}>
          <div className="task-group">
            <label>客户公司<input type="text" aria-label="客户公司代码或 CIK" placeholder="股票代码或 CIK"
              value={scanCustomer} onChange={e => setScanCustomer(e.target.value)} /></label>
          </div>
          {scanMutation.error && <p role="alert">{describeError(scanMutation.error)}</p>}
        </TaskPanel>}
        {!editor && scanMutation.error && <p role="alert">{describeError(scanMutation.error)}</p>}
        {scanResult && <div className="risk-readout" aria-live="polite">
          <strong>{scanResult.customer_symbol ?? scanResult.customer_cik} · {scanResult.relationships.length
            ? `${scanResult.relationships.length} 条供应关系` : "未找到具名供应商"}</strong>
          {scanResult.gaps.length > 0 && <div className="risk-limit">资料缺口 · {scanResult.gaps.join("、")}</div>}
          {scanResult.relationships.map(rel => <div key={rel.relation_id} className="relation-entry">
            <strong>{rel.supplier_symbol ?? rel.supplier_name ?? rel.supplier_cik}</strong> · {rel.product}
            {rel.status === "terminated" && "（已终止）"}
            <SupplyQuote quote={rel.evidence} />
          </div>)}
          {!scanResult.relationships.some(rel => rel.evidence.accession === scanResult.accession) &&
            <details><summary>年报申报编号</summary>{scanResult.accession}</details>}
        </div>}
      </section>}
    </div>
  );
}
