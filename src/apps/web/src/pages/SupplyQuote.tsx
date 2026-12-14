import { safeExternalHref } from "../lib/markdownSafety";
import { SourceMark } from "../ui/SiteIcon";

const roles: Record<string, string> = {
  relationship: "供应关系",
  previous_capex: "前期资本支出",
  current_capex: "当期资本支出",
  calendar: "财务期间",
  diagnostic: "核查依据",
};

export function SupplyQuote({ quote: q }: { quote: {
  role: string; accession: string; source_url: string; start: number; end: number; quote: string;
} }) {
  const link = safeExternalHref(q.source_url);
  const role = roles[q.role] ?? q.role;
  return <>
    <blockquote>“{q.quote}”</blockquote>
    {link && <a className="document-link" href={link.href} target="_blank" rel="noreferrer">
      <SourceMark host={link.host} />{/(^|\.)sec\.gov$/.test(link.host) ? "SEC" : link.host}{role && " · " + role}
    </a>}
    <details><summary>引文位置</summary>{[!link && role, q.accession, q.start != null && q.end != null && `字符 ${q.start}–${q.end}`].filter(Boolean).join(" · ")}</details>
  </>;
}
