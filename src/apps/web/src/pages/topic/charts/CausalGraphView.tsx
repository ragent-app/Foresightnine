import { Segmented } from "../../../ui/controls";
import type { ResearchV2 } from "@foresightnine/contracts";
import { useRef, useLayoutEffect, useId, useMemo, useState, type KeyboardEvent, type RefObject } from "react";
import {
  CAUSAL_CATEGORY_LABEL,
  CAUSAL_DIRECTION_LABEL,
  CAUSAL_STATUS_LABEL,
} from "../../../lib/copy";
import { Icon } from "../../../ui/icons";
import { computeCausalGraphLayout, type LayoutEdge, type LayoutNode } from "./causalGraphLayout";

export type GraphSelection =
  | { kind: "node"; id: string }
  | { kind: "edge"; index: number; anchor?: string }
  | null;

interface CausalGraphViewProps {
  graph: ResearchV2.CausalGraphSpec;
  title: string;
  onSelectClaim?: ((claimId: string) => void) | undefined;
  claimText?: ((claimId: string) => string | undefined) | undefined;
  svgRef?: RefObject<SVGSVGElement>;
  modal?: boolean;
  selection?: GraphSelection;
  onSelect?: (selection: GraphSelection) => void;
}

function handleEnterOrSpace(event: KeyboardEvent, action: () => void): void {
  if (event.key === "Enter" || event.key === " ") {
    event.preventDefault();
    action();
  }
}

export function CausalGraphView({
  graph,
  title,
  onSelectClaim,
  claimText,
  svgRef,
  modal = false,
  selection, onSelect,
}: CausalGraphViewProps) {
  const uid = useId().replace(/:/g, "");
  const layout = useMemo(() => computeCausalGraphLayout(graph), [graph]);
  const [local, setLocal] = useState<GraphSelection>(null);
  const selected = selection === undefined ? local : selection;
  const setSelected = onSelect ?? setLocal;
  // A fitted multi-column map makes text illegible on a phone. Start at native
  // label size and let the user explicitly choose an overview.
  const [zoom, setZoom] = useState(modal ? 1 : 0);
  const wrapper = useRef<HTMLDivElement>(null);
  const [needsPath, setNeedsPath] = useState(false);
  const [choice, setChoice] = useState<"path" | "map" | null>(null);
  const path = choice ? choice === "path" : needsPath;
  // Estimate the displayed label size, including both fit constraints. The
  // SVG stays mounted for export and for switching back to the same selection.
  useLayoutEffect(() => {
    const host = wrapper.current;
    if (!host || typeof ResizeObserver === "undefined") return;
    const measure = () => {
      if (!host.clientWidth) return;
      const scale = modal ? Math.min(host.clientWidth / layout.width, innerHeight * .44 / layout.height) : 1;
      const label = host.querySelector(".cg-node-label");
      const size = label ? parseFloat(getComputedStyle(label).fontSize) : 0;
      setNeedsPath(host.clientWidth < 600 || size * scale < 14);
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(host);
    window.addEventListener("resize", measure);
    return () => { observer.disconnect(); window.removeEventListener("resize", measure); };
  }, [layout, modal]);
  const viewport = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const box = viewport.current;
    if (!box || !modal || path) return;
    const active = box.querySelector(".is-selected");
    if (zoom && active) active.scrollIntoView?.({block:"nearest", inline:"center"});
    else if (!zoom) box.scrollLeft = box.scrollTop = 0;
  }, [zoom, modal, selected, path]);

  const selectedNode: LayoutNode | null =
    selected?.kind === "node" ? layout.nodeById.get(selected.id) ?? null : null;
  const selectedEdge: LayoutEdge | null =
    selected?.kind === "edge" ? layout.edges.find((e) => e.index === selected.index) ?? null : null;

  const relatedNodeClaimIds = useMemo(() => {
    if (!selectedNode) return [];
    const seen = new Set<string>();
    const ids: string[] = [];
    for (const item of layout.edges) {
      if (item.edge.from_id !== selectedNode.node.id && item.edge.to_id !== selectedNode.node.id) continue;
      for (const cid of item.edge.claim_ids ?? []) {
        if (seen.has(cid)) continue;
        seen.add(cid);
        ids.push(cid);
      }
    }
    return ids;
  }, [layout.edges, selectedNode]);

  const markerId = (dir: string, isSelected: boolean) =>
    isSelected ? `${uid}-arrow-selected` : `${uid}-arrow-${dir}`;

  const activateNode = (nodeId: string) => {
    setSelected({ kind: "node", id: nodeId });
  };

  const activateEdge = (item: LayoutEdge) => {
    setSelected({ kind: "edge", index: item.index });
    const claims = item.edge.claim_ids ?? [];
    if (!modal && claims.length === 1 && !item.edge.unverified_assumption) {
      onSelectClaim?.(claims[0]!);
    }
  };

  const renderClaimJumpButtons = (claimIds: readonly string[]) => {
    if (claimIds.length === 0) return null;
    return (
      <div className="cg-detail-claims">
        <span className="sr-only">关联结论</span>
        {claimIds.map((cid, idx) => {
          const text = claimText?.(cid);
          return (
            <button
              key={cid}
              type="button"
              className="cg-claim-btn"
              title={text || `跳转至结论 ${cid}`}
              onClick={() => onSelectClaim?.(cid)}
            >
              <span>{text ? `${text.slice(0, 26)}${text.length > 26 ? "…" : ""}` : `定位结论 #${idx + 1} (${cid})`}</span>
              <Icon name="chev" size={16} />
            </button>
          );
        })}
      </div>
    );
  };

  // Selecting an incoming branch should not move the reader to its other end.
  const anchor = selected?.kind === "edge" && selected.anchor === selectedEdge?.to.node.id
    ? selectedEdge?.to : selectedEdge?.from;
  const focus = selectedNode ?? anchor ?? layout.nodes[0];
  const branches = focus ? layout.edges.filter(edge => edge.from.node.id === focus.node.id || edge.to.node.id === focus.node.id) : [];
  const [query, setQuery] = useState("");
  const matches = layout.nodes.filter(({ node }) => node.label.toLowerCase().includes(query.trim().toLowerCase()));

  return (
    <div ref={wrapper} data-view={path ? "path" : "map"} className={`cg-wrap${modal ? " is-modal" : ""}`} data-chart-engine="causal-svg">
      <Segmented label="传导关系视图" value={path ? "path" : "map"} onChange={setChoice}
        options={[{ value:"path", label:"阅读路径" }, { value:"map", label:"完整关系图" }]} />
      {path && focus && <div className="path-reader">
        {layout.nodes.length > 6 && <input type="search" aria-label="搜索节点" placeholder="搜索节点" value={query}
          onChange={event => setQuery(event.target.value)} />}
        <select aria-label="选择路径起点" value={matches.includes(focus) ? focus.node.id : ""}
          onChange={event => { activateNode(event.target.value); setQuery(""); }}>
          <option disabled value="">{matches.length ? "选择节点" : "未找到匹配的节点"}</option>
          {matches.map(({node}) => <option key={node.id} value={node.id}>{node.label}</option>)}
        </select>
        <div className="path-heading">
          <span>{CAUSAL_CATEGORY_LABEL[focus.node.category]} · {CAUSAL_STATUS_LABEL[focus.node.status ?? "assumption"]}</span>
          {!matches.includes(focus) && <strong>{focus.node.label}</strong>}
          {focus.node.detail && <p>{focus.node.detail}</p>}
        </div>
        <div className="meta">{branches.length ? `相邻关系 · ${branches.length} 条` : "该节点没有相邻关系"}</div>
        {branches.map(item => {
          const { edge, from, to, index } = item;
          const neighbor = from.node.id === focus.node.id ? to : from;
          const unverified = edge.unverified_assumption || !edge.claim_ids?.length;
          return <section className="path-step" key={index} data-current={selectedEdge?.index === index}>
            <button type="button" aria-pressed={selectedEdge?.index === index}
              aria-label={[CAUSAL_DIRECTION_LABEL[edge.direction ?? "uncertain"], unverified ? "未核实假设" : "已关联引证", from.node.label + " → " + to.node.label].join(" · ")}
              onClick={() => setSelected({ kind: "edge", index, anchor: focus.node.id })}>
              <span>{CAUSAL_DIRECTION_LABEL[edge.direction ?? "uncertain"]} · {unverified ? "未核实假设" : "已关联引证"}</span>
              <strong>{from.node.id === to.node.id ? "回到 " + from.node.label
                : from.node.id === focus.node.id ? "→ " + to.node.label : "← " + from.node.label}</strong>
            </button>
            <p>{edge.relation}</p>
            {renderClaimJumpButtons(edge.claim_ids ?? [])}
            {neighbor.node.id !== focus.node.id && <button type="button" className="link" onClick={() => {
              activateNode(neighbor.node.id);
              setQuery("");
              wrapper.current?.querySelector<HTMLElement>(".path-reader select")?.focus();
            }} aria-label={"查看" + neighbor.node.label + "的关系"}>继续查看 <Icon name="chev" size={14} /></button>}
          </section>;
        })}
      </div>}
      {modal && <div className="graph-controls" role="group" aria-label="关系图缩放">
        <select aria-label="定位节点" value={selected?.kind === "node" ? selected.id : ""}
          onChange={e => activateNode(e.target.value)}>
          <option value="" disabled>定位节点</option>
          {graph.nodes.map(node => <option key={node.id} value={node.id}>{node.label}</option>)}
        </select>
        <div className="graph-zoom material">
          <button type="button" aria-label="缩小关系图" disabled={!zoom} onClick={() => setZoom(zoom - 1)}><Icon name="minus" /></button>
          <button type="button" aria-label="适配" title="适配" disabled={!zoom} onClick={() => setZoom(0)}><Icon name="maximize" /></button>
          <button type="button" aria-label="放大关系图" disabled={zoom === 3} onClick={() => setZoom(zoom + 1)}><Icon name="plus" /></button>
        </div>
      </div>}
      <div ref={viewport} className="cg-scroll" data-zoom={modal ? zoom : undefined}>
        <svg
          ref={svgRef}
          className="cg-svg"
          width={layout.width * Math.max(1, zoom)}
          height={layout.height * Math.max(1, zoom)}
          viewBox={`0 0 ${layout.width} ${layout.height}`}
          role="img"
          aria-label={`${title} 逻辑传导图`}
        >
          <title>{title}</title>
          <defs>
            {(["positive", "negative", "conditional", "uncertain", "selected"] as const).map((kind) => (
              <marker
                key={kind}
                id={`${uid}-arrow-${kind}`}
                viewBox="0 0 10 10"
                refX="8.5"
                refY="5"
                markerWidth="6.5"
                markerHeight="6.5"
                orient="auto-start-reverse"
              >
                <path d="M 0 1.5 L 9 5 L 0 8.5 z" className={`cg-arrow-head is-${kind}`} />
              </marker>
            ))}
          </defs>

          <g className="cg-edges">
            {layout.edges.map((item) => {
              const dir = item.edge.direction ?? "uncertain";
              const isSelected = selected?.kind === "edge" && selected.index === item.index;
              const isUnverified = Boolean(item.edge.unverified_assumption || (item.edge.claim_ids?.length ?? 0) === 0);
              const claimCount = item.edge.claim_ids?.length ?? 0;
              const edgeLabel = `${item.from.node.label} ${CAUSAL_DIRECTION_LABEL[dir] ?? dir} ${item.to.node.label}：${item.edge.relation}${isUnverified ? "（未核实假设）" : ""}`;
              const edgeClasses = [
                "cg-edge",
                `dir-${dir}`,
                isUnverified ? "is-unverified" : "is-verified",
                isSelected ? "is-selected" : "",
              ]
                .filter(Boolean)
                .join(" ");

              return (
                <g
                  key={`${item.edge.from_id}-${item.edge.to_id}-${item.index}`}
                  className={edgeClasses}
                  role="button"
                  tabIndex={0}
                  aria-label={edgeLabel}
                  aria-pressed={isSelected}
                  onClick={() => activateEdge(item)}
                  onKeyDown={(event) => handleEnterOrSpace(event, () => activateEdge(item))}
                >
                  <title>{edgeLabel}</title>
                  <path className="cg-edge-hit" d={item.path} fill="none" />
                  <path
                    className="cg-edge-line"
                    d={item.path}
                    fill="none"
                    markerEnd={`url(#${markerId(dir, isSelected)})`}
                  />
                  <g className="cg-edge-pill-group">
                    <rect
                      className="cg-edge-pill-bg"
                      x={item.labelX - 54}
                      y={item.labelY - 10}
                      width={108}
                      height={20}
                      rx={6}
                    />
                    <text
                      className="cg-edge-pill-text"
                      x={item.labelX}
                      y={item.labelY + 3.5}
                      textAnchor="middle"
                    >
                      {item.shortLabel}
                    </text>
                    {!isUnverified && claimCount > 0 ? (
                      <text
                        className="cg-edge-claim-count"
                        x={item.labelX}
                        y={item.labelY + 20}
                        textAnchor="middle"
                      >
                        {`引证 ${claimCount}`}
                      </text>
                    ) : isUnverified ? (
                      <text
                        className="cg-edge-unverified-tag"
                        x={item.labelX}
                        y={item.labelY + 20}
                        textAnchor="middle"
                      >
                        假设
                      </text>
                    ) : null}
                  </g>
                </g>
              );
            })}
          </g>

          <g className="cg-nodes">
            {layout.nodes.map((item) => {
              const status = item.node.status ?? "assumption";
              const catLabel = CAUSAL_CATEGORY_LABEL[item.node.category] ?? item.node.category;
              const statusLabel = CAUSAL_STATUS_LABEL[status] ?? status;
              const isSelected = selected?.kind === "node" && selected.id === item.node.id;
              const nodeClasses = [
                "cg-node",
                `cat-${item.node.category}`,
                `status-${status}`,
                isSelected ? "is-selected" : "",
              ]
                .filter(Boolean)
                .join(" ");
              const ariaLabel = `${catLabel} · ${item.node.label}（${statusLabel}）${item.node.detail ? `：${item.node.detail}` : ""}`;

              return (
                <g
                  key={item.node.id}
                  className={nodeClasses}
                  role="button"
                  tabIndex={0}
                  aria-label={ariaLabel}
                  aria-pressed={isSelected}
                  onClick={() => activateNode(item.node.id)}
                  onKeyDown={(event) => handleEnterOrSpace(event, () => activateNode(item.node.id))}
                >
                  <title>{ariaLabel}</title>
                  <rect
                    className="cg-node-box"
                    x={item.x}
                    y={item.y}
                    width={item.width}
                    height={item.height}
                    rx={10}
                  />
                  <text className="cg-node-cat" x={item.x + 10} y={item.y + 16}>
                    {catLabel}
                  </text>
                  {status !== "confirmed" ? (
                    <text className="cg-node-status" x={item.x + item.width - 10} y={item.y + 16} textAnchor="end">
                      {statusLabel}
                    </text>
                  ) : null}
                  {item.lines.map((line, lineIdx) => (
                    <text
                      key={lineIdx}
                      className="cg-node-label"
                      x={item.x + 10}
                      y={item.y + 34 + lineIdx * 16}
                    >
                      {line}
                    </text>
                  ))}
                </g>
              );
            })}
          </g>
        </svg>
      </div>
      <div className="cg-legend" aria-label="传导图图例">
        {[
          { show: graph.nodes.some(node => node.status === "confirmed"), kind: "confirmed", label: "已核实" },
          { show: graph.nodes.some(node => node.status !== "confirmed"), kind: "assumption", label: "假设" },
          { show: graph.edges.some(edge => edge.direction === "positive"), kind: "pos", label: "正向" },
          { show: graph.edges.some(edge => edge.direction === "negative"), kind: "neg", label: "负向" },
          { show: graph.edges.some(edge => !edge.direction || edge.direction === "conditional" || edge.direction === "uncertain"),
            kind: "cond", label: "条件或不确定" },
        ].map(({ show, kind, label }) => show && <span key={kind} className="cg-legend-item">
          <span className={`cg-swatch is-${kind}`} aria-hidden="true" />{label}
        </span>)}
      </div>

      <div className="cg-detail" aria-live="polite">
        {selectedNode ? (
          <div className="cg-detail-body">
            <div className="cg-detail-head">
              <span className="cg-detail-badge">
                {CAUSAL_CATEGORY_LABEL[selectedNode.node.category] ?? selectedNode.node.category}
              </span>
              <strong className="cg-detail-title">{selectedNode.node.label}</strong>
              <span className={`chart-badge ${selectedNode.node.status === "confirmed" ? "is-updated" : "is-proj"}`}>
                {CAUSAL_STATUS_LABEL[selectedNode.node.status ?? "assumption"] ?? selectedNode.node.status}
              </span>
            </div>
            {selectedNode.node.detail ? <p className="cg-detail-note">{selectedNode.node.detail}</p> : null}
            {layout.edges.filter(item => [item.edge.from_id, item.edge.to_id].includes(selectedNode.node.id)).map(item =>
              <button className="graph-path" type="button" key={item.index} onClick={() => setSelected({ kind: "edge", index: item.index, anchor: selectedNode.node.id })}>
                {item.from.node.label} → {item.to.node.label} · {CAUSAL_DIRECTION_LABEL[item.edge.direction ?? "uncertain"]}
              </button>)}
            {renderClaimJumpButtons(relatedNodeClaimIds)}
          </div>
        ) : selectedEdge ? (
          <div className="cg-detail-body">
            <div className="cg-detail-head">
              <span className="cg-detail-badge">
                {CAUSAL_DIRECTION_LABEL[selectedEdge.edge.direction ?? "uncertain"] ?? selectedEdge.edge.direction}
              </span>
              <strong className="cg-detail-title">
                {`${selectedEdge.from.node.label} → ${selectedEdge.to.node.label}`}
              </strong>
              {selectedEdge.edge.unverified_assumption || (selectedEdge.edge.claim_ids?.length ?? 0) === 0 ? (
                <span className="chart-badge is-proj">未核实假设</span>
              ) : (
                <span className="chart-badge is-updated">已关联引证</span>
              )}
            </div>
            <p className="cg-detail-note">{selectedEdge.edge.relation}</p>
            {renderClaimJumpButtons(selectedEdge.edge.claim_ids ?? [])}
          </div>
        ) : (
          <span className="meta">点选节点或连线查看条件<span className="chart-keys">，回车或空格选中</span></span>
        )}
      </div>
    </div>
  );
}
