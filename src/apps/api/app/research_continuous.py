"""Continuous Research v1: multi-company versioned comparison, 1Y total return scenarios, incremental updates, and pinned snapshot Q&A."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .research_judgments import ContinuousJudgment, LABELS, metric_sources, publish_judgments
from .research_clock import us_equity_instant
from .research_operating_types import OperatingReview
from .research_continuous_coverage import SourceCheck, price_state
from .research_continuous_task import ContinuousTask, Goal, GoalResult, goal_for


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:16]}"


def _dec(val: Any) -> Decimal | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        d = Decimal(str(val).strip())
        return d if d.is_finite() else None
    except Exception:
        return None


def _q(val: Decimal | None, places: int = 2) -> str | None:
    if val is None:
        return None
    fmt = "1" if places <= 0 else "0." + ("0" * places)
    return str(val.quantize(Decimal(fmt), rounding=ROUND_HALF_UP))


RecommendationTier = Literal["prefer", "conditional", "low_appeal", "needs_verification"]
TriggerKind = Literal[
    "initial_t0",
    "candidate_added",
    "filing_update",
    "price_update",
    "news_check",
    "price_control_sim",
]
CheckStatus = Literal["checked_changed", "checked_unchanged", "check_failed"]
ProposalStatus = Literal["pending", "accepted", "rejected", "kept_dissent", "superseded"]


class _FrozenContinuousModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class MetricDatum(_FrozenContinuousModel):
    name: str = Field(min_length=1, max_length=120)
    value: str = Field(min_length=1, max_length=64)
    unit: str = Field(min_length=1, max_length=64)
    currency: str | None = Field(default=None, max_length=16)
    period_label: str = Field(min_length=1, max_length=64)
    definition: str = Field(min_length=1, max_length=240)
    source_id: str = Field(min_length=1, max_length=120)
    quotation: str | None = Field(default=None, max_length=1000)
    location: str | None = Field(default=None, max_length=240)


class CompanyFactBundleRef(_FrozenContinuousModel):
    """Reusable company-level fact bundle bound to exact accession, timestamps, and permissions."""

    bundle_id: str = Field(default_factory=lambda: _new_id("bnd"), min_length=1, max_length=120)
    entity_id: str = Field(min_length=1, max_length=120)
    cik: str = Field(min_length=1, max_length=20)
    symbol: str = Field(min_length=1, max_length=24)
    company_name: str = Field(min_length=1, max_length=200)
    sector_plugin: str | None = Field(default=None, max_length=80)
    disclosure_rule_version: str = Field(default="v4a.3", max_length=40)
    accession: str = Field(min_length=1, max_length=64)
    form_type: str = Field(min_length=1, max_length=32)
    period_end_date: str = Field(min_length=4, max_length=32)
    period_label: str = Field(min_length=1, max_length=64)
    disclosed_at: str = Field(min_length=4, max_length=64)
    obtained_at: str = Field(min_length=4, max_length=64)
    source_cached_at: str | None = None
    historical_reconstruction: bool = False
    revised_at: str | None = Field(default=None, max_length=64)
    source_ids: list[str] = Field(default_factory=list)
    content_sha256: str = Field(min_length=8, max_length=128)
    operating_review: OperatingReview | None = None
    operating_metrics: list[MetricDatum] = Field(default_factory=list)
    metric_provenance: dict[str, dict[str, str]] = Field(default_factory=dict)
    counter_evidence: list[str] = Field(default_factory=list)
    open_gaps: list[str] = Field(default_factory=list)
    # Key valuation & capital fields (string Decimals preserving precision)
    valuation_model: Literal["bank_total_return_v1", "corp_fcf_total_return_v1", "unknown"] = "bank_total_return_v1"
    tbvps_reported_usd: str | None = None
    tbvps_reported_basis: str | None = None
    tbvps_xbrl_std_usd: str | None = None
    rotce_pct: str | None = None
    cet1_pct: str | None = None
    cet1_reg_min_pct: str | None = None
    cet1_buffer_bps: str | None = None
    dividends_per_share_annual_usd: str | None = None
    nii_q_usd: str | None = None
    fcf_per_share_ttm_usd: str | None = None
    eps_ttm_usd: str | None = None
    revenue_yoy_pct: str | None = None
    operating_margin_pct: str | None = None
    roic_pct: str | None = None
    exportable: bool = True

    @model_validator(mode="after")
    def check_operating_scope(self) -> "CompanyFactBundleRef":
        review = self.operating_review
        if review:
            method = {"corp_fcf_total_return_v1": "corporate_cash_v1",
                      "bank_total_return_v1": "bank_capital_v1"}.get(self.valuation_model)
            if review.period_end != self.period_end_date or review.method != method:
                raise ValueError("Operating review does not match the method or period")
            if not set(review.source_ids).issubset(self.source_ids) or any(
                sid.startswith("sec:") and not sid.startswith(f"sec:{self.cik}:") for sid in review.source_ids
            ):
                raise ValueError("Operating evidence outside this bundle")
            if method == "corporate_cash_v1" and any(
                ref.partition("#")[0] not in review.source_ids
                for component in review.components for ref in component.sources
            ):
                raise ValueError("Cash component missing its underlying filing")
        return self

    def material(self) -> dict[str, Any]:
        """Collection metadata alone must not create an investment event."""
        return self.model_dump(mode="json", exclude={"bundle_id", "obtained_at", "source_cached_at", "historical_reconstruction"})


class ReferencePriceAnchor(_FrozenContinuousModel):
    symbol: str = Field(min_length=1, max_length=24)
    price_usd: str | None = None
    price_date: str | None = None
    session_close_at: str | None = None
    published_at: str | None = None
    exchange: str = "NYSE"
    provider: str = "twelve_data"
    license_scope: str = "dev_personal_non_commercial"
    is_simulated: bool = False
    split_basis: str = "split_adjusted_unadjusted_div"
    dividend_basis: str = "trailing_4q_declared_dps"
    price_disclosure_order: str = "disclosure_order_unknown"
    status: str = "missing_close"
    source_ref: str | None = None
    exportable: bool = True


class HoldingPeriodScenario(_FrozenContinuousModel):
    scenario_name: Literal["base", "downside", "upside"]
    horizon_months: int = Field(default=12, ge=1, le=120)
    currency: str = Field(default="USD", max_length=16)
    tbvps_basis: str | None = None
    starting_tbvps_usd: str | None = None
    rotce_assumption_pct: str | None = None
    coe_pct: str | None = None
    terminal_g_pct: str | None = None
    projected_ending_tbvps_usd: str | None = None
    target_ptbv_multiple: str | None = None
    valuation_basis: str | None = None
    starting_metric_per_share_usd: str | None = None
    projected_ending_metric_per_share_usd: str | None = None
    growth_assumption_pct: str | None = None
    target_multiple: str | None = None
    multiple_rationale: str
    ending_price_usd: str
    period_cash_dividends_per_share_usd: str
    dividend_rationale: str
    price_return_pct: str
    dividend_yield_pct: str
    total_return_pct: str
    formula_version: Literal["bank_total_return_v1", "corp_fcf_total_return_v1", "bank_total_return_v2", "corp_fcf_total_return_v2"] = "bank_total_return_v1"


class SensitivityPoint(_FrozenContinuousModel):
    rotce_pct: str | None = None
    target_ptbv: str | None = None
    growth_pct: str | None = None
    target_multiple: str | None = None
    total_return_pct: str


class FlipCondition(_FrozenContinuousModel):
    condition_id: str = Field(default_factory=lambda: _new_id("flp"), min_length=1, max_length=120)
    kind: Literal["price_threshold", "metric_threshold", "disclosure_event"]
    target_symbol: str = Field(min_length=1, max_length=24)
    metric_key: str = Field(min_length=1, max_length=80)
    operator: Literal["lt", "lte", "gt", "gte", "eq", "event"]
    threshold_value: str
    unit: str
    description: str = Field(min_length=1, max_length=600)
    effect_summary: str = Field(min_length=1, max_length=600)


class CandidateAssessment(_FrozenContinuousModel):
    symbol: str
    cik: str
    company_name: str
    fact_bundle: CompanyFactBundleRef
    reference_price: ReferencePriceAnchor | None = None
    scenarios: list[HoldingPeriodScenario] = Field(default_factory=list)
    sensitivity_grid: list[SensitivityPoint] = Field(default_factory=list)
    recommendation_tier: RecommendationTier
    valuation_method: str | None = None
    valuation_basis: str | None = None
    assumption_provenance: dict[str, str] = Field(default_factory=dict)
    verification_reasons: list[str] = Field(default_factory=list)
    verification_next_steps: list[str] = Field(default_factory=list)
    supporting_evidence: list[str] = Field(default_factory=list)
    counter_evidence: list[str] = Field(default_factory=list)
    evidence_independence: str = "unverified"
    invalidation_conditions: list[str] = Field(default_factory=list)
    relative_to: list[str] = Field(default_factory=list)
    decisive_reasons: list[str] = Field(default_factory=list)
    strongest_counterpoint: str = ""
    missing_inputs: list[str] = Field(default_factory=list)
    reused_from_snapshot_id: str | None = None


class DualPriceDecomposition(_FrozenContinuousModel):
    symbol: str
    old_price_usd: str | None = None
    new_price_usd: str | None = None
    old_base_return_pct: str | None = None
    new_facts_at_old_price_return_pct: str | None = None
    new_facts_at_new_price_return_pct: str | None = None
    fundamental_effect_pp: str | None = None
    price_effect_pp: str | None = None
    assumption_effect_pp: str | None = None
    unresolved_reason: str | None = None
    ranking_at_old_price: list[str] = Field(default_factory=list)
    ranking_at_new_price: list[str] = Field(default_factory=list)
    ranking_groups_at_old_price: list[list[str]] = Field(default_factory=list)
    ranking_groups_at_new_price: list[list[str]] = Field(default_factory=list)


class MetricChangeEntry(_FrozenContinuousModel):
    symbol: str
    metric_name: str
    old_value: str | None = None
    new_value: str | None = None
    unit: str = ""
    source_id: str | None = None
    source_ids: list[str] = Field(default_factory=list)
    impact_note: str = ""


class SnapshotDiff(_FrozenContinuousModel):
    parent_snapshot_id: str | None = None
    comparison_baseline_id: str | None = None
    comparison_scope_changed: bool = False
    comparison_became_available: bool = False
    trigger_kind: TriggerKind
    conclusion_changed: bool = False
    ranking_changed: bool = False
    old_ranking: list[str] = Field(default_factory=list)
    new_ranking: list[str] = Field(default_factory=list)
    old_ranking_groups: list[list[str]] = Field(default_factory=list)
    new_ranking_groups: list[list[str]] = Field(default_factory=list)
    affected_symbols: list[str] = Field(default_factory=list)
    reused_symbols: list[str] = Field(default_factory=list)
    report_period_mismatch_notes: list[str] = Field(default_factory=list)
    metric_changes: list[MetricChangeEntry] = Field(default_factory=list)
    assumption_impacts: list[str] = Field(default_factory=list)
    dual_price_decompositions: list[DualPriceDecomposition] = Field(default_factory=list)
    cumulative_decompositions: list[DualPriceDecomposition] = Field(default_factory=list)
    relative_position_changes: list[dict[str, str]] = Field(default_factory=list)
    primary_driver_symbol: str | None = None
    primary_driver_reason: str | None = None
    attribution_method: str = "Fixed order: operating inputs, growth/multiple assumptions, then price; interaction belongs to the later step."
    signal_assessment: dict[str, Any] = Field(default_factory=lambda: {
        "status": "disabled", "reason": "No independently validated signal inputs are available."})
    explanation: str = ""
    check_status: CheckStatus = "checked_unchanged"
    check_error: str | None = None
    last_successful_check_at: str | None = None


class PendingJudgmentProposal(_FrozenContinuousModel):
    proposal_id: str = Field(default_factory=lambda: _new_id("prop"), min_length=1, max_length=120)
    target_claim_id: str = Field(min_length=1, max_length=120)
    base_ledger_version: int | None = Field(default=None, ge=1)
    affected_metric_keys: list[str] = Field(default_factory=list)
    target_kind: Literal["confirmed_thesis", "holding_reason"] = "confirmed_thesis"
    symbol: str = Field(min_length=1, max_length=24)
    old_statement: str = Field(min_length=1, max_length=2000)
    proposed_statement: str = Field(min_length=1, max_length=2000)
    evidence_refs: list[str] = Field(default_factory=list)
    rationale: str = Field(min_length=1, max_length=1500)
    status: ProposalStatus = "pending"
    decided_at: str | None = None
    decision_note: str | None = None
    prior_decision_proposal_id: str | None = None
    prior_decision_snapshot_id: str | None = None
    prior_decision: Literal["accepted", "rejected", "kept_dissent"] | None = None
    superseded_reason: str | None = None
    successor_proposal_id: str | None = None
    successor_snapshot_id: str | None = None


ComparisonStatus = Literal["complete", "partial", "pending", "not_applicable", "simulation"]


class PublishedComparison(_FrozenContinuousModel):
    """Self-contained pointer to the last complete, real group comparison."""

    snapshot_id: str
    price_date: str
    symbols: list[str]
    ranking_groups: list[list[str]]
    split_basis: str
    dividend_basis: str
    currency: str
    horizon_months: int


class ContinuousResearchSnapshot(_FrozenContinuousModel):
    judgments: list[ContinuousJudgment] = Field(default_factory=list)
    goal_results: list[GoalResult] = Field(default_factory=list)
    task: ContinuousTask | None = None
    schema_version: Literal["v1"] = "v1"
    snapshot_id: str = Field(default_factory=lambda: _new_id("csnp"), min_length=1, max_length=120)
    topic_id: str = Field(min_length=1, max_length=120)
    version_id: str | None = None
    parent_snapshot_id: str | None = None
    account_id: str = Field(min_length=1, max_length=120)
    as_of: str = Field(min_length=4, max_length=64)
    created_at: str = Field(default_factory=lambda: _utcnow().isoformat())
    trigger_kind: TriggerKind = "initial_t0"
    question: str = Field(min_length=1, max_length=10000)
    horizon_months: int = Field(default=12, ge=1, le=120)
    currency: str = Field(default="USD", max_length=16)
    candidates: list[CandidateAssessment] = Field(default_factory=list)
    ranking_order: list[str] = Field(default_factory=list)
    ranking_groups: list[list[str]] = Field(default_factory=list)
    ranking_scope: Literal["complete", "partial", "unavailable"] = "unavailable"
    comparison_status: ComparisonStatus = "not_applicable"
    comparison_issues: list[str] = Field(default_factory=list)
    last_valid_comparison: PublishedComparison | None = None
    flip_conditions: list[FlipCondition] = Field(default_factory=list)
    comparability_warnings: list[str] = Field(default_factory=list)
    update_diff: SnapshotDiff | None = None
    pending_proposals: list[PendingJudgmentProposal] = Field(default_factory=list)
    tracking_status: Literal["untracked", "tracked"] = "untracked"
    source_event_keys: list[str] = Field(default_factory=list)
    reused_operating_research: bool = False
    exportable: bool = True
    is_simulated: bool = False

    @property
    def comparison_baseline_id(self) -> str | None:
        if self.update_diff and self.update_diff.comparison_baseline_id:
            return self.update_diff.comparison_baseline_id
        return self.parent_snapshot_id or (self.update_diff.parent_snapshot_id if self.update_diff else None)


class ContinuousTopicHistoryView(_FrozenContinuousModel):
    holding_conditions: list[dict[str, Any]] = Field(default_factory=list)
    pending_proposals: list[dict[str, Any]] = Field(default_factory=list)
    source_checks: list[SourceCheck] = Field(default_factory=list)
    tracking_companies: list[dict[str, Any]] = Field(default_factory=list)
    tracking_reasons: dict[str, list[Literal["holding", "watchlist", "explicit", "this_topic", "other_topic", "disabled", "unresolved"]]] = Field(default_factory=dict)
    topic_id: str
    tracking_status: Literal["untracked", "tracked"] = "untracked"
    latest_snapshot_id: str | None = None
    latest_check_status: CheckStatus | None = None
    latest_check_error: str | None = None
    last_successful_check_at: str | None = None
    snapshots: list[ContinuousResearchSnapshot] = Field(default_factory=list)
    latest_snapshot: ContinuousResearchSnapshot | None = None


@dataclass(frozen=True)
class ScenarioFactors:
    """Unrounded 3C control inputs. Return only after the full scenario passes validation."""
    metric_per_share: Decimal
    multiple: Decimal
    dividend: Decimal


def compute_bank_holding_period_scenarios(
    bundle: CompanyFactBundleRef,
    price_anchor: ReferencePriceAnchor | None,
    *,
    horizon_months: int = 12,
    currency: str = "USD",
    coe_pct: str = "10.0",
    terminal_g_pct: str = "3.0",
    _raw_base_return: list[Decimal] | None = None,
    _base_factors: list[ScenarioFactors] | None = None,
) -> tuple[list[HoldingPeriodScenario], list[SensitivityPoint], list[str]]:
    """Deterministically compute 1Y total return scenarios: (Ending Price - Ref Price + Dividends) / Ref Price."""
    missing: list[str] = []
    starting_tbvps = _dec(bundle.tbvps_reported_usd)
    tbvps_basis = bundle.tbvps_reported_basis or "reported_market_convention"
    if starting_tbvps is None or starting_tbvps <= 0:
        starting_tbvps = _dec(bundle.tbvps_xbrl_std_usd)
        tbvps_basis = "xbrl_std_fallback"
    if starting_tbvps is None or starting_tbvps <= 0:
        missing.append("tbvps_usd")

    rotce_base = _dec(bundle.rotce_pct)
    if rotce_base is None:
        missing.append("rotce_pct")

    ref_price = _dec(price_anchor.price_usd) if price_anchor is not None else None
    valid_price_status = price_anchor is not None and price_anchor.status in (
        "current_close",
        "historical_reference",
    )
    if ref_price is None or ref_price <= 0 or not valid_price_status:
        missing.append("reference_price_usd")

    ke_base = _dec(coe_pct)
    g_base = _dec(terminal_g_pct)
    if ke_base is None or g_base is None or ke_base <= 0 or ke_base <= g_base:
        missing.append("valid_cost_of_equity")
    if rotce_base is not None and rotce_base <= 0:
        missing.append("positive_rotce_model_applicability")

    ann_div = _dec(bundle.dividends_per_share_annual_usd)
    if ann_div is None or ann_div < 0:
        missing.append("dividends_per_share_annual_usd")
    missing.extend(gap for gap in bundle.open_gaps if gap.startswith("newer_earnings_release_pending_verification:"))
    if missing:
        return [], [], missing

    assert starting_tbvps is not None and rotce_base is not None and ref_price is not None and ann_div is not None
    div_rationale = f"Trailing four-quarter common dividends (${_q(ann_div, 2)}/yr) prorated for {horizon_months}m."
    raw_period_div = ann_div * Decimal(horizon_months) / Decimal("12")
    period_div = raw_period_div.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    horizon_yrs = Decimal(horizon_months) / Decimal("12")
    scenario_specs: list[tuple[Literal["base", "downside", "upside"], Decimal, Decimal, Decimal, str]] = [
        (
            "base",
            rotce_base,
            ke_base,
            g_base,
            f"Gordon P/TBV = (ROTCE {_q(rotce_base)}% - g {_q(g_base)}%) / (Ke {_q(ke_base)}% - g {_q(g_base)}%)",
        ),
        (
            "downside",
            rotce_base - Decimal("2.50"),
            ke_base + Decimal("1.00"),
            g_base - Decimal("0.50"),
            "Downside stress (-250 bps ROTCE, +100 bps Ke, -50 bps g)",
        ),
        (
            "upside",
            rotce_base + Decimal("1.50"),
            ke_base - Decimal("0.50"),
            g_base,
            "Upside case (+150 bps ROTCE, -50 bps Ke)",
        ),
    ]

    for name, s_rotce, s_ke, s_g, _ in scenario_specs:
        # The published two-decimal inputs must also leave a positive denominator.
        if s_ke <= 0 or s_ke - s_g < Decimal("0.01") or _q(s_ke) == "0.00":
            missing.append(f"{name}_valid_cost_of_equity")
        if s_rotce <= 0:
            missing.append(f"{name}_positive_rotce_model_applicability")
        if raw_period_div > starting_tbvps * s_rotce / Decimal("100") * horizon_yrs:
            missing.append(f"{name}_dividend_exceeds_modeled_earnings")
        if starting_tbvps * (Decimal("1") + s_rotce / Decimal("100") * horizon_yrs) - raw_period_div <= 0:
            missing.append(f"{name}_positive_ending_tbvps")
    if missing:
        return [], [], missing

    scenarios: list[HoldingPeriodScenario] = []
    raw_base: Decimal | None = None
    raw_returns: list[Decimal] = []
    for name, s_rotce, s_ke, s_g, rationale in scenario_specs:
        ptbv = max(Decimal("0.30"), (s_rotce - s_g) / (s_ke - s_g))
        # Retained earnings grow TBVPS while distributed cash dividends reduce ending TBVPS cleanly
        ending_tbvps = max(
            Decimal("0.01"),
            starting_tbvps * (Decimal("1") + (s_rotce / Decimal("100")) * horizon_yrs) - raw_period_div,
        )
        ending_px = ending_tbvps * ptbv
        px_ret = (ending_px - ref_price) / ref_price * Decimal("100")
        div_yld = raw_period_div / ref_price * Decimal("100")
        tot_ret = (ending_px - ref_price + raw_period_div) / ref_price * Decimal("100")
        raw_returns.append(tot_ret)
        if name == "base":
            raw_base = tot_ret
            factors = ScenarioFactors(ending_tbvps, ptbv, raw_period_div)
        scenarios.append(
            HoldingPeriodScenario(
                scenario_name=name,
                horizon_months=horizon_months,
                currency=currency,
                tbvps_basis=tbvps_basis,
                starting_tbvps_usd=_q(starting_tbvps, 2) or "0.00",
                rotce_assumption_pct=_q(s_rotce, 2) or "0.00",
                coe_pct=_q(s_ke, 2) or "10.00",
                terminal_g_pct=_q(s_g, 2) or "3.00",
                projected_ending_tbvps_usd=_q(ending_tbvps, 2) or "0.00",
                target_ptbv_multiple=_q(ptbv, 2) or "1.00",
                multiple_rationale=rationale,
                ending_price_usd=_q(ending_px, 2) or "0.00",
                period_cash_dividends_per_share_usd=_q(period_div, 2) or "0.00",
                dividend_rationale=div_rationale,
                price_return_pct=_q(px_ret, 2) or "0.00",
                dividend_yield_pct=_q(div_yld, 2) or "0.00",
                total_return_pct=_q(tot_ret, 2) or "0.00",
                formula_version="bank_total_return_v2",
            )
        )

    if not (raw_returns[1] <= raw_returns[0] <= raw_returns[2]):
        return [], [], ["scenario_direction_invalid"]

    base_ptbv = max(Decimal("0.30"), (rotce_base - g_base) / (ke_base - g_base))
    grid: list[SensitivityPoint] = []
    for dr in (Decimal("-2.00"), Decimal("0.00"), Decimal("2.00")):
        r_val = rotce_base + dr
        if r_val <= 0:
            return [], [], ["sensitivity_positive_rotce_model_applicability"]
        if raw_period_div > starting_tbvps * r_val / Decimal("100") * horizon_yrs:
            return [], [], ["sensitivity_dividend_exceeds_modeled_earnings"]
        if starting_tbvps * (Decimal("1") + r_val / Decimal("100") * horizon_yrs) - raw_period_div <= 0:
            return [], [], ["sensitivity_positive_ending_tbvps"]
        e_tbv = max(
            Decimal("0.01"),
            starting_tbvps * (Decimal("1") + (r_val / Decimal("100")) * horizon_yrs) - raw_period_div,
        )
        for dm in (Decimal("-0.25"), Decimal("0.00"), Decimal("0.25")):
            m_val = max(Decimal("0.30"), base_ptbv + dm)
            e_px = e_tbv * m_val
            t_ret = (e_px - ref_price + raw_period_div) / ref_price * Decimal("100")
            grid.append(
                SensitivityPoint(
                    rotce_pct=_q(r_val, 2) or "0.00",
                    target_ptbv=_q(m_val, 2) or "1.00",
                    total_return_pct=_q(t_ret, 2) or "0.00",
                )
            )
    if _raw_base_return is not None and raw_base is not None:
        _raw_base_return.append(raw_base)
    if _base_factors is not None and raw_base is not None:
        _base_factors.append(factors)
    return scenarios, grid, []


def compute_corp_holding_period_scenarios(
    bundle: CompanyFactBundleRef,
    price_anchor: ReferencePriceAnchor | None,
    *,
    horizon_months: int = 12,
    currency: str = "USD",
    _raw_base_return: list[Decimal] | None = None,
    _base_factors: list[ScenarioFactors] | None = None,
) -> tuple[list[HoldingPeriodScenario], list[SensitivityPoint], list[str]]:
    """Deterministically compute 1Y total return scenarios for non-financial corporates (FCF/EPS * exit multiple + DPS)."""
    missing: list[str] = []
    fcf_ps = _dec(bundle.fcf_per_share_ttm_usd)
    eps_ps = _dec(bundle.eps_ttm_usd)
    if fcf_ps is not None and fcf_ps > 0:
        start_metric = fcf_ps
        basis = "fcf_per_share_ttm"
    elif eps_ps is not None and eps_ps > 0:
        start_metric = eps_ps
        basis = "eps_ttm"
    else:
        start_metric = None
        basis = "fcf_per_share_ttm"
        missing.append("fcf_or_eps_per_share_usd")

    ref_price = _dec(price_anchor.price_usd) if price_anchor is not None else None
    valid_price_status = price_anchor is not None and price_anchor.status in (
        "current_close",
        "historical_reference",
    )
    if ref_price is None or ref_price <= 0 or not valid_price_status:
        missing.append("reference_price_usd")

    ann_div = _dec(bundle.dividends_per_share_annual_usd)
    if ann_div is None or ann_div < 0:
        missing.append("dividends_per_share_annual_usd")

    if missing:
        return [], [], missing

    assert start_metric is not None and ref_price is not None
    raw_g = _dec(bundle.revenue_yoy_pct)
    base_g = max(Decimal("-5.00"), min(Decimal("20.00"), raw_g)) if raw_g is not None else Decimal("6.00")
    base_mult_cap = Decimal("28.00") if basis == "fcf_per_share_ttm" else Decimal("25.00")
    slope = Decimal("0.60") if basis == "fcf_per_share_ttm" else Decimal("0.50")
    raw_base_mult = max(Decimal("10.00"), min(base_mult_cap, Decimal("12.00") + base_g * slope))
    base_mult = raw_base_mult.quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )

    assert ann_div is not None
    div_rationale = f"Trailing annual dividends (${_q(ann_div, 2)}/yr) prorated for {horizon_months}m."
    raw_period_div = ann_div * Decimal(horizon_months) / Decimal("12")
    period_div = raw_period_div.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    horizon_yrs = Decimal(horizon_months) / Decimal("12")

    specs: list[tuple[Literal["base", "downside", "upside"], Decimal, Decimal, str]] = [
        (
            "base",
            base_g,
            raw_base_mult,
            f"Base {basis} growth {_q(base_g)}% at {base_mult}x exit multiple",
        ),
        (
            "downside",
            max(Decimal("-10.00"), base_g - Decimal("6.00")),
            max(Decimal("8.00"), raw_base_mult * Decimal("0.80")),
            "Downside compression (-600 bps growth, -20% multiple)",
        ),
        (
            "upside",
            min(Decimal("25.00"), base_g + Decimal("4.00")),
            min(Decimal("32.00"), raw_base_mult * Decimal("1.15")),
            "Upside expansion (+400 bps growth, +15% multiple)",
        ),
    ]

    scenarios: list[HoldingPeriodScenario] = []
    raw_base: Decimal | None = None
    for name, g_pct, mult, rationale in specs:
        factor = Decimal(str((1.0 + float(g_pct) / 100.0) ** float(horizon_yrs)))
        ending_metric = max(Decimal("0.01"), start_metric * factor)
        ending_px = ending_metric * mult
        px_ret = (ending_px - ref_price) / ref_price * Decimal("100")
        div_yld = raw_period_div / ref_price * Decimal("100")
        tot_ret = (ending_px - ref_price + raw_period_div) / ref_price * Decimal("100")
        if name == "base":
            raw_base = tot_ret
            factors = ScenarioFactors(ending_metric, mult, raw_period_div)
        scenarios.append(
            HoldingPeriodScenario(
                scenario_name=name,
                horizon_months=horizon_months,
                currency=currency,
                valuation_basis=basis,
                starting_metric_per_share_usd=_q(start_metric, 2) or "0.00",
                projected_ending_metric_per_share_usd=_q(ending_metric, 2) or "0.00",
                growth_assumption_pct=_q(g_pct, 2) or "0.00",
                target_multiple=_q(mult, 2) or "12.00",
                multiple_rationale=rationale,
                ending_price_usd=_q(ending_px, 2) or "0.00",
                period_cash_dividends_per_share_usd=_q(period_div, 2) or "0.00",
                dividend_rationale=div_rationale,
                price_return_pct=_q(px_ret, 2) or "0.00",
                dividend_yield_pct=_q(div_yld, 2) or "0.00",
                total_return_pct=_q(tot_ret, 2) or "0.00",
                formula_version="corp_fcf_total_return_v2",
            )
        )

    grid: list[SensitivityPoint] = []
    for dg in (Decimal("-3.00"), Decimal("0.00"), Decimal("3.00")):
        g_val = max(Decimal("-10.00"), base_g + dg)
        fac = Decimal(str((1.0 + float(g_val) / 100.0) ** float(horizon_yrs)))
        em = max(Decimal("0.01"), start_metric * fac)
        for dm in (Decimal("-2.00"), Decimal("0.00"), Decimal("2.00")):
            m_val = max(Decimal("8.00"), raw_base_mult + dm)
            e_px = em * m_val
            t_ret = (e_px - ref_price + raw_period_div) / ref_price * Decimal("100")
            grid.append(
                SensitivityPoint(
                    growth_pct=_q(g_val, 2) or "0.00",
                    target_multiple=_q(m_val, 2) or "12.00",
                    total_return_pct=_q(t_ret, 2) or "0.00",
                )
            )
    if _raw_base_return is not None and raw_base is not None:
        _raw_base_return.append(raw_base)
    if _base_factors is not None and raw_base is not None:
        _base_factors.append(factors)
    return scenarios, grid, []


def compute_candidate_holding_period_scenarios(
    bundle: CompanyFactBundleRef,
    price_anchor: ReferencePriceAnchor | None,
    *,
    horizon_months: int = 12,
    currency: str = "USD",
    _raw_base_return: list[Decimal] | None = None,
) -> tuple[list[HoldingPeriodScenario], list[SensitivityPoint], list[str]]:
    """Dispatch holding-period valuation to bank P/TBV-ROTCE or corporate FCF/EPS model."""
    if bundle.valuation_model == "unknown":
        return [], [], ["valuation_method_and_industry"]
    is_bank_bundle = (
        bundle.valuation_model == "bank_total_return_v1"
        and (bundle.tbvps_reported_usd is not None or bundle.tbvps_xbrl_std_usd is not None or bundle.rotce_pct is not None or bundle.sector_plugin == "v4a_us_major_banks")
    )
    if is_bank_bundle:
        return compute_bank_holding_period_scenarios(bundle, price_anchor, horizon_months=horizon_months, currency=currency, _raw_base_return=_raw_base_return)
    return compute_corp_holding_period_scenarios(bundle, price_anchor, horizon_months=horizon_months, currency=currency, _raw_base_return=_raw_base_return)


def _base_return(c: CandidateAssessment) -> Decimal | None:
    if c.missing_inputs:
        return None
    for s in c.scenarios:
        if s.scenario_name == "base":
            return _dec(s.total_return_pct)
    return None


def _downside_return(c: CandidateAssessment) -> Decimal | None:
    for s in c.scenarios:
        if s.scenario_name == "downside":
            return _dec(s.total_return_pct)
    return None


def _display_value(value: str | None, *, prefix: str = "", suffix: str = "", signed: bool = False) -> str:
    if value is None or value == "":
        return "unavailable"
    number = _dec(value)
    sign = "+" if signed and number is not None and number > 0 and not value.startswith("+") else ""
    return f"{prefix}{sign}{value}{suffix}"


def _assess_evidence(bundle: CompanyFactBundleRef, goal: Goal, reused: str | None) -> CandidateAssessment:
    reasons: list[str] = []
    missing: list[str] = []
    if goal == "dividend_safety":
        dividend = _dec(bundle.dividends_per_share_annual_usd)
        if dividend is None or dividend < 0:
            missing.append("缺少核实的年度每股股息")
        elif dividend == 0:
            reasons.append("已披露年度股息为零，无法计算分红覆盖倍数。")
        else:
            reasons.append(f"年度每股股息为 ${dividend}。")
        if bundle.valuation_model == "corp_fcf_total_return_v1":
            cash = _dec(bundle.fcf_per_share_ttm_usd)
            if cash is None:
                missing.append("缺少近十二个月每股自由现金流")
            elif dividend is not None and dividend > 0:
                reasons.append(f"近十二个月每股自由现金流 ${cash} ÷ 年度每股股息 ${dividend} = {_q(cash / dividend)} 倍。"
                               + ("现金流未覆盖年度股息。" if cash < dividend else "现金流覆盖年度股息。"))
                missing.append("需核对现金流与股息期间并核实未来资本开支")
        elif bundle.valuation_model == "bank_total_return_v1":
            buffer = _dec(bundle.cet1_buffer_bps)
            if buffer is None:
                missing.append("缺少核心一级资本缓冲")
            else:
                reasons.append(f"核心一级资本缓冲为 {buffer} 个基点，仅反映监管空间。")
            missing.append("需核对银行分派限制与压力测试结果")
        else:
            missing.append("行业与适用的分红分析方法尚未核实")
        counter = "分红政策可能改变，历史分派与现金流不能保证未来分红。"
    else:
        for name, value in (("每股收益（美元）", bundle.eps_ttm_usd), ("营收同比（%）", bundle.revenue_yoy_pct),
                            ("每股有形账面价值（美元）", bundle.tbvps_reported_usd), ("ROTCE（%）", bundle.rotce_pct),
                            ("年度每股股息（美元）", bundle.dividends_per_share_annual_usd)):
            if value is not None:
                reasons.append(f"{name} {value}")
        if not reasons:
            missing.append("缺少可核对的披露指标")
        counter = "仅展示已提取的期间指标，其他事实请回到原始披露核对。"
    return CandidateAssessment(symbol=bundle.symbol, cik=bundle.cik, company_name=bundle.company_name,
        fact_bundle=bundle, recommendation_tier="needs_verification", decisive_reasons=reasons,
        missing_inputs=missing, strongest_counterpoint=counter, reused_from_snapshot_id=reused)


@dataclass(frozen=True)
class _Comparison:
    status: ComparisonStatus
    scope: Literal["complete", "partial", "unavailable"]
    members: frozenset[str]
    issues: list[str]
    basis: tuple[str, str, str] | None = None

    def publish(self, snapshot_id: str, groups: list[list[str]], currency: str,
                horizon_months: int) -> PublishedComparison | None:
        if self.status != "complete" or self.basis is None:
            return None
        day, split, dividend = self.basis
        return PublishedComparison(snapshot_id=snapshot_id, price_date=day, symbols=sorted(self.members),
                                   ranking_groups=groups, split_basis=split, dividend_basis=dividend,
                                   currency=currency, horizon_months=horizon_months)


def _comparison_eligibility(
    raw_items: list[tuple[CompanyFactBundleRef, ReferencePriceAnchor | None, str | None]],
    valued: set[str], *, as_of: str, price_as_of: str, currency: str, simulated: bool,
) -> _Comparison:
    """Select one unambiguous group for the target session, independently of input order."""
    if len(raw_items) < 2:
        return _Comparison("simulation" if simulated else "not_applicable",
                           "complete" if valued else "unavailable", frozenset(valued), [])
    issues: list[str] = []
    groups: dict[tuple[str, str, str], set[str]] = {}
    for b, price, _ in raw_items:
        if b.symbol not in valued or price is None:
            continue
        if price.symbol != b.symbol or currency != "USD":
            issues.append(f"{b.symbol} 的证券或币种与估值依据不一致。")
            continue
        manual = price.provider in ("manual", "manual_input")
        split = price.split_basis.strip()
        if manual and split in ("", "unknown"):
            split = "manual_reference"
        if split in ("", "unknown") or price.dividend_basis != "trailing_4q_declared_dps":
            issues.append(f"{b.symbol} 的复权或分红口径待核实。")
            continue
        try:
            cutoff = us_equity_instant(as_of)
            if any(us_equity_instant(stamp) > cutoff for stamp in (b.disclosed_at, b.revised_at) if stamp):
                issues.append(f"{b.symbol} 的披露晚于研究截止时间。")
                continue
            if any(us_equity_instant(stamp) > cutoff for stamp in (price.session_close_at, price.published_at) if stamp):
                issues.append(f"{b.symbol} 的报价晚于研究截止时间。")
                continue
            # Recheck carried-over 'current_close' labels against the new session.
            # Hypothetical prices are bound to the simulation's own target day.
            target = us_equity_instant(price_as_of)
            day = price.price_date
            if not day:
                issues.append(f"{b.symbol} 缺少报价日期。")
                continue
            check_at = price_as_of if manual else target.isoformat()
            if price_state(day, check_at, price.exchange, manual or split == "manual_reference") != "current_close":
                issues.append(f"{b.symbol} 的报价为 {day}，等待目标交易日的报价。")
                continue
        except ValueError:
            issues.append(f"{b.symbol} 的披露或报价时点无法核实。")
            continue
        groups.setdefault((day, split, price.dividend_basis), set()).add(b.symbol)

    if len(groups) > 1:
        issues.append("公司间报价日期、复权或分红口径不一致。")
    # Tied subsets lack a preferred basis. Never choose a leader by arrival order.
    size = max((len(g) for g in groups.values()), default=0)
    best = [basis for basis, g in groups.items() if len(g) == size and size >= 2]
    basis = best[0] if len(best) == 1 else None
    members = frozenset(groups[basis]) if basis else frozenset()
    scope = "unavailable" if not members else "complete" if len(members) == len(raw_items) else "partial"
    status = "simulation" if simulated else "pending" if not members else scope
    if scope == "partial":
        issues.append(f"当前仅可比较 {'、'.join(sorted(members))}，全组排序待核实。")
    return _Comparison(status, scope, members, issues, basis)


def _assess_and_rank_candidates(
    raw_items: list[tuple[CompanyFactBundleRef, ReferencePriceAnchor | None, str | None]],
    *,
    horizon_months: int,
    currency: str,
    goal: Goal = "valuation",
    as_of: str,
    price_as_of: str | None = None,
    simulated: bool = False,
) -> tuple[list[CandidateAssessment], _Comparison, list[FlipCondition], list[str]]:
    if goal != "valuation":
        comparison = _Comparison("not_applicable", "unavailable", frozenset(), [])
        return [_assess_evidence(b, goal, reused) for b, _, reused in raw_items], comparison, [], []
    interim: list[tuple[CompanyFactBundleRef, ReferencePriceAnchor | None, list[HoldingPeriodScenario], list[SensitivityPoint], list[str], str | None]] = []
    warnings: list[str] = []
    period_labels = {b.period_label for b, _, _ in raw_items}
    if len(period_labels) > 1:
        warnings.append(
            "Reporting period mismatch across candidates: "
            + ", ".join(f"{b.symbol}={b.period_label} ({b.period_end_date})" for b, _, _ in raw_items)
        )
    val_models = {b.valuation_model for b, _, _ in raw_items}
    if len(val_models) > 1:
        warnings.append(
            "跨行业使用不同估值方法（"
            + ", ".join(f"{b.symbol}={b.valuation_model}" for b, _, _ in raw_items)
            + f"）。共同口径为 {horizon_months} 个月、{currency}、含现金股息的情景总回报；排名依据基准情景。"
            "银行的市价/有形账面价值和有形普通股权益回报率，不能与一般企业的市价/自由现金流、营收增长率或营业利润率直接横向比较。"
            "报告截止日相同也可能采用不同的指标期间；情景假设并非预测。"
        )

    priced = [p for _, p, _ in raw_items if p and p.price_usd and not p.is_simulated]
    if len({p.price_date for p in priced}) > 1:
        dates = "、".join(f"{p.symbol} {p.price_date or '日期未知'}" for p in priced)
        warnings.append(f"各公司报价日期不同（{dates}）。仅按各自参考价重估，全组同日排序仍待核实。")
    if len({(p.split_basis, p.dividend_basis) for p in priced}) > 1:
        warnings.append("公司间复权或分红口径不同，需核实公司行为后再判断相对吸引力。")
    for bundle, price_anchor, reused_id in raw_items:
        scenarios, grid, missing = compute_candidate_holding_period_scenarios(
            bundle, price_anchor, horizon_months=horizon_months, currency=currency
        )
        all_missing = list(dict.fromkeys([*missing]))
        if price_anchor is not None and price_anchor.is_simulated:
            warnings.append(f"{bundle.symbol} uses simulated price control (${price_anchor.price_usd}) — isolated from real evidence.")
        if price_anchor is not None and price_anchor.price_disclosure_order == "close_before_disclosure":
            warnings.append(f"{bundle.symbol} quote closed prior to disclosure timestamp; price_disclosure_order=close_before_disclosure.")
        interim.append((bundle, price_anchor, scenarios, grid, all_missing, reused_id))

    valued = {b.symbol for b, _, scenarios, _, gaps, _ in interim if scenarios and not gaps}
    comparison = _comparison_eligibility(raw_items, valued, as_of=as_of, price_as_of=price_as_of or as_of,
                                         currency=currency, simulated=simulated)

    def _sort_key(item: tuple[CompanyFactBundleRef, Any, list[HoldingPeriodScenario], Any, list[str], Any]) -> tuple[int, Decimal, str]:
        sc = item[2]
        if item[0].symbol in comparison.members:
            ret = Decimal(sc[0].total_return_pct)
            return (0, -ret, item[0].symbol)
        return (1, Decimal("0"), item[0].symbol)

    sorted_interim = sorted(interim, key=_sort_key)
    all_symbols = [it[0].symbol for it in sorted_interim]
    priced_count = sum(1 for it in sorted_interim if it[2] and not it[4])
    incomplete_peer_set = len(sorted_interim) >= 2 and priced_count < len(sorted_interim)
    if incomplete_peer_set:
        missing_syms = "、".join(it[0].symbol for it in sorted_interim if not it[2] or it[4])
        if priced_count == 0:
            scope_note = "尚无可计算的含息回报情景，暂不能比较。"
        elif priced_count == 1:
            scope_note = f"仅 {next(iter(valued))} 可计算含息回报，暂不能判断相对优劣。"
        else:
            scope_note = "目前只能比较资料齐全的公司。"
        comparison.issues.append(f"{scope_note}全组排序仍需补齐 {missing_syms} 的估值依据。")
    warnings.extend(comparison.issues)

    assessed: list[CandidateAssessment] = []
    for idx, (bundle, price_anchor, scenarios, grid, missing, reused_id) in enumerate(sorted_interim):
        peers = [s for s in all_symbols if s != bundle.symbol and s in comparison.members] if bundle.symbol in comparison.members else []
        if bundle.valuation_model == "unknown":
            reasons: list[str] = ["Industry and applicable valuation method have not been verified."]
        elif bundle.valuation_model == "corp_fcf_total_return_v1" and not (
            bundle.tbvps_reported_usd or bundle.rotce_pct
        ):
            reasons: list[str] = [
                f"Operating snapshot ({bundle.period_label}, {bundle.form_type} {bundle.accession}): "
                f"FCF/sh={_display_value(bundle.fcf_per_share_ttm_usd, prefix='$')}, EPS={_display_value(bundle.eps_ttm_usd, prefix='$')}, "
                f"Rev YoY={_display_value(bundle.revenue_yoy_pct, suffix='%')}, OpMargin={_display_value(bundle.operating_margin_pct, suffix='%')}, ROIC={_display_value(bundle.roic_pct, suffix='%')}."
            ]
        else:
            reasons = [
                f"Operating snapshot ({bundle.period_label}, {bundle.form_type} {bundle.accession}): "
                f"TBVPS={_display_value(bundle.tbvps_reported_usd or bundle.tbvps_xbrl_std_usd, prefix='$')}, "
                f"ROTCE={_display_value(bundle.rotce_pct, suffix='%')}, CET1={_display_value(bundle.cet1_pct, suffix='%')} "
                f"(buffer {_display_value(bundle.cet1_buffer_bps, suffix=' bps', signed=True)})."
            ]
        if missing or not scenarios:
            tier: RecommendationTier = "needs_verification"
            if "dividends_per_share_annual_usd" in missing:
                reasons.append("缺少可核验的年度每股宣告股息。支付额不能代替宣告额，暂不计算含息回报。")
            reasons.append(f"Valuation & holding-period total return pending missing inputs: {', '.join(missing)}.")
        else:
            b_sc = scenarios[0]
            d_sc = scenarios[1]
            reasons.append(
                f"{horizon_months}m base total return {b_sc.total_return_pct}% at ${price_anchor.price_usd if price_anchor else 'n/a'} "
                f"(ending ${b_sc.ending_price_usd} + ${b_sc.period_cash_dividends_per_share_usd} div; downside {d_sc.total_return_pct}%)."
            )
            tier = "needs_verification"
            reasons.append("Illustrative valuation assumptions and downside require verification before assigning a recommendation tier.")
            peer_returns = [Decimal(it[2][0].total_return_pct) for it in sorted_interim if it[0].symbol in peers]
            if peer_returns and grid:
                values = [Decimal(point.total_return_pct) for point in grid]
                if any(min(values) <= ret <= max(values) for ret in peer_returns):
                    reasons.append("The sensitivity grid overlaps a peer's base return; ordering depends on the modeled growth or valuation assumptions and requires evidence.")

        counterpoint = (
            bundle.counter_evidence[0]
            if bundle.counter_evidence
            else (
                f"CET1 buffer {_display_value(bundle.cet1_buffer_bps, suffix=' bps', signed=True)} / "
                f"ROTCE {_display_value(bundle.rotce_pct, suffix='%')} sensitivity to funding & credit costs."
                if bundle.rotce_pct
                else (
                    f"OpMargin {_display_value(bundle.operating_margin_pct, suffix='%')} / "
                    f"Rev YoY {_display_value(bundle.revenue_yoy_pct, suffix='%')} multiple compression risk."
                    if bundle.operating_margin_pct or bundle.revenue_yoy_pct
                    else "Incomplete operating/valuation disclosures limit conviction."
                )
            )
        )
        assessed.append(
            CandidateAssessment(
                symbol=bundle.symbol,
                cik=bundle.cik,
                company_name=bundle.company_name,
                fact_bundle=bundle,
                reference_price=price_anchor,
                scenarios=scenarios,
                sensitivity_grid=grid,
                recommendation_tier=tier,
                valuation_method=bundle.valuation_model,
                valuation_basis=(scenarios[0].valuation_basis or scenarios[0].tbvps_basis) if scenarios else None,
                assumption_provenance=({"revenue_growth": "unverified_projection_from_historical_revenue" if bundle.revenue_yoy_pct is not None else "illustrative_default", "exit_multiple": "illustrative_formula"}
                    if bundle.valuation_model == "corp_fcf_total_return_v1" else
                    {"cost_of_equity": "illustrative_default", "terminal_growth": "illustrative_default"} if bundle.valuation_model == "bank_total_return_v1" else {}),
                verification_reasons=([f"missing_input:{item}" for item in missing] +
                    (["independent_method_validation_missing", "assumptions_and_downside_unverified"] if scenarios else []) +
                    (["comparison_incomplete"] if len(all_symbols) > 1 and comparison.status not in ("complete", "simulation") else []) +
                    (["counter_evidence_missing"] if not bundle.counter_evidence else [])),
                verification_next_steps=([f"Obtain and verify {item}." for item in missing] +
                    (["Independently validate the valuation method and its assumptions before assigning a recommendation tier."] if scenarios else []) +
                    (["Obtain the strongest relevant counter-evidence and check source independence."] if not bundle.counter_evidence else []) +
                    (["Align candidate prices and valuation inputs before comparing the full group."] if len(all_symbols) > 1 and comparison.status not in ("complete", "simulation") else [])),
                supporting_evidence=list(bundle.source_ids),
                counter_evidence=list(bundle.counter_evidence),
                relative_to=peers,
                decisive_reasons=reasons,
                strongest_counterpoint=counterpoint,
                missing_inputs=missing,
                reused_from_snapshot_id=reused_id,
            )
        )

    flips: list[FlipCondition] = []
    comparable = assessed if comparison.status == "complete" else []
    for candidate in comparable:
        peers = [c for c in comparable if c.symbol != candidate.symbol]
        if not peers:
            continue
        peer = max(peers, key=lambda c: _base_return(c))
        peer_return = _base_return(peer)
        raw_return = _raw_attribution_return(candidate.fact_bundle, candidate.reference_price, horizon_months)
        ref_price = _dec(candidate.reference_price.price_usd) if candidate.reference_price else None
        if raw_return is None or ref_price is None:
            continue
        proceeds = ref_price * (Decimal("1") + raw_return / Decimal("100"))
        if proceeds <= 0:
            continue
        def ret_at(cents: int) -> Decimal:
            return ((proceeds / (Decimal(cents) / 100) - 1) * 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if _base_return(candidate) >= peer_return:
            if ret_at(10**12) >= peer_return:
                continue
            lo, hi = 1, 10**12
            while lo < hi:
                mid = (lo + hi) // 2
                if ret_at(mid) >= peer_return: lo = mid + 1
                else: hi = mid
            operator, cents = "gte", lo
            effect = f"{candidate.symbol} falls below {peer.symbol} on the base scenario."
        else:
            if ret_at(1) <= peer_return:
                continue
            lo, hi = 1, 10**12
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if ret_at(mid) > peer_return: lo = mid
                else: hi = mid - 1
            operator, cents = "lte", lo
            effect = f"{candidate.symbol} moves above {peer.symbol} on the base scenario."
        price = Decimal(cents) / 100
        flips.append(FlipCondition(kind="price_threshold", target_symbol=candidate.symbol,
            metric_key="reference_price_usd", operator=operator, threshold_value=f"{price:.2f}", unit="USD_per_share",
            description=f"At {candidate.symbol} {operator} ${price:.2f}, its rounded {horizon_months}m base return crosses {peer.symbol} ({peer_return}%); other inputs fixed.", effect_summary=effect))
    for candidate in assessed:
        if candidate.missing_inputs:
            flips.append(FlipCondition(kind="disclosure_event", target_symbol=candidate.symbol,
                metric_key=candidate.missing_inputs[0].split(":")[0], operator="event", threshold_value="verified_input_supplied", unit="status",
                description=f"Supply verified {', '.join(candidate.missing_inputs)} for {candidate.symbol} to reassess comparability.",
                effect_summary="Reassess comparability; recommendation assumptions still require verification."))
    return assessed, comparison, flips, warnings


def _ranking_groups(candidates: list[CandidateAssessment], comparison: _Comparison) -> list[list[str]]:
    groups: list[list[str]] = []
    previous: Decimal | None = None
    for candidate in candidates:
        if candidate.symbol not in comparison.members:
            continue
        value = _base_return(candidate)
        if value is None:
            continue
        if not groups or value != previous:
            groups.append([])
        groups[-1].append(candidate.symbol)
        previous = value
    return groups


def _ordered_symbols(groups: list[list[str]]) -> list[str]:
    return [symbol for group in groups for symbol in group]


def _ranking_text(groups: list[list[str]]) -> str:
    return " > ".join(" = ".join(group) for group in groups) or "pending verification"


def build_initial_continuous_snapshot(
    *,
    topic_id: str,
    account_id: str,
    question: str,
    as_of: str,
    candidates: list[tuple[CompanyFactBundleRef, ReferencePriceAnchor | None]],
    version_id: str | None = None,
    horizon_months: int = 12,
    currency: str = "USD",
    tracking_status: Literal["untracked", "tracked"] = "untracked",
    source_event_keys: list[str] | None = None,
    task: ContinuousTask | None = None,
) -> ContinuousResearchSnapshot:
    snapshot_id = _new_id("csnp")
    is_sim = any(p is not None and p.is_simulated for _, p in candidates)
    assessed, comparison, flips, warnings = _assess_and_rank_candidates(
        [(b, p, None) for b, p in candidates], as_of=as_of, simulated=is_sim,
        goal=task.goal if task else goal_for(question),
        horizon_months=horizon_months,
        currency=currency,
    )
    exportable = all(b.exportable and (p is None or p.exportable) for b, p in candidates)
    groups = _ranking_groups(assessed, comparison)
    return publish_judgments(ContinuousResearchSnapshot(
        snapshot_id=snapshot_id,
        comparison_status=comparison.status,
        comparison_issues=comparison.issues,
        last_valid_comparison=comparison.publish(snapshot_id, groups, currency, horizon_months),
        task=task,
        topic_id=topic_id,
        version_id=version_id,
        parent_snapshot_id=None,
        account_id=account_id,
        as_of=as_of,
        trigger_kind="initial_t0",
        question=question,
        horizon_months=horizon_months,
        currency=currency,
        candidates=assessed,
        ranking_order=_ordered_symbols(groups),
        ranking_groups=groups,
        ranking_scope=comparison.scope,
        flip_conditions=flips,
        comparability_warnings=warnings,
        update_diff=None,
        pending_proposals=[],
        tracking_status=tracking_status,
        source_event_keys=list(dict.fromkeys(source_event_keys or [])),
        reused_operating_research=False,
        exportable=exportable,
        is_simulated=is_sim,
    ))


_PRICE_KEYS = {"price", "price_usd", "reference_price", "reference_price_usd"}


def _price_premise_changed(before: ReferencePriceAnchor | None, after: ReferencePriceAnchor | None,
                            conditions: list[tuple[str, str]]) -> bool:
    if not before or not after or before.status in {"stale_close", "missing_close", "future_close"} or after.status in {
        "stale_close", "missing_close", "future_close"
    }:
        return False
    old, new = _dec(before.price_usd), _dec(after.price_usd)
    if old is None or new is None or old == new:
        return False
    if not conditions:
        return False
    for operator, raw in conditions:
        threshold = _dec(raw)
        if threshold is None:
            continue
        if ((operator == "<=" and old > threshold >= new) or (operator == "<" and old >= threshold > new)
                or (operator == ">=" and old < threshold <= new) or (operator == ">" and old <= threshold < new)):
            return True
    return False


def holding_condition_limit(candidate: CandidateAssessment | None, key: str) -> str | None:
    """Return a missing-verification reason; never infer a safe condition from a gap."""
    if candidate is None:
        return "Company is not present in the current research."
    if key in _PRICE_KEYS:
        price = candidate.reference_price
        if (not price or price.is_simulated or not price.price_usd or not price.price_date
                or price.provider.strip().lower() in {"manual", "manual_input", "manual_reference", "simulated_control"}
                or not price.source_ref or price.status != "current_close"):
            return "A verified, current market quote and source are required."
        return None
    bundle = candidate.fact_bundle
    if key not in CompanyFactBundleRef.model_fields or getattr(bundle, key, None) is None:
        return "The required metric is unavailable."
    provenance = bundle.metric_provenance.get(key) or {}
    units = {"_usd": {"USD/share"} if "per_share" in key or "ps_" in key or key.startswith("tbvps") else {"USD"},
             "_pct": {"percent"}, "_bps": {"bps"}}
    allowed = next((v for suffix, v in units.items() if key.endswith(suffix)), set())
    if (not allowed or provenance.get("unit") not in allowed
            or provenance.get("period_end") != bundle.period_end_date
            or provenance.get("source") not in {"sec_companyfacts", "8k_supplement"}
            or not (provenance.get("accessions") or provenance.get("accession"))):
        return "Metric source, unit or reporting period cannot be verified."
    return None


def _premise_value(candidate: CandidateAssessment, key: str) -> str:
    if key in _PRICE_KEYS:
        return f"${candidate.reference_price.price_usd}"
    value = getattr(candidate.fact_bundle, key)
    if key.endswith("_pct"):
        return f"{value}%"
    if key.endswith("_bps"):
        return f"{value} bps"
    return f"${value}" if key.endswith("_usd") else str(value)


def proposal_revision(before: CandidateAssessment, after: CandidateAssessment, keys: list[str],
                      *, corrected: bool = False) -> dict[str, Any]:
    """Describe a standalone replacement. The user's full original remains in old_statement."""
    values = [f"{LABELS.get(k, '参考价' if k in _PRICE_KEYS else k)} {_premise_value(before, k)} -> {_premise_value(after, k)}"
              for k in sorted(set(keys))]
    price, operating = bool(set(keys) & _PRICE_KEYS), bool(set(keys) - _PRICE_KEYS)
    refs = [after.reference_price.source_ref] if price and after.reference_price and after.reference_price.source_ref else []
    if operating:
        for key in sorted(set(keys) - _PRICE_KEYS):
            refs.extend(metric_sources(after.fact_bundle, key) or after.fact_bundle.source_ids)
    meaning = ("原经营前提需重新核实，在确认变化原因和持续性前保留意见。" if operating else
               "原价格条件已触发，重新核对估值空间，经营依据未因报价而改变。")
    if set(keys) & {"revenue_yoy_pct", "fcf_per_share_ttm_usd"}:
        meaning = "合并营收与每股现金流的转化关系仍待核实，需排除业务构成、营运资本及股数变化的影响。"
    prefix = f"{after.symbol} · " + ("更正后，" if corrected else "")
    detail = "，".join(values)
    if len(prefix + detail + meaning) > 1998:
        detail = f"{values[0]} 等 {len(values)} 项条件变化，详见本版指标差异"
    return {"proposed_statement": prefix + detail + "。" + meaning,
            "evidence_refs": list(dict.fromkeys(refs)),
            "rationale": ("此前决定所依赖的证据已更正。" if corrected else "已确认的观察条件触发。") + meaning}


def _raw_attribution_return(bundle: CompanyFactBundleRef, anchor: ReferencePriceAnchor | None, horizon: int) -> Decimal | None:
    """Use the validated scenario kernel before display rounding."""
    raw: list[Decimal] = []
    scenarios, _, gaps = compute_candidate_holding_period_scenarios(bundle, anchor, horizon_months=horizon, _raw_base_return=raw)
    return raw[0] if scenarios and not gaps and raw else None


def _attribution_unresolved(old: CandidateAssessment, new: CandidateAssessment) -> str | None:
    old_s = next((s for s in old.scenarios if s.scenario_name == "base"), None)
    new_s = next((s for s in new.scenarios if s.scenario_name == "base"), None)
    if old_s is None or new_s is None:
        return "inputs_not_recomputable"
    if old_s.formula_version != new_s.formula_version:
        return "valuation_method_changed"
    if old.fact_bundle.valuation_model != new.fact_bundle.valuation_model or (old_s and new_s and (old_s.valuation_basis, old_s.tbvps_basis) != (new_s.valuation_basis, new_s.tbvps_basis)):
        return "valuation_method_changed"
    if (old.fact_bundle.valuation_model == "corp_fcf_total_return_v1" and
        (old.fact_bundle.revenue_yoy_pct is None) != (new.fact_bundle.revenue_yoy_pct is None)):
        return "assumption_replaced_by_evidence"
    return None


def apply_continuous_update(
    parent: ContinuousResearchSnapshot,
    *,
    as_of: str,
    trigger_kind: TriggerKind,
    canonical_event_key: str | None = None,
    updated_bundles: dict[str, CompanyFactBundleRef] | None = None,
    updated_prices: dict[str, ReferencePriceAnchor] | None = None,
    confirmed_claims: list[dict[str, Any]] | None = None,
    check_error: str | None = None,
    version_id: str | None = None,
    comparison_baseline: ContinuousResearchSnapshot | None = None,
) -> tuple[ContinuousResearchSnapshot, bool]:
    """Apply an incremental disclosure, price, or simulated price-control update.

    Returns ``(snapshot, deduplicated)``. When ``canonical_event_key`` was already
    processed in ``parent.source_event_keys``, returns ``(parent, True)`` idempotently.
    When ``check_error`` is supplied, preserves parent facts/ranking and surfaces the failure.
    """
    if canonical_event_key and canonical_event_key in parent.source_event_keys:
        return parent, True

    if check_error:
        # Preserve validated parent candidates & ranking while surfacing explicit failure status
        failed_diff = SnapshotDiff(
            parent_snapshot_id=parent.snapshot_id,
            trigger_kind=trigger_kind,
            conclusion_changed=False,
            ranking_changed=False,
            old_ranking=list(parent.ranking_order),
            new_ranking=list(parent.ranking_order),
            old_ranking_groups=parent.ranking_groups,
            new_ranking_groups=parent.ranking_groups,
            affected_symbols=[],
            reused_symbols=[c.symbol for c in parent.candidates],
            explanation=f"Update check failed ({check_error}); preserved prior verified conclusions from {parent.snapshot_id}.",
            check_status="check_failed",
            check_error=check_error,
            last_successful_check_at=parent.created_at,
        )
        return (
            parent.model_copy(
                update={
                    "update_diff": failed_diff,
                }
            ),
            False,
        )

    upd_bundles = {k.upper(): v for k, v in (updated_bundles or {}).items()}
    upd_prices = {k.upper(): v for k, v in (updated_prices or {}).items()}

    raw_items: list[tuple[CompanyFactBundleRef, ReferencePriceAnchor | None, str | None]] = []
    old_map = {c.symbol.upper(): c for c in parent.candidates}
    affected: list[str] = []
    reused: list[str] = []

    for sym_key, old_c in old_map.items():
        new_b = upd_bundles.get(sym_key)
        new_p = upd_prices.get(sym_key)
        if (new_p and old_c.reference_price and not new_p.is_simulated and new_p.price_usd
                and new_p.price_date and old_c.reference_price.price_date
                and new_p.price_date < old_c.reference_price.price_date):
            new_p = None
        # Repeated retrieval metadata alone does not change research; corrected
        # metrics, provenance, permissions and quality gaps do.
        bundle_changed = new_b is not None and (
            new_b.material()
            != old_c.fact_bundle.material()
        )
        price_changed = new_p is not None and (
            old_c.reference_price is None
            or new_p.price_usd != old_c.reference_price.price_usd
            or new_p.price_date != old_c.reference_price.price_date
            or new_p.session_close_at != old_c.reference_price.session_close_at
            or new_p.published_at != old_c.reference_price.published_at
            or new_p.status != old_c.reference_price.status
            or new_p.provider != old_c.reference_price.provider
            or new_p.split_basis != old_c.reference_price.split_basis
            or new_p.dividend_basis != old_c.reference_price.dividend_basis
            or new_p.exchange != old_c.reference_price.exchange
            or new_p.exportable != old_c.reference_price.exportable
            or new_p.is_simulated != old_c.reference_price.is_simulated
        )
        final_b = new_b if bundle_changed else old_c.fact_bundle
        final_p = new_p if new_p is not None else old_c.reference_price
        reused_id = None if bundle_changed else (old_c.reused_from_snapshot_id or parent.snapshot_id)
        if not bundle_changed:
            reused.append(old_c.symbol)
        if bundle_changed or price_changed:
            affected.append(old_c.symbol)
        raw_items.append((final_b, final_p, reused_id))

    # Support adding any newly introduced peer in upd_bundles not previously in parent
    for sym_key, new_b in upd_bundles.items():
        if sym_key not in old_map:
            raw_items.append((new_b, upd_prices.get(sym_key), None))
            affected.append(new_b.symbol)

    goal = parent.task.goal if parent.task else goal_for(parent.question)
    is_sim = parent.is_simulated or trigger_kind == "price_control_sim" or any(p and p.is_simulated for _, p, _ in raw_items)
    snapshot_id = _new_id("csnp")
    assessed, comparison, flips, warnings = _assess_and_rank_candidates(
        raw_items, as_of=as_of, simulated=is_sim,
        horizon_months=parent.horizon_months,
        currency=parent.currency,
        goal=goal,
    )
    new_groups = _ranking_groups(assessed, comparison)
    new_ranking = _ordered_symbols(new_groups)
    published = comparison.publish(snapshot_id, new_groups, parent.currency, parent.horizon_months)
    new_map = {c.symbol.upper(): c for c in assessed}

    metric_changes: list[MetricChangeEntry] = []
    assumption_impacts: list[str] = []
    decompositions: list[DualPriceDecomposition] = []

    # Compute old-price + new-facts cross-check for dual-price attribution
    old_price_items = [
        (new_map[sym].fact_bundle, old_map[sym].reference_price if sym in old_map else None, None)
        for sym in new_map
    ]
    old_px_assessed, old_px_comparison, _, _ = _assess_and_rank_candidates(
        old_price_items, as_of=as_of, price_as_of=parent.as_of, simulated=parent.is_simulated,
        horizon_months=parent.horizon_months,
        currency=parent.currency,
        goal=goal,
    )
    old_px_map = {c.symbol.upper(): c for c in old_px_assessed}
    old_px_groups = _ranking_groups(old_px_assessed, old_px_comparison)
    ranking_at_old_px = _ordered_symbols(old_px_groups)

    for sym_key, new_c in new_map.items():
        old_c = old_map.get(sym_key)
        if old_c is None:
            continue
        for field_key, label, unit in (
            ("tbvps_reported_usd", "Reported TBVPS", "USD"),
            ("rotce_pct", "ROTCE", "%"),
            ("cet1_pct", "CET1 Ratio", "%"),
            ("cet1_buffer_bps", "CET1 Buffer", "bps"),
            ("fcf_per_share_ttm_usd", "FCF/Share TTM", "USD"),
            ("eps_ttm_usd", "EPS TTM", "USD"),
            ("revenue_yoy_pct", "Revenue YoY", "%"),
            ("operating_margin_pct", "Operating Margin", "%"),
            ("roic_pct", "ROIC", "%"),
            ("dividends_per_share_annual_usd", "Annual DPS", "USD"),
        ):
            ov = getattr(old_c.fact_bundle, field_key)
            nv = getattr(new_c.fact_bundle, field_key)
            if ov != nv:
                cited_sources = metric_sources(new_c.fact_bundle, field_key)
                cited_source = cited_sources[0] if len(cited_sources) == 1 else None
                if not cited_sources and field_key not in new_c.fact_bundle.metric_provenance:
                    new_sources = [source for source in new_c.fact_bundle.source_ids if source not in old_c.fact_bundle.source_ids]
                    cited_source = new_sources[0] if len(new_sources) == 1 else None
                metric_changes.append(
                    MetricChangeEntry(
                        symbol=new_c.symbol,
                        metric_name=label,
                        old_value=ov,
                        new_value=nv,
                        unit=unit,
                        source_id=cited_source, source_ids=cited_sources or ([cited_source] if cited_source else []),
                        impact_note=f"Updated from {old_c.fact_bundle.period_label} to {new_c.fact_bundle.period_label}.",
                    )
                )
        if parent.task and "revenue_ttm_usd" in parent.task.requested_metrics:
            def reported_revenue(c):
                b = c.fact_bundle
                rows = [m for m in b.operating_metrics if m.name == "revenue_ttm_usd"
                        and m.period_label == b.period_end_date and m.currency == m.unit == "USD"
                        and m.source_id in b.source_ids]
                return rows[0] if len({m.value for m in rows}) == 1 else None
            previous_row, current_row = reported_revenue(old_c), reported_revenue(new_c)
            previous_value = previous_row.value if previous_row else None
            current_value = current_row.value if current_row else None
            if previous_value != current_value:
                metric_changes.append(MetricChangeEntry(symbol=new_c.symbol, metric_name="Revenue TTM",
                    old_value=previous_value, new_value=current_value, unit="USD",
                    source_id=current_row.source_id if current_row else None,
                    source_ids=metric_sources(new_c.fact_bundle, "revenue_ttm_usd"),
                    impact_note=f"{old_c.fact_bundle.period_label} → {new_c.fact_bundle.period_label}"))
        if goal != "valuation":
            continue
        old_ret = _raw_attribution_return(old_c.fact_bundle, old_c.reference_price, parent.horizon_months)
        mid_ret = _raw_attribution_return(new_c.fact_bundle, old_c.reference_price, parent.horizon_months)
        new_ret = _raw_attribution_return(new_c.fact_bundle, new_c.reference_price, parent.horizon_months)
        unresolved = _attribution_unresolved(old_c, new_c)
        held = new_c.fact_bundle.model_copy(update={"revenue_yoy_pct": old_c.fact_bundle.revenue_yoy_pct})
        operating_ret = _raw_attribution_return(held, old_c.reference_price, parent.horizon_months)
        if any(value is None for value in (old_ret, operating_ret, mid_ret, new_ret)):
            unresolved = unresolved or "inputs_not_recomputable"
        fund_eff = (operating_ret - old_ret) if not unresolved and operating_ret is not None and old_ret is not None else None
        assumption_eff = (mid_ret - operating_ret) if not unresolved and mid_ret is not None and operating_ret is not None else None
        px_eff = (new_ret - mid_ret) if not unresolved and (new_ret is not None and mid_ret is not None) else None
        decompositions.append(
            DualPriceDecomposition(
                symbol=new_c.symbol,
                old_price_usd=old_c.reference_price.price_usd if old_c.reference_price else None,
                new_price_usd=new_c.reference_price.price_usd if new_c.reference_price else None,
                old_base_return_pct=_q(old_ret, 2),
                new_facts_at_old_price_return_pct=_q(mid_ret, 2),
                new_facts_at_new_price_return_pct=_q(new_ret, 2),
                fundamental_effect_pp=_q(fund_eff, 2),
                price_effect_pp=_q(px_eff, 2),
                assumption_effect_pp=_q(assumption_eff, 2),
                unresolved_reason=unresolved,
                ranking_at_old_price=ranking_at_old_px,
                ranking_at_new_price=new_ranking,
                ranking_groups_at_old_price=old_px_groups,
                ranking_groups_at_new_price=new_groups,
            )
        )
        if fund_eff is not None and fund_eff != Decimal("0.00"):
            assumption_impacts.append(
                f"{new_c.symbol} operating/fundamental shift moved {parent.horizon_months}m base total return by {fund_eff:+.2f}pp at the comparison baseline price."
            )
        if px_eff is not None and px_eff != Decimal("0.00"):
            assumption_impacts.append(
                f"{new_c.symbol} reference price move shifted {parent.horizon_months}m base total return by {px_eff:+.2f}pp."
            )

    period_mismatch_notes = [w for w in warnings if w.startswith("Reporting period mismatch")]
    # Keep per-event facts and attribution attached to the actual parent. A group
    # comparison can span several such versions, including restarts and late peers.
    prior = parent.last_valid_comparison
    scope_changed = goal == "valuation" and not is_sim and set(new_map) != set(old_map)
    old_groups: list[list[str]] = []
    baseline_id = None
    became_available = bool(published and prior is None)
    if published and prior:
        same_scope = (published.symbols == prior.symbols and published.split_basis == prior.split_basis
                      and published.dividend_basis == prior.dividend_basis
                      and published.currency == prior.currency and published.horizon_months == prior.horizon_months)
        if same_scope:
            baseline_id = prior.snapshot_id
            old_groups = prior.ranking_groups
        else:
            scope_changed = True
    elif is_sim and comparison.scope == parent.ranking_scope == "complete" and len(assessed) >= 2:
        if set(old_map) == set(new_map):
            old_groups = parent.ranking_groups
            baseline_id = parent.snapshot_id
    baseline = comparison_baseline if comparison_baseline and comparison_baseline.snapshot_id == baseline_id else (parent if parent.snapshot_id == baseline_id else None)
    cumulative: list[DualPriceDecomposition] = []
    primary_symbol = None
    primary_reason = None
    relative_changes: list[dict[str, str]] = []
    method_changed = False
    if baseline:
        baseline_map = {c.symbol.upper(): c for c in baseline.candidates}
        raw_deltas: dict[str, Decimal] = {}
        for sym in sorted(new_map):
            old_c = baseline_map.get(sym)
            new_c = new_map[sym]
            if not old_c:
                continue
            unresolved = _attribution_unresolved(old_c, new_c)
            method_changed |= unresolved == "valuation_method_changed"
            old_ret = _raw_attribution_return(old_c.fact_bundle, old_c.reference_price, parent.horizon_months)
            new_ret = _raw_attribution_return(new_c.fact_bundle, new_c.reference_price, parent.horizon_months)
            mid_ret = _raw_attribution_return(new_c.fact_bundle, old_c.reference_price, parent.horizon_months)
            held = new_c.fact_bundle.model_copy(update={"revenue_yoy_pct": old_c.fact_bundle.revenue_yoy_pct})
            operating_ret = _raw_attribution_return(held, old_c.reference_price, parent.horizon_months)
            if None in (old_ret, new_ret, mid_ret, operating_ret):
                unresolved = unresolved or "inputs_not_recomputable"
            if not unresolved and old_ret is not None and new_ret is not None:
                raw_deltas[sym] = new_ret - old_ret
            fund = operating_ret - old_ret if not unresolved and operating_ret is not None and old_ret is not None else None
            assumption = mid_ret - operating_ret if not unresolved and mid_ret is not None and operating_ret is not None else None
            price = new_ret - mid_ret if not unresolved and new_ret is not None and mid_ret is not None else None
            cumulative.append(DualPriceDecomposition(symbol=sym,
                old_price_usd=old_c.reference_price.price_usd if old_c.reference_price else None,
                new_price_usd=new_c.reference_price.price_usd if new_c.reference_price else None,
                old_base_return_pct=_q(old_ret, 2), new_facts_at_old_price_return_pct=_q(mid_ret, 2),
                new_facts_at_new_price_return_pct=_q(new_ret, 2), fundamental_effect_pp=_q(fund, 2),
                price_effect_pp=_q(price, 2), assumption_effect_pp=_q(assumption, 2), unresolved_reason=unresolved))
        # Compare each pair on the same baseline and identify which pairs actually crossed.
        crossing_symbols: set[str] = set()
        old_positions = {symbol: i for i, group in enumerate(old_groups) for symbol in group}
        new_positions = {symbol: i for i, group in enumerate(new_groups) for symbol in group}
        for i, left in enumerate(cumulative):
            for right in cumulative[i + 1:]:
                if left.symbol not in raw_deltas or right.symbol not in raw_deltas:
                    continue
                delta = raw_deltas[left.symbol] - raw_deltas[right.symbol]
                relative_changes.append({"left_symbol": left.symbol, "right_symbol": right.symbol, "change_pp": _q(delta, 2) or "0.00"})
                old_order = old_positions.get(left.symbol, 0) - old_positions.get(right.symbol, 0)
                new_order = new_positions.get(left.symbol, 0) - new_positions.get(right.symbol, 0)
                if old_order * new_order < 0:
                    crossing_symbols.update((left.symbol, right.symbol))
        # Only a fully explainable comparison can name a main cause.
        if cumulative and all(not d.unresolved_reason for d in cumulative):
            effects = [(abs(Decimal(value)), d.symbol, label, value)
                for d in cumulative if not crossing_symbols or d.symbol in crossing_symbols
                for label, value in (("operating", d.fundamental_effect_pp), ("assumptions", d.assumption_effect_pp), ("price", d.price_effect_pp)) if value is not None]
            if effects:
                magnitude, primary_symbol, label, value = max(effects, key=lambda x: (x[0], x[1], x[2]))
                if magnitude:
                    primary_reason = f"{primary_symbol} {label} contribution {value} percentage points since the previous complete comparison."
                else:
                    primary_symbol = None
    elif baseline_id:
        primary_reason = "The previous comparison inputs are unavailable; cumulative attribution cannot be verified."
    ranking_changed = bool(old_groups and old_groups != new_groups and not method_changed)
    coverage_changed = parent.comparison_status != comparison.status
    tiers_changed = any(
        old_map[s].recommendation_tier != new_map[s].recommendation_tier
        for s in old_map
        if s in new_map
    )
    conclusion_changed = bool(ranking_changed or scope_changed or coverage_changed or tiers_changed or metric_changes or trigger_kind == "price_control_sim")
    check_status: CheckStatus = "checked_changed" if conclusion_changed or affected else "checked_unchanged"

    reused_operating = not any(
        sym in upd_bundles and (sym not in old_map or
            upd_bundles[sym].material() !=
            old_map[sym].fact_bundle.material())
        for sym in new_map
    )

    proposals: list[PendingJudgmentProposal] = []
    for clm in ([] if is_sim else (confirmed_claims or [])):
        claim_id = str(clm.get("claim_id") or "")
        statement = str(clm.get("statement") or "")
        symbol = str(clm.get("symbol") or "").upper()
        metrics = {str(key).lower() for key in clm.get("metric_keys", [])}
        if not claim_id or not statement or symbol not in old_map or symbol not in new_map or not metrics:
            continue
        old_c, target_c = old_map[symbol], new_map[symbol]
        changed: list[str] = []
        for metric in metrics:
            if clm.get("kind") == "holding_reason" and (holding_condition_limit(old_c, metric) or holding_condition_limit(target_c, metric)):
                continue
            if metric in _PRICE_KEYS:
                if symbol in upd_prices and _price_premise_changed(
                        old_c.reference_price, target_c.reference_price, clm.get("price_conditions") or []):
                    changed.append(metric)
            elif symbol in upd_bundles and metric in CompanyFactBundleRef.model_fields and metric.endswith(("_usd", "_pct", "_bps")):
                previous = _dec(getattr(old_c.fact_bundle, metric))
                current = _dec(getattr(target_c.fact_bundle, metric))
                conditions = (clm.get("metric_conditions") or {}).get(metric, [])
                on_change = clm.get("kind") != "holding_reason" and metric in clm.get("change_metrics", [])
                if previous is not None and current is not None and previous != current and (on_change or any(
                    ((op == "<" and previous >= threshold > current) or
                     (op == "<=" and previous > threshold >= current) or
                     (op == ">" and previous <= threshold < current) or
                     (op == ">=" and previous < threshold <= current))
                    for op, raw in conditions if (threshold := _dec(raw)) is not None
                )):
                    changed.append(metric)
        if not changed:
            continue
        proposals.append(PendingJudgmentProposal(
            target_claim_id=claim_id, base_ledger_version=clm.get("ledger_version"),
            affected_metric_keys=sorted(changed),
            target_kind="holding_reason" if clm.get("kind") == "holding_reason" else "confirmed_thesis",
            symbol=symbol, old_statement=statement,
            **proposal_revision(old_c, target_c, changed),
        ))

    expl_parts = []
    if goal != "valuation":
        expl_parts.append("已核对本次披露与原有证据，本任务不进行价格排序。")
    elif len(assessed) == 1:
        expl_parts.append("仅研究一家公司，不进行相对排序。")
    elif comparison.scope != "complete":
        if scope_changed:
            expl_parts.append("候选范围已变化。")
        if comparison.scope == "partial":
            expl_parts.append(f"仅在可比子集内排序（{_ranking_text(new_groups)}）。")
        else:
            expl_parts.append("本轮暂不能判断相对优劣。")
        expl_parts.extend(comparison.issues)
        if prior:
            expl_parts.append(f"最近一次完整比较的报价日期为 {prior.price_date}。")
    elif scope_changed:
        expl_parts.append(f"候选范围或比较口径已变化。当前可比结果为 {_ranking_text(new_groups)}。")
    elif not old_groups:
        expl_parts.append(f"已可比较，基准情景排序为 {_ranking_text(new_groups)}。")
    elif ranking_changed:
        expl_parts.append(f"Scenario ranking shifted from {_ranking_text(old_groups)} to {_ranking_text(new_groups)} ({comparison.status}).")
    else:
        expl_parts.append(f"Scenario ranking maintained ({_ranking_text(new_groups)}; {comparison.status}).")
    if reused_operating:
        expl_parts.append("Operating research reused identically; only valuation inputs updated.")
    elif reused:
        expl_parts.append(f"Updated {', '.join(upd_bundles.keys())}; reused prior bundle(s) for {', '.join(reused)}.")
    if metric_changes:
        expl_parts.append(f"{len(metric_changes)} key operating/capital metric change(s) recorded.")

    event_keys = list(parent.source_event_keys)
    if canonical_event_key:
        event_keys.append(canonical_event_key)

    diff = SnapshotDiff(
        parent_snapshot_id=parent.snapshot_id,
        trigger_kind=trigger_kind,
        conclusion_changed=conclusion_changed,
        ranking_changed=ranking_changed,
        comparison_baseline_id=baseline_id,
        comparison_scope_changed=scope_changed,
        comparison_became_available=became_available,
        old_ranking=_ordered_symbols(old_groups),
        new_ranking=list(new_ranking),
        old_ranking_groups=old_groups,
        new_ranking_groups=new_groups,
        affected_symbols=sorted(set(affected)),
        reused_symbols=sorted(set(reused)),
        report_period_mismatch_notes=period_mismatch_notes,
        metric_changes=metric_changes,
        assumption_impacts=assumption_impacts,
        dual_price_decompositions=decompositions,
        cumulative_decompositions=cumulative,
        relative_position_changes=relative_changes,
        primary_driver_symbol=primary_symbol,
        primary_driver_reason=primary_reason,
        explanation=" ".join(expl_parts),
        check_status=check_status,
        last_successful_check_at=as_of,
    )

    exportable = all(b.exportable and (p is None or p.exportable) for b, p, _ in raw_items)
    # The prior statement can contain restricted facts even without a ranking or quote.
    if not parent.exportable and (parent.judgments or decompositions or prior):
        exportable = False

    task = parent.task
    if task and trigger_kind == "candidate_added":
        task = task.model_copy(update={"symbols": list(dict.fromkeys([*task.symbols, *upd_bundles])),
            "requested_symbols": list(dict.fromkeys([*task.requested_symbols, *upd_bundles])) if not task.stop_reason else []})
    new_snap = ContinuousResearchSnapshot(
        snapshot_id=snapshot_id,
        comparison_status=comparison.status,
        comparison_issues=comparison.issues,
        last_valid_comparison=published or prior,
        task=task,
        topic_id=parent.topic_id,
        version_id=version_id,
        parent_snapshot_id=parent.snapshot_id,
        account_id=parent.account_id,
        as_of=as_of,
        trigger_kind=trigger_kind,
        question=parent.question,
        horizon_months=parent.horizon_months,
        currency=parent.currency,
        candidates=assessed,
        ranking_order=new_ranking,
        ranking_groups=new_groups,
        ranking_scope=comparison.scope,
        flip_conditions=flips,
        comparability_warnings=warnings,
        update_diff=diff,
        pending_proposals=proposals,
        tracking_status=parent.tracking_status,
        source_event_keys=list(dict.fromkeys(event_keys)),
        reused_operating_research=reused_operating,
        exportable=exportable,
        is_simulated=is_sim,
    )
    return publish_judgments(new_snap, parent, confirmed_claims), False


def decide_judgment_proposal(
    snapshot: ContinuousResearchSnapshot,
    *,
    proposal_id: str,
    decision: Literal["accept", "reject", "keep_dissent"],
    decision_note: str | None = None,
) -> ContinuousResearchSnapshot:
    status_map: dict[str, ProposalStatus] = {
        "accept": "accepted",
        "reject": "rejected",
        "keep_dissent": "kept_dissent",
    }
    now_iso = _utcnow().isoformat()
    found = False
    new_props: list[PendingJudgmentProposal] = []
    for prop in snapshot.pending_proposals:
        if prop.proposal_id == proposal_id:
            found = True
            if prop.status != "pending":
                if prop.status == status_map[decision] and prop.decision_note == decision_note:
                    return snapshot
                raise ValueError("Proposal already has a different decision.")
            new_props.append(
                prop.model_copy(
                    update={
                        "status": status_map[decision],
                        "decided_at": now_iso,
                        "decision_note": decision_note,
                    }
                )
            )
        else:
            new_props.append(prop)
    if not found:
        raise KeyError(f"Proposal {proposal_id!r} not found on snapshot {snapshot.snapshot_id!r}")
    return snapshot.model_copy(update={"pending_proposals": new_props})


def pinned_snapshot_source_ids(snapshot: ContinuousResearchSnapshot) -> set[str]:
    out = set(snapshot.task.source_ids) if snapshot.task else set()
    for cand in snapshot.candidates:
        out.update(cand.fact_bundle.source_ids)
    return out


def build_pinned_snapshot_context(snapshot: ContinuousResearchSnapshot) -> dict[str, Any]:
    """Build strictly isolated point-in-time context for follow-up Q&A on a historical snapshot."""
    return {
        "snapshot_id": snapshot.snapshot_id,
        "judgments": [row.model_dump(mode="json", exclude={"prior_statement", "affected_claim_ids"}) for row in snapshot.judgments],
        "goal_results": [row.model_dump(mode="json") for row in snapshot.goal_results],
        "version_id": snapshot.version_id,
        "as_of": snapshot.as_of,
        "trigger_kind": snapshot.trigger_kind,
        "question": snapshot.question,
        "horizon_months": snapshot.horizon_months,
        "currency": snapshot.currency,
        "ranking_order": list(snapshot.ranking_order),
        "ranking_groups": snapshot.ranking_groups,
        "ranking_scope": snapshot.ranking_scope,
        "comparison_status": snapshot.comparison_status,
        "comparison_issues": snapshot.comparison_issues,
        "last_valid_comparison": snapshot.last_valid_comparison.model_dump(mode="json") if snapshot.last_valid_comparison else None,
        "comparison_baseline_id": snapshot.update_diff.comparison_baseline_id if snapshot.update_diff else None,
        "comparability_warnings": list(snapshot.comparability_warnings),
        "update_diff": snapshot.update_diff.model_dump(mode="json") if snapshot.update_diff else None,
        "is_simulated": snapshot.is_simulated,
        "candidates": [
            {
                "symbol": c.symbol,
                "period_label": c.fact_bundle.period_label,
                "accession": c.fact_bundle.accession,
                "disclosed_at": c.fact_bundle.disclosed_at,
                "obtained_at": c.fact_bundle.obtained_at,
                "source_cached_at": c.fact_bundle.source_cached_at,
                "historical_reconstruction": c.fact_bundle.historical_reconstruction,
                "metric_provenance": c.fact_bundle.metric_provenance,
                "tbvps_reported_usd": c.fact_bundle.tbvps_reported_usd,
                "tbvps_xbrl_std_usd": c.fact_bundle.tbvps_xbrl_std_usd,
                "rotce_pct": c.fact_bundle.rotce_pct,
                "cet1_pct": c.fact_bundle.cet1_pct,
                "dividends_per_share_annual_usd": c.fact_bundle.dividends_per_share_annual_usd,
                "reference_price": (
                    {
                        "price_usd": c.reference_price.price_usd,
                        "price_date": c.reference_price.price_date,
                        "is_simulated": c.reference_price.is_simulated,
                        "price_disclosure_order": c.reference_price.price_disclosure_order,
                    }
                    if c.reference_price
                    else None
                ),
                "recommendation_tier": c.recommendation_tier,
                "scenario_scope": "illustrative_only",
                "valuation_method": c.valuation_method,
                "valuation_basis": c.valuation_basis,
                "assumption_provenance": c.assumption_provenance,
                "verification_reasons": c.verification_reasons,
                "verification_next_steps": c.verification_next_steps,
                "supporting_evidence": c.supporting_evidence,
                "counter_evidence": c.counter_evidence,
                "evidence_independence": c.evidence_independence,
                "invalidation_conditions": c.invalidation_conditions,
                "scenarios": [
                    {
                        "name": s.scenario_name,
                        "total_return_pct": s.total_return_pct,
                        "ending_price_usd": s.ending_price_usd,
                        "dividends_usd": s.period_cash_dividends_per_share_usd,
                        "target_ptbv": s.target_ptbv_multiple,
                    }
                    for s in c.scenarios
                ],
                "sensitivity_grid": [point.model_dump(mode="json") for point in c.sensitivity_grid],
                "missing_inputs": list(c.missing_inputs),
                "decisive_reasons": list(c.decisive_reasons),
                "strongest_counterpoint": c.strongest_counterpoint if c.counter_evidence else None,
                "risk_prompt": None if c.counter_evidence else c.strongest_counterpoint,
                "source_ids": list(c.fact_bundle.source_ids),
            }
            for c in snapshot.candidates
        ],
        "flip_conditions": [f.model_dump(mode="json") for f in snapshot.flip_conditions],
    }


def render_continuous_snapshot_markdown(
    snapshot: ContinuousResearchSnapshot, *, baseline: ContinuousResearchSnapshot | None = None,
    source_excerpts: Mapping[str, str] | None = None,
) -> str:
    ranking = _ranking_text(snapshot.ranking_groups)
    scope = snapshot.ranking_scope
    lines = [
        f"# Continuous Research Snapshot ({snapshot.snapshot_id})",
        "",
        f"- **Topic**: `{snapshot.topic_id}` | **As-Of**: `{snapshot.as_of}` | **Trigger**: `{snapshot.trigger_kind}`",
        f"- **Question**: {snapshot.question}",
        f"- **Horizon**: {snapshot.horizon_months}m | **Currency**: {snapshot.currency} | **Scenario ranking ({scope})**: `{ranking}`",
        f"- **Simulated Price Control**: `{snapshot.is_simulated}` | **Tracking**: `{snapshot.tracking_status}`",
        "",
    ]
    if snapshot.comparison_status != "not_applicable":
        lines.append("排序仅比较已列示假设下的情景回报，推荐度仍待核实。")
    for j in snapshot.judgments:
        lines.extend([f"## {j.symbol} · 本版判断（{'待核实' if j.recommendation_status == 'needs_verification' else '仅核对依据'}）",
                      f"判断 `{j.judgment_id}` · 版本 `{j.version_id}` · 前版 `{j.previous_version_id or '无'}`",
                      j.statement, j.reason, *([f"前版 · {j.prior_statement}"] if j.prior_statement and j.prior_statement != j.statement else []),
                      *[f"- 假设 · {v}" for v in j.assumptions], *[f"- 反证 · {v}" for v in j.counter_evidence],
                      *[f"- 待核实 · {v}" for v in j.gaps], *[f"- 观察 · {v}" for v in j.watch_conditions],
                      "依据 · " + ("、".join(j.evidence_refs) or "缺失"), ""])
        if j.operating_review:
            review = j.operating_review
            lines.extend(f"- 其他可能解释 · {note}" for note in review.alternatives)
            if review.components:
                lines.append(f"### {j.symbol} · 经营拆解依据（{review.period_end}）")
                for part in review.components:
                    lines.append(f"- {part.label} · {part.value} {part.unit} · {part.formula} · "
                                 + "、".join(part.sources))
        if j.operating_version_id and j.operating_version_id != j.version_id:
            lines.append(f"经营依据沿用 `{j.operating_version_id}`")
    if snapshot.task:
        lines.extend(["## 研究依据", "、".join(snapshot.task.evidence_required), snapshot.task.stop_reason or ""])
    titles = {"valuation": "投资价值", "dividend_safety": "分红安全性", "facts": "事实核查"}
    for row in snapshot.goal_results:
        lines.append(f"### {row.symbol} · {titles[row.goal]}")
        lines.extend(f"- {value}" for value in row.findings)
        lines.extend(f"- 反证 · {value}" for value in row.counter_evidence)
        lines.extend(f"- 待核实 · {value}" for value in row.gaps)
        lines.extend(f"- 附件 `{c.source_id}` 字符 [{c.character_start}, {c.character_end})"
                     for c in row.citations)
        lines.append("")
    if snapshot.comparison_status == "not_applicable":
        lines = [line for line in lines if "Scenario ranking" not in line]
    elif snapshot.comparison_status in ("partial", "pending", "simulation"):
        previous = snapshot.last_valid_comparison
        if previous:
            lines.append(f"- 上次完整真实比较（{previous.price_date}，历史版本 `{previous.snapshot_id}`）"
                         f" {_ranking_text(previous.ranking_groups)}。该结果仅适用于当时的候选范围与报价。")
        if snapshot.comparison_status == "pending":
            lines.append("- 本轮缺少可比较的公司，暂不发布排序。")
    baseline_id = snapshot.comparison_baseline_id
    if baseline_id:
        caption = f"`{baseline_id}`"
        if baseline and baseline.snapshot_id == baseline_id:
            if baseline.is_simulated:
                kind = "simulated comparison"
            elif baseline.trigger_kind == "initial_t0":
                kind = "initial research"
            else:
                kind = "actual update"
            caption = f"{kind}, as of {baseline.as_of} ({caption})"
        lines.append(f"- **Comparison baseline**: {caption}")
    if snapshot.is_simulated:
        lines.append("- This is a hypothetical branch. The actual research judgment remains in effect.")
    if baseline_id or snapshot.is_simulated:
        lines.append("")
    if snapshot.update_diff is not None:
        d = snapshot.update_diff
        lines.extend([
            "## Update Summary",
            f"- **Status**: `{d.check_status}` | **Ranking Changed**: `{d.ranking_changed}` (`{_ranking_text(d.old_ranking_groups)}` -> `{_ranking_text(d.new_ranking_groups)}`)",
            f"- **Explanation**: {d.explanation}",
            *[f"- **Changed metric**: {m.symbol} {m.metric_name}: {m.old_value or 'unavailable'} → {m.new_value or 'unavailable'} {m.unit}; source: `{', '.join(m.source_ids) or m.source_id or 'unavailable'}`" for m in d.metric_changes],
            "",
        ])
        if d.dual_price_decompositions:
            if d.comparison_baseline_id and d.comparison_baseline_id != d.parent_snapshot_id:
                lines.append(f"全组排序与最近有效比较核对。以下逐项贡献对照直接上一版 `{d.parent_snapshot_id}`。")
            lines.extend([
                f"### {snapshot.horizon_months} 个月基准情景回报变化",
                "先在原价下更新经营资料，再以新参考价计算。下列贡献均为百分点。公司披露不能单独核实行情或解释价格变化的原因。",
                "",
            ])
            for effect in d.dual_price_decompositions:
                old_price = f"${effect.old_price_usd}" if effect.old_price_usd is not None else "缺失"
                new_price = f"${effect.new_price_usd}" if effect.new_price_usd is not None else "缺失"
                lines.append(
                    f"- **{effect.symbol}** 参考价 `{old_price} → {new_price}`，"
                    f"基本面贡献 {effect.fundamental_effect_pp or '待核实'}，股价贡献 {effect.price_effect_pp or '待核实'}"
                )
            lines.append("")
        if d.cumulative_decompositions:
            lines.extend([f"### 本轮累计归因（相对完整基准 `{d.comparison_baseline_id}`）", d.attribution_method])
            if d.primary_driver_reason:
                lines.append(f"- 主要变化：{d.primary_driver_reason}")
            for effect in d.cumulative_decompositions:
                lines.append(f"- {effect.symbol}：经营 {effect.fundamental_effect_pp or '待核实'}，假设 {effect.assumption_effect_pp or '待核实'}，价格 {effect.price_effect_pp or '待核实'} 个百分点；原因 {effect.unresolved_reason or '可复算'}。")
            lines.extend(f"- {r['left_symbol']} 相对 {r['right_symbol']} 变化 {r['change_pp']} 个百分点。" for r in d.relative_position_changes)
            lines.append("")
        elif d.comparison_baseline_id and d.primary_driver_reason:
            lines.extend([f"- 累计归因待核实：{d.primary_driver_reason}", ""])
    if snapshot.comparability_warnings:
        lines.extend(["## Comparability", *[f"- {w}" for w in snapshot.comparability_warnings], ""])
    lines.append("## Candidates")
    for c in snapshot.candidates:
        source_line = f"- **Sources**: {', '.join(c.fact_bundle.source_ids) or 'unavailable'}"
        source_line += (f" · 获取 {c.fact_bundle.obtained_at} · 缓存 {c.fact_bundle.source_cached_at or '未记录'}"
                        + (" · 历史重建，不能证明当时已取得资料" if c.fact_bundle.historical_reconstruction else ""))
        provenance_lines = [f"- **Source location** ({name}): {details.get('source_id') or details.get('source') or 'unavailable'} · {details.get('location') or ('SEC accessions: ' + details['accessions'] if details.get('accessions') else 'unavailable')}" for name, details in c.fact_bundle.metric_provenance.items()]
        if snapshot.task and snapshot.task.goal != "valuation":
            lines.extend([f"### {c.symbol} — {c.company_name}",
                          f"{c.fact_bundle.period_label} · {c.fact_bundle.accession}", source_line, *provenance_lines,
                          *c.decisive_reasons, *c.missing_inputs, c.strongest_counterpoint, ""])
            continue
        px = f"${c.reference_price.price_usd} ({c.reference_price.price_date})" if c.reference_price and c.reference_price.price_usd else "MISSING"
        b_ret = next((s.total_return_pct for s in c.scenarios if s.scenario_name == "base"), "n/a")
        d_ret = next((s.total_return_pct for s in c.scenarios if s.scenario_name == "downside"), "n/a")
        if c.fact_bundle.valuation_model == "unknown":
            m_line = "- **Metrics**: Industry and valuation method not verified."
        elif c.fact_bundle.valuation_model == "corp_fcf_total_return_v1" and not (
            c.fact_bundle.tbvps_reported_usd or c.fact_bundle.rotce_pct
        ):
            m_line = (
                f"- **Metrics**: FCF/sh `${c.fact_bundle.fcf_per_share_ttm_usd or 'n/a'}`, "
                f"EPS `${c.fact_bundle.eps_ttm_usd or 'n/a'}`, "
                f"Rev YoY `{c.fact_bundle.revenue_yoy_pct or 'n/a'}%`, ROIC `{c.fact_bundle.roic_pct or 'n/a'}%`"
            )
        else:
            m_line = (
                f"- **Metrics**: TBVPS `${c.fact_bundle.tbvps_reported_usd or c.fact_bundle.tbvps_xbrl_std_usd or 'n/a'}`, "
                f"ROTCE `{c.fact_bundle.rotce_pct or 'n/a'}%`, CET1 `{c.fact_bundle.cet1_pct or 'n/a'}%`"
            )
        lines.extend([
            f"### {c.symbol} — {c.company_name} (`{c.recommendation_tier}`)",
            f"- **Filing**: `{c.fact_bundle.form_type}` `{c.fact_bundle.accession}` (`{c.fact_bundle.period_label}`, disclosed `{c.fact_bundle.disclosed_at}`)",
            m_line,
            source_line,
            *provenance_lines,
            f"- **Reference Price**: {px} | **{snapshot.horizon_months}m Base Return**: `{b_ret}%` | **Downside**: `{d_ret}%`",
            f"- **Method / basis**: {c.valuation_method or 'unavailable'} / {c.valuation_basis or 'unavailable'}",
            f"- **Assumption provenance**: {c.assumption_provenance or 'unavailable'}",
            f"- **Verification gaps**: {', '.join(c.verification_reasons) or 'unavailable'}",
            f"- **Next steps**: {'; '.join(c.verification_next_steps) or 'unavailable'}",
            f"- **Evidence independence**: {c.evidence_independence}",
            f"- **Reasons**: {"; ".join(c.decisive_reasons)}",
            f"- **{'Counterpoint' if c.counter_evidence else 'Risk prompt (unverified)'}**: {c.strongest_counterpoint}",
            f"- **Sensitivity**: {"; ".join(str(p.model_dump(exclude_none=True)) for p in c.sensitivity_grid) or "unavailable"}",
        ])
        if c.missing_inputs:
            lines.append(f"- **Missing Inputs**: `{', '.join(c.missing_inputs)}`")
        lines.append("")
    if snapshot.pending_proposals:
        lines.append("## Judgment proposals")
        for proposal in snapshot.pending_proposals:
            lines.extend([f"### {proposal.symbol} · {proposal.status}",
                f"- **Previous**: {proposal.old_statement}", f"- **Proposed**: {proposal.proposed_statement}",
                f"- **Rationale**: {proposal.rationale}", f"- **Evidence sources**: {', '.join(proposal.evidence_refs) or 'unavailable'}", ""])
    if not any(p.status == "pending" for p in snapshot.pending_proposals):
        lines.extend(["当前快照没有待确认的判断修改建议。", ""])
    if snapshot.flip_conditions:
        lines.append("## Flip Conditions")
        for f in snapshot.flip_conditions:
            lines.append(f"- **{f.target_symbol}** `{f.metric_key} {f.operator} {f.threshold_value} {f.unit}`: {f.description}")
    if source_excerpts:
        lines.extend(["## 授权原文摘录", "每份资料最多展示开头 1,000 字，段落仅供核对。", ""])
        for sid, text in source_excerpts.items():
            # Indented code blocks keep external markup inert, including embedded links.
            lines.extend([f"资料 `{sid}`", "", *["    " + row for row in text[:1000].splitlines()], ""])
    return "\n".join(lines).strip() + "\n"


def evaluate_price_flip_conditions(
    snapshot: ContinuousResearchSnapshot,
    latest_prices: Mapping[str, Decimal],
) -> list[FlipCondition]:
    """Deterministically check whether latest market prices breach any snapshot ``price_threshold`` flip conditions."""
    px_map = {str(k).strip().upper(): v for k, v in latest_prices.items() if v is not None and v > 0}
    breached: list[FlipCondition] = []
    for cond in snapshot.flip_conditions:
        if cond.kind != "price_threshold":
            continue
        obs = px_map.get(cond.target_symbol.upper())
        thr = _dec(cond.threshold_value)
        if obs is None or thr is None:
            continue
        hit = (
            (cond.operator == "lte" and obs <= thr)
            or (cond.operator == "lt" and obs < thr)
            or (cond.operator == "gte" and obs >= thr)
            or (cond.operator == "gt" and obs > thr)
            or (cond.operator == "eq" and obs == thr)
        )
        if hit:
            breached.append(cond)
    return breached
