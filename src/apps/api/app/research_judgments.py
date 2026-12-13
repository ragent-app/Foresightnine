"""A deterministic, versioned operating judgment shared by all continuous views."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .research_continuous_task import goal_for
from .research_operating_types import OperatingExpectation, OperatingReview, expectation_for

if TYPE_CHECKING:
    from .research_continuous import CandidateAssessment, ContinuousResearchSnapshot


class ContinuousJudgment(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    judgment_id: str
    version_id: str
    previous_version_id: str | None = None
    symbol: str
    subject: str
    statement: str
    prior_statement: str | None = None
    status: Literal["established", "weakened", "reinforced", "unresolved", "unchanged", "watch"]
    change_kind: Literal["initial", "carried", "price_only", "metric_change", "evidence_gap",
                         "counter_evidence", "correction", "simulation", "evidence_update"]
    reason: str
    metric_keys: list[str]
    observed_metrics: dict[str, str]
    metric_sources: dict[str, list[str]] = Field(default_factory=dict)
    operating_version_id: str | None = None
    operating_review: OperatingReview | None = None
    operating_expectation: OperatingExpectation | None = None
    assumptions: list[str]
    counter_evidence: list[str]
    evidence_refs: list[str]
    gaps: list[str]
    watch_conditions: list[str]
    affected_claim_ids: list[str]
    review_required: bool
    calculation_status: Literal["available", "unavailable", "not_applicable"]
    comparison_scope: Literal["complete", "partial", "unavailable"]
    recommendation_status: Literal["needs_verification", "not_applicable"]


LABELS = {
    "revenue_yoy_pct": "合并营收同比", "fcf_per_share_ttm_usd": "过去十二个月每股自由现金流",
    "eps_ttm_usd": "过去十二个月每股收益", "revenue_ttm_usd": "过去十二个月营收",
    "dividends_per_share_annual_usd": "年化每股股息", "operating_margin_pct": "营业利润率",
    "roic_pct": "投入资本回报率", "rotce_pct": "有形普通股权益回报率", "cet1_pct": "核心一级资本比率",
    "cet1_buffer_bps": "核心一级资本缓冲", "tbvps_reported_usd": "披露的每股有形净资产",
    "tbvps_xbrl_std_usd": "标准化每股有形净资产", "nii_q_usd": "季度净利息收入",
    "cet1_reg_min_pct": "核心一级资本最低要求",
}
CASH = "fcf_per_share_ttm_usd"
GROWTH = "revenue_yoy_pct"


def _number(raw: str | None) -> Decimal | None:
    try:
        n = Decimal(raw) if raw is not None else None
        return n if n is not None and n.is_finite() else None
    except InvalidOperation:
        return None


def _basis(c: CandidateAssessment, s: ContinuousResearchSnapshot):
    b = c.fact_bundle
    goal = s.task.goal if s.task else goal_for(s.question)
    bank = b.valuation_model == "bank_total_return_v1"
    if goal == "facts":
        return ("所问披露指标能否核实", (list(s.task.requested_metrics) if s.task else []) or
                [key for key in LABELS if getattr(b, key, None) is not None],
                "核对新披露的期间、定义和更正。")
    if b.valuation_model == "unknown":
        return ("经营依据能否核实", [], "取得行业、公司身份及相应披露后再判断。")
    if goal == "dividend_safety":
        return ("当前分派是否有足够支持", ["dividends_per_share_annual_usd", "cet1_buffer_bps" if bank else CASH],
                "分派增加或现金覆盖、资本缓冲下降时复核分派的可持续性。")
    if bank:
        return ("盈利与资本能否支持每股有形净资产增长", ["rotce_pct", "cet1_pct",
                "tbvps_reported_usd" if b.tbvps_reported_usd is not None else "tbvps_xbrl_std_usd"],
                "盈利或资本缓冲下降、每股有形净资产口径变化时复核。")
    service = "服务" in s.question or "service" in s.question.lower()
    subject = "服务收入增长能否稳定转化为每股现金流" if service else "营收增长能否稳定转化为每股现金流"
    return (subject, [GROWTH, CASH],
            "若可比期间收入增长但每股自由现金流下降，核查服务收入、营运资本、资本开支和稀释。")


def metric_sources(bundle: Any, key: str) -> list[str]:
    """Resolve all contributing filings, without inventing permission to read them."""
    row = bundle.metric_provenance.get(key, {})
    accessions = row.get("accessions") or row.get("accession") or ""
    refs = [f"sec:{bundle.cik}:{a.strip()}" for a in accessions.split(",") if a.strip()]
    if row.get("source_id"):
        refs.append(row["source_id"])
    refs.extend(m.source_id for m in bundle.operating_metrics if m.name == key)
    return list(dict.fromkeys(sid for sid in refs if sid in bundle.source_ids))


def _subsequent_filing(disclosed: str, registered: str) -> bool:
    """A date-only filing must be later even at the beginning of the given day."""
    try:
        event = datetime.fromisoformat(disclosed.replace("Z", "+00:00"))
        recorded = datetime.fromisoformat(registered.replace("Z", "+00:00"))
        if len(disclosed) == 10:
            event = event.replace(tzinfo=timezone.utc)
        return event > recorded
    except (TypeError, ValueError):
        return False


def _build(s: ContinuousResearchSnapshot, c: CandidateAssessment, parent: ContinuousResearchSnapshot | None,
           claims: list[dict[str, Any]]) -> ContinuousJudgment:
    b = c.fact_bundle
    subject, keys, watch = _basis(c, s)
    identity = sha256(f"{s.topic_id}|{b.entity_id}|{c.symbol}".encode()).hexdigest()[:24]
    previous = next((j for j in parent.judgments if j.judgment_id == identity), None) if parent else None
    before = next((x for x in parent.candidates if x.symbol == c.symbol), None) if previous else None
    goal = s.task.goal if s.task else goal_for(s.question)
    review = b.operating_review
    if goal == "facts" and not any(term in s.question.lower() for term in (
        "为什么", "原因", "拆解", "变化", "现金转", "复核", "资本缓冲", "why", "explain", "driver", "conversion",
    )):
        review = None
    old_review = previous.operating_review if previous else None
    rows = [r for r in s.goal_results if r.symbol == c.symbol]
    counter = list(dict.fromkeys([*b.counter_evidence, *c.counter_evidence, *(v for r in rows for v in r.counter_evidence)]))
    refs = list(dict.fromkeys([*b.source_ids, *(sid for r in rows for sid in r.source_ids)]))
    # Quote availability and scenario validity belong to the comparison. They
    # must not create an apparent operating revision on a price-only refresh.
    valuation_codes = {*c.missing_inputs, *c.verification_reasons}
    gaps = [v for r in rows for v in r.gaps if v not in valuation_codes]
    sources = {k: metric_sources(b, k) for k in keys}
    metrics = {k: getattr(b, k) for k in keys if _number(getattr(b, k, None)) is not None}
    for key in keys:
        if key not in metrics and key != "revenue_ttm_usd":
            gaps.append("缺少可核实的" + LABELS.get(key, key))
        elif key in metrics and not sources[key]:
            gaps.append(LABELS.get(key, key) + "尚缺指标级出处。")
    if not refs:
        gaps.append("缺少原始资料定位。")
    if not counter:
        gaps.append("尚未取得可核实的反证。")
    assumptions = []
    base = next((v for v in c.scenarios if v.scenario_name == "base"), None)
    if base:
        if base.growth_assumption_pct is not None:
            assumptions.append(f"示例增长率 {base.growth_assumption_pct}%，退出倍数 {base.target_multiple} 倍。")
        elif base.coe_pct is not None:
            assumptions.append(f"示例股权成本 {base.coe_pct}%，长期增长 {base.terminal_g_pct}%。")
    if goal == "valuation":
        gaps.append("预测假设、下行风险和相对优势尚未独立验证。")
    if keys == [GROWTH, CASH] and goal == "valuation":
        gaps.append("合并营收不能单独证明服务增长或现金转化的持续性，需核对业务构成与多期数据。")
    facts = [LABELS.get(k, k) + " " + v + ("%" if k.endswith("_pct") else " 基点" if k.endswith("_bps") else " 美元")
             for k, v in metrics.items()]
    if goal == "facts":
        facts = [v for r in rows if r.goal == goal for v in r.findings] or facts
    statement = f"{subject}？" + (f"{b.period_label}，" + "，".join(facts) + "。" if facts else "缺少可核实的经营数据。")
    if goal != "facts" and keys:
        statement += "持续性待核实。"
    watches = [watch]
    if review:
        statement += " " + review.summary
        gaps.extend(review.gaps)
        watches.extend(review.watch)
    changed = [k for k in keys if previous and _number(previous.observed_metrics.get(k)) != _number(metrics.get(k))]
    counter_changed = bool(previous and set(counter) != set(previous.counter_evidence))
    def measures(row: OperatingReview | None) -> dict[tuple[str, str], Decimal]:
        return {(part.key, part.unit): Decimal(part.value) for part in row.components} if row else {}

    old_parts, new_parts = measures(old_review), measures(review)
    revised_part = any(old_parts[key] != new_parts[key] for key in old_parts.keys() & new_parts.keys())
    corrected = bool(before and before.fact_bundle.period_end_date == b.period_end_date and (
        revised_part or
        b.revised_at != before.fact_bundle.revised_at or (changed and b.accession == before.fact_bundle.accession)))
    missing = bool(previous and (set(previous.observed_metrics) - set(metrics) or (previous.evidence_refs and not refs)
                                 or any(v and not sources.get(k) for k, v in previous.metric_sources.items())))
    lost_review = bool(old_review and old_review.components and
                       (not review or review.status == "unavailable"
                        or old_review.status == "observed" and review.status != "observed"
                        or ("cet1_buffer_bps", "bps") in old_parts and ("cet1_buffer_bps", "bps") not in new_parts))
    missing = missing or lost_review
    prior_test = previous.operating_expectation if previous else None
    # Check only the next comparable disclosure, against the value frozen at origin.
    # Preserve the test over intermediate quotes, news and incomplete filings.
    next_period = bool(prior_test and review and not b.historical_reconstruction and not s.is_simulated
                       and b.form_type in ("10-K", "10-Q") and review.method == prior_test.method
                       and review.period_end > prior_test.origin_period_end
                       and _subsequent_filing(b.disclosed_at, prior_test.registered_at))
    observed = expectation_for(review, s.snapshot_id, s.created_at) if next_period else None
    test_breached = bool(observed and Decimal(observed.origin_value) < Decimal(prior_test.origin_value))
    constraint_changed = bool(previous and review and review != old_review
                              and review.interpretation == "capital_constraint"
                              and (not old_review or old_review.interpretation != "capital_constraint"))
    status = "unresolved"
    kind, reason = "initial", "首次核对披露和经营假设。"
    if goal == "facts" and not review and facts and refs and not any(r.gaps for r in rows) and not counter and rows:
        status, reason = "established", "所问事实已取得对应披露，不据此推断投资价值。"
    if s.is_simulated:
        kind, status, reason = "simulation", "unchanged", "仅作价格试算，真实判断保持原版。"
    elif previous and before:
        if missing:
            kind, reason = "evidence_gap", "关键证据缺失，前版判断暂停沿用。"
        elif corrected:
            kind, status, reason = "correction", "watch", "同一期间的依据已更正，需复核原判断。"
        elif constraint_changed:
            kind, status, reason = "metric_change", "watch", "当期资本比率未超过已核实的适用要求，需复核分派假设。"
        elif counter_changed:
            kind, status, reason = "counter_evidence", "watch", "反证发生变化，需复核原判断，尚未认定原判断失效。"
        elif changed:
            kind, status, reason = "metric_change", "watch", "、".join(LABELS.get(k, k) for k in changed) + "变化，需核对原因。"
            if (goal == "valuation" and CASH in changed and GROWTH in keys and b.period_end_date > before.fact_bundle.period_end_date
                    and (not review or review.status == "observed")
                    and (not old_review or old_review.status == "observed")
                    and _number(metrics.get(GROWTH)) is not None and Decimal(metrics[GROWTH]) > 0
                    and CASH in previous.observed_metrics and all(sources.values()) and previous.metric_sources.get(CASH)
                    and all(b.metric_provenance.get(k, {}).get("period_end") == b.period_end_date for k in keys)
                    and before.fact_bundle.metric_provenance.get(CASH, {}).get("period_end") == before.fact_bundle.period_end_date
                    and b.metric_provenance[CASH].get("unit") == before.fact_bundle.metric_provenance[CASH].get("unit") == "USD/share"
                    and b.metric_provenance[GROWTH].get("unit") == "percent"
                    and b.metric_provenance[CASH].get("formula") == before.fact_bundle.metric_provenance[CASH].get("formula")
                    and b.metric_provenance[CASH].get("formula")
                    and Decimal(metrics[CASH]) < Decimal(previous.observed_metrics[CASH])):
                status = "weakened"
                reason = "合并营收同比为正，每股自由现金流低于上次披露。现金转化的支持减弱，仍须排除季节性和口径变化。"
        elif (review != old_review or statement != previous.statement or refs != previous.evidence_refs or set(gaps) != set(previous.gaps)
              or b.metric_provenance != before.fact_bundle.metric_provenance):
            kind, status, reason = "evidence_update", "watch", "更新披露或资料定位，尚不足以改变经营结论。"
        elif c.reference_price != before.reference_price:
            kind, status, reason = "price_only", "unchanged", "仅报价变化，经营依据沿用，估值按新价格核对。"
        else:
            kind, status, reason = "carried", "unchanged", "本次没有影响这条经营判断的新依据，沿用前版。"
    if observed:
        def display(value: str) -> str:
            return format(Decimal(value), ".4f" if observed.unit == "USD/share" else ".2f")
        effect = "低于登记值，需核对原因" if test_breached else "未低于登记值，持续性仍需核查"
        label = "每股研究口径现金流" if observed.unit == "USD/share" else "当期资本缓冲"
        reason += (f" 对照 {prior_test.origin_period_end} 版本的观察条件，{label}由 "
                   f"{display(prior_test.origin_value)} 变为 {display(observed.origin_value)} {observed.unit}，{effect}。")
    if counter_changed and not s.is_simulated and any("lost a major customer" in v for v in counter):
        reason += "核对流失客户的收入占比、续约时间与新增订单能否抵消影响，暂不推算损失金额。"
    if counter_changed and kind != "counter_evidence" and not s.is_simulated:
        reason += "反证也有变化，需复核。"
    carried = previous and kind in {"carried", "price_only", "simulation"}
    if carried and (previous.gaps or previous.status in {"weakened", "watch", "unresolved"}):
        reason += "前版未决事项仍待核实。"
    expectation = None
    if carried:
        expectation = previous.operating_expectation
    elif prior_test and not observed and not corrected and not b.historical_reconstruction:
        expectation = prior_test
    elif review and not s.is_simulated and not b.historical_reconstruction and b.form_type in ("10-K", "10-Q"):
        if previous and old_review == review and previous.operating_expectation:
            expectation = previous.operating_expectation
        else:
            expectation = expectation_for(review, s.snapshot_id, s.created_at)
    if expectation:
        watches.append(expectation.test.replace("本期", expectation.origin_period_end + " 登记值"))
    proposals = [p for p in s.pending_proposals if p.symbol == c.symbol]
    impacted = [p.target_claim_id for p in proposals]
    if (counter_changed or missing or test_breached or constraint_changed or status == "weakened") and not s.is_simulated:
        impacted.extend(t["claim_id"] for t in claims if t.get("claim_id") and
                        (t.get("symbol") or "").upper() == c.symbol.upper() and
                        (set(t.get("metric_keys") or []) & set(keys) or not t.get("metric_keys")))
    return ContinuousJudgment(
        judgment_id=identity, symbol=c.symbol, version_id=s.snapshot_id,
        previous_version_id=previous.version_id if previous else None,
        prior_statement=previous.statement if previous else None, statement=statement, subject=subject,
        status=status, reason=reason, change_kind=kind, metric_keys=keys, observed_metrics=metrics,
        metric_sources=sources, operating_version_id=(previous.operating_version_id or previous.version_id) if carried else s.snapshot_id,
        assumptions=assumptions, counter_evidence=counter, gaps=list(dict.fromkeys(gaps)), evidence_refs=refs,
        operating_review=review, operating_expectation=expectation,
        watch_conditions=list(dict.fromkeys(watches)), affected_claim_ids=list(dict.fromkeys(impacted)),
        review_required=not s.is_simulated and bool(proposals or missing or counter_changed or test_breached or constraint_changed or corrected or status == "weakened"),
        calculation_status=("available" if base else "unavailable") if goal == "valuation" else "not_applicable",
        comparison_scope=s.ranking_scope if c.symbol in s.ranking_order and len(s.candidates) > 1 else "unavailable",
        recommendation_status="needs_verification" if goal == "valuation" else "not_applicable")


def publish_judgments(snapshot: ContinuousResearchSnapshot, parent: ContinuousResearchSnapshot | None = None,
                      claims: list[dict[str, Any]] | None = None) -> ContinuousResearchSnapshot:
    judgments = [_build(snapshot, c, parent, claims or []) for c in snapshot.candidates]
    return snapshot.model_copy(update={"judgments": judgments})
