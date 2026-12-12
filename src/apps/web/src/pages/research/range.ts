import type { HomeDraft } from "./homeDraft";

const NON_TICKER_WORDS = new Set(["A", "I", "AI", "AM", "AND", "ARE", "AS", "AT", "BE", "CEO", "CFO", "DCF", "EPS", "ETF", "FCF", "FOR", "FROM", "IN", "IS", "IT", "NYSE", "NASDAQ", "OF", "OR", "PE", "ROE", "SEC", "THE", "TO", "US", "USD", "VS", "WHAT", "WHICH", "WITH"]);

/** Route only explicit ticker questions that ask for a decision, never ordinary fact queries. */
export function continuousQuestionSymbols(question: string): string[] | null {
  const decision = /投资价值|值得(?:买|投资|持有|关注|优先)|买入|估值是否|股息.{0,8}(?:安全|可持续|稳定)|分红.{0,8}(?:安全|可持续|稳定)|(?:worth|attractive|good|better)\s+(?:buy|investment|investing)|(?:\bbuy\b|invest in|investment value)|(?:safe|safest|sustainable).{0,18}dividend|dividend.{0,24}(?:safe|safety|sustainable|sustainability)/i;
  if (!decision.test(question) || /深度|专家|deep\s+(?:research|analysis)|detailed\s+(?:research|analysis)/i.test(question)) return null;
  return tickerCodes(question);
}

export function tickerCodes(question: string) {
  const symbols = Array.from(question.matchAll(/(?<![A-Za-z0-9])(?:\$[A-Za-z]{1,5}|[A-Z]{1,5})(?:\.[A-Z])?(?![A-Za-z0-9])/g), (match) => match[0]);
  const unique = [...new Set(symbols.filter((symbol) => !NON_TICKER_WORDS.has(symbol)).map(s => s.replace(/^\$/, "").toUpperCase()))];
  return unique.length ? unique : null;
}

export function researchRange({ question, entry, options, symbols, months }: HomeDraft) {
  const standard = options.depthTier === "standard";
  const detected = standard ? continuousQuestionSymbols(question) : null;
  const compareOpen = entry === "compare";
  const comparison = standard && (compareOpen || (entry === "auto" && Boolean(detected)));
  const mentioned = compareOpen ? tickerCodes(question) : detected;
  const horizon = question.match(/(?<![0-9.])(\d{1,3})\s*[- ]?\s*(个月|年|months?\b|years?\b)/i);
  const explicitMonths = horizon ? Number(horizon[1]) * (/年|year/i.test(horizon[2]!) ? 12 : 1) : null;
  const horizonMonths = Number(months ?? explicitMonths ?? 12);
  const codes = symbols ?? mentioned?.join(", ") ?? "";
  const selected = Array.from(new Set(codes.toUpperCase().split(/[\s,，、/]+/).filter(Boolean)));
  return { standard, detected, comparison, mentioned, explicitMonths, horizonMonths, codes, selected };
}

export function validateRange(draft: HomeDraft) {
  const { prices } = draft;
  const { selected, horizonMonths, mentioned, explicitMonths } = researchRange(draft);
  if (selected.length > 6) return invalid("一次最多研究 6 家公司，请调整问题中的代码。");
  if (!selected.length || selected.some(s => !/^[A-Z][A-Z0-9.-]{0,9}$/.test(s))) return invalid("请输入 1–6 个美股代码。");
  if (!Number.isInteger(horizonMonths) || horizonMonths < 1 || horizonMonths > 120) return invalid("请指定 1 至 120 个月的研究期限。");
  if ((mentioned && (mentioned.length !== selected.length || mentioned.some(s => !selected.includes(s))))
    || (explicitMonths !== null && explicitMonths !== horizonMonths)) {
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
