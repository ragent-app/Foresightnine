import type { LucideIcon, LucideProps } from "lucide-react";
import {
  Layers,
  MailCheck,
  UserRound,
  Monitor,
  CircleAlert,
  TriangleAlert,
  CircleCheck,
  Database,
  Download,
  ExternalLink,
  FileText,
  Globe,
  LineChart,
  Library,
  Link2,
  Newspaper,
  LogOut,
  Maximize2,
  PanelRight,
  PenLine,
  Pin,
  RotateCcw,
  GitBranch,
  Settings,
  Sigma,
  SlidersHorizontal,
  Square,
  Sparkles,
  Table2,
  Trash2,
  Upload,
} from "lucide-react";

// One vocabulary for navigation, toolbars, menus and inline actions.
const fallbackIcons = {
  layers: Layers,
  readMail: MailCheck,
  user: UserRound,
  display: Monitor,
  stop: Square,
  tune: SlidersHorizontal,
  inspector: PanelRight,
  settings: Settings,
  logout: LogOut,
  fetch: Download,
  pen: PenLine,
  pin: Pin,
  undo: RotateCcw,
  fork: GitBranch,
  trash: Trash2,
  sum: Sigma,
  download: Download,
  globe: Globe,
  chart: LineChart,
  maximize: Maximize2,
  table: Table2,
  file: FileText,
  upload: Upload,
  link: Link2,
  external: ExternalLink,
  database: Database,
  ok: CircleCheck,
  alert: CircleAlert,
  warning: TriangleAlert,
  sparkles: Sparkles,
  library: Library,
  news: Newspaper,
} satisfies Record<string, LucideIcon>;

// Original paths on the same 24-unit canvas as the remaining Lucide symbols.
// Keep open counters at small sizes, especially on the copy and book glyphs.
const paths = {
  sidebar: "M7 3.75h10q4 0 4 4v8.5q0 4-4 4H7q-4 0-4-4v-8.5q0-4 4-4Z M9.25 4v16",
  menu: "M3 6h18M3 12h18M3 18h18",
  compose: "M12 4H7Q3 4 3 8v9q0 4 4 4h9q4 0 4-4v-5 M18 3q1.4-1.4 2.8 0t0 2.8L12 14.6l-4 1.2 1.2-4Z M16.7 4.3l2.8 2.8",
  read: "M12 6C9.3 4 5.6 3.9 2 4.9v14.4c3.6-1 7.3-.9 10 1.1 2.7-2 6.4-2.1 10-1.1V4.9c-3.6-1-7.3-.9-10 1.1v14.4",
  copy: "M11.5 8.25h6.75q2.75 0 2.75 2.75v7.5q0 2.75-2.75 2.75H11.5q-2.75 0-2.75-2.75V11q0-2.75 2.75-2.75Z M5.5 15.75Q3 15.75 3 13V5.5q0-2.75 2.75-2.75h6.75q2.75 0 2.75 2.5",
  regenerate: "M12.5 2.5 16 5.8 12.5 9 M15.5 5.8h-4a7.7 7.7 0 1 0 7.6 6.2",
  search: "M17.5 10a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0Zm-2.1 5.4 5.9 5.9",
  filter: "M2.5 5.5h19 M6 12h12 M9.5 18.5h5",
  bell: "M5.5 10a6.5 6.5 0 0 1 13 0c0 3.2.7 4.3 2 6q1.3 2-1 2h-15q-2.3 0-1-2c1.3-1.7 2-2.8 2-6ZM12 2v1.4 M10 21q2 2 4 0",
  barChart: "M4 14v6h3v-6ZM10.5 9v11h3V9ZM17 4v16h3V4Z",
  plus: "M3.5 12h17M12 3.5v17",
  minus: "M3.5 12h17",
  send: "M12 21V3M4.5 10.5 12 3l7.5 7.5",
  outbound: "M5 19 19 5M6.5 5H19v12.5",
  check: "m3.5 12.5 5.5 5.8L20.5 5.7",
  close: "m5.5 5.5 13 13m0-13-13 13",
  back: "m15.8 3.9-8.1 8.1 8.1 8.1",
  chev: "m8.3 4.7 7.3 7.3-7.3 7.3",
  picker: "m6.5 9 5.5-5.5L17.5 9m-11 6 5.5 5.5 5.5-5.5",
  down: "m4.7 8.3 7.3 7.3 7.3-7.3",
  up: "m4.7 15.7 7.3-7.3 7.3 7.3",
};

export type IconName = keyof typeof paths | keyof typeof fallbackIcons | "more";

export function Icon({ name, size = 18, ...rest }: { name: IconName; size?: number } & Omit<LucideProps, "ref">) {
  const weight = size <= 16 ? 2.2 : size <= 20 ? 1.95 : 1.8;
  const strokeWidth = name === "send" || name === "check" || name === "back" || name === "close" ? weight + .35 : weight;
  if (name in fallbackIcons) {
    const Component = fallbackIcons[name as keyof typeof fallbackIcons];
    return <Component className="i" data-symbol={name} size={size} strokeWidth={strokeWidth} aria-hidden="true" focusable="false" {...rest} />;
  }
  const path = paths[name as keyof typeof paths];
  return <svg className="i" data-symbol={name} viewBox="0 0 24 24" width={size} height={size}
    fill="none" stroke="currentColor" strokeWidth={strokeWidth} strokeLinecap="round" strokeLinejoin="round"
    aria-hidden="true" focusable="false" {...rest}>
    {path ? <path d={path} /> : [4.5, 12, 19.5].map(cx =>
      <circle key={cx} cx={cx} cy="12" r="2.1" fill="currentColor" stroke="none" />)}
  </svg>;
}

const TOOL_ICON: Record<string, IconName> = {
  read_sources: "read",
  search_library: "library",
  news_search: "news",
  acquire_sources: "fetch",
  sec_company_concept: "database",
  historical_prices: "chart",
  resolve_entity: "globe",
  market_data: "chart",
  company_financials: "database",
  filings: "fetch",
  issuer_documents: "globe",
  extract_statements: "table",
  record_facts: "pen",
  calculate_financials: "sum",
  create_chart: "barChart",
  submit_research: "check",
};

export function toolIcon(tool: string | null): IconName {
  return (tool && TOOL_ICON[tool]) || "check";
}
