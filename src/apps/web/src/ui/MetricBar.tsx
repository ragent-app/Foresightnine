/** Values are scaled only for drawing. The accompanying text keeps the source units. */
export function plottingValue(raw: unknown): number | null {
  if (typeof raw !== "number" && (typeof raw !== "string" || !raw.trim())) return null;
  const value = Number(raw);
  return Number.isFinite(value) ? value : null;
}

export function extent(values: readonly unknown[]) {
  const numbers = values.map(plottingValue).filter((v): v is number => v !== null);
  return { min: Math.min(0, ...numbers), max: Math.max(0, ...numbers) };
}

export function MetricBar({ raw, scale, tone = "reference" }: {
  raw: unknown;
  scale: ReturnType<typeof extent>;
  tone?: "reference" | "selected" | "signed" | "risk";
}) {
  const value = plottingValue(raw);
  const range = scale.max - scale.min;
  if (value === null || value < scale.min || value > scale.max || !Number.isFinite(range)) return null;
  const zero = range ? -scale.min / range * 100 : 0;
  const width = range ? Math.abs(value) / range * 100 : 0;
  return <svg className={`metric-bar ${tone === "signed" ? value < 0 ? "loss" : "gain" : tone}`} aria-hidden="true" width="100%" height="10">
    <rect y="2" width="100%" height="6" rx="2" fill="var(--fill-2)" />
    <rect x={(value < 0 ? zero - width : zero) + "%"} y="2" width={width + "%"} height="6" rx="2" fill="currentColor" />
    <line x1={zero + "%"} x2={zero + "%"} y1="0" y2="10" stroke="var(--on-tertiary)" strokeWidth="1.5" />
  </svg>;
}
