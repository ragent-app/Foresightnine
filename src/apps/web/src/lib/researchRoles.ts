import type { ModelSlot } from "../api/settings";

export const researchRole: Readonly<Record<ModelSlot, string>> = {
  fast_extractor: "资料取证",
  deep_reasoner: "研究规划",
  bear_reviewer: "反方审查",
  writer: "报告撰写",
};
