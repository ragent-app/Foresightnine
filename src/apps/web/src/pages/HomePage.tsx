import { ConfirmDialog } from "../ui/ConfirmDialog";
import { Menu } from "../ui/Menu";
import { Panel } from "../ui/Panel";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useLaunchContinuousTopic } from "../api/continuous";
import { useCreateResearch } from "../api/queries";
import { ChartNoAxesColumn, ChevronDown, ChevronRight, FileSearch } from "lucide-react";
import { hasResearchDraft, readDraft, saveDraft, freshDraft, type HomeDraft } from "./research/homeDraft";
import { researchRange, tickerCodes, trackingRequest, validateRange } from "./research/range";
import { RecentResearch } from "./research/RecentResearch";
import { useSession } from "../auth/session";
import { formatDateTime } from "../lib/format";
import { Composer, type ComposerHandle, type ComposerToken } from "../ui/Composer";
import { useLayout } from "../ui/AppLayout";
import { NetworkBanner, Toolbar } from "../ui/Toolbar";
import { describeError } from "./research/errors";
import { AddSourcesPanel, type AddSourceInitial } from "./research/AddSourcesPanel";
import { localInputToIso, optionsValid, runRequestFields, type RunOptions } from "./research/options";
import { optionTokens } from "./research/optionTokens";
import { ResearchSettingsPanel } from "./research/ResearchSettingsPanel";

type HomePanel = { kind: "range" } | { kind: "settings" } | { kind: "add"; initial?: AddSourceInitial } | null;

export { continuousQuestionSymbols } from "./research/range";

/** Spec §4.2: the research home doubles as the new-research entry. */
export function HomePage() {
  const navigate = useNavigate();
  const create = useCreateResearch();
  const launchCompare = useLaunchContinuousTopic();
  const { setPanelOpen, homeAction, startFresh } = useLayout();
  const homeRef = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const root = homeRef.current;
    if (!root) return;
    // Interpolate the vertical position independently of the navigation breakpoint.
    const place = () => root.style.setProperty("--home-progress", String(Math.max(0, Math.min(1, (innerWidth - 520) / 379))));
    place();
    window.addEventListener("resize", place);
    return () => window.removeEventListener("resize", place);
  }, []);
  const composerRef = useRef<ComposerHandle>(null);
  const session = useSession();
  const [draft, setDraft] = useState(startFresh ? freshDraft : readDraft);
  const { question, topic, options, staged, entry, autoTrack, prices } = draft;
  const [entryError, setEntryError] = useState<string | null>(null);
  const [panel, setPanel] = useState<HomePanel>(null);
  const patch = (changes: Partial<HomeDraft>) => {
    setEntryError(null);
    if (create.isError) create.reset();
    if (launchCompare.isError) launchCompare.reset();
    setDraft(prev => ({ ...prev, ...changes }));
  };
  const setOptions = (next: RunOptions) => patch({ options: next });
  useEffect(() => saveDraft(draft), [draft]);

  useEffect(() => {
    setPanelOpen(panel !== null);
    return () => setPanelOpen(false);
  }, [panel, setPanelOpen]);

  const tokens: ComposerToken[] = staged.map((source) => ({
    attachment: true,
    key: `source-${source.source_id}`,
    label: `资料：${source.title}`,
    removeLabel: `移除资料 ${source.title}`,
    onRemove: () => patch({ staged: staged.filter(item => item.source_id !== source.source_id) }),
  }));
  if (topic.asOf) tokens.push({ key: "asof", label: `截止 ${formatDateTime(localInputToIso(topic.asOf))}`, removeLabel: "移除截止时间", onRemove: () => patch({ topic: { ...topic, asOf: "" } }) });
  if (topic.scope.trim()) tokens.push({ key: "scope", label: `范围：${topic.scope.trim()}`, removeLabel: "移除研究范围", onRemove: () => patch({ topic: { ...topic, scope: "" } }) });
  tokens.push(...optionTokens(options, setOptions));

  const [clearOpen, setClearOpen] = useState(false);
  const { standard, detected, comparison, horizonMonths, selected, explicitMonths, lookback } = researchRange(draft);
  const hasDraft = hasResearchDraft(draft);
  const canSubmit = Boolean(question.trim() || staged.length || (comparison && selected.length));
  // Hold the submitted question separately from edits made during creation.
  const [nextText, setNextText] = useState("");
  const nextTextRef = useRef("");
  const origin = useRef<number>();
  const destination = useRef("");
  const updateNextText = (value: string) => {
    nextTextRef.current = value;
    setNextText(value);
    if (destination.current) {
      try { sessionStorage.setItem(destination.current, value); } catch { /* storage unavailable */ }
    }
  };
  const busy = create.isPending || launchCompare.isPending || create.isSuccess || launchCompare.isSuccess;
  const requestNew = () => {
    if (busy) return;
    if (hasDraft) setClearOpen(true);
    else composerRef.current?.focus();
  };
  useEffect(() => {
    if (!homeAction) return;
    homeAction.current = requestNew;
    return () => { homeAction.current = null; };
  });
  useEffect(() => {
    if (!startFresh) return;
    navigate("/research", { replace: true });
    composerRef.current?.focus();
  }, [startFresh, navigate]);
  const finish = (result: { topic: { topic_id: string }; snapshot?: { is_simulated: boolean; snapshot_id: string } }) => {
    destination.current = `research-draft:${session?.account.account_id ?? "anonymous"}:${result.topic.topic_id}`;
    if (nextTextRef.current) updateNextText(nextTextRef.current);
    saveDraft(null);
    const trial = result.snapshot?.is_simulated ? "?snapshot=" + encodeURIComponent(result.snapshot.snapshot_id) : "";
    navigate('/research/' + encodeURIComponent(result.topic.topic_id) + trial, {
      state: { composerBottom: homeRef.current?.querySelector(".composer")?.getBoundingClientRect().bottom },
    });
  };

  function submit() {
    if (!canSubmit || busy) return;
    if (!optionsValid(options)) {
      setPanel({ kind: "settings" });
      return;
    }
    origin.current = homeRef.current?.querySelector(".composer")?.getBoundingClientRect().bottom;
    // Load the reader while the write is in flight, without delaying it.
    void import("./TopicPage").catch(() => undefined);
    const text = question.trim();
    const asOf = localInputToIso(topic.asOf);
    const input = {
      source_ids: staged.map(source => source.source_id),
      ...(topic.scope.trim() ? { scope: topic.scope.trim() } : {}),
      ...(asOf ? { as_of: asOf } : {}),
    };
    setEntryError(null);
    if (!comparison) {
      create.mutate({ input: { ...input, question: text }, run: runRequestFields(options) }, { onSuccess: finish });
      return;
    }
    const result = validateRange(draft);
    if ("error" in result) return setEntryError(result.error);
    const { manual } = result;
    launchCompare.mutate({
      ...input, ...(draft.rangeConfirmed ? { range_confirmed: true } : {}), symbols: selected, horizon_months: horizonMonths, auto_track: autoTrack,
      question: text || `对比 ${selected.join(" vs ")} 未来 ${horizonMonths} 个月投资价值`,
      controls: runRequestFields(options),
      ...(Object.keys(manual).length ? { manual_prices: manual } : {}),
    }, { onSuccess: finish });
  }

  return (
    <>
      <Toolbar scrolled={false} showNew={false} title={<strong className="wordmark">ForesightNine</strong>} />
      <NetworkBanner />
      <div className="scroll" data-page="HomePage">
        <div ref={homeRef} className={busy ? "home sending" : hasDraft ? "home writing" : "home"}>
          {busy && <div className="pending-request">
            <div className="ask-wrap"><div className="ask" dir="auto">{question.trim() || (comparison
              ? `对比 ${selected.join(" vs ")} 未来 ${horizonMonths} 个月投资价值` : staged.map(item => item.title).join("、"))}</div></div>
            <span role="status" className="meta">正在提交研究…</span>
          </div>}
          <h1><span className="sun" aria-hidden="true" />今天想研究什么？</h1>
          <div className="prompts">
            {session ? <RecentResearch /> : null}
            <button type="button" onClick={() => {
              patch({ question: "对比微软和苹果最近两年的收入增速，核对财年口径与数据来源。" });
              composerRef.current?.focus();
            }}><ChartNoAxesColumn size={19} aria-hidden="true" />对比两家公司的收入增速</button>
            <button type="button" onClick={() => setPanel({ kind: "add" })}>
              <FileSearch size={18} aria-hidden="true" />核对一份年报里的数字
            </button>
          </div>
          <Composer
            ref={composerRef}
            variant={busy ? "dock" : "home"}
            fromBottom={busy ? origin.current : undefined}
            value={busy ? nextText : question}
            onChange={busy ? updateNextText : value => {
              const previous = tickerCodes(question);
              const next = tickerCodes(value);
              const changed = previous?.join() !== next?.join();
              patch({ question: value, ...(!value && entry === "question" ? { entry: "auto" } : {}), rangeConfirmed: false, ...(changed || trackingRequest(value) !== trackingRequest(question) ? { autoTrack: trackingRequest(value) } : {}) });
            }}
            onSubmit={submit}
            onOpenSettings={() => setPanel({ kind: "settings" })}
            onAddSources={() => setPanel({ kind: "add" })}
            onDropFiles={files => { if (!busy && files[0]) setPanel({ kind: "add", initial: { tab: "file", file: files[0] } }); }}
            label={busy ? "追问" : "研究问题"}
            placeholder={busy ? "继续追问…" : staged.length ? "写下问题，或直接概括资料" : "公司、行业或研究问题"}
            submitLabel="开始研究"
            busy={busy}
            addDisabled={busy}
            canSubmit={canSubmit}
            tokens={busy ? [] : tokens}
            controls={busy ? null : <Menu
              label="研究方式"
              trigger={<>{comparison ? "多股研究" : standard ? "标准研究" : "深度研究"}<ChevronDown size={15} aria-hidden="true" /></>}
              align="start"
              triggerClassName="mode-picker"
              items={[
                { key: "standard", selected: standard, label: "标准研究", onSelect: () => setOptions({ ...options, depthTier: "standard" }) },
                { key: "deep", selected: !standard, label: "深度研究", onSelect: () => setOptions({ ...options, depthTier: "deep_squad" }) },
                { key: "compare", label: "多股研究", onSelect: () => setPanel({ kind: "range" }) },
                { key: "settings", label: "研究设置", icon: "tune", onSelect: () => setPanel({ kind: "settings" }) },
                ...(hasDraft ? [{ key: "clear", label: "清空草稿", destructive: true, onSelect: () => setClearOpen(true) }] : []),
              ]}
            />}
            error={entryError ?? (create.isError ? describeError(create.error) : launchCompare.isError ? describeError(launchCompare.error) : null)}
          >
            {!busy && nextText && <span className="meta">已保留追问草稿 · <button type="button" className="link" onClick={() => {
              patch({ question: [question, nextText].filter(Boolean).join("\n") });
              updateNextText("");
            }}>合并到问题</button></span>}
            {busy ? null : comparison ? (
              <button className="range-summary" type="button" onClick={() => setPanel({ kind: "range" })}>
                <span>{selected.join(" · ") || "选择公司"} · {explicitMonths === null && draft.months === null ? "默认 " : ""}{horizonMonths} 个月 · 标准{lookback ? " · 回看 " + lookback + " 个月" : ""}{/(分红|股息|dividend)/i.test(question) && /投资价值|投资|估值|investment/i.test(question) ? " · 分红与投资价值" : ""}{autoTrack ? " · 持续追踪" : ""}{prices ? " · 价格试算" : ""}</span>
                <ChevronRight size={16} />
              </button>
            ) : !standard ? <p className="mode-note">深度研究适用于单家美股财报，可能消耗更多额度。{entry === "compare" ? "多股设置已保留，本轮不使用。" : ""}</p>
              : detected && entry === "question" ? <button type="button" className="range-summary" onClick={() => patch({ entry: "auto" })}>已仅研究原问题 · 恢复识别</button> : null}
          </Composer>
        </div>
      </div>
      {clearOpen ? <ConfirmDialog title="清空草稿？" description="问题、已选资料和本次研究设置都会清空。"
        onCancel={() => setClearOpen(false)} actions={[{ key: "clear", label: "清空草稿", tone: "danger", onSelect: () => {
          patch(freshDraft()); setClearOpen(false); setPanel(null);
          requestAnimationFrame(() => composerRef.current?.focus());
        } }]} /> : null}
      {panel?.kind === "range" ? <RangeEditor draft={draft} onClose={() => setPanel(null)}
        onApply={changes => { patch(changes); setPanel(null); }} /> : null}
      {panel?.kind === "settings" ? (
        <ResearchSettingsPanel
          mode="new"
          options={options}
          topic={topic}
          onApply={(nextOptions, nextTopic) => { patch({ options: nextOptions, topic: nextTopic }); }}
          onClose={() => setPanel(null)}
        />
      ) : null}
      {panel?.kind === "add" ? (
        <AddSourcesPanel
          asOfIso={localInputToIso(topic.asOf)}
          initial={panel.initial}
          onAdded={async (source) => { if (!staged.some(item => item.source_id === source.source_id)) patch({ staged: [...staged, { source_id: source.source_id, title: source.title }] }); }}
          onClose={() => setPanel(null)}
        />
      ) : null}
    </>
  );
}

function RangeEditor({ draft, onApply, onClose }: {
  draft: HomeDraft;
  onApply: (changes: Partial<HomeDraft>) => void;
  onClose: () => void;
}) {
  const [edited, setEdited] = useState<HomeDraft>(() => ({
    ...draft, entry: "compare", options: { ...draft.options, depthTier: "standard" },
  }));
  const [error, setError] = useState("");
  const { codes, explicitMonths, detected } = researchRange(edited);
  const change = (changes: Partial<HomeDraft>) => {
    setError("");
    setEdited(prev => ({ ...prev, ...changes }));
  };
  const apply = () => {
    const result = validateRange(edited);
    if ("error" in result) return setError(result.error);
    onApply({ entry: "compare", symbols: edited.symbols, months: edited.months,
      prices: edited.prices, autoTrack: edited.autoTrack, rangeConfirmed: edited.rangeConfirmed, options: edited.options });
  };
  return <Panel title="多股研究" onClose={onClose} footer={<button type="button" className="btn primary" onClick={apply}>{draft.options.depthTier === "deep_squad" ? "改用标准并应用" : "应用"}</button>}>
    <div className="comparison-input">
      {draft.options.depthTier === "deep_squad" && <p role="status">深度研究仅适用于单家美股财报。应用多股范围将改用标准研究，返回可保留原设置。</p>}
      <p>比较 1–6 家美股公司，使用标准研究。{!draft.months && explicitMonths === null ? "未指定期限时默认 12 个月。" : ""}</p>
      <label>美股代码<input aria-label="输入 1–6 个美股代码" placeholder="如 MSFT, AAPL" value={codes}
        onChange={e => change({ symbols: e.target.value, autoTrack: false, rangeConfirmed: false })} /></label>
      <label>持有期（月）<input type="number" min={1} max={120} value={edited.months ?? String(explicitMonths ?? 12)}
        onChange={e => change({ months: e.target.value })} /></label>
      {draft.question && <label className="track"><input type="checkbox" checked={edited.rangeConfirmed}
        onChange={e => change({ rangeConfirmed: e.target.checked })} />公司或期限识别有误，按上方范围研究</label>}
      <details open={edited.prices ? true : undefined}>
        <summary>手填价格仅用于试算，不改变真实判断</summary>
        <input aria-label="参考价" placeholder="例如 MSFT:400, AAPL:200" value={edited.prices} onChange={e => change({ prices: e.target.value })} />
      </details>
      <label className="track"><input type="checkbox" checked={edited.autoTrack}
        onChange={e => change({ autoTrack: e.target.checked })} />持续追踪这些公司的披露与价格变化</label>
      {error ? <div role="alert" className="inline-error">{error}</div> : null}
      {detected ? <button type="button" className="link" onClick={() => change({ symbols: null, months: null, autoTrack: trackingRequest(draft.question), rangeConfirmed: false })}>恢复识别结果</button> : null}
      {draft.entry === "compare" || detected ? <button type="button" className="link" onClick={() =>
        onApply({ entry: draft.question ? "question" : "auto", symbols: null, months: null, prices: "", autoTrack: false, rangeConfirmed: false })}>
        {detected ? "只研究原问题" : "退出多股研究"}{draft.prices || draft.autoTrack ? "（移除手动价格与追踪）" : ""}
      </button> : null}
    </div>
  </Panel>;
}
