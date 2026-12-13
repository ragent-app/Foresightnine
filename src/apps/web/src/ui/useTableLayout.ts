import { useLayoutEffect, type RefObject } from "react";

/**
 * Keep the actual cells, buttons, headers and copy/export order. Reflow only
 * simple grids. A matrix with grouped headers still needs a scrollable grid.
 */
export function useTableLayout(ref: RefObject<HTMLTableElement>, data: unknown) {
  useLayoutEffect(() => {
    const table = ref.current;
    const viewport = table?.parentElement;
    const header = table?.tHead?.rows[0];
    if (!table || !viewport || !header || typeof ResizeObserver === "undefined") return;
    const labels = Array.from(header.cells, cell => cell.dataset.heading ?? cell.textContent?.trim() ?? "");
    const rows = Array.from(table.tBodies[0]?.rows ?? []);
    if (table.tHead?.rows.length !== 1 || labels.length < 2 || labels.length > 6 ||
      !rows.length || rows.some(row => row.cells.length !== labels.length)) return;
    for (const row of rows) {
      Array.from(row.cells).forEach((cell, i) => { cell.dataset.heading = labels[i] ?? ""; });
    }
    table.classList.add("adaptive-table");
    const comparison = labels.length === 4 && !!labels[1] && !!labels[2] &&
      /变化|变动|同比|增速|差异|change|delta/i.test(labels[3] ?? "");
    if (comparison) table.dataset.comparison = "";
    let width = -1;
    const measure = () => {
      if (!viewport.clientWidth || width === viewport.clientWidth) return;
      width = viewport.clientWidth;
      delete table.dataset.layout;
      const overflow = table.scrollWidth > width;
      // A comparison can keep its shared header if the amounts and
      // the minimum label width in CSS all fit. Otherwise reflow by row.
      if (overflow || (width < 460 && labels.length >= 4 && !comparison)) {
        table.dataset.layout = comparison ? "periods" : "rows";
      }
    };
    const observe = new ResizeObserver(measure);
    const fontChange = () => { width = -1; measure(); };
    document.fonts?.addEventListener("loadingdone", fontChange);
    observe.observe(viewport);
    measure();
    return () => {
      document.fonts?.removeEventListener("loadingdone", fontChange);
      observe.disconnect();
      table.classList.remove("adaptive-table");
      delete table.dataset.comparison;
      delete table.dataset.layout;
      for (const row of rows) for (const cell of Array.from(row.cells)) delete cell.dataset.heading;
    };
  }, [ref, data]);
}
