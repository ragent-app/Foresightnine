import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useLaunchContinuousTopic } from "../api/continuous";
import { useCreateResearch } from "../api/queries";
import type { CreatedSource } from "../api/types";
import { formatDateTime } from "../lib/format";
import { Composer, type ComposerHandle, type ComposerToken } from "../ui/Composer";
import { useLayout } from "../ui/AppLayout";
import { Segmented } from "../ui/controls";
import { NetworkBanner, Toolbar } from "../ui/Toolbar";
import { describeError } from "./research/errors";
import { AddSourcesPanel, type AddSourceInitial } from "./research/AddSourcesPanel";
import { DEFAULT_OPTIONS, localInputToIso, optionsValid, runRequestFields, type RunOptions } from "./research/options";
import { optionTokens } from "./research/optionTokens";
import { ResearchSettingsPanel, type TopicFields } from "./research/ResearchSettingsPanel";

type HomePanel = { kind: "settings" } | { kind: "add"; initial?: AddSourceInitial } | null;

const DEPTH_CHOICES = [
  { value: "standard" as const, label: "标准研究（默认 · 省额度）" },
  { value: "deep_squad" as const, label: "专家深度小组（6阶段）" },
];

const NON_TICKER_WORDS = new Set(["A", "I", "AI", "AM", "AND", "ARE", "AS", "AT", "BE", "CEO", "CFO", "DCF", "EPS", "ETF", "FCF", "FOR", "FROM", "IN", "IS", "IT", "NYSE", "NASDAQ", "OF", "OR", "PE", "ROE", "SEC", "THE", "TO", "US", "USD", "VS", "WHAT", "WHICH", "WITH"]);

/** Route only explicit ticker questions that ask for a decision, never ordinary fact queries. */
export function continuousQuestionSymbols(question: string): string[] | null {
  const decision = /投资价值|值得(?:买|投资|持有|关注|优先)|买入|估值是否|股息.{0,8}(?:安全|可持续|稳定)|分红.{0,8}(?:安全|可持续|稳定)|(?:worth|attractive|good|better)\s+(?:buy|investment|investing)|(?:\bbuy\b|invest in|investment value)|(?:safe|safest|sustainable).{0,18}dividend|dividend.{0,24}(?:safe|safety|sustainable|sustainability)/i;
  if (!decision.test(question) || /深度|专家|deep\s+(?:research|analysis)|detailed\s+(?:research|analysis)/i.test(question)) return null;
  const symbols = Array.from(question.matchAll(/(?<![A-Za-z0-9])(?:\$[A-Za-z]{1,5}|[A-Z]{1,5})(?:\.[A-Z])?(?![A-Za-z0-9])/g), (match) => match[0]);
  const unique = [...new Set(symbols.filter((symbol) => !NON_TICKER_WORDS.has(symbol)).map(s => s.replace(/^\$/, "").toUpperCase()))];
  return unique.length ? unique : null;
}

/** Spec §4.2: the research home doubles as the new-research entry. */
export function HomePage() {
  const navigate = useNavigate();
  const create = useCreateResearch();
  const launchCompare = useLaunchContinuousTopic();
  const { setPanelOpen } = useLayout();
  const composerRef = useRef<ComposerHandle>(null);
  const [question, setQuestion] = useState("");
  const [topic, setTopic] = useState<TopicFields>({ asOf: "", scope: "" });
  const [options, setOptions] = useState<RunOptions>(DEFAULT_OPTIONS);
  const [panel, setPanel] = useState<HomePanel>(null);
  // Sources created before the topic exists; they become the topic's initial sources.
  const [staged, setStaged] = useState<CreatedSource[]>([]);
  const [compareOpen, setCompareOpen] = useState(false);
  const [compareSymbolsText, setCompareSymbolsText] = useState("JPM, BAC");
  const [compareHorizon, setCompareHorizon] = useState<number>(12);
  const [compareAutoTrack, setCompareAutoTrack] = useState<boolean>(false);
  const [compareManualPricesText, setCompareManualPricesText] = useState("");

  useEffect(() => {
    setPanelOpen(panel !== null);
    return () => setPanelOpen(false);
  }, [panel, setPanelOpen]);

  const tokens: ComposerToken[] = staged.map((source) => ({
    key: `source-${source.source_id}`,
    label: `资料：${source.title}`,
    removeLabel: `移除资料 ${source.title}`,
    onRemove: () => setStaged((list) => list.filter((item) => item.source_id !== source.source_id)),
  }));
  if (topic.asOf) tokens.push({ key: "asof", label: `截止 ${formatDateTime(localInputToIso(topic.asOf))}`, removeLabel: "移除截止时间", onRemove: () => setTopic({ ...topic, asOf: "" }) });
  if (topic.scope.trim()) tokens.push({ key: "scope", label: `范围：${topic.scope.trim()}`, removeLabel: "移除研究范围", onRemove: () => setTopic({ ...topic, scope: "" }) });
  tokens.push(...optionTokens(options, setOptions));

  const recognizedSymbols = options.depthTier === "standard" ? continuousQuestionSymbols(question) : null;
  const horizon = question.match(/(?<![0-9])(\d{1,3})\s*(个月|年|months?\b|years?\b)/i);
  const questionHorizon = horizon ? Number(horizon[1]) * (/年|year/i.test(horizon[2]!) ? 12 : 1) : compareHorizon;
  const [entryError, setEntryError] = useState<string | null>(null);
  const canSubmit = question.trim().length > 0 || staged.length > 0;
  const submit = () => {
    const text = question.trim();
    if (!canSubmit || create.isPending || launchCompare.isPending || !optionsValid(options)) return;
    const asOf = localInputToIso(topic.asOf);
    setEntryError(null);
    if (recognizedSymbols) {
      if (questionHorizon < 1 || questionHorizon > 120) {
        setEntryError("请指定 1 至 120 个月的研究期限。");
        return;
      }
      if (recognizedSymbols.length > 6) {
        setEntryError("一次最多研究 6 家公司，请调整问题中的代码。");
        return;
      }
      launchCompare.mutate({
        symbols: recognizedSymbols, question: text, horizon_months: questionHorizon, auto_track: compareAutoTrack,
        source_ids: staged.map((source) => source.source_id),
        ...(topic.scope.trim() ? { scope: topic.scope.trim() } : {}),
        ...(asOf ? { as_of: asOf } : {}), controls: runRequestFields(options),
      }, { onSuccess: (result) => navigate(`/research/${encodeURIComponent(result.topic.topic_id)}`) });
      return;
    }
    create.mutate(
      {
        // With sources and no question the backend asks for a document overview.
        input: {
          question: text,
          source_ids: staged.map((source) => source.source_id),
          ...(topic.scope.trim() ? { scope: topic.scope.trim() } : {}),
          ...(asOf ? { as_of: asOf } : {}),
        },
        run: runRequestFields(options),
      },
      { onSuccess: (result) => navigate(`/research/${encodeURIComponent(result.topic.topic_id)}`) },
    );
  };

  const handleLaunchCompare = (event: React.FormEvent) => {
    event.preventDefault();
    const syms = Array.from(
      new Set(
        compareSymbolsText
          .split(/[\s,，、/]+/)
          .map((s) => s.trim().toUpperCase())
          .filter(Boolean),
      ),
    );
    if (syms.length < 1 || syms.length > 6) {
      setEntryError("请输入 1–6 个美股代码。");
      return;
    }
    if (launchCompare.isPending || !optionsValid(options)) return;
    setEntryError(null);
    const manualPrices: Record<string, string> = {};
    for (const pair of compareManualPricesText.split(/[,\n，]+/)) {
      const m = pair.split(/[:=]/);
      if (m.length === 2) {
        const k = m[0]?.trim().toUpperCase();
        const v = m[1]?.trim();
        if (k && v) manualPrices[k] = v;
      }
    }
    const asOf = localInputToIso(topic.asOf);
    launchCompare.mutate(
      {
        symbols: syms,
        question: question.trim() || `对比 ${syms.join(" vs ")} 未来 ${compareHorizon} 个月投资价值`,
        horizon_months: compareHorizon,
        auto_track: compareAutoTrack,
        source_ids: staged.map((source) => source.source_id),
        ...(topic.scope.trim() ? { scope: topic.scope.trim() } : {}),
        controls: runRequestFields(options),
        ...(asOf ? { as_of: asOf } : {}),
        ...(Object.keys(manualPrices).length > 0 ? { manual_prices: manualPrices } : {}),
      },
      { onSuccess: (res) => navigate(`/research/${encodeURIComponent(res.topic.topic_id)}`) },
    );
  };

  return (
    <>
      <Toolbar scrolled={false} />
      <NetworkBanner />
      <div className="scroll" data-page="HomePage">
      <div className="home">
        <h1>你想研究什么？</h1>
        <div className="home-dock">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, marginBottom: 8, flexWrap: "wrap" }}>
            <Segmented
              inline
              label="研究深度"
              options={DEPTH_CHOICES}
              value={options.depthTier}
              onChange={(depthTier) => setOptions({ ...options, depthTier })}
            />
            <span style={{ fontSize: 12, opacity: 0.75 }}>
              {options.depthTier === "standard"
                ? "优先使用免费官方数据 + 单协调者综合"
                : "仅单家美股财报提问可直进 6 阶段买方小组"}
            </span>
          </div>
          <Composer
            ref={composerRef}
            variant="home"
            value={question}
            onChange={setQuestion}
            onSubmit={submit}
            onOpenSettings={() => setPanel({ kind: "settings" })}
            onAddSources={() => setPanel({ kind: "add" })}
            onDropFiles={(files) => { if (files[0]) setPanel({ kind: "add", initial: { tab: "file", file: files[0] } }); }}
            label="研究问题"
            placeholder={staged.length > 0 ? "写下问题；也可以直接开始，先概括这些资料" : "例如：分析 NVDA 最新季度财报，或先点击下方场景快捷开始"}
            submitLabel="开始研究"
            busy={create.isPending || launchCompare.isPending}
            canSubmit={canSubmit}
            tokens={tokens}
            error={entryError ?? (create.isError ? describeError(create.error) : launchCompare.isError ? describeError(launchCompare.error) : null)}
          />
          {recognizedSymbols ? (
            <div style={{ marginTop: 8, fontSize: 13 }}>
              <div>持续研究 · {recognizedSymbols.join("、")} · {questionHorizon} 个月</div>
              <label style={{ display: "flex", alignItems: "center", gap: 6 }}>
              <input type="checkbox" checked={compareAutoTrack} onChange={(event) => setCompareAutoTrack(event.target.checked)} />
              持续追踪这些公司的披露与价格变化
              </label>
            </div>
          ) : null}
        </div>
        <div className="examples" style={{ marginTop: 14 }}>
          <button
            type="button"
            className="link"
            onClick={() => {
              setQuestion("深度拆解 NVDA 最新季度财报，对比估值隐含预期与风险");
              composerRef.current?.focus();
            }}
          >
            1. 单股财报体检（如 NVDA / JPM）
          </button>
          <button
            type="button"
            className="link"
            onClick={() => setCompareOpen((v) => !v)}
          >
            2. 多股并排对比与持续追踪（如 JPM vs BAC）
          </button>
          <button
            type="button"
            className="link"
            onClick={() => setPanel({ kind: "add" })}
          >
            3. 上传研报 / 电话会纪要核验
          </button>
          <Link className="link" to="/compare">
            4. 同业财务估值筛查（0 Token）
          </Link>
          <Link className="link" to="/inbox">
            变化收件箱 →
          </Link>
        </div>

        {compareOpen ? (
          <form
            onSubmit={handleLaunchCompare}
            style={{
              marginTop: 14,
              padding: 14,
              borderRadius: 12,
              border: "1px solid var(--border, #e5e7eb)",
              maxWidth: 680,
              width: "100%",
              textAlign: "left",
            }}
          >
            <div style={{ fontWeight: 600, marginBottom: 8 }}>研究公司与比较投资价值</div>
            <div style={{ display: "grid", gap: 8 }}>
              <label style={{ fontSize: 13 }}>
                <span>输入 1–6 个美股代码（逗号/空格分隔）</span>
                <input
                  value={compareSymbolsText}
                  onChange={(e) => setCompareSymbolsText(e.target.value)}
                  placeholder="例如：JPM, BAC 或 NVDA, AMD"
                  style={{ width: "100%", marginTop: 4 }}
                />
              </label>
              <div style={{ display: "flex", gap: 12, flexWrap: "wrap", alignItems: "center" }}>
                <label style={{ fontSize: 13 }}>
                  <span>持有期（月） </span>
                  <select value={compareHorizon} onChange={(e) => setCompareHorizon(Number(e.target.value))}>
                    <option value={6}>6 个月</option>
                    <option value={12}>12 个月</option>
                    <option value={24}>24 个月</option>
                  </select>
                </label>
                <label style={{ fontSize: 13, display: "flex", alignItems: "center", gap: 6 }}>
                  <input
                    type="checkbox"
                    checked={compareAutoTrack}
                    onChange={(e) => setCompareAutoTrack(e.target.checked)}
                  />
                  <span>跟踪新披露与价格变化</span>
                </label>
              </div>
              <label style={{ fontSize: 12, opacity: 0.9 }}>
                <span>可选参考价（未配行情 Key 时可填，格式如 JPM:311.68, BAC:52.45）</span>
                <input
                  value={compareManualPricesText}
                  onChange={(e) => setCompareManualPricesText(e.target.value)}
                  placeholder="留空时按授权获取行情，缺价可在结果页补填"
                  style={{ width: "100%", marginTop: 4 }}
                />
              </label>
              <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                <button type="submit" className="btn primary" disabled={launchCompare.isPending}>
                  {launchCompare.isPending ? "正在拉取 SEC 与生成对比…" : "开始公司研究"}
                </button>
                <button type="button" className="btn plain" onClick={() => setCompareOpen(false)}>收起</button>
              </div>
              {entryError ? <span className="inline-error" role="alert">{entryError}</span> : null}
              {launchCompare.isError ? (
                <span className="inline-error" role="alert">{describeError(launchCompare.error)}</span>
              ) : null}
            </div>
          </form>
        ) : null}
      </div>
      </div>
      {panel?.kind === "settings" ? (
        <ResearchSettingsPanel
          mode="new"
          options={options}
          topic={topic}
          onApply={(nextOptions, nextTopic) => { setOptions(nextOptions); setTopic(nextTopic); }}
          onClose={() => setPanel(null)}
        />
      ) : null}
      {panel?.kind === "add" ? (
        <AddSourcesPanel
          asOfIso={localInputToIso(topic.asOf)}
          initial={panel.initial}
          onAdded={async (source) => { setStaged((list) => (list.some((item) => item.source_id === source.source_id) ? list : [...list, source])); }}
          onClose={() => setPanel(null)}
        />
      ) : null}
    </>
  );
}
