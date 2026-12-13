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


class Citation(BaseModel):
    source_id: str
    character_start: int
    character_end: int
    metric: str
    value: str
    period_end: str


class GoalResult(BaseModel):
    model_config = ConfigDict(frozen=True)
    symbol: str
    goal: Goal
    findings: list[str]
    gaps: list[str]
    counter_evidence: list[str]
    source_ids: list[str]
    citations: list[Citation]


class ContinuousTask(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    question: str
    goal: Goal
    goals: list[Goal] = Field(default_factory=list)
    lookback_months: int | None = None
    requested_metrics: list[str] = Field(default_factory=list)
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


_HORIZON = re.compile(
    r"(?<![\d.])(\d{1,3}|[一二两三四五六七八九十])\s*[- ]?\s*(个月|年|months?\b|years?\b)", re.I)
_HISTORICAL = re.compile(r"(?:过去|最近|近|此前|前|历史|回看|past|last|previous|trailing)\s*$", re.I)
_METRICS = {
    "revenue_yoy_pct": r"(?:营收|收入|销售)(?:增|同比)|revenue growth|sales growth|revenue yoy",
    "revenue_ttm_usd": r"营收(?!增|同比)|营业收入(?!增|同比)|revenue(?! growth| yoy)",
    "operating_margin_pct": r"营业利润率|经营利润率|operating margin",
    "roic_pct": r"\broic\b|投入资本回报",
    "eps_ttm_usd": r"\beps\b|每股收益",
    "ebitda": r"ebitda|息税折旧摊销前",
    "fcf_per_share_ttm_usd": r"自由现金流|\bfcf\b|free cash flow",
}
_TRACK = re.compile(r"(?:持续|长期|定期|请|帮我|自动)(?:跟踪|追踪|关注|监控)|(?:^|[，。；、\s])(?:跟踪|追踪|监控)|加入(?:我的)?(?:关注|跟踪)|\b(?:track|monitor|watchlist)\b", re.I)
_NO_TRACK = re.compile(r"(?:别|不|停止|取消|无需|不要|不用|不必)(?:再|自动|持续|长期|定期)*(?:跟踪|追踪|关注|监控)|(?:do not|don't|never|stop) (?:track|monitor)", re.I)


def wants_tracking(question: str) -> bool:
    return bool(_TRACK.search(question) and not _NO_TRACK.search(question))


def question_windows(question: str) -> tuple[int | None, set[int]]:
    past = None
    forward = set()
    for match in _HORIZON.finditer(question):
        raw, unit = match.groups()
        n = int(raw) if raw.isdigit() else "〇一二三四五六七八九十".index(raw.replace("两", "二"))
        months = n * (12 if unit.lower().startswith(("年", "year")) else 1)
        if _HISTORICAL.search(question[:match.start()]):
            past = months
        else:
            forward.add(months)
    return past, forward


def requested_metrics(question: str) -> list[str]:
    return [key for key, pattern in _METRICS.items() if re.search(pattern, question, re.I)]


def goals_for(question: str) -> list[Goal]:
    value = re.search(r"投资价值|估值|值得|买入|优先|吸引力|valuation|attractive|worth|investment|prioriti|\bbuy\b", question, re.I)
    dividend = re.search(r"分红|派息|股息|dividend|payout", question, re.I)
    safety = re.search(r"安全|稳定|可持续|覆盖|削减|保障|saf|sustain|cover|cut|reliab", question, re.I)
    facts = requested_metrics(question) or re.search(
        r"多少|列出|查一下|何时|哪天|财报数据|what (?:is|was|were)|how (?:much|many)|when did", question, re.I)
    goals: list[Goal] = []
    if value:
        goals.append("valuation")
    if dividend and (safety or value or not facts):
        goals.append("dividend_safety")
    if facts and (not goals or requested_metrics(question) or re.search(r"多少|列出|何时|how much", question, re.I)):
        goals.append("facts")
    return goals or ["valuation"]


def goal_for(question: str) -> Goal:
    return goals_for(question)[0]


def evidence_for(goal: Goal) -> list[str]:
    if goal == "dividend_safety":
        return ["年度每股股息", "近十二个月每股自由现金流或银行资本缓冲", "分红政策和可持续性反证"]
    if goal == "facts":
        return ["原始披露", "期间与单位"]
    return ["原始披露", "参考价格与日期", "总回报情景及下行敏感性"]


def inspect_attachment(source: Any, symbols: list[str], cutoff: datetime, goal: Goal) -> AttachmentEvidence:
    """Find an inspectable lead. Supplied text never overrides verified financial inputs."""
    data = {"source_id": source.source_id, "sha256": source.content_sha256}
    from .research_source_policy import is_fred_source
    if source.url and is_fred_source(str(source.url)):
        return AttachmentEvidence(**data, status="restricted")
    if not source.permissions.store or not source.permissions.display or not source.permissions.model_input:
        return AttachmentEvidence(**data, status="restricted")
    if source.is_simulated:
        return AttachmentEvidence(**data, status="simulated")
    if not source.published_at or source.published_at > cutoff or (source.revised_at and source.revised_at > cutoff):
        return AttachmentEvidence(**data, status="after_cutoff")
    pattern = re.compile(r"dividend|payout|分红|股息|派息|现金流|DPS|FCF|free cash flow" if goal == "dividend_safety" else
                         r"return|cash|revenue|earnings|price|capital|FCF|ROTCE|ROIC|DPS|dividend|股息|分红|营收|现金流|盈利|价格|资本", re.I)
    for match in pattern.finditer(source.text):
        start, end = max(0, match.start() - 100), min(len(source.text), match.end() + 100)
        found = [s for s in symbols if re.search(rf"(?<![A-Z0-9]){re.escape(s)}(?![A-Z0-9])", source.text[start:end], re.I)]
        if found:
            return AttachmentEvidence(**data, status="lead", symbols=found, character_start=start, character_end=end)
    return AttachmentEvidence(**data, status="unmatched")


def named_symbols(question: str) -> list[str]:
    """Match known aliases locally before resolving an issuer at an authorized source."""
    from .research_earnings_routing import _CJK_ALIASES, _EN_ALIAS_PATTERNS
    found = [(question.index(alias), ticker) for alias, ticker in _CJK_ALIASES if alias in question]
    found += [(m.start(), ticker) for pattern, ticker in _EN_ALIAS_PATTERNS if (m := pattern.search(question))]
    return list(dict.fromkeys(ticker for _, ticker in sorted(found)))

def question_plan(question: str) -> dict[str, Any]:
    """Same preliminary requirements for interactive acquisition and persistent research."""
    lookback, horizons = question_windows(question)
    return {"goals": goals_for(question), "lookback_months": lookback,
            "forward_months": sorted(horizons), "requested_metrics": requested_metrics(question),
            "tracking_requested": wants_tracking(question)}


def missing_comparison_target(question: str, symbols: list[str]) -> bool:
    return len(symbols) == 1 and bool(re.search(r"哪家|谁更|二者|两家公司|两者|\bvs\.?\s|\bwhich company", question, re.I))
