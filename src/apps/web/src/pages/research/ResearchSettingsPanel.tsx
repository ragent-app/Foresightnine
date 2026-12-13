import { useId, useState } from "react";
import type { AvailableVersionSource } from "../../api/types";
import { formatDateTimeWithOffset } from "../../lib/format";
import { ineligibility, INELIGIBLE_TEXT, MAX_SOURCES_PER_RUN } from "../../lib/sources";
import { Disclosure, OptionalDate, Segmented } from "../../ui/controls";
import { Panel } from "../../ui/Panel";
import { BUDGET_FIELDS, budgetError, optionsValid, type RunOptions } from "./options";

const DEPTH = [
  { value: "standard" as const, label: "标准研究" },
  { value: "deep_squad" as const, label: "深度研究" },
];

export interface TopicFields {
  asOf: string;
  scope: string;
}

type Props =
  | { mode: "new"; options: RunOptions; topic: TopicFields; onApply: (options: RunOptions, topic: TopicFields) => void; onClose: () => void }
  | {
    mode: "topic"; options: RunOptions; asOfIso: string | null; scope: string; sources: readonly AvailableVersionSource[];
    onApply: (options: RunOptions) => void; onClose: () => void;
  };

/** Spec §4.6. On an existing topic the cutoff and scope are fixed at creation and read-only. */
export function ResearchSettingsPanel(props: Props) {
  const [options, setOptions] = useState<RunOptions>(props.options);
  const [topic, setTopic] = useState<TopicFields>(props.mode === "new" ? props.topic : { asOf: "", scope: "" });
  const ids = useId();
  const valid = optionsValid(options);

  const apply = () => {
    if (!valid) return;
    if (props.mode === "new") props.onApply(options, topic);
    else props.onApply(options);
    props.onClose();
  };

  return (
    <Panel
      title="研究设置"
      onClose={props.onClose}
      commit={<button type="button" className="btn primary" onClick={apply} disabled={!valid}>应用</button>}
    >
      <p className="run-summary sr-only" aria-live="polite">
        {options.depthTier === "standard" ? "标准研究" : "深度研究"} · {options.discover === "on" ? "联网搜索" : "关闭搜索"} · {options.autoFetch === "off" ? "关闭自动获取" : "自动获取官方资料"}
        {options.selectedSourceIds !== null ? ` · 已选 ${options.selectedSourceIds.length} 份资料` : ""}
      </p>
      <section className="run-depth" aria-label="研究深度">
        <Segmented label="研究深度模式" options={DEPTH} value={options.depthTier} onChange={(depthTier) => setOptions({ ...options, depthTier })} />
        {options.depthTier !== "standard" && <p className="note">适合单家美股财报，进一步核查盈利质量、估值与风险。</p>}
      </section>
      <div className="field">
        <label htmlFor={`${ids}-scope`}>研究范围与期望成果</label>
        {props.mode === "new" ? (
          <textarea id={`${ids}-scope`} value={topic.scope} maxLength={4000} onChange={(event) => setTopic({ ...topic, scope: event.target.value })} placeholder="例如：只看最近两个财年，输出一张对比表" />
        ) : (
          <textarea id={`${ids}-scope`} readOnly value={props.scope || "未设置"} />
        )}
      </div>
      <div className="field">
        <label htmlFor={`${ids}-asof`}>截止时间</label>
        {props.mode === "new" ? (
          <OptionalDate id={`${ids}-asof`} empty="不限" type="datetime-local" value={topic.asOf} onChange={(event) => setTopic({ ...topic, asOf: event.target.value })} />
        ) : (
          <input id={`${ids}-asof`} readOnly value={props.asOfIso ? formatDateTimeWithOffset(props.asOfIso) : "未设置"} />
        )}
        {props.mode === "topic" ? <span className="help">主题创建后，研究范围和截止时间不可修改。</span> :
          topic.asOf && <span className="help">仅用此前公开的资料。</span>}
      </div>
      <div className="list run-options">
        <div className="item">
          <div className="line"><span className="grow">联网搜索</span>
            <label className="switch">
              <input type="checkbox" role="switch" aria-label="联网搜索" checked={options.discover === "on"}
                onChange={(event) => setOptions({ ...options, discover: event.target.checked ? "on" : "off" })} />
              <span />
            </label>
          </div>
        </div>
        <div className="item">
          <div className="line"><span className="grow">自动获取官方资料</span>
            <label className="switch">
              <input type="checkbox" role="switch" aria-label="自动获取官方资料" checked={options.autoFetch === "auto"}
                onChange={(event) => setOptions({ ...options, autoFetch: event.target.checked ? "auto" : "off" })} />
              <span />
            </label>
          </div>
        </div>
      </div>
      {options.selectedSourceIds !== null && (props.mode !== "topic" || !props.sources.length) && <p className="note">已选 {options.selectedSourceIds.length} 份资料</p>}
      {props.mode === "topic" && props.sources.length > 0 ? (
        <SourceSelection search={options.discover === "on" && (!options.budget.searchCalls.trim() || Number(options.budget.searchCalls) > 0)}
          autoFetch={options.autoFetch === "auto" && options.selectedSourceIds?.length !== 0} sources={props.sources} asOfIso={props.asOfIso} selected={options.selectedSourceIds} onChange={(selectedSourceIds) => setOptions({ ...options, selectedSourceIds })} />
      ) : null}
      <Disclosure summary="预算（可选）" defaultOpen={BUDGET_FIELDS.some(({ key }) => options.budget[key] !== "")}>
        <div className="budget-list">
          {BUDGET_FIELDS.map((field) => {
            const error = budgetError(field.key, options.budget[field.key]);
            const id = `${ids}-${field.key}`;
            return (
              <div className="field budget-row" key={field.key}>
                <label htmlFor={id}>{field.label}</label>
                <input
                  id={id}
                  inputMode={field.decimal ? "decimal" : "numeric"}
                  placeholder={field.placeholder}
                  value={options.budget[field.key]}
                  aria-invalid={error ? true : undefined}
                  aria-describedby={error ? `${id}-err` : undefined}
                  onChange={(event) => setOptions({ ...options, budget: { ...options.budget, [field.key]: event.target.value } })}
                />
                {error ? <span className="err" id={`${id}-err`}>{error}</span> : null}
              </div>
            );
          })}
        </div>
        <p className="note">留空按提示处理，填 0 表示零额度。请求超时与服务商限制仍有效。</p>
      </Disclosure>
    </Panel>
  );
}

/** Which of the topic's sources the next turn reads; all eligible ones by default (null). */
function SourceSelection({ sources, asOfIso, selected, onChange, search, autoFetch }: {
  search: boolean;
  autoFetch: boolean;
  sources: readonly AvailableVersionSource[];
  asOfIso: string | null;
  selected: readonly string[] | null;
  onChange: (selected: readonly string[] | null) => void;
}) {
  const reasons = new Map(sources.map((source) => [source.source_id, ineligibility(source, asOfIso)]));
  const eligible = sources.filter((source) => reasons.get(source.source_id) === null).map((source) => source.source_id);
  const chosen = new Set(selected ?? eligible);
  const count = eligible.filter((id) => chosen.has(id)).length;
  const toggle = (id: string) => {
    const next = new Set(chosen);
    if (next.has(id)) next.delete(id); else next.add(id);
    const ids = eligible.filter((item) => next.has(item));
    onChange(ids.length === eligible.length ? null : ids);
  };
  return (
    <div className="field">
      <span className="lt">本轮读取的资料</span>
      <div className="list">
        {sources.map((source) => {
          const reason = reasons.get(source.source_id) ?? null;
          return (
            <label key={source.source_id} className={`item check-row${reason ? " off" : ""}`}>
              <input type="checkbox" checked={reason === null && chosen.has(source.source_id)} disabled={reason !== null} onChange={() => toggle(source.source_id)} />
              <span className="grow">
                <span>{source.title}</span>
                {reason ? <span className="meta">不会读取：{INELIGIBLE_TEXT[reason]}</span> : null}
              </span>
            </label>
          );
        })}
      </div>
      <span className="help">
        已选 {count} / {eligible.length} 份可读取的资料。
        {count === 0 && (autoFetch
          ? search ? "可搜索线索并尝试获取官方资料。" : "仅尝试获取官方资料。"
          : search ? "仅搜索线索，不自动获取原文。" : "本轮不会自动取材。")}
        {count > MAX_SOURCES_PER_RUN ? `每轮最多读取 ${MAX_SOURCES_PER_RUN} 份，超出的部分不会处理。` : ""}
      </span>
    </div>
  );
}
