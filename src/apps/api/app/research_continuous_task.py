"""A versioned research mandate shared by question, attachment and comparison entry."""
from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Goal = Literal["valuation", "dividend_safety", "facts"]


class TaskControls(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    selected_source_ids: list[str] | None = None
    discover_sources: bool | None = Field(default=None, strict=True)
    auto_fetch_official: bool | None = Field(default=None, strict=True)
    allow_auto_squad: bool | None = Field(default=None, strict=True)
    max_model_calls: int | None = Field(default=None, ge=0, strict=True)
    max_input_tokens_per_call: int | None = Field(default=None, ge=1, strict=True)
    max_search_calls: int | None = Field(default=None, ge=0, strict=True)
    max_elapsed_seconds: int | None = Field(default=None, ge=0, strict=True)
    max_total_tokens: int | None = Field(default=None, ge=0, strict=True)
    max_cost_usd: Decimal | None = Field(default=None, ge=0, allow_inf_nan=False)

    def restriction(self) -> str | None:
        if self.selected_source_ids is not None:
            return "仅限指定资料，未自动获取其他来源。" if self.selected_source_ids else "来源选择为空。"
        if self.discover_sources is False or self.auto_fetch_official is False:
            return "来源发现或自动获取已关闭。"
        if self.max_search_calls == 0 or self.max_cost_usd == 0 or self.max_elapsed_seconds == 0:
            return "搜索、费用或时间预算为零。"
        if self.max_cost_usd is not None or self.max_elapsed_seconds is not None:
            return "当前取数工具无法预先保证总费用或耗时上限，保留限制并停止外部取数。"
        return None


class AttachmentEvidence(BaseModel):
    model_config = ConfigDict(frozen=True)
    source_id: str
    sha256: str
    status: Literal["lead", "unmatched", "restricted", "after_cutoff", "simulated"]
    symbols: list[str] = Field(default_factory=list)
    character_start: int | None = None
    character_end: int | None = None


class ContinuousTask(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    question: str
    goal: Goal
    symbols: list[str]
    horizon_months: int
    currency: str
    scope: str = ""
    as_of: str
    source_ids: list[str] = Field(default_factory=list)
    attachments: list[AttachmentEvidence] = Field(default_factory=list)
    controls: TaskControls = Field(default_factory=TaskControls)
    cache_only: bool = False
    tracking_requested: bool = False
    stop_reason: str | None = None
    evidence_required: list[str] = Field(default_factory=list)
    # These are coordinator invocations, not downstream HTTP requests.
    requested_symbols: list[str] = Field(default_factory=list)
    model_calls: int = 0
    search_calls: int = 0


def goal_for(question: str) -> Goal:
    if re.search(r"分红|派息|股息|dividend|payout", question, re.I) and re.search(
            r"安全|稳|持续|覆盖|削减|保障|saf|sustain|cover|cut|reliab", question, re.I):
        return "dividend_safety"
    if re.search(r"多少|列出|查一下|何时|哪天|财报数据|what (?:is|was|were)|how (?:much|many)|when did", question, re.I) and not re.search(
            r"估值|投资价值|值得|优先|valuation|worth|prioriti", question, re.I):
        return "facts"
    return "valuation"


def evidence_for(goal: Goal) -> list[str]:
    if goal == "dividend_safety":
        return ["年度每股股息", "近十二个月每股自由现金流或银行资本缓冲", "分红政策和可持续性反证"]
    if goal == "facts":
        return ["原始披露", "期间与单位"]
    return ["原始披露", "参考价格与日期", "总回报情景及下行敏感性"]


def inspect_attachment(source: Any, symbols: list[str], cutoff: datetime, goal: Goal) -> AttachmentEvidence:
    """Find an inspectable lead. Supplied text never overrides verified financial inputs."""
    data = {"source_id": source.source_id, "sha256": source.content_sha256}
    if source.url and (source.url.host or "").lower().endswith(".stlouisfed.org"):
        return AttachmentEvidence(**data, status="restricted")
    if not source.permissions.display or not source.permissions.model_input:
        return AttachmentEvidence(**data, status="restricted")
    if source.is_simulated:
        return AttachmentEvidence(**data, status="simulated")
    if any(dt and dt > cutoff for dt in (source.published_at or source.obtained_at, source.revised_at)):
        return AttachmentEvidence(**data, status="after_cutoff")
    pattern = re.compile(r"dividend|payout|分红|股息|派息|现金流" if goal == "dividend_safety" else
                         r"return|cash|revenue|earnings|price|capital|FCF|ROTCE|营收|现金流|盈利|价格|资本", re.I)
    for match in pattern.finditer(source.text):
        start, end = max(0, match.start() - 100), min(len(source.text), match.end() + 100)
        found = [s for s in symbols if re.search(rf"(?<![A-Z0-9]){re.escape(s)}(?![A-Z0-9])", source.text[start:end], re.I)]
        if found:
            return AttachmentEvidence(**data, status="lead", symbols=found, character_start=start, character_end=end)
    return AttachmentEvidence(**data, status="unmatched")
