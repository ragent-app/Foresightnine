import type { SourceCheck } from "../api/continuous";

const names = {
  price: "报价", disclosure: "披露", dividend: "宣告股息", directory: "申报目录",
  filing: "披露原文", insider: "内部人交易", ownership: "大股东持股", scale: "事件规模依据",
};
const statuses = {
  ok: "正常", missing: "缺失", stale: "报价过期", future: "晚于截止时间", failed: "获取失败",
  blocked: "权限或预算受限", throttled: "来源限流", disabled: "未启用",
};
const stamp = (iso?: string | null) => iso ? new Date(iso).toLocaleString("zh-CN", { hour12: false }) : "暂无成功记录";

export function SourceCoverage({ checks, inbox = false }: { checks: SourceCheck[]; inbox?: boolean }) {
  if (!checks.length) return null;
  const groups = new Map<SourceCheck["status"], SourceCheck[]>();
  const gaps = checks.filter(check => check.status !== "ok" && check.status !== "disabled");
  const first = gaps[0];
  for (const check of checks) {
    const peers = groups.get(check.status) ?? [];
    peers.push(check);
    groups.set(check.status, peers);
  }
  const order = [...new Set(gaps.map(check => check.status)), "ok", "disabled"] as const;
  return (
    <details open={!inbox && !!gaps.length} data-testid={inbox ? "radar-coverage" : "continuous-coverage"}
      className="source-coverage">
      <summary>{first ? `有 ${gaps.length} 项资料待核实 · ${first.symbol} ${names[first.kind]}${statuses[first.status]}` :
        groups.has("ok") ? "查看各公司报价和披露检查结果" : "信源检查未启用"}</summary>
      {order.map(status => {
        const rows = groups.get(status);
        if (!rows) return null;
        return <section key={status}>
          {rows.length > 1 && <strong>{statuses[status]}</strong>}
          {rows.map((c, i) => (
            <div key={[c.symbol, c.kind, c.provider, i].join("-")}>
              <strong>{c.symbol} {names[c.kind]} · {statuses[c.status]}</strong>
              {" · "}{c.provider === "declared_dividend_evidence" ? "公司宣告记录" : c.provider}
              {c.price_date ? ` · 报价日 ${c.price_date}` : ""}
              {c.status !== "disabled" ? <div>检查于 {stamp(c.checked_at)} · 最近成功 {stamp(c.last_successful_at)}</div> : null}
              {c.covered_through ? <div>已覆盖至 {stamp(c.covered_through)}</div> : null}
              {c.gap_since ? <div>待核查区间自 {stamp(c.gap_since)} {c.gap_until ? `至 ${stamp(c.gap_until)} 之前，需另补历史资料` : "起"}</div> : null}
              {c.next_retry_at ? <div>预计补查 {stamp(c.next_retry_at)}</div> : null}
            </div>
          ))}
        </section>;
      })}
    </details>
  );
}
