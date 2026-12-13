import { expect, it } from "vitest";
import { freshDraft } from "./homeDraft";
import { researchRange, trackingRequest, validateRange } from "./range";

it("separates time windows, company names and financial terms", () => {
  const question = "比较微软和苹果过去三年的 ROIC、EBITDA 和未来两年投资价值，请持续跟踪";
  expect(researchRange({...freshDraft(), question})).toMatchObject({
    selected: ["MSFT", "AAPL"], lookback: 36, horizonMonths: 24, comparison: true,
  });
  expect(trackingRequest(question)).toBe(true);
  expect(trackingRequest("跟踪 MSFT")).toBe(true);
  expect(trackingRequest("不要持续跟踪苹果")).toBe(false);
});
it("asks about the missing comparison target and respects corrections", () => {
  const draft = {...freshDraft(), question: "微软和一家新公司的投资价值，谁更高？"};
  expect(validateRange(draft)).toHaveProperty("error");
  expect(validateRange({...draft, symbols: "MSFT, AAPL", rangeConfirmed: true})).toEqual({manual: {}});
});
