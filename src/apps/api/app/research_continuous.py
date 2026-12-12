"""Continuous Research v1: multi-company versioned comparison, 1Y total return scenarios, incremental updates, and pinned snapshot Q&A."""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from .research_continuous_coverage import SourceCheck
from .research_continuous_task import ContinuousTask, Goal, goal_for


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
ProposalStatus = Literal["pending", "accepted", "rejected", "kept_dissent"]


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
    revised_at: str | None = Field(default=None, max_length=64)
    source_ids: list[str] = Field(default_factory=list)
    content_sha256: str = Field(min_length=8, max_length=128)
    operating_metrics: list[MetricDatum] = Field(default_factory=list)
    metric_provenance: dict[str, dict[str, str]] = Field(default_factory=dict)
    counter_evidence: list[str] = Field(default_factory=list)
    open_gaps: list[str] = Field(default_factory=list)
    # Key valuation & capital fields (string Decimals preserving precision)
    valuation_model: Literal["bank_total_return_v1", "corp_fcf_total_return_v1"] = "bank_total_return_v1"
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
    formula_version: Literal["bank_total_return_v1", "corp_fcf_total_return_v1"] = "bank_total_return_v1"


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
    impact_note: str = ""


class SnapshotDiff(_FrozenContinuousModel):
    parent_snapshot_id: str | None = None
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


class ContinuousResearchSnapshot(_FrozenContinuousModel):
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
        return self.parent_snapshot_id or (self.update_diff.parent_snapshot_id if self.update_diff else None)


class ContinuousTopicHistoryView(_FrozenContinuousModel):
    source_checks: list[SourceCheck] = Field(default_factory=list)
    tracking_reasons: dict[str, list[Literal["holding", "watchlist", "explicit", "this_topic", "other_topic", "disabled", "unresolved"]]] = Field(default_factory=dict)
    topic_id: str
    tracking_status: Literal["untracked", "tracked"] = "untracked"
    latest_snapshot_id: str | None = None
    latest_check_status: CheckStatus | None = None
    latest_check_error: str | None = None
    last_successful_check_at: str | None = None
    snapshots: list[ContinuousResearchSnapshot] = Field(default_factory=list)
    latest_snapshot: ContinuousResearchSnapshot | None = None


def compute_bank_holding_period_scenarios(
    bundle: CompanyFactBundleRef,
    price_anchor: ReferencePriceAnchor | None,
    *,
    horizon_months: int = 12,
    currency: str = "USD",
    coe_pct: str = "10.0",
    terminal_g_pct: str = "3.0",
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

    ke_base = _dec(coe_pct) or Decimal("10.0")
    g_base = _dec(terminal_g_pct) or Decimal("3.0")
    if ke_base <= g_base:
        missing.append("valid_cost_of_equity")

    ann_div = _dec(bundle.dividends_per_share_annual_usd)
    if ann_div is None or ann_div < 0:
        missing.append("dividends_per_share_annual_usd")
    missing.extend(gap for gap in bundle.open_gaps if gap.startswith("newer_earnings_release_pending_verification:"))
    if missing:
        return [], [], missing

    assert starting_tbvps is not None and rotce_base is not None and ref_price is not None and ann_div is not None
    div_rationale = f"Trailing four-quarter common dividends (${_q(ann_div, 2)}/yr) prorated for {horizon_months}m."
    period_div = (ann_div * Decimal(horizon_months) / Decimal("12")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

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
            max(Decimal("1.00"), rotce_base - Decimal("2.50")),
            ke_base + Decimal("1.00"),
            max(Decimal("1.50"), g_base - Decimal("0.50")),
            "Downside stress (-250 bps ROTCE, +100 bps Ke, -50 bps g)",
        ),
        (
            "upside",
            rotce_base + Decimal("1.50"),
            max(g_base + Decimal("1.00"), ke_base - Decimal("0.50")),
            g_base,
            "Upside case (+150 bps ROTCE, -50 bps Ke)",
        ),
    ]

    scenarios: list[HoldingPeriodScenario] = []
    for name, s_rotce, s_ke, s_g, rationale in scenario_specs:
        ptbv = max(Decimal("0.30"), (s_rotce - s_g) / (s_ke - s_g))
        ptbv_q = Decimal(_q(ptbv, 2) or "1.00")
        # Retained earnings grow TBVPS while distributed cash dividends reduce ending TBVPS cleanly
        ending_tbvps = max(
            Decimal("0.01"),
            starting_tbvps * (Decimal("1") + (s_rotce / Decimal("100")) * horizon_yrs) - period_div,
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        ending_px = (ending_tbvps * ptbv_q).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        px_ret = (((ending_px - ref_price) / ref_price) * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        div_yld = ((period_div / ref_price) * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        tot_ret = (((ending_px - ref_price + period_div) / ref_price) * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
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
                target_ptbv_multiple=_q(ptbv_q, 2) or "1.00",
                multiple_rationale=rationale,
                ending_price_usd=_q(ending_px, 2) or "0.00",
                period_cash_dividends_per_share_usd=_q(period_div, 2) or "0.00",
                dividend_rationale=div_rationale,
                price_return_pct=_q(px_ret, 2) or "0.00",
                dividend_yield_pct=_q(div_yld, 2) or "0.00",
                total_return_pct=_q(tot_ret, 2) or "0.00",
            )
        )

    base_sc = scenarios[0]
    base_ptbv = Decimal(base_sc.target_ptbv_multiple or "1.00")
    grid: list[SensitivityPoint] = []
    for dr in (Decimal("-2.00"), Decimal("0.00"), Decimal("2.00")):
        r_val = max(Decimal("1.00"), rotce_base + dr)
        e_tbv = max(
            Decimal("0.01"),
            starting_tbvps * (Decimal("1") + (r_val / Decimal("100")) * horizon_yrs) - period_div,
        )
        for dm in (Decimal("-0.25"), Decimal("0.00"), Decimal("0.25")):
            m_val = max(Decimal("0.30"), base_ptbv + dm)
            e_px = (e_tbv * m_val).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            t_ret = (((e_px - ref_price + period_div) / ref_price) * Decimal("100")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            grid.append(
                SensitivityPoint(
                    rotce_pct=_q(r_val, 2) or "0.00",
                    target_ptbv=_q(m_val, 2) or "1.00",
                    total_return_pct=_q(t_ret, 2) or "0.00",
                )
            )
    return scenarios, grid, []


def compute_corp_holding_period_scenarios(
    bundle: CompanyFactBundleRef,
    price_anchor: ReferencePriceAnchor | None,
    *,
    horizon_months: int = 12,
    currency: str = "USD",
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
    base_mult = max(Decimal("10.00"), min(base_mult_cap, Decimal("12.00") + base_g * slope)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )

    assert ann_div is not None
    div_rationale = f"Trailing annual dividends (${_q(ann_div, 2)}/yr) prorated for {horizon_months}m."
    period_div = (ann_div * Decimal(horizon_months) / Decimal("12")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    horizon_yrs = Decimal(horizon_months) / Decimal("12")

    specs: list[tuple[Literal["base", "downside", "upside"], Decimal, Decimal, str]] = [
        (
            "base",
            base_g,
            base_mult,
            f"Base {basis} growth {_q(base_g)}% at {base_mult}x exit multiple",
        ),
        (
            "downside",
            max(Decimal("-10.00"), base_g - Decimal("6.00")),
            max(Decimal("8.00"), (base_mult * Decimal("0.80")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
            "Downside compression (-600 bps growth, -20% multiple)",
        ),
        (
            "upside",
            min(Decimal("25.00"), base_g + Decimal("4.00")),
            min(Decimal("32.00"), (base_mult * Decimal("1.15")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
            "Upside expansion (+400 bps growth, +15% multiple)",
        ),
    ]

    scenarios: list[HoldingPeriodScenario] = []
    for name, g_pct, mult, rationale in specs:
        factor = Decimal(str((1.0 + float(g_pct) / 100.0) ** float(horizon_yrs)))
        ending_metric = max(Decimal("0.01"), (start_metric * factor)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        ending_px = (ending_metric * mult).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        px_ret = (((ending_px - ref_price) / ref_price) * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        div_yld = ((period_div / ref_price) * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        tot_ret = (((ending_px - ref_price + period_div) / ref_price) * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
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
                formula_version="corp_fcf_total_return_v1",
            )
        )

    grid: list[SensitivityPoint] = []
    for dg in (Decimal("-3.00"), Decimal("0.00"), Decimal("3.00")):
        g_val = max(Decimal("-10.00"), base_g + dg)
        fac = Decimal(str((1.0 + float(g_val) / 100.0) ** float(horizon_yrs)))
        em = max(Decimal("0.01"), start_metric * fac)
        for dm in (Decimal("-2.00"), Decimal("0.00"), Decimal("2.00")):
            m_val = max(Decimal("8.00"), base_mult + dm)
            e_px = (em * m_val).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            t_ret = (((e_px - ref_price + period_div) / ref_price) * Decimal("100")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            grid.append(
                SensitivityPoint(
                    growth_pct=_q(g_val, 2) or "0.00",
                    target_multiple=_q(m_val, 2) or "12.00",
                    total_return_pct=_q(t_ret, 2) or "0.00",
                )
            )
    return scenarios, grid, []


def compute_candidate_holding_period_scenarios(
    bundle: CompanyFactBundleRef,
    price_anchor: ReferencePriceAnchor | None,
    *,
    horizon_months: int = 12,
    currency: str = "USD",
) -> tuple[list[HoldingPeriodScenario], list[SensitivityPoint], list[str]]:
    """Dispatch holding-period valuation to bank P/TBV-ROTCE or corporate FCF/EPS model."""
    is_bank_bundle = (
        bundle.valuation_model == "bank_total_return_v1"
        and (bundle.tbvps_reported_usd is not None or bundle.tbvps_xbrl_std_usd is not None or bundle.rotce_pct is not None or bundle.sector_plugin == "v4a_us_major_banks")
    )
    if is_bank_bundle:
        return compute_bank_holding_period_scenarios(bundle, price_anchor, horizon_months=horizon_months, currency=currency)
    return compute_corp_holding_period_scenarios(bundle, price_anchor, horizon_months=horizon_months, currency=currency)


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
        else:
            buffer = _dec(bundle.cet1_buffer_bps)
            if buffer is None:
                missing.append("缺少核心一级资本缓冲")
            else:
                reasons.append(f"核心一级资本缓冲为 {buffer} 个基点，仅反映监管空间。")
            missing.append("需核对银行分派限制与压力测试结果")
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


def _assess_and_rank_candidates(
    raw_items: list[tuple[CompanyFactBundleRef, ReferencePriceAnchor | None, str | None]],
    *,
    horizon_months: int,
    currency: str,
    goal: Goal = "valuation",
) -> tuple[list[CandidateAssessment], list[str], list[FlipCondition], list[str]]:
    if goal != "valuation":
        return [_assess_evidence(b, goal, reused) for b, _, reused in raw_items], [], [], []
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

    def _sort_key(item: tuple[CompanyFactBundleRef, Any, list[HoldingPeriodScenario], Any, list[str], Any]) -> tuple[int, Decimal, str]:
        sc = item[2]
        if sc and not item[4]:
            ret = Decimal(sc[0].total_return_pct)
            return (0, -ret, item[0].symbol)
        return (1, Decimal("0"), item[0].symbol)

    sorted_interim = sorted(interim, key=_sort_key)
    all_symbols = [it[0].symbol for it in sorted_interim]
    priced_count = sum(1 for it in sorted_interim if it[2] and not it[4])
    incomplete_peer_set = len(sorted_interim) >= 2 and priced_count < len(sorted_interim)
    if incomplete_peer_set:
        missing_syms = [f"{it[0].symbol} (missing {', '.join(it[4]) or 'scenario'})" for it in sorted_interim if not it[2] or it[4]]
        warnings.append("Only the available subset can be compared; full-group ranking is pending: " + "; ".join(missing_syms))

    assessed: list[CandidateAssessment] = []
    for idx, (bundle, price_anchor, scenarios, grid, missing, reused_id) in enumerate(sorted_interim):
        peers = [s for s in all_symbols if s != bundle.symbol]
        if bundle.valuation_model == "corp_fcf_total_return_v1" and not (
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
            peer_returns = [Decimal(it[2][0].total_return_pct) for it in sorted_interim if it[0].symbol != bundle.symbol and it[2] and not it[4]]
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
                relative_to=peers,
                decisive_reasons=reasons,
                strongest_counterpoint=counterpoint,
                missing_inputs=missing,
                reused_from_snapshot_id=reused_id,
            )
        )

    ranking_order = [c.symbol for c in assessed if _base_return(c) is not None]
    flips: list[FlipCondition] = []
    comparable = [c for c in assessed if _base_return(c) is not None]
    for candidate in comparable:
        peers = [c for c in comparable if c.symbol != candidate.symbol]
        if not peers:
            continue
        peer = max(peers, key=lambda c: _base_return(c))
        peer_return = _base_return(peer)
        scenario = next(s for s in candidate.scenarios if s.scenario_name == "base")
        proceeds = Decimal(scenario.ending_price_usd) + Decimal(scenario.period_cash_dividends_per_share_usd)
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
    return assessed, ranking_order, flips, warnings


def _ranking_groups(candidates: list[CandidateAssessment]) -> list[list[str]]:
    groups: list[list[str]] = []
    previous: Decimal | None = None
    for candidate in candidates:
        value = _base_return(candidate)
        if value is None:
            continue
        if not groups or value != previous:
            groups.append([])
        groups[-1].append(candidate.symbol)
        previous = value
    return groups


def _ranking_scope(candidates: list[CandidateAssessment]) -> Literal["complete", "partial", "unavailable"]:
    count = sum(_base_return(c) is not None for c in candidates)
    return "unavailable" if count == 0 else "complete" if count == len(candidates) else "partial"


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
    assessed, ranking_order, flips, warnings = _assess_and_rank_candidates(
        [(b, p, None) for b, p in candidates],
        goal=task.goal if task else goal_for(question),
        horizon_months=horizon_months,
        currency=currency,
    )
    exportable = all(b.exportable and (p is None or p.exportable) for b, p in candidates)
    is_sim = any(p is not None and p.is_simulated for _, p in candidates)
    return ContinuousResearchSnapshot(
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
        ranking_order=ranking_order,
        ranking_groups=_ranking_groups(assessed),
        ranking_scope=_ranking_scope(assessed),
        flip_conditions=flips,
        comparability_warnings=warnings,
        update_diff=None,
        pending_proposals=[],
        tracking_status=tracking_status,
        source_event_keys=list(dict.fromkeys(source_event_keys or [])),
        reused_operating_research=False,
        exportable=exportable,
        is_simulated=is_sim,
    )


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
        return True
    for operator, raw in conditions:
        threshold = _dec(raw)
        if threshold is None:
            continue
        if ((operator == "<=" and old > threshold >= new) or (operator == "<" and old >= threshold > new)
                or (operator == ">=" and old < threshold <= new) or (operator == ">" and old <= threshold < new)):
            return True
    return False


def _premise_value(candidate: CandidateAssessment, key: str) -> str:
    if key in _PRICE_KEYS:
        return f"${candidate.reference_price.price_usd}"
    value = getattr(candidate.fact_bundle, key)
    if key.endswith("_pct"):
        return f"{value}%"
    if key.endswith("_bps"):
        return f"{value} bps"
    return f"${value}" if key.endswith("_usd") else str(value)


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
            old_ranking_groups=_ranking_groups(parent.candidates),
            new_ranking_groups=_ranking_groups(parent.candidates),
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
        # Repeated retrieval metadata alone does not change research; corrected
        # metrics, provenance, permissions and quality gaps do.
        bundle_changed = new_b is not None and (
            new_b.model_dump(exclude={"bundle_id", "obtained_at"})
            != old_c.fact_bundle.model_dump(exclude={"bundle_id", "obtained_at"})
        )
        price_changed = new_p is not None and (
            old_c.reference_price is None
            or new_p.price_usd != old_c.reference_price.price_usd
            or new_p.price_date != old_c.reference_price.price_date
            or new_p.status != old_c.reference_price.status
            or new_p.is_simulated != old_c.reference_price.is_simulated
        )
        final_b = new_b if new_b is not None else old_c.fact_bundle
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
    assessed, new_ranking, flips, warnings = _assess_and_rank_candidates(
        raw_items,
        horizon_months=parent.horizon_months,
        currency=parent.currency,
        goal=goal,
    )
    new_map = {c.symbol.upper(): c for c in assessed}

    metric_changes: list[MetricChangeEntry] = []
    assumption_impacts: list[str] = []
    decompositions: list[DualPriceDecomposition] = []

    # Compute old-price + new-facts cross-check for dual-price attribution
    old_price_items = [
        (new_map[sym].fact_bundle, old_map[sym].reference_price if sym in old_map else None, None)
        for sym in new_map
    ]
    old_px_assessed, ranking_at_old_px, _, _ = _assess_and_rank_candidates(
        old_price_items,
        horizon_months=parent.horizon_months,
        currency=parent.currency,
        goal=goal,
    )
    old_px_map = {c.symbol.upper(): c for c in old_px_assessed}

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
            ("dividends_per_share_annual_usd", "Annual DPS", "USD"),
        ):
            ov = getattr(old_c.fact_bundle, field_key)
            nv = getattr(new_c.fact_bundle, field_key)
            if ov != nv:
                provenance = new_c.fact_bundle.metric_provenance.get(field_key, {})
                cited_source = provenance.get("source_id")
                if not cited_source:
                    new_sources = [source for source in new_c.fact_bundle.source_ids if source not in old_c.fact_bundle.source_ids]
                    cited_source = new_sources[0] if len(new_sources) == 1 else None
                metric_changes.append(
                    MetricChangeEntry(
                        symbol=new_c.symbol,
                        metric_name=label,
                        old_value=ov,
                        new_value=nv,
                        unit=unit,
                        source_id=cited_source,
                        impact_note=f"Updated from {old_c.fact_bundle.period_label} to {new_c.fact_bundle.period_label}.",
                    )
                )
        if goal != "valuation":
            continue
        old_ret = _base_return(old_c)
        mid_ret = _base_return(old_px_map[sym_key]) if sym_key in old_px_map else None
        new_ret = _base_return(new_c)
        fund_eff = (mid_ret - old_ret) if (mid_ret is not None and old_ret is not None) else None
        px_eff = (new_ret - mid_ret) if (new_ret is not None and mid_ret is not None) else None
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
                ranking_at_old_price=ranking_at_old_px,
                ranking_at_new_price=new_ranking,
                ranking_groups_at_old_price=_ranking_groups(old_px_assessed),
                ranking_groups_at_new_price=_ranking_groups(assessed),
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
    old_groups = _ranking_groups(parent.candidates)
    new_groups = _ranking_groups(assessed)
    common_symbols = {symbol for group in old_groups for symbol in group} & {symbol for group in new_groups for symbol in group}
    def common_groups(groups: list[list[str]]) -> list[list[str]]:
        return [sorted(members) for group in groups if (members := [symbol for symbol in group if symbol in common_symbols])]
    ranking_changed = common_groups(new_groups) != common_groups(old_groups)
    scope_changed = {symbol for group in old_groups for symbol in group} != {symbol for group in new_groups for symbol in group}
    tiers_changed = any(
        old_map[s].recommendation_tier != new_map[s].recommendation_tier
        for s in old_map
        if s in new_map
    )
    conclusion_changed = bool(ranking_changed or scope_changed or tiers_changed or metric_changes or trigger_kind == "price_control_sim")
    check_status: CheckStatus = "checked_changed" if conclusion_changed or affected else "checked_unchanged"

    reused_operating = not any(
        sym in upd_bundles and (sym not in old_map or
            upd_bundles[sym].model_dump(exclude={"bundle_id", "obtained_at"}) !=
            old_map[sym].fact_bundle.model_dump(exclude={"bundle_id", "obtained_at"}))
        for sym in new_map
    )

    proposals: list[PendingJudgmentProposal] = []
    for clm in confirmed_claims or []:
        claim_id = str(clm.get("claim_id") or "")
        statement = str(clm.get("statement") or "")
        symbol = str(clm.get("symbol") or "").upper()
        metrics = {str(key).lower() for key in clm.get("metric_keys", [])}
        if not claim_id or not statement or symbol not in old_map or symbol not in new_map or not metrics:
            continue
        old_c, target_c = old_map[symbol], new_map[symbol]
        changed: list[str] = []
        for metric in metrics:
            if metric in _PRICE_KEYS:
                if symbol in upd_prices and _price_premise_changed(
                        old_c.reference_price, target_c.reference_price, clm.get("price_conditions") or []):
                    changed.append(metric)
            elif symbol in upd_bundles and metric in CompanyFactBundleRef.model_fields and metric.endswith(("_usd", "_pct", "_bps")):
                previous = _dec(getattr(old_c.fact_bundle, metric))
                current = _dec(getattr(target_c.fact_bundle, metric))
                if previous is not None and current is not None and previous != current:
                    changed.append(metric)
        if not changed:
            continue
        proposals.append(PendingJudgmentProposal(
            target_claim_id=claim_id, base_ledger_version=clm.get("ledger_version"),
            affected_metric_keys=sorted(changed),
            target_kind="holding_reason" if clm.get("kind") == "holding_reason" else "confirmed_thesis",
            symbol=symbol, old_statement=statement,
            proposed_statement=(f"{statement} [Updated premises: " + "; ".join(
                f"{metric} {_premise_value(old_c, metric)} -> {_premise_value(target_c, metric)}"
                for metric in sorted(changed)) + "]")[:2000],
            evidence_refs=list(dict.fromkeys([
                *([target_c.reference_price.source_ref] if set(changed) & _PRICE_KEYS and target_c.reference_price
                  and target_c.reference_price.source_ref else []),
                *(target_c.fact_bundle.source_ids if set(changed) - _PRICE_KEYS else []),
            ]))[:4],
            rationale=f"Changed observable premise: {', '.join(sorted(changed))}.",
        ))

    expl_parts = []
    if goal != "valuation":
        expl_parts.append("已核对本次披露与原有证据，本任务不进行价格排序。")
    elif not new_ranking:
        expl_parts.append("Relative ranking is pending verification of the missing inputs.")
    elif scope_changed:
        expl_parts.append(f"Comparable scope changed: {_ranking_text(new_groups)} ({_ranking_scope(assessed)}); full-group ranking requires verification." if _ranking_scope(assessed) != "complete" else f"Comparable scope changed: {_ranking_text(new_groups)} (complete).")
    elif not parent.ranking_order:
        expl_parts.append(f"Available inputs support the scenario ranking {_ranking_text(new_groups)} ({_ranking_scope(assessed)}).")
    elif ranking_changed:
        expl_parts.append(f"Scenario ranking shifted from {_ranking_text(old_groups)} to {_ranking_text(new_groups)} ({_ranking_scope(assessed)}).")
    else:
        expl_parts.append(f"Scenario ranking maintained ({_ranking_text(new_groups)}; {_ranking_scope(assessed)}).")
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
        old_ranking=list(parent.ranking_order),
        new_ranking=list(new_ranking),
        old_ranking_groups=old_groups,
        new_ranking_groups=new_groups,
        affected_symbols=sorted(set(affected)),
        reused_symbols=sorted(set(reused)),
        report_period_mismatch_notes=period_mismatch_notes,
        metric_changes=metric_changes,
        assumption_impacts=assumption_impacts,
        dual_price_decompositions=decompositions,
        explanation=" ".join(expl_parts),
        check_status=check_status,
        last_successful_check_at=as_of,
    )

    exportable = all(b.exportable and (p is None or p.exportable) for b, p, _ in raw_items)
    is_sim = any(p is not None and p.is_simulated for _, p, _ in raw_items) or trigger_kind == "price_control_sim"

    task = parent.task
    if task and trigger_kind == "candidate_added":
        task = task.model_copy(update={"symbols": list(dict.fromkeys([*task.symbols, *upd_bundles])),
            "requested_symbols": list(dict.fromkeys([*task.requested_symbols, *upd_bundles])) if not task.stop_reason else []})
    new_snap = ContinuousResearchSnapshot(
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
        ranking_scope=_ranking_scope(assessed),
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
    return new_snap, False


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
        "version_id": snapshot.version_id,
        "as_of": snapshot.as_of,
        "trigger_kind": snapshot.trigger_kind,
        "question": snapshot.question,
        "horizon_months": snapshot.horizon_months,
        "currency": snapshot.currency,
        "ranking_order": list(snapshot.ranking_order),
        "ranking_groups": _ranking_groups(snapshot.candidates),
        "ranking_scope": _ranking_scope(snapshot.candidates),
        "comparability_warnings": list(snapshot.comparability_warnings),
        "is_simulated": snapshot.is_simulated,
        "candidates": [
            {
                "symbol": c.symbol,
                "period_label": c.fact_bundle.period_label,
                "accession": c.fact_bundle.accession,
                "disclosed_at": c.fact_bundle.disclosed_at,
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
                "strongest_counterpoint": c.strongest_counterpoint,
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
    ranking = _ranking_text(_ranking_groups(snapshot.candidates))
    scope = _ranking_scope(snapshot.candidates)
    lines = [
        f"# Continuous Research Snapshot ({snapshot.snapshot_id})",
        "",
        f"- **Topic**: `{snapshot.topic_id}` | **As-Of**: `{snapshot.as_of}` | **Trigger**: `{snapshot.trigger_kind}`",
        f"- **Question**: {snapshot.question}",
        f"- **Horizon**: {snapshot.horizon_months}m | **Currency**: {snapshot.currency} | **Scenario ranking ({scope})**: `{ranking}`",
        f"- **Simulated Price Control**: `{snapshot.is_simulated}` | **Tracking**: `{snapshot.tracking_status}`",
        "",
    ]
    if snapshot.task:
        lines.extend(["## 研究依据", "、".join(snapshot.task.evidence_required), snapshot.task.stop_reason or ""])
        if snapshot.task.goal != "valuation":
            lines = [line for line in lines if "Scenario ranking" not in line]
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
            *[f"- **Changed metric**: {m.symbol} {m.metric_name}: {m.old_value or 'unavailable'} → {m.new_value or 'unavailable'} {m.unit}; source: `{m.source_id or 'unavailable'}`" for m in d.metric_changes],
            "",
        ])
        if d.dual_price_decompositions:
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
    if snapshot.comparability_warnings:
        lines.extend(["## Comparability", *[f"- {w}" for w in snapshot.comparability_warnings], ""])
    lines.append("## Candidates")
    for c in snapshot.candidates:
        source_line = f"- **Sources**: {', '.join(c.fact_bundle.source_ids) or 'unavailable'}"
        provenance_lines = [f"- **Source location** ({name}): {details.get('source_id', 'unavailable')} · {details.get('location', 'unavailable')}" for name, details in c.fact_bundle.metric_provenance.items()]
        if snapshot.task and snapshot.task.goal != "valuation":
            lines.extend([f"### {c.symbol} — {c.company_name}",
                          f"{c.fact_bundle.period_label} · {c.fact_bundle.accession}", source_line, *provenance_lines,
                          *c.decisive_reasons, *c.missing_inputs, c.strongest_counterpoint, ""])
            continue
        px = f"${c.reference_price.price_usd} ({c.reference_price.price_date})" if c.reference_price and c.reference_price.price_usd else "MISSING"
        b_ret = next((s.total_return_pct for s in c.scenarios if s.scenario_name == "base"), "n/a")
        d_ret = next((s.total_return_pct for s in c.scenarios if s.scenario_name == "downside"), "n/a")
        if c.fact_bundle.valuation_model == "corp_fcf_total_return_v1" and not (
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
            f"- **Reasons**: {"; ".join(c.decisive_reasons)}",
            f"- **Counterpoint**: {c.strongest_counterpoint}",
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
