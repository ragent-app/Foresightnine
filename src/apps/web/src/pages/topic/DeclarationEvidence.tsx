import type { CompanyFactBundleRef } from "../../api/continuous";

const labels = new Map([
  ["included", "计入本季"], ["corroborated", "已与季度汇总核对，仅计一次"],
  ["special", "特别股息，单列"], ["post_period", "期后宣告，不计入本期"],
  ["superseded", "已被更正"], ["duplicate", "重复来源"], ["unverified", "待核实"],
]);
const gaps = new Map([
  ["declaration_missing", "缺本季普通股息宣告额"],
  ["declaration_fiscal_calendar_unverified", "尚无法确认连续四个财季的起止日期"],
  ["declaration_conflicting_declared_quarter", "本季申报记录相互矛盾"],
  ["declaration_inconsistent_declared_totals", "年度与前三季累计额不一致"],
  ["declaration_ambiguous_declared_totals", "无法唯一确定季度宣告额"],
  ["declaration_source_blocked", "补充来源未获授权"],
  ["declaration_evidence_unverified", "补充证据未通过核验"],
  ["no_verified_declarations", "未找到可核实的宣告记录"],
  ["declaration_contradictory_declarations", "多份公告不一致"],
  ["declaration_inconsistent_sources", "公告与季度汇总不一致"],
  ["declaration_ambiguous_revision", "更正关系待核对"],
  ["declaration_unclear_special_dividend", "普通与特别股息尚未分清"],
  ["declaration_inconsistent_periods", "财季起止不一致"],
]);

function parseEvents(raw: string): Record<string, string>[] {
  try {
    const rows: unknown = JSON.parse(raw);
    if (!Array.isArray(rows)) return [];
    return rows.filter(row => row && typeof row === "object" &&
      Object.values(row).every(v => v === null || typeof v === "string") &&
      row.declared_on && row.amount && row.currency === "USD" && labels.has(row.status));
  } catch {
    return [];
  }
}

function officialLink(address: string): string | null {
  try {
    const url = new URL(address);
    return url.protocol === "https:" && !url.username && !url.password && !url.port && !url.search && !url.hash
      ? url.href : null;
  } catch {
    return null;
  }
}

export function DeclarationEvidence({ bundle }: {
  bundle: Pick<CompanyFactBundleRef, "metric_provenance" | "open_gaps">;
}) {
  const source = bundle.metric_provenance?.dividends_per_share_annual_usd
    ?? bundle.metric_provenance?.dividend_evidence_pending;
  const rows = source?.events_json ? parseEvents(source.events_json) : [];
  const issues = (bundle.open_gaps ?? []).flatMap(key => {
    const [reason, end] = key.split(":");
    const label = gaps.get(reason ?? "");
    return label ? [end ? `截至 ${end} 的财季 · ${label}` : label] : [];
  });
  if (!rows.length && !issues.length && !source?.events_json) return null;
  return (
    <details style={{ marginBottom: 8, fontSize: 13 }} open={issues.length > 0}>
      <summary>每股股息宣告依据{source?.unrounded_usd ? ` · 四季合计 $${source.unrounded_usd}` : ""}</summary>
      {issues.map(issue => <p key={issue}>{issue}</p>)}
      {!rows.length && source?.events_json ? <p>宣告明细无法核实，请查阅原始披露。</p> : null}
      {rows.map((row, i) => {
        const url = officialLink(row.url ?? "");
        return <div key={`${row.source_id}-${i}`} style={{ marginTop: 6 }}>
          <strong>{row.declared_on} 宣告 ${row.amount}</strong> · {labels.get(row.status ?? "")}
          {row.period_end ? ` · 财季截止 ${row.period_end}` : ""}
          <div>普通股 · 每股美元 · 未复权
            {row.published_at ? ` · 公开于 ${row.published_at.slice(0, 10)}` : ""}
            {row.record_on ? ` · 登记日 ${row.record_on}` : ""}
            {row.ex_dividend_on ? ` · 除息日 ${row.ex_dividend_on}` : ""}
            {row.payable_on ? ` · 支付日 ${row.payable_on}` : ""}
            {url ? <> · <a href={url} target="_blank" rel="noopener noreferrer">
              {row.kind === "issuer_release" ? "董事会公告" : "SEC 原文"}
            </a></> : null}
          </div>
        </div>;
      })}
    </details>
  );
}
