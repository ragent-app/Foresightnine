import { Segmented } from "../../../ui/controls";
import type { ResearchV2 } from "@foresightnine/contracts";
import * as Dialog from "@radix-ui/react-dialog";
import {
  Component,
  Suspense,
  lazy,
  useCallback,
  useContext,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { saveBlob } from "../../../lib/download";
import { Menu } from "../../../ui/Menu";
import { Icon } from "../../../ui/icons";
import { DocumentLink } from "../DocumentLink";
import { TopicContext } from "../context";
import { CausalGraphView, type GraphSelection } from "./CausalGraphView";
import { ChartDataTable } from "./ChartDataTable";
import {
  exportPngFromDataUrl,
  exportSvgElement,
  formatChartCsv,
  periodComparison,
  useChartTheme,
  type ChartTheme,
} from "./chartTheme";
import type { ChartCanvasHandle } from "./PriceSeriesChart";

const LazyPriceSeriesChart = lazy(() => import("./PriceSeriesChart"));
const LazyEChartsCanvasChart = lazy(() => import("./EChartsCanvasChart"));

interface ChartCardProps {
  chart: ResearchV2.ResearchChart;
  onSelectProvenance?: (provenance: ResearchV2.ChartProvenance) => void;
  onSelectClaim?: (claimId: string) => void;
  sourceTitle?: (sourceId: string) => string;
}

type ViewMode = "chart" | "table";

class ChartErrorBoundary extends Component<
  { fallback: ReactNode; children: ReactNode },
  { hasError: boolean }
> {
  override state = { hasError: false };
  static getDerivedStateFromError(): { hasError: boolean } {
    return { hasError: true };
  }
  override render() {
    if (this.state.hasError) return this.props.fallback;
    return this.props.children;
  }
}

function safeFileSlug(title: string, chartId: string): string {
  const cleaned = title
    .trim()
    .replace(/[\\/:*?"<>|\s]+/g, "-")
    .replace(/-+/g, "-")
    .replace(/^-|-$/g, "")
    .slice(0, 48);
  return cleaned || chartId;
}

function ChartCanvasBody({
  chart,
  theme,
  size,
  canvasRef,
  sourceTitle,
  onSelectProvenance,
}: {
  chart: ResearchV2.ResearchChart;
  theme: ChartTheme;
  size: "card" | "modal";
  canvasRef: React.RefObject<ChartCanvasHandle>;
  sourceTitle: (sourceId: string) => string;
  onSelectProvenance: (provenance: ResearchV2.ChartProvenance) => void;
}) {
  const fallbackTable = (
    <ChartDataTable
      chart={chart}
      sourceTitle={sourceTitle}
      onSelectProvenance={onSelectProvenance}
    />
  );

  return (
    <ChartErrorBoundary fallback={fallbackTable}>
      <Suspense fallback={<div className="chart-skeleton">正在加载图表引擎…</div>}>
        {chart.chart_type === "price_series" ? (
          <LazyPriceSeriesChart
            ref={canvasRef}
            chart={chart}
            theme={theme}
            size={size}
            onSelectProvenance={onSelectProvenance}
          />
        ) : (
          <LazyEChartsCanvasChart
            ref={canvasRef}
            chart={chart}
            theme={theme}
            size={size}
            onSelectProvenance={onSelectProvenance}
          />
        )}
      </Suspense>
    </ChartErrorBoundary>
  );
}

// Some providers repeat the same scale beside the unit. Preserve all other
// qualifiers and source text, including scales that differ between axes.
function chartSubtitle(text: string) {
  return text.replace(/\b(millions|billions|thousands)（量级：\1）/gi, "$1")
    .replace(/\bUSD millions\b/g, "百万美元").replace(/\bUSD billions\b/g, "十亿美元")
    .replace(/(左轴|右轴)：percent\b/g, "$1：%");
}

export function ChartCard({
  chart,
  onSelectProvenance,
  onSelectClaim,
  sourceTitle: sourceTitleProp,
}: ChartCardProps) {
  const view = useContext(TopicContext);
  const theme = useChartTheme();
  const [mode, setMode] = useState<ViewMode>("chart");
  const points = useMemo(() => chart.chart_type === "price_series" || chart.chart_type === "causal_graph" ? []
    : (chart.series ?? []).flatMap(series => series.points.map(point => ({
      point, label: [point.x, series.name, point.display_value, (series.is_projected || point.is_projected) ? "推演" : ""].filter(Boolean).join(" · "),
    }))), [chart]);
  const [pinned, setPinned] = useState<ResearchV2.ChartPoint | null>(null);
  const pointIndex = pinned ? points.findIndex(item => item.point === pinned) : -1;
  const currentPoint = points[pointIndex];
  const [selection, setSelection] = useState<GraphSelection>(null);
  const [zoomOpen, setZoomOpen] = useState(false);
  const cardCanvasRef = useRef<ChartCanvasHandle>(null);
  const modalCanvasRef = useRef<ChartCanvasHandle>(null);
  const cardSvgRef = useRef<SVGSVGElement>(null);
  const modalSvgRef = useRef<SVGSVGElement>(null);

  const isCausalGraph = chart.chart_type === "causal_graph" && Boolean(chart.causal_graph);
  // Remove only system labels already conveyed by the chart and its badges.
  // Dates, provenance qualifiers and user-provided explanations stay intact.
  const paired = periodComparison(chart);
  const caption = chartSubtitle(chart.subtitle ?? "").split(" · ").filter(part => {
    if (chart.is_simulated && part === "【模拟数据】") return false;
    if (paired && chart.axes?.some(axis => part === chartSubtitle((axis.id === "right" ? "右轴：" : "左轴：") + axis.unit))) return false;
    if (!isCausalGraph) return true;
    if (/^(?:因果|逻辑)传导图(?:（\d+ 节点 \/ \d+ 条边）)?$/.test(part)) return false;
    return !chart.has_projected_points || !["含未核实假设或推演传导", "含未核实假设", "含已核实引证与未核实假设"].includes(part);
  }).join(" · ");

  const resolveSourceTitle = useMemo(
    () => sourceTitleProp ?? view?.sourceTitle ?? ((id: string) => id),
    [sourceTitleProp, view],
  );

  const claimById = useMemo(() => {
    const map = new Map<string, string>();
    for (const claim of view?.content.claims ?? []) {
      if (claim.claim_id) map.set(claim.claim_id, claim.text);
    }
    return map;
  }, [view?.content.claims]);

  const resolveClaimText = useCallback((claimId: string) => claimById.get(claimId), [claimById]);

  const handleSelectProvenance = useCallback(
    (prov: ResearchV2.ChartProvenance) => {
      setZoomOpen(false);
      if (onSelectProvenance) {
        onSelectProvenance(prov);
        return;
      }
      const range =
        prov.character_start != null && prov.character_end != null && prov.character_end > prov.character_start
          ? ([prov.character_start, prov.character_end] as const)
          : null;
      view?.openPanel({ kind: "reader", sourceId: prov.source_id, range });
    },
    [onSelectProvenance, view],
  );

  const handleSelectClaim = useCallback(
    (claimId: string) => {
      setZoomOpen(false);
      if (onSelectClaim) {
        onSelectClaim(claimId);
        return;
      }
      view?.gotoClaim(claimId);
    },
    [onSelectClaim, view],
  );

  const handleExportCsv = useCallback(() => {
    const csv = `\uFEFF${formatChartCsv(chart)}`;
    saveBlob(new Blob([csv], { type: "text/csv;charset=utf-8" }), `${safeFileSlug(chart.title, chart.chart_id)}.csv`);
  }, [chart]);

  const handleExportPng = useCallback(
    async (preferModal: boolean) => {
      const target = (preferModal ? modalCanvasRef.current : cardCanvasRef.current) ?? cardCanvasRef.current;
      const dataUrl = target?.getPngDataUrl() ?? null;
      if (!dataUrl) {
        view?.notify("图表画布尚未就绪，可先导出 CSV 明细。", "info");
        return;
      }
      await exportPngFromDataUrl(dataUrl, `${safeFileSlug(chart.title, chart.chart_id)}.png`);
    },
    [chart.chart_id, chart.title, view],
  );

  const handleExportSvg = useCallback(
    (preferModal: boolean) => {
      const target = (preferModal ? modalSvgRef.current : cardSvgRef.current) ?? cardSvgRef.current;
      const ok = exportSvgElement(target, theme.surface, `${safeFileSlug(chart.title, chart.chart_id)}.svg`);
      if (!ok) {
        view?.notify("矢量图尚未就绪，可先导出 CSV 明细。", "info");
      }
    },
    [chart.chart_id, chart.title, theme.surface, view],
  );

  const documents = useMemo(() => {
    const ids = chart.source_ids && chart.source_ids.length > 0
      ? chart.source_ids
      : [...new Set((chart.series ?? []).flatMap((s) => s.points.map((p) => p.provenance.source_id)))];
    return [...new Set(ids)].map(id => <DocumentLink key={id} id={id} title={resolveSourceTitle(id)}
      onOpen={view || onSelectProvenance ? () => handleSelectProvenance({source_id:id}) : undefined} />);
  }, [chart.series, chart.source_ids, resolveSourceTitle, view, onSelectProvenance, handleSelectProvenance]);

  const renderGraphic = (size: "card" | "modal") => {
    if (isCausalGraph) {
      return (
        <CausalGraphView
          selection={selection}
          onSelect={setSelection}
          graph={chart.causal_graph!}
          title={chart.title}
          svgRef={size === "modal" ? modalSvgRef : cardSvgRef}
          onSelectClaim={handleSelectClaim}
          claimText={resolveClaimText}
          modal={size === "modal"}
        />
      );
    }
    return (
      <ChartCanvasBody
        chart={chart}
        theme={theme}
        size={size}
        canvasRef={size === "modal" ? modalCanvasRef : cardCanvasRef}
        sourceTitle={resolveSourceTitle}
        onSelectProvenance={prov => {
          const item = points.find(entry => entry.point.provenance === prov);
          if (size === "card" && item) setPinned(item.point);
          else handleSelectProvenance(prov);
        }}
      />
    );
  };

  return (
    <>
      <figure className="chart-card" data-periods={paired ? "" : undefined} role="figure" aria-label={chart.title}>
        <div className="chart-head">
          <div className="chart-title-wrap">
            <div className="chart-title-row">
              <h4 className="chart-title">{chart.title}</h4>
              {chart.is_simulated ? <span className="chart-badge is-sim">模拟数据</span> : null}
              {chart.has_projected_points ? (
                <span className="chart-badge is-proj">{isCausalGraph ? "含未核实假设或推演" : "含推演点"}</span>
              ) : null}
              {chart.replaces_chart_id ? <span className="chart-badge is-updated">已更新</span> : null}
            </div>
            {caption && !paired ? <p className="chart-subtitle">{caption}</p> : null}
          </div>

          <div className="chart-tools" role="toolbar" aria-label={`${chart.title} 图表操作`}>
            <Segmented<ViewMode> inline label="视图切换" value={mode} onChange={setMode}
              options={[
                {value:"chart",label:"图表"},
                {value:"table",label:"数据表"},
              ]} />
            <Menu
              label="图表操作"
              triggerClassName="chart-tool-btn"
              trigger={<Icon name="more" size={19} />}
              items={[
                { key: "enlarge", label: "放大查看", icon: "maximize", onSelect: () => {
                  const first = chart.causal_graph?.nodes[0];
                  if (first && !selection) setSelection({ kind: "node", id: first.id });
                  setZoomOpen(true);
                } },
                { key: "graphic", label: isCausalGraph ? "导出 SVG" : "导出 PNG", disabled: mode !== "chart",
                  onSelect: () => isCausalGraph ? handleExportSvg(false) : void handleExportPng(false) },
                { key: "csv", label: "导出 CSV", onSelect: handleExportCsv },
              ]}
            />
          </div>
        </div>

        <div className="chart-body">
          {mode === "chart" ? (
            points.length ? <div role="slider" tabIndex={0} aria-label="逐点读取图表"
              aria-valuemin={1} aria-valuemax={points.length} aria-valuenow={Math.max(1, pointIndex + 1)}
              aria-valuetext={currentPoint?.label ?? points[0]?.label}
              onFocus={event => {
                if (!currentPoint && event.target.matches(":focus-visible")) setPinned(points[0]!.point);
              }}
              onKeyDown={event => {
                if (event.target !== event.currentTarget) return;
                const step = Math.max(0, pointIndex);
                const index = ({ ArrowLeft: step - 1, ArrowDown: step - 1, ArrowRight: step + 1, ArrowUp: step + 1,
                  Home: 0, End: points.length - 1 } as Record<string, number>)[event.key];
                if (index == null) return;
                event.preventDefault();
                setPinned(points[Math.min(points.length - 1, Math.max(0, index))]!.point);
              }}>{renderGraphic("card")}<span className="chart-key-help">方向键切换读数</span></div> : renderGraphic("card")
          ) : (
            <ChartDataTable
              selection={selection}
              activePoint={currentPoint?.point ?? null}
              onSelectEdge={index => setSelection({kind: "edge", index})}
              chart={chart}
              sourceTitle={resolveSourceTitle}
              onSelectProvenance={prov => {
                const item = points.find(entry => entry.point.provenance === prov);
                if (item) setPinned(item.point);
                handleSelectProvenance(prov);
              }}
              onSelectClaim={handleSelectClaim}
              claimText={resolveClaimText}
            />
          )}
        </div>

        <figcaption className="chart-foot">
          {paired && caption && <span className="meta">{caption}</span>}
          {documents.length > 0 && <div className="chart-documents">{documents}</div>}
          {currentPoint && mode === "chart" ? <div className="chart-pinned">
            <span>{currentPoint.label}</span>
            <button type="button" className="link" onClick={() => handleSelectProvenance(currentPoint.point.provenance)}>定位原文</button>
          </div> : null}
        </figcaption>
      </figure>

      {zoomOpen ? (
        <Dialog.Root open onOpenChange={(open) => { if (!open) setZoomOpen(false); }}>
          <Dialog.Portal>
            {/* Avoid Dialog.Overlay because react-remove-scroll injects <style> blocked by strict CSP. */}
            <div className="scrim chart-scrim" aria-hidden="true" onClick={() => setZoomOpen(false)} />
            <Dialog.Content className="chart-modal glass" aria-describedby={undefined}>
              <div className="chart-modal-head">
                <Dialog.Close className="icon-btn close material" aria-label="关闭放大视图">
                  <Icon name="close" size={20} />
                </Dialog.Close>
                <Dialog.Title asChild>
                  <h3 className="chart-modal-title">{chart.title}</h3>
                </Dialog.Title>
                <Menu label="导出图表" triggerClassName="icon-btn material"
                  trigger={<Icon name="download" size={20} />}
                  items={[
                    { key: "graphic", label: isCausalGraph ? "导出 SVG" : "导出 PNG",
                      onSelect: () => isCausalGraph ? handleExportSvg(true) : void handleExportPng(true) },
                    { key: "csv", label: "导出 CSV", onSelect: handleExportCsv },
                  ]} />
              </div>
              {(chart.is_simulated || chart.has_projected_points || caption) && <div className="chart-modal-context">
                {chart.is_simulated && <span className="chart-badge is-sim">模拟数据</span>}
                {chart.has_projected_points && <span className="chart-badge is-proj">
                  {isCausalGraph ? "含未核实假设或推演" : "含推演点"}
                </span>}
                {caption && <span className="meta">{caption}</span>}
              </div>}
              <div className="chart-modal-body">{renderGraphic("modal")}</div>
              {documents.length > 0 && <div className="chart-documents">{documents}</div>}
            </Dialog.Content>
          </Dialog.Portal>
        </Dialog.Root>
      ) : null}
    </>
  );
}
