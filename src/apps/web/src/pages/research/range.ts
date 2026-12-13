import { companyAliases } from "./companyAliases";
import type { HomeDraft } from "./homeDraft";

const NON_TICKER_WORDS = new Set(["A", "I", "AI", "AM", "AND", "ARE", "AS", "AT", "BE", "CEO", "CFO", "DCF", "EPS", "EBIT", "EBITDA", "CASH", "FLOW", "NET", "DIVIDEND", "ROIC", "ROCE", "ROTCE", "CET1", "EV", "TTM", "DPS", "EBT", "P", "E", "YOY", "CAGR", "ROA", "CAPEX", "ETF", "FCF", "FOR", "FROM", "IN", "IS", "IT", "NYSE", "NASDAQ", "OF", "OR", "PE", "ROE", "SEC", "THE", "TO", "US", "USD", "VS", "WHAT", "WHICH", "WITH"]);

/** Route only explicit ticker questions that ask for a decision, never ordinary fact queries. */
export function continuousQuestionSymbols(question: string): string[] | null {
  const decision = /投资价值|值得(?:买|投资|持有|关注|优先)|买入|估值是否|股息.{0,8}(?:安全|可持续|稳定)|分红.{0,8}(?:安全|可持续|稳定)|(?:worth|attractive|good|better)\s+(?:buy|investment|investing)|(?:\bbuy\b|invest in|investment value)|(?:safe|safest|sustainable).{0,18}dividend|dividend.{0,24}(?:safe|safety|sustainable|sustainability)/i;
  if ((!decision.test(question) && !trackingRequest(question)) || /深度|专家|deep\s+(?:research|analysis)|detailed\s+(?:research|analysis)/i.test(question)) return null;
  return tickerCodes(question);
}

const aliases = new RegExp(Object.keys(companyAliases).sort((a, b) => b.length - a.length)
  .map(alias => {
    const name = alias.replace(/[.*+?^$\x7b\x7d()|[\]\\]/g, "\\$&");
    return /^[a-z]/i.test(alias) ? "(?<![a-z0-9])" + name + "(?![a-z0-9])" : name;
  }).join("|"), "gi");

export function tickerCodes(question: string) {
  const names = [...question.matchAll(aliases)];
  const mentions = names.map(m => ({ i: m.index!, code: companyAliases[m[0].toLowerCase()]! }));
  for (const m of question.matchAll(/(?<![A-Za-z0-9])(?:\$[A-Za-z]{1,5}|[A-Z]{1,5})(?:\.[A-Z])?(?![A-Za-z0-9])/g)) {
    if (!NON_TICKER_WORDS.has(m[0]) && !names.some(n => n.index! <= m.index! && m.index! < n.index! + n[0].length)) {
      mentions.push({ i: m.index!, code: m[0].replace(/^\$/, "").toUpperCase() });
    }
  }
  const unique = [...new Set(mentions.sort((a,b) => a.i - b.i).map(m => m.code))];
  return unique.length ? unique : null;
}

export function trackingRequest(text: string) {
  const disabled = /(?:别|不|停止|取消|无需|不要|不用|不必)(?:再|自动|持续|长期|定期)*(?:跟踪|追踪|关注|监控)|(?:do not|don't|never|stop) (?:track|monitor)/i;
  return !disabled.test(text) && /(?:持续|长期|定期|请|帮我|自动)(?:跟踪|追踪|关注|监控)|(?:^|[，。；、\s])(?:跟踪|追踪|监控)|加入(?:我的)?(?:关注|跟踪)|\b(?:track|monitor|watchlist)\b/i.test(text);
}

function windows(text: string) {
  const forward = new Set<number>();
  let lookback: number | null = null;
  for (const m of text.matchAll(/(?<![\d.])(\d{1,3}|[一二两三四五六七八九十])\s*[- ]?\s*(个月|年|months?\b|years?\b)/gi)) {
    const amount = Number(m[1]) || "〇一二三四五六七八九十".indexOf(m[1]!.replace("两","二"));
    const months = amount * (/年|year/i.test(m[2]!) ? 12 : 1);
    if (/(?:过去|最近|近|此前|前|历史|回看|past|last|previous|trailing)\s*$/i.test(text.slice(0,m.index))) lookback = months;
    else forward.add(months);
  }
  return { lookback, explicitMonths: [...forward][0] ?? null, conflicting: forward.size > 1 };
}

export function researchRange({ question, entry, options, symbols, months }: HomeDraft) {
  const standard = options.depthTier === "standard";
  const detected = standard ? continuousQuestionSymbols(question) : null;
  const compareOpen = entry === "compare";
  const comparison = standard && (compareOpen || (entry === "auto" && Boolean(detected)));
  const mentioned = compareOpen ? tickerCodes(question) : detected;
  const { explicitMonths, lookback, conflicting } = windows(question);
  const horizonMonths = Number(months ?? explicitMonths ?? 12);
  const codes = symbols ?? mentioned?.join(", ") ?? "";
  const selected = Array.from(new Set(codes.toUpperCase().split(/[\s,，、/]+/).filter(Boolean)));
  return { standard, detected, comparison, mentioned, explicitMonths, horizonMonths, codes, selected, lookback, conflicting };
}

export function validateRange(draft: HomeDraft) {
  const { prices } = draft;
  const { selected, horizonMonths, mentioned, explicitMonths, conflicting } = researchRange(draft);
  if (selected.length > 6) return invalid("一次最多研究 6 家公司，请调整问题中的代码。");
  if (!selected.length || selected.some(s => !/^[A-Z][A-Z0-9.-]{0,9}$/.test(s))) return invalid("请输入 1–6 个美股代码。");
  if (!Number.isInteger(horizonMonths) || horizonMonths < 1 || horizonMonths > 120) return invalid("请指定 1 至 120 个月的研究期限。");
  if (!draft.rangeConfirmed && selected.length === 1 && /哪家|谁更|二者|两家公司|两者|\bvs\.?\s|\bwhich company/i.test(draft.question))
    return invalid("只识别到一家公司。请补充另一家公司的代码，或确认只研究当前公司。");
  if (!draft.rangeConfirmed && (conflicting || (mentioned && (mentioned.length !== selected.length || mentioned.some(s => !selected.includes(s))))
    || (explicitMonths !== null && explicitMonths !== horizonMonths))) {
    return invalid("公司或期限与问题不一致，请修改问题或恢复识别结果。");
  }
  const manual: Record<string, string> = {};
  for (const pair of prices.split(/[,\n，]+/).filter(v => v.trim())) {
    const match = pair.trim().match(/^([\w.-]+)\s*[:：=]\s*(\d+(?:\.\d+)?)$/);
    const code = match?.[1]?.toUpperCase();
    const price = match?.[2];
    if (!code || !selected.includes(code) || !price || !Number.isFinite(Number(price)) || Number(price) <= 0 || manual[code]) {
      return invalid("每家公司只填写一个正数参考价，代码须与上方一致，例如 MSFT:400。");
    }
    manual[code] = price;
  }
  return { manual };
}

function invalid(error: string) { return { error }; }
