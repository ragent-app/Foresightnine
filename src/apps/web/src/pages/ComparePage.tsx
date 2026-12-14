import { TaskPanel } from "../ui/TaskPanel";
import { Menu } from "../ui/Menu";
import { describeError } from "./research/errors";
import { Icon } from "../ui/icons";
import { Segmented } from "../ui/controls";
import { extent, MetricBar, plottingValue } from "../ui/MetricBar";
import { useMedia } from "../ui/media";
import { Fragment, useEffect, useLayoutEffect, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useLaunchContinuousTopic } from "../api/continuous";
import {
  useCreatePeerGroup,
  useDeletePeerGroup,
  usePeerAttributionBrief,
  usePeerCompare,
  usePeerRelativeWatch,
  usePeerSuggest,
  type PeerCompanyMetrics,
  type PeerComparisonMatrix,
  type QualityLight,
} from "../api/peers";
import { showToast } from "../ui/toast";

interface MetricRowSpec {
  key: keyof PeerCompanyMetrics;
  label: string;
  unit: "%" | "x" | "pp" | "$B" | "raw";
  group: "scale" | "growth" | "profit" | "cash" | "valuation";
}

const METRIC_ROWS: MetricRowSpec[] = [
  { key: "market_cap_usd", label: "市值 (USD)", unit: "$B", group: "scale" },
  { key: "enterprise_value_usd", label: "企业价值 EV (USD)", unit: "$B", group: "scale" },
  { key: "ttm_revenue_usd", label: "TTM 营收 (USD)", unit: "$B", group: "scale" },
  { key: "ttm_fcf_usd", label: "TTM 自由现金流 (USD)", unit: "$B", group: "scale" },

  { key: "ttm_revenue_yoy_pct", label: "TTM 营收同比", unit: "%", group: "growth" },
  { key: "latest_q_revenue_yoy_pct", label: "最新单季营收同比", unit: "%", group: "growth" },
  { key: "revenue_accel_pp", label: "增速边际变化 (单季 - TTM)", unit: "pp", group: "growth" },

  { key: "ttm_gross_margin_pct", label: "TTM 毛利率", unit: "%", group: "profit" },
  { key: "ttm_operating_margin_pct", label: "TTM 营业利润率", unit: "%", group: "profit" },
  { key: "ttm_net_margin_pct", label: "TTM 净利率", unit: "%", group: "profit" },
  { key: "ttm_roic_pct", label: "TTM ROIC", unit: "%", group: "profit" },

  { key: "ttm_fcf_margin_pct", label: "TTM FCF 利润率", unit: "%", group: "cash" },
  { key: "ocf_to_ni_ratio", label: "OCF / 净利润", unit: "x", group: "cash" },
  { key: "sbc_pct_of_fcf", label: "SBC / FCF", unit: "%", group: "cash" },

  { key: "pe_ttm", label: "P/E (TTM)", unit: "x", group: "valuation" },
  { key: "ev_to_sales_ttm", label: "EV / Sales", unit: "x", group: "valuation" },
  { key: "ev_to_ebit_ttm", label: "EV / EBIT", unit: "x", group: "valuation" },
  { key: "ev_to_fcf_ttm", label: "EV / FCF", unit: "x", group: "valuation" },
  { key: "ev_to_fcf_ex_sbc_ttm", label: "EV / FCF (扣 SBC)", unit: "x", group: "valuation" },
  { key: "reverse_dcf_implied_5y_fcf_cagr_pct", label: "Reverse-DCF 隐含 5Y CAGR", unit: "%", group: "valuation" },
];

const GROUP_TITLES: Record<MetricRowSpec["group"], string> = {
  scale: "规模与企业价值",
  growth: "增长动能",
  profit: "盈利能力与资本回报",
  cash: "现金流质量与稀释",
  valuation: "相对估值与隐含预期",
};

const QUALITY_BADGE: Record<QualityLight, { label: string; cls: string }> = {
  green: { label: "良好", cls: "peer-light peer-light-green" },
  yellow: { label: "留意", cls: "peer-light peer-light-yellow" },
  red: { label: "警示", cls: "peer-light peer-light-red" },
  not_applicable: { label: "金融豁免", cls: "peer-light peer-light-na" },
};

const PEER_MEMBER_GAPS: Readonly<Record<string, string>> = {
  ticker_not_found: "未识别该代码，请核对当前交易代码",
  no_periodic_filing: "截止日前无已核实的定期报告",
  bank_disclosure_unavailable: "银行披露资料不可用",
  source_unavailable: "数据源暂不可用",
  partial: "历史资料未取齐",
  security_price_identity_unverified: "未核实该代码在截止日对应的证券，暂缺依赖股价的指标",
};

function formatMetricCell(raw: unknown, unit: MetricRowSpec["unit"]): string {
  if (raw === null || raw === undefined || raw === "") return "—";
  const num = Number(raw);
  if (!Number.isFinite(num)) return String(raw);
  if (unit === "$B") {
    if (Math.abs(num) < 1e8 && num !== 0) {
      return "$" + new Intl.NumberFormat("en-US", {notation:"compact", maximumSignificantDigits:3}).format(num);
    }
    const b = num / 1e9;
    return `$${b.toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 })}B`;
  }
  if (unit === "%") return `${num.toFixed(2)}%`;
  if (unit === "pp") return `${num >= 0 ? "+" : ""}${num.toFixed(2)}pp`;
  if (unit === "x") return `${num.toFixed(2)}x`;
  return String(raw);
}

function PeerChart({ matrix }: { matrix: PeerComparisonMatrix }) {
  const [key, setKey] = useState("ttm_revenue_yoy_pct");
  const available = METRIC_ROWS.filter(row =>
    matrix.companies.filter(company => plottingValue(company[row.key]) !== null).length >= 2);
  const selected = available.find(row => row.key === key) ?? available[0];
  if (!selected) return null;
  const scale = extent(matrix.companies.map(company => company[selected.key]));
  return <details className="peer-visual"><summary>图表对比</summary><figure className="peer-chart">
    <figcaption>
      <strong>指标对比</strong>
      <select aria-label="图表指标" value={selected.key} onChange={e => setKey(e.target.value)}>
        {available.map(row => <option key={row.key} value={row.key}>{row.label}</option>)}
      </select>
    </figcaption>
    {matrix.companies.map(company => {
      const raw = company[selected.key];
      const primary = company.symbol === matrix.primary_symbol;
      return <div key={company.symbol} className="chart-row">
        <span>{primary ? "★ " : ""}{company.symbol}</span>
        <div><MetricBar raw={raw} scale={scale} tone={primary ? "selected" : "reference"} /></div>
        <b>{formatMetricCell(raw, selected.unit)}</b>
      </div>;
    })}
  </figure></details>;
}

export function ComparePage() {
  const navigate = useNavigate();
  const launchContinuous = useLaunchContinuousTopic();
  const [searchParams, setSearchParams] = useSearchParams();
  const initialPrimary = (searchParams.get("primary") || "NVDA").trim().toUpperCase();
  const initialPeers = (searchParams.get("peers") || "")
    .split(",")
    .map((s) => s.trim().toUpperCase())
    .filter(Boolean);

  const [primary, setPrimary] = useState<string>(initialPrimary);
  const [symbols, setSymbols] = useState<string[]>(
    initialPeers.length > 0 ? Array.from(new Set([initialPrimary, ...initialPeers])) : [initialPrimary, "AMD", "AVGO", "INTC", "TSM"],
  );
  const [editing, setEditing] = useState(false);
  const [tickerInput, setTickerInput] = useState("");
  const [groupNameInput, setGroupNameInput] = useState("");
  const [excludeNonComparable, setExcludeNonComparable] = useState(true);
  const [follow, setFollow] = useState<"launch" | "watch" | "brief" | null>(null);
  const briefCard = useRef<HTMLElement>(null);
  const [autoTrackContinuous, setAutoTrackContinuous] = useState(false);
  const [matrix, setMatrix] = useState<PeerComparisonMatrix | null>(null);
  const resultPage = useRef<HTMLDivElement>(null);
  // The submit button can be a screen below the top in landscape. Start the
  // newly loaded comparison at its heading, without resetting local switches.
  useLayoutEffect(() => {
    const scroll = resultPage.current?.closest(".tool-scroll");
    if (matrix && scroll) scroll.scrollTop = 0;
  }, [matrix]);

  const suggest = usePeerSuggest(primary);
  const compareMutation = usePeerCompare();
  const briefMutation = usePeerAttributionBrief();
  const watchMutation = usePeerRelativeWatch();
  const followBusy = launchContinuous.isPending || watchMutation.isPending || briefMutation.isPending;
  useEffect(() => {
    if (briefMutation.data) briefCard.current?.scrollIntoView?.({block: "center"});
  }, [briefMutation.data]);
  const createGroupMutation = useCreatePeerGroup();
  const deleteGroupMutation = useDeletePeerGroup();

  useEffect(() => {
    if (initialPeers.length > 0 && !matrix && !compareMutation.isPending) {
      if (new Set([initialPrimary, ...initialPeers]).size > 6) {
        showToast("一次最多选择 6 家公司，请移除多余代码。", { tone: "error" });
        return;
      }
      compareMutation.mutate(
        {
          primary_symbol: initialPrimary,
          symbols: Array.from(new Set([initialPrimary, ...initialPeers])),
          exclude_non_comparable_from_median: excludeNonComparable,
        },
        { onSuccess: (data) => { setMatrix(data); setEditing(false); } },
      );
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);



  function runCompare(nextPrimary = primary, nextSymbols = symbols, nextExclude = excludeNonComparable) {
    const clean = Array.from(new Set([nextPrimary, ...nextSymbols].map((s) => s.trim().toUpperCase()).filter(Boolean)));
    if (clean.length > 6) {
      showToast("一次最多选择 6 家公司，请移除多余代码。", { tone: "error" });
      return;
    }
    const [primarySymbol, ...peers] = clean;
    if (!primarySymbol || peers.length === 0) {
      showToast("请至少选择 2 家公司进行同业对比。", { tone: "error" });
      return;
    }
    setMatrix(null);
    setAutoTrackContinuous(false);
    setPrimary(primarySymbol);
    setSymbols(clean);
    setSearchParams({ primary: primarySymbol, peers: peers.join(",") }, { replace: true });
    briefMutation.reset();
    compareMutation.mutate(
      {
        primary_symbol: primarySymbol,
        symbols: clean,
        exclude_non_comparable_from_median: nextExclude,
      },
      {
        onSuccess: (data) => { setMatrix(data); setEditing(false); },
        onError: (err) => showToast(`对比失败：${err.message}`, { tone: "error" }),
      },
    );
  }

  function handleAddTicker() {
    const clean = tickerInput.trim().toUpperCase();
    if (!clean) return;
    if (symbols.includes(clean)) {
      setTickerInput("");
      return;
    }
    if (symbols.length >= 6) {
      showToast("单次横评最多支持 6 家标的。", { tone: "error" });
      return;
    }
    setMatrix(null);
    setAutoTrackContinuous(false);
    if (!symbols.length) setPrimary(clean);
    setSymbols([...symbols, clean]);
    setTickerInput("");
  }

  function handleRemoveTicker(sym: string) {
    const next = symbols.filter((s) => s !== sym);
    setMatrix(null);
    setAutoTrackContinuous(false);
    setSymbols(next);
    if (!next.length) setPrimary("");
    const [nextPrimary] = next;
    if (sym === primary && nextPrimary) {
      setPrimary(nextPrimary);
    }
  }

  function handleSaveGroup() {
    const name = groupNameInput.trim();
    if (!name || symbols.length < 2) {
      showToast("请输入组名并确保至少有 2 个标的。", { tone: "error" });
      return;
    }
    createGroupMutation.mutate(
      { name, symbols },
      {
        onSuccess: () => {
          setGroupNameInput("");
          showToast(`已保存同业组「${name}」`);
        },
        onError: (err) => showToast(`保存失败：${err.message}`, { tone: "error" }),
      },
    );
  }

  return (
    <div ref={resultPage} className="peer-page" data-picker={!matrix || editing || undefined}>
      <header className="peer-header">
        <div>
          <h1 className="peer-title">同业横评</h1>
          {!matrix ? <p className="peer-subtitle">选择 2–6 家美股公司。基础对比不消耗模型额度。</p> : null}
        </div>
        {matrix && <div className="peer-selection">
          <button type="button" className="link" aria-expanded={editing} onClick={() => setEditing(!editing)}>{editing ? "收起配置" : "修改公司"}</button>
          {!editing && <Menu trigger={<Icon name="more" />} triggerClassName="icon-btn" label="更多横评操作" items={[
            {key:"launch", label:"转为持续研究", afterClose:true, disabled:followBusy || !matrix.companies.length || matrix.companies.length > 6,
              onSelect:() => { launchContinuous.reset(); setAutoTrackContinuous(false); setFollow("launch"); }},
            {key:"watch", label:"监控估值偏离", afterClose:true, disabled:followBusy, onSelect:() => { watchMutation.reset(); setFollow("watch"); }},
            {key:"brief", label:"生成 AI 简评", afterClose:true, disabled:followBusy, onSelect:() => setFollow("brief")},
          ]} />}
        </div>}
      </header>
      {!matrix || editing ? <>
      <fieldset className="peer-controls-card" disabled={compareMutation.isPending} aria-label="选择比较公司">
        <details className="peer-companies" open={editing || symbols.length > 6 || symbols.length < 2}>
          <summary><strong className="peer-expanded">比较公司</strong><strong className="peer-collapsed">{primary} 与 {Math.max(0, symbols.length - 1)} 家公司</strong>
            <span>{symbols.filter(symbol => symbol !== primary).join(" · ") || "添加对比公司"}</span>
          </summary>
        <div className="peer-chip-row">
          {symbols.map((sym) => (
            <span key={sym} className={`peer-chip${sym === primary ? " peer-chip-primary" : ""}`}>
              <button type="button" aria-pressed={sym === primary} className="peer-chip-btn" onClick={() => { setMatrix(null); setAutoTrackContinuous(false); setPrimary(sym); }}>
                {sym}{sym === primary && <span>主公司</span>}
              </button>
              <button
                type="button"
                className="peer-chip-remove"
                aria-label={`移除 ${sym}`}
                onClick={() => handleRemoveTicker(sym)}
              >
                <Icon name="close" size={16} />
              </button>
            </span>
          ))}
          <form
            className="peer-add-form"
            onSubmit={(e) => {
              e.preventDefault();
              handleAddTicker();
            }}
          >
            <input
              className="peer-input"
              value={tickerInput}
              onChange={(e) => setTickerInput(e.target.value)}
              placeholder="添加美股代码如 MSFT"
              maxLength={12}
              aria-label="添加美股代码"
            />
            <button type="submit" className="btn">添加</button>
          </form>
        </div>

        </details>
        {suggest.isError ? <div role="status">行业预设加载失败，可以直接输入代码。</div> : null}
        {suggest.data?.curated_groups.length ? <div className="peer-presets-row">
          <span className="peer-label">行业预设：</span>
          {(suggest.data?.curated_groups ?? []).slice(0, 8).map((g) => (
            <button
              key={g.group_id}
              type="button"
              className="peer-preset-btn"
              onClick={() => runCompare(g.symbols[0], g.symbols)}
            >
              {g.name}
            </button>
          ))}
        </div> : null}

        {(suggest.data?.user_groups ?? []).length > 0 ? (
          <div className="peer-presets-row">
            <span className="peer-label">我的分组：</span>
            {suggest.data!.user_groups.map((ug) => (
              <span key={ug.group_id} className="peer-user-group">
                <button
                  type="button"
                  className="peer-preset-btn"
                  onClick={() => runCompare(ug.symbols[0], ug.symbols)}
                >
                  {ug.name} ({ug.symbols.join("/")})
                </button>
                <button
                  type="button"
                  className="peer-chip-remove"
                  aria-label={`删除 ${ug.name}`}
                  onClick={() => deleteGroupMutation.mutate(ug.group_id)}
                >
                  <Icon name="close" size={16} />
                </button>
              </span>
            ))}
          </div>
        ) : null}

        <div className="peer-options-row">
          <label className="peer-toggle">
            <span>仅用可比公司计算中位数</span>
            <span className="switch"><input
              type="checkbox" role="switch"
              checked={excludeNonComparable}
              onChange={(e) => {
                const nextVal = e.target.checked;
                setExcludeNonComparable(nextVal);
                if (matrix) runCompare(primary, symbols, nextVal);
              }}
            /><span /></span>
          </label>

        </div>
      </fieldset>
        <div className="peer-header-actions">
          <button
            type="button"
            className={matrix ? "btn" : "btn primary"}
            disabled={compareMutation.isPending || symbols.length < 2}
            onClick={() => runCompare()}
          >
            {compareMutation.isPending ? "拉取并计算中…" : "开始同业对比"}
          </button>
        </div>
        <div className="peer-save">
          <details><summary>保存自定义分组</summary><div className="peer-save-group">
            <input
              className="peer-input"
              value={groupNameInput}
              onChange={(e) => setGroupNameInput(e.target.value)}
              aria-label="自定义分组名称" placeholder="分组名称"
              maxLength={60}
            />
            <button
              type="button"
              className="btn"
              disabled={createGroupMutation.isPending || !groupNameInput.trim()}
              onClick={handleSaveGroup}
            >
              保存分组
            </button>
          </div></details>
        </div>
      </> : null}

      {matrix ? (
        <>
          {matrix.symbol_results?.some((member) => member.status !== "ok" || member.gaps?.length) ? (
            <section className="peer-warnings-box" aria-label="标的纳入情况">
              {matrix.symbol_results.filter((member) => member.status !== "ok" || member.gaps?.length).map((member) => (
                <p key={member.symbol} className="peer-warning">
                  <strong>{member.symbol}</strong>{" "}
                  {member.status === "duplicate"
                    ? `与 ${member.duplicate_of ?? "已有标的"} 对应同一发行人，本次合并统计`
                    : member.status === "ok"
                      ? member.gaps.map((gap) => PEER_MEMBER_GAPS[gap] ?? "部分资料未核实").join("；")
                      : (PEER_MEMBER_GAPS[member.reason ?? ""] ?? "本次缺少可比资料，未纳入统计")}
                </p>
              ))}
            </section>
          ) : null}

          {matrix.bank_metric_sample_counts && matrix.bank_peer_medians ? (
            <p className="peer-footnote">
              同行 P/TBV 中位数 {formatMetricCell(matrix.bank_peer_medians.p_to_tbv_primary, "x")}
              {" · "}有效样本 {matrix.bank_metric_sample_counts.p_to_tbv_primary ?? 0}
              {matrix.symbol_results?.length ? `/${matrix.symbol_results.length}` : ""}
            </p>
          ) : null}

          {matrix.comparability_warnings.length > 0 ? (
            <section className="peer-warnings-box" aria-label="可比性告警">
              {matrix.comparability_warnings.map((w, idx) => (
                <div key={`${w.code}-${idx}`} className={`peer-warning peer-warning-${w.severity}`}>
                  <strong>[{w.code}]</strong> {w.message}
                </div>
              ))}
            </section>
          ) : null}

          <ComparisonTable key={matrix.comparison_id} matrix={matrix} />
          <PeerChart matrix={matrix} />
          <section className="peer-summary-strip">
            <div className="peer-summary-main">
              <strong>{matrix.primary_symbol} 在同业中的位置</strong>
              <span>{matrix.primary_coordinate_summary}</span>
            </div>
          </section>

          {briefMutation.data ? (
            <section className="peer-brief-card" ref={briefCard}>
              <h2>AI 同业简评</h2>
              {briefMutation.data.verified_metric_count < briefMutation.data.total_cited_metric_count &&
                <div className="health-warn">{briefMutation.data.total_cited_metric_count - briefMutation.data.verified_metric_count} 个引用数字尚未核实</div>}
              <p className="peer-brief-text">{briefMutation.data.summary}</p>
              <p className="peer-brief-text">{briefMutation.data.valuation_vs_fundamentals}</p>
              {briefMutation.data.relative_risks.length > 0 ? (
                <ul className="peer-brief-risks">
                  {briefMutation.data.relative_risks.map((r, i) => (
                    <li key={i}>{r}</li>
                  ))}
                </ul>
              ) : null}
              <details>
                <summary>核验与用量</summary>
                引用数字已核验 {briefMutation.data.verified_metric_count}/{briefMutation.data.total_cited_metric_count}
                {briefMutation.data.model_used ? ` · ${briefMutation.data.model_used}` : ""}
                {briefMutation.data.tokens_used > 0 ? ` · ${briefMutation.data.tokens_used} tokens` : ""}
              </details>
            </section>
          ) : null}

          {matrix.reverse_dcf_assumptions ? <p className="peer-footnote">{matrix.reverse_dcf_assumptions}</p> : null}
          {follow === "launch" && <TaskPanel title="持续研究" action="创建" busy={launchContinuous.isPending}
            onClose={() => setFollow(null)} onSubmit={() => {
              const syms = matrix.companies.map((c) => c.symbol);
              const manualPrices: Record<string, string> = {};
              for (const c of matrix.companies) {
                if (c.price_usd && c.price_source === "manual") manualPrices[c.symbol] = c.price_usd;
              }
              launchContinuous.mutate(
                {
                  symbols: syms,
                  question: `对比 ${syms.join(" vs ")} 未来 12 个月投资价值`,
                  horizon_months: 12,
                  auto_track: autoTrackContinuous,
                  ...(Object.keys(manualPrices).length > 0 ? { manual_prices: manualPrices } : {}),
                },
                {
                  onSuccess: (res) => navigate("/research/" + encodeURIComponent(res.topic.topic_id) + (res.snapshot?.is_simulated ? "?snapshot=" + encodeURIComponent(res.snapshot.snapshot_id) : ""), { state: { fromWorkspace: true } }),
                },
              );
            }}>
            <p>对比 {matrix.companies.map(c => c.symbol).join("、")} 未来 12 个月的投资价值。</p>
            <div className="task-group">
              <label>持续跟踪披露与价格
                <span className="switch"><input type="checkbox" role="switch" checked={autoTrackContinuous}
                  onChange={event => setAutoTrackContinuous(event.target.checked)} /><span /></span>
              </label>
            </div>
            <p className="meta">{matrix.companies.some(c => c.price_usd && c.price_source === "manual")
              && "手填价格仅用于模拟。"}可能产生额外用量。</p>
            {launchContinuous.error && <p role="alert">{describeError(launchContinuous.error)}</p>}
          </TaskPanel>}
          {follow === "watch" && <TaskPanel title="监控估值偏离" action="开启" busy={watchMutation.isPending}
            onClose={() => setFollow(null)} onSubmit={() => {
              watchMutation.mutate(
                {
                  primary_symbol: matrix.primary_symbol,
                  symbols: matrix.companies.map((c) => c.symbol),
                  metric_key: "peer_reverse_dcf_spread_bps",
                  operator: "<=",
                  threshold_decimal: "1500",
                },
                {
                  onSuccess: () => { setFollow(null); showToast(`已开启 ${matrix.primary_symbol} 的估值监控`); },
                },
              );
            }}>
            <p>{matrix.primary_symbol} 相对同业的反向 DCF 估值偏离不高于 1,500 基点时提醒。</p>
            <p className="meta">对比公司 · {matrix.companies.map(c => c.symbol).join("、")}</p>
            {watchMutation.error && <p role="alert">{describeError(watchMutation.error)}</p>}
          </TaskPanel>}
          {follow === "brief" && <TaskPanel title="AI 同业简评" action="生成" busy={briefMutation.isPending}
            onClose={() => setFollow(null)} onSubmit={() => briefMutation.mutate({comparison_id: matrix.comparison_id},
              {onSuccess: () => setFollow(null)})}>
            <p>分析 {matrix.companies.map(c => c.symbol).join("、")} 的估值差异与风险。</p>
            <p className="meta">调用模型可能产生费用。</p>
            {briefMutation.error && <p role="alert">{describeError(briefMutation.error)}</p>}
          </TaskPanel>}
        </>
      ) : compareMutation.isError ? <p className="inline-error" role="alert">对比失败，请检查公司代码后重试。</p> : null}
      <details className="method-note"><summary>计算方法与数据口径</summary>
        {matrix ? <p>计算耗时 {matrix.elapsed_ms} ms · 缓存命中 {matrix.cache_hits}/{matrix.cache_hits + matrix.cache_misses}</p> : null}
        财务数据来自 SEC 结构化披露。可比公司采用美国会计准则和美元口径，排除不适用的金融公司。反向现金流折现默认使用 10% 折现率和 3% 永续增长率，具体以结果说明为准。AI 简评需另行生成。
      </details>
    </div>
  );
}

const groupedRows = (Object.keys(GROUP_TITLES) as MetricRowSpec["group"][]).map(group => ({
  group, rows: METRIC_ROWS.filter(row => row.group === group),
}));

function companyBasis(c: PeerCompanyMetrics) {
  return `${c.fiscal_period_label || c.period_basis} · ${c.accounting_standard}/${c.currency}`;
}

function CompanyHeading({ c, hideName = false, sharedBasis = false, sharedMissingPrice = false, sharedQuality = false }: {
  c: PeerCompanyMetrics; hideName?: boolean; sharedBasis?: boolean; sharedMissingPrice?: boolean; sharedQuality?: boolean;
}) {
  return <>
    {(!hideName || !sharedQuality && c.quality_light !== "green") && <div className="peer-th-sym">
      {!hideName && <span>{c.symbol}</span>}
      {!sharedQuality && c.quality_light !== "green" && <span className={QUALITY_BADGE[c.quality_light].cls}>
        {QUALITY_BADGE[c.quality_light].label}
      </span>}
    </div>}
    {!sharedBasis && <div className="peer-th-sub">{companyBasis(c)}</div>}
    {!sharedMissingPrice && <div className="peer-th-sub">
      {c.price_usd != null ? `$${c.price_usd}${c.price_as_of_date ? ` (${c.price_as_of_date})` : ""}` : "无行情"}
    </div>}
  </>;
}

function comparisonGroups(matrix: PeerComparisonMatrix, primary: PeerCompanyMetrics, peer?: PeerCompanyMetrics) {
  return groupedRows.map(({group, rows}) => {
    // Only move rows with no information on either side. Zero is a reported value.
    const missing = rows.filter(({key, unit}) =>
      formatMetricCell(primary[key], unit) === "—" && primary.ranks[key] === undefined && primary.vs_median[key] == null &&
      formatMetricCell(peer ? peer[key] : matrix.peer_medians[key], unit) === "—" &&
      (peer ? peer.ranks[key] === undefined && peer.vs_median[key] == null : matrix.peer_metric_sample_counts?.[key] === undefined));
    return { group, missing, visible: rows.filter(row => !missing.includes(row)) };
  });
}

function MissingMetrics({ groups, title }: { groups: ReturnType<typeof comparisonGroups>; title: string }) {
  const unavailable = groups.filter(({ missing }) => missing.length > 0);
  if (!unavailable.length) return null;
  return <section className="pair-unavailable" aria-label={title}>
    <details className="pair-missing">
      <summary>{title} · {unavailable.reduce((n, item) => n + item.missing.length, 0)} 项</summary>
      {unavailable.map(({ group, missing }) => (
        <p key={group}>
          <strong>{GROUP_TITLES[group]}</strong>
          {missing.map(row => row.label).join("、")}
        </p>
      ))}
    </details>
  </section>;
}

function pairDifference(a: number, b: number, unit: MetricRowSpec["unit"], left: string, right: string) {
  if (a === b) return "两者相同";
  const high = a > b ? left : right;
  const low = a > b ? right : left;
  const difference = Math.abs(a - b);
  const compact = (n: number) => n.toLocaleString("zh-CN", { maximumFractionDigits: 2 });
  if (unit === "$B") {
    if (Math.min(a, b) > 0) {
      const ratio = Math.max(a, b) / Math.min(a, b);
      if (ratio >= 1.1 && ratio < 1000) {
        const qualifier = Number.isInteger(ratio * 100) ? "是" : "约为";
        return `${high} ${qualifier} ${low} 的 ${compact(ratio)} 倍`;
      }
    }
    const amount = difference >= 1e8 ? compact(difference / 1e8) + " 亿" : difference >= 1e4 ? compact(difference / 1e4) + " 万" : compact(difference);
    return `${high} 高出 ${amount}美元`;
  }
  const suffix = unit === "%" || unit === "pp" ? " 个百分点" : unit === "x" ? " 倍" : "";
  return `${high} 高出 ${difference < .005 ? "不足 0.01" : compact(difference)}${suffix}`;
}

function comparisonLimit(matrix: PeerComparisonMatrix, primary: PeerCompanyMetrics, peer?: PeerCompanyMetrics) {
  const companies = peer ? [primary, peer] : [primary];
  if (companies.some(c => c.is_financial_gated || c.is_comparable_for_median === false || c.non_comparable_reasons?.length))
    return "含不可比公司，仅列原值";
  if (matrix.comparability_warnings.some(w => w.severity === "error" &&
      (!w.symbols.length || companies.some(c => w.symbols.includes(c.symbol))))) return "存在可比性限制，仅列原值";
  if (companies.some(c => c.period_basis === "partial")) return "期间不完整，仅列原值";
  if (peer && (primary.currency !== peer.currency || primary.accounting_standard !== peer.accounting_standard ||
    primary.period_basis !== peer.period_basis)) return "财务口径不同，仅列原值";
  if (peer && primary.period_end_date && peer.period_end_date && primary.period_end_date !== peer.period_end_date)
    return `财报截止日不同（${primary.period_end_date} 与 ${peer.period_end_date}），仅列原值`;
  return null;
}

function PeerRank({company, metric}: { company:PeerCompanyMetrics; metric:keyof PeerCompanyMetrics }) {
  const rank = company.ranks[metric];
  const delta = company.vs_median[metric];
  if (rank == null && delta == null) return null;
  return <small className="peer-cell-meta">{[rank != null && `#${rank}`, delta != null && `较中位数 ${delta}`].filter(Boolean).join(" · ")}</small>;
}

function PairMetric({ primary, peer, matrix, spec, limit }: {
  primary: PeerCompanyMetrics; peer: PeerCompanyMetrics | undefined; matrix: PeerComparisonMatrix;
  spec: MetricRowSpec; limit: string | null;
}) {
  const {key, unit, label} = spec;
  const left = primary[key];
  const right = peer ? peer[key] : matrix.peer_medians[key];
  const a = plottingValue(left), b = plottingValue(right);
  const scale = extent([left, right]);
  const other = peer?.symbol ?? "中位数";
  const count = !peer ? matrix.peer_metric_sample_counts?.[key] : undefined;
  const differentPriceDates = (key === "market_cap_usd" || key === "enterprise_value_usd" || spec.group === "valuation")
    && primary.price_as_of_date && peer?.price_as_of_date && primary.price_as_of_date !== peer.price_as_of_date;
  const comparable = !limit && !differentPriceDates && a !== null && b !== null && count !== 0;
  return <div className="pair-metric">
    <dt>
      <span>{label.replace(" (USD)", "")}</span>
      {!limit && differentPriceDates && <span className="pair-limit">行情日期不同，仅列原值</span>}
      {comparable && <strong>{pairDifference(a, b, unit, primary.symbol, other)}</strong>}
    </dt>
    {[primary, peer].map((company, i) => {
      const raw = i ? right : left;
      return <dd key={company?.symbol ?? "median"}>
        <span>{company?.symbol ?? other}</span>
        {comparable ? <MetricBar raw={raw} scale={scale} tone={i ? "reference" : "selected"} /> : <span />}
        <b>{formatMetricCell(raw, unit)}</b>
        {company && plottingValue(raw) === null && <PeerRank company={company} metric={key} />}
        {i === 1 && count !== undefined && <small>{count} 个有效样本</small>}
      </dd>;
    })}
  </div>;
}

function ComparisonTable({ matrix }: { matrix: PeerComparisonMatrix }) {
  const narrow = useMedia("(max-width: 899px)");
  const [full, setFull] = useState(false);
  const primary = matrix.companies.find(c => c.symbol === matrix.primary_symbol);
  const others = matrix.companies.filter(c => c !== primary);
  const [symbol, setSymbol] = useState(others[0]?.symbol ?? "");
  const peer = others.find(c => c.symbol === symbol);
  const sharedBasis = Boolean(primary && peer && companyBasis(primary) === companyBasis(peer));
  const sharedMissingPrice = Boolean(primary && peer && primary.price_usd == null && peer.price_usd == null);

  const [showAll, setShowAll] = useState(false);
  const first = matrix.companies[0];
  const tableBasis = first && matrix.companies.every(c => companyBasis(c) === companyBasis(first)) ? companyBasis(first) : "";
  const noPrices = !!first && matrix.companies.every(c => c.price_usd == null);
  const groups = groupedRows.map(({ group, rows }) => {
    const missing = rows.filter(({ key, unit }) =>
      matrix.companies.every(c => formatMetricCell(c[key], unit) === "—" && c.ranks[key] === undefined && c.vs_median[key] == null) &&
      formatMetricCell(matrix.peer_medians[key], unit) === "—" && matrix.peer_metric_sample_counts?.[key] === undefined);
    return { group, missing, visible: narrow || showAll ? rows : rows.filter(row => !missing.includes(row)) };
  });
  const pair = primary && (!narrow || !full) ? comparisonGroups(matrix, primary, peer) : [];
  const limit = primary ? comparisonLimit(matrix, primary, peer) : null;
  const sharedQuality = primary && peer && primary.quality_light === peer.quality_light ? QUALITY_BADGE[primary.quality_light] : null;
  const sharedHeader = { sharedBasis, sharedMissingPrice, sharedQuality: !!sharedQuality };
  const tableQuality = first && matrix.companies.every(c => c.quality_light === first.quality_light)
    ? first.quality_light : null;
  const selector = <span className="pair-selector"><select aria-label="选择对照" value={symbol} onChange={event => setSymbol(event.target.value)}>
    {others.map(c => <option key={c.symbol} value={c.symbol}>{c.symbol}</option>)}
    <option value="">同业中位数</option>
  </select></span>;
  const qualityNotes = matrix.companies.filter(c => c.quality_notes?.length && (!narrow || full || c === primary || c === peer));
  const sharedNotice = (light: QualityLight | null) => {
    if (!light || light === "green" || (light === "yellow" && qualityNotes.length)) return null;
    return <span className={QUALITY_BADGE[light].cls}>
      {light === "yellow" ? "财务指标需留意" : light === "red" ? "财务指标警示" : "金融豁免"}
    </span>;
  };
  const highlights = primary && !narrow && !limit ? pair.flatMap(group => group.visible.filter(({key}) =>
    plottingValue(primary[key]) !== null && plottingValue(peer ? peer[key] : matrix.peer_medians[key]) !== null &&
    (peer || matrix.peer_metric_sample_counts?.[key] !== 0)
  ).slice(0,1)).slice(0,2) : [];
  const wrap = useRef<HTMLElement>(null);
  const [position, setPosition] = useState(0);
  const updatePosition = () => {
    const node = wrap.current;
    const col = node?.querySelector("th:nth-child(2)");
    if (node && col) setPosition(Math.round(node.scrollLeft / col.getBoundingClientRect().width));
  };
  return <>
    {narrow && primary ? <div className="peer-view">
      <Segmented inline label="比较视图" value={full ? "matrix" : "pair"}
        onChange={view => { setPosition(0); setFull(view === "matrix"); }}
        options={[{value:"pair",label:"两两对比"},{value:"matrix",label:"完整矩阵"}]} />
      {full && <span className="peer-footnote">— 缺失或不适用</span>}
    </div> : null}
    {qualityNotes.length > 0 && <details className="pair-notes" open={qualityNotes.some(c => c.quality_light === "red")}>
      <summary>需留意的财务指标</summary>
      {qualityNotes.map(c => <p key={c.symbol}><strong>{c.symbol}</strong> {c.quality_notes?.join("、")}</p>)}
    </details>}
    {narrow && primary && !full ? <section className="peer-pair" aria-label="两两对比">
      <div className="pair-head">
        <div><strong><span className="sr-only">主公司 </span>{primary.symbol}</strong><CompanyHeading c={primary} hideName {...sharedHeader} /></div>
        <div>
          {selector}
          {peer ? <CompanyHeading c={peer} hideName {...sharedHeader} /> : null}
        </div>
        {(sharedMissingPrice || sharedQuality) && <div className="pair-basis">
          {sharedNotice(sharedQuality ? primary.quality_light : null)}
          {sharedMissingPrice && <span>均无行情</span>}
        </div>}
        {limit && <span className="pair-limit">{limit}</span>}
      </div>
      {pair.map(({group, visible}) => visible.length > 0 && (
        <section key={group} aria-label={GROUP_TITLES[group]}>
          {visible.length > 1 && <h3>{GROUP_TITLES[group]}</h3>}
          <dl>{visible.map(spec => <PairMetric key={spec.key} primary={primary} peer={peer} matrix={matrix} spec={spec} limit={limit} />)}</dl>
        </section>
      ))}
      {sharedBasis && <div className="pair-unavailable pair-method">共同口径 · {companyBasis(primary)}</div>}
      <MissingMetrics groups={pair} title="双方均缺失或不适用" />
    </section> : <>
      {!narrow && primary && others.length > 0 && <section className="pair-highlights">
        <div><strong>{primary.symbol}</strong> 与 {selector} 对比</div>
        {limit ? <span className="pair-limit">{limit}</span> : highlights.length > 0 ?
          <dl>{highlights.map(spec => <PairMetric key={spec.key} primary={primary} peer={peer} matrix={matrix} spec={spec} limit={limit} />)}</dl>
          : <span>没有可直接比较的指标</span>}
      </section>}
      {narrow && <div className="matrix-location">{matrix.companies[position]?.symbol ?? "同业中位数"}　{position + 1} / {matrix.companies.length + 1}</div>}
      <div className="matrix-options">
        {sharedNotice(tableQuality)}
        <span>{[tableBasis, noPrices && "均无行情"].filter(Boolean).join(" · ")}</span>
        {!narrow && groups.some(g => g.missing.length) && <button type="button" className="link matrix-toggle" aria-expanded={showAll} onClick={() => setShowAll(!showAll)}>
          {showAll ? "仅看有数据的指标" : "显示全部指标"}
        </button>}
      </div>
      <section ref={wrap} onScroll={updatePosition} className="peer-table-wrap" tabIndex={0} aria-label="同业指标比较，可横向滚动">
        <table className="peer-table">
          <thead>
            <tr>
              <th scope="col" className="peer-col-metric">指标 / 口径</th>
              {matrix.companies.map((c) => (
                <th scope="col" key={c.symbol} className={c.symbol === matrix.primary_symbol ? "peer-col-primary" : ""}>
                  <CompanyHeading c={c} sharedQuality={!!tableQuality} sharedBasis={!!tableBasis} sharedMissingPrice={noPrices} />
                </th>
              ))}
              <th className="peer-col-median">同业中位数</th>
            </tr>
          </thead>
          <tbody>
            {groups.map(({ group, visible: rows }) => rows.length > 0 && (
              <Fragment key={group}>
                <tr className="peer-group-row">
                  <td colSpan={matrix.companies.length + 2}><span>{GROUP_TITLES[group]}</span></td>
                </tr>
                {rows.map((spec) => {
                  const kStr = String(spec.key);
                  const medVal = matrix.peer_medians[kStr];
                  return (
                    <tr key={kStr}>
                      <td className="peer-col-metric">{spec.label}</td>
                      {matrix.companies.map((c) => {
                        const rawVal = c[spec.key];
                        return (
                          <td
                            key={`${c.symbol}-${kStr}`}
                            className={c.symbol === matrix.primary_symbol ? "peer-col-primary" : ""}
                          >
                            <div className="peer-cell-val">{formatMetricCell(rawVal, spec.unit)}</div>
                            <PeerRank company={c} metric={spec.key} />
                          </td>
                        );
                      })}
                      <td className="peer-col-median">
                        {formatMetricCell(medVal, spec.unit)}
                        {matrix.peer_metric_sample_counts?.[kStr] !== undefined ? (
                          <div className="peer-cell-meta">
                            {matrix.peer_metric_sample_counts[kStr]} 个有效样本
                          </div>
                        ) : null}
                      </td>
                    </tr>
                  );
                })}
              </Fragment>
            ))}
          </tbody>
        </table>
      </section>
      {!narrow && <div className="matrix-legend">— 缺失或不适用</div>}
      {!narrow && !showAll && <MissingMetrics groups={groups} title="均缺失或不适用" />}
    </>}
  </>;
}
