"""Continuous Research v1: multi-company versioned comparison, 1Y total return scenarios, incremental updates, and pinned snapshot Q&A."""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field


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
    target_kind: Literal["confirmed_thesis", "holding_reason"] = "confirmed_thesis"
    symbol: str = Field(min_length=1, max_length=24)
    old_statement: str = Field(min_length=1, max_length=1500)
    proposed_statement: str = Field(min_length=1, max_length=1500)
    evidence_refs: list[str] = Field(default_factory=list)
    rationale: str = Field(min_length=1, max_length=1500)
    status: ProposalStatus = "pending"
    decided_at: str | None = None
    decision_note: str | None = None


class ContinuousResearchSnapshot(_FrozenContinuousModel):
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
    flip_conditions: list[FlipCondition] = Field(default_factory=list)
    comparability_warnings: list[str] = Field(default_factory=list)
    update_diff: SnapshotDiff | None = None
    pending_proposals: list[PendingJudgmentProposal] = Field(default_factory=list)
    tracking_status: Literal["untracked", "tracked"] = "untracked"
    source_event_keys: list[str] = Field(default_factory=list)
    reused_operating_research: bool = False
    exportable: bool = True
    is_simulated: bool = False


class ContinuousTopicHistoryView(_FrozenContinuousModel):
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
        "stale_close",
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
        "stale_close",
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


def _assess_and_rank_candidates(
    raw_items: list[tuple[CompanyFactBundleRef, ReferencePriceAnchor | None, str | None]],
    *,
    horizon_months: int,
    currency: str,
) -> tuple[list[CandidateAssessment], list[str], list[FlipCondition], list[str]]:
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
        if sc:
            ret = Decimal(sc[0].total_return_pct)
            return (0, -ret, item[0].symbol)
        return (1, Decimal("0"), item[0].symbol)

    sorted_interim = sorted(interim, key=_sort_key)
    all_symbols = [it[0].symbol for it in sorted_interim]
    priced_count = sum(1 for it in sorted_interim if it[2])
    incomplete_peer_set = len(sorted_interim) >= 2 and priced_count < len(sorted_interim)
    if incomplete_peer_set:
        missing_syms = [f"{it[0].symbol} (missing {', '.join(it[4])})" for it in sorted_interim if it[4]]
        warnings.append(
            "Relative ranking requires price & scenario inputs for all candidates; missing inputs on: "
            + "; ".join(missing_syms)
        )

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
            if incomplete_peer_set:
                tier = "needs_verification"
                reasons.append("Relative peer ranking downgraded to needs_verification until missing candidate quote/valuation is supplied.")
            elif idx == 0:
                ret = Decimal(b_sc.total_return_pct)
                d_ret = Decimal(d_sc.total_return_pct)
                runner_ret = Decimal(sorted_interim[1][2][0].total_return_pct) if len(sorted_interim) > 1 and sorted_interim[1][2] else Decimal("-999")
                if ret >= Decimal("5.00") and ((ret - runner_ret) >= Decimal("3.00") or d_ret >= Decimal("-10.00")):
                    tier = "prefer"
                else:
                    tier = "conditional"
            else:
                ret = Decimal(b_sc.total_return_pct)
                tier = "conditional" if ret >= Decimal("0.00") else "low_appeal"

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

    ranking_order = [] if any(c.recommendation_tier == "needs_verification" for c in assessed) else all_symbols
    flips: list[FlipCondition] = []
    if len(ranking_order) >= 2:
        leader, runner = assessed[0], assessed[1]
        l_sc, r_sc = leader.scenarios[0], runner.scenarios[0]
        r_ret = Decimal(r_sc.total_return_pct)
        l_ret = Decimal(l_sc.total_return_pct)
        # Find the first/last whole-cent price that actually changes the rank.
        # Ranking uses returns rounded to 0.01% and symbol order for ties, so
        # rounding the algebraic break-even price can signal a false flip.
        def ranks_before(candidate: CandidateAssessment, scenario: HoldingPeriodScenario,
                         price_cents: int, peer: CandidateAssessment, peer_return: Decimal) -> bool:
            price = Decimal(price_cents) / Decimal("100")
            proceeds = Decimal(scenario.ending_price_usd) + Decimal(scenario.period_cash_dividends_per_share_usd)
            ret = ((proceeds / price - 1) * 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            return (-ret, candidate.symbol) < (-peer_return, peer.symbol)

        max_cents = 10**12
        if not ranks_before(leader, l_sc, max_cents, runner, r_ret):
            lo, hi = 1, max_cents
            while lo < hi:
                mid = (lo + hi) // 2
                if ranks_before(leader, l_sc, mid, runner, r_ret):
                    lo = mid + 1
                else:
                    hi = mid
            l_flip_px = Decimal(lo) / 100
            flips.append(
                FlipCondition(
                    kind="price_threshold", target_symbol=leader.symbol,
                    metric_key="reference_price_usd", operator="gte",
                    threshold_value=f"{l_flip_px:.2f}", unit="USD_per_share",
                    description=f"If {leader.symbol} trades >= ${l_flip_px:.2f}, its rounded {horizon_months}m base return ranks below {runner.symbol} ({r_ret}%), with symbol order breaking ties.",
                    effect_summary=f"Flips #1 ranking from {leader.symbol} to {runner.symbol}.",
                )
            )
        if ranks_before(runner, r_sc, 1, leader, l_ret):
            lo, hi = 1, max_cents
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if ranks_before(runner, r_sc, mid, leader, l_ret):
                    lo = mid
                else:
                    hi = mid - 1
            r_flip_px = Decimal(lo) / 100
            flips.append(
                FlipCondition(
                    kind="price_threshold", target_symbol=runner.symbol,
                    metric_key="reference_price_usd", operator="lte",
                    threshold_value=f"{r_flip_px:.2f}", unit="USD_per_share",
                    description=f"If {runner.symbol} drops <= ${r_flip_px:.2f}, its rounded {horizon_months}m base return ranks above {leader.symbol} ({l_ret}%), with symbol order breaking ties.",
                    effect_summary=f"Flips #1 ranking from {leader.symbol} to {runner.symbol}.",
                )
            )
        l_rotce = _dec(leader.fact_bundle.rotce_pct)
        if l_rotce is not None:
            rotce_thr = max(Decimal("5.00"), l_rotce - Decimal("2.00"))
            flips.append(
                FlipCondition(
                    kind="metric_threshold",
                    target_symbol=leader.symbol,
                    metric_key="rotce_pct",
                    operator="lte",
                    threshold_value=_q(rotce_thr, 2) or "10.00",
                    unit="%",
                    description=f"If {leader.symbol} quarterly ROTCE drops to <= {_q(rotce_thr, 2)}%, justified P/TBV compresses and requires re-ranking.",
                    effect_summary=f"Re-evaluate {leader.symbol} leadership vs {runner.symbol}.",
                )
            )
        else:
            l_growth = _dec(leader.fact_bundle.revenue_yoy_pct)
            growth_thr = (l_growth - Decimal("5.00")) if l_growth is not None else Decimal("0.00")
            flips.append(
                FlipCondition(
                    kind="metric_threshold",
                    target_symbol=leader.symbol,
                    metric_key="revenue_yoy_pct",
                    operator="lte",
                    threshold_value=_q(growth_thr, 2) or "0.00",
                    unit="%",
                    description=f"If {leader.symbol} revenue YoY decelerates to <= {_q(growth_thr, 2)}%, target exit multiple compresses and requires re-ranking.",
                    effect_summary=f"Re-evaluate {leader.symbol} leadership vs {runner.symbol}.",
                )
            )
    elif len(assessed) >= 1:
        target = next((c for c in assessed if c.missing_inputs), assessed[0])
        flips.append(
            FlipCondition(
                condition_id=_new_id("flp"),
                kind="disclosure_event",
                target_symbol=target.symbol,
                metric_key=target.missing_inputs[0].split(":")[0] if target.missing_inputs else "next_quarterly_filing",
                operator="event",
                threshold_value="verified_input_supplied",
                unit="status",
                description=f"Supply verified {', '.join(target.missing_inputs) or 'next quarterly filing'} for {target.symbol} to unlock complete ranking.",
                effect_summary="Transitions recommendation from needs_verification to full ranking.",
            )
        )
    return assessed, ranking_order, flips, warnings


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
) -> ContinuousResearchSnapshot:
    assessed, ranking_order, flips, warnings = _assess_and_rank_candidates(
        [(b, p, None) for b, p in candidates],
        horizon_months=horizon_months,
        currency=currency,
    )
    exportable = all(b.exportable and (p is None or p.exportable) for b, p in candidates)
    is_sim = any(p is not None and p.is_simulated for _, p in candidates)
    return ContinuousResearchSnapshot(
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
        bundle_changed = new_b is not None and (
            new_b.accession != old_c.fact_bundle.accession
            or new_b.content_sha256 != old_c.fact_bundle.content_sha256
            or new_b.period_label != old_c.fact_bundle.period_label
        )
        price_changed = new_p is not None and (
            old_c.reference_price is None
            or new_p.price_usd != old_c.reference_price.price_usd
            or new_p.price_date != old_c.reference_price.price_date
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

    assessed, new_ranking, flips, warnings = _assess_and_rank_candidates(
        raw_items,
        horizon_months=parent.horizon_months,
        currency=parent.currency,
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
            ("fcf_per_share_ttm_usd", "FCF/Share TTM", "USD"),
            ("eps_ttm_usd", "EPS TTM", "USD"),
            ("revenue_yoy_pct", "Revenue YoY", "%"),
            ("operating_margin_pct", "Operating Margin", "%"),
            ("dividends_per_share_annual_usd", "Annual DPS", "USD"),
        ):
            ov = getattr(old_c.fact_bundle, field_key)
            nv = getattr(new_c.fact_bundle, field_key)
            if ov != nv:
                metric_changes.append(
                    MetricChangeEntry(
                        symbol=new_c.symbol,
                        metric_name=label,
                        old_value=ov,
                        new_value=nv,
                        unit=unit,
                        source_id=new_c.fact_bundle.source_ids[0] if new_c.fact_bundle.source_ids else None,
                        impact_note=f"Updated from {old_c.fact_bundle.period_label} to {new_c.fact_bundle.period_label}.",
                    )
                )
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
            )
        )
        if fund_eff is not None and fund_eff != Decimal("0.00"):
            assumption_impacts.append(
                f"{new_c.symbol} operating/fundamental shift moved 1Y base total return by {fund_eff:+.2f}pp at old T0 price."
            )
        if px_eff is not None and px_eff != Decimal("0.00"):
            assumption_impacts.append(
                f"{new_c.symbol} reference price move shifted 1Y base total return by {px_eff:+.2f}pp."
            )

    period_mismatch_notes = [w for w in warnings if w.startswith("Reporting period mismatch")]
    ranking_changed = new_ranking != parent.ranking_order
    tiers_changed = any(
        old_map[s].recommendation_tier != new_map[s].recommendation_tier
        for s in old_map
        if s in new_map
    )
    conclusion_changed = bool(ranking_changed or tiers_changed or metric_changes or trigger_kind == "price_control_sim")
    check_status: CheckStatus = "checked_changed" if conclusion_changed or affected else "checked_unchanged"

    reused_operating = not any(sym in upd_bundles and (sym not in old_map or upd_bundles[sym].content_sha256 != old_map[sym].fact_bundle.content_sha256 or upd_bundles[sym].accession != old_map[sym].fact_bundle.accession) for sym in new_map)

    proposals: list[PendingJudgmentProposal] = []
    if confirmed_claims:
        for clm in confirmed_claims:
            clm_id = str(clm.get("claim_id") or "")
            stmt = str(clm.get("statement") or "")
            clm_sym = str(clm.get("symbol") or "").upper()
            if not clm_id or not stmt:
                continue
            if clm_sym:
                cand_pairs = [
                    (old_map.get(clm_sym), new_map.get(clm_sym))
                ]
            else:
                # Topic-level confirmed claim: match against updated/affected candidates (leader first)
                cand_pairs = [
                    (old_map.get(sym.upper()), new_map.get(sym.upper()))
                    for sym in new_ranking
                    if sym.upper() in upd_bundles or sym in affected
                ]
                if not cand_pairs:
                    cand_pairs = [(old_map.get(s), new_map.get(s)) for s in old_map]
            for old_c, target_c in cand_pairs:
                if target_c is None or old_c is None:
                    continue
                rotce_old, rotce_new = _dec(old_c.fact_bundle.rotce_pct), _dec(target_c.fact_bundle.rotce_pct)
                cet1_old, cet1_new = _dec(old_c.fact_bundle.cet1_pct), _dec(target_c.fact_bundle.cet1_pct)
                rotce_drop = (rotce_new - rotce_old) if (rotce_old is not None and rotce_new is not None) else Decimal("0")
                cet1_drop = (cet1_new - cet1_old) if (cet1_old is not None and cet1_new is not None) else Decimal("0")
                rev_old, rev_new = _dec(old_c.fact_bundle.revenue_yoy_pct), _dec(target_c.fact_bundle.revenue_yoy_pct)
                rev_drop = (rev_new - rev_old) if (rev_old is not None and rev_new is not None) else Decimal("0")
                fcf_old, fcf_new = _dec(old_c.fact_bundle.fcf_per_share_ttm_usd), _dec(target_c.fact_bundle.fcf_per_share_ttm_usd)
                fcf_pct_drop = (
                    ((fcf_new - fcf_old) / fcf_old * Decimal("100"))
                    if (fcf_old is not None and fcf_old > 0 and fcf_new is not None)
                    else Decimal("0")
                )
                corp_shifted = rev_drop <= Decimal("-5.00") or fcf_pct_drop <= Decimal("-10.00")
                if rotce_drop <= Decimal("-1.00") or cet1_drop <= Decimal("-0.25") or corp_shifted or ranking_changed or tiers_changed:
                    detail_str = (
                        f"ROTCE {_display_value(old_c.fact_bundle.rotce_pct, suffix='%')} -> {_display_value(target_c.fact_bundle.rotce_pct, suffix='%')}, "
                        f"CET1 {_display_value(old_c.fact_bundle.cet1_pct, suffix='%')} -> {_display_value(target_c.fact_bundle.cet1_pct, suffix='%')}."
                        if (rotce_old is not None or cet1_old is not None)
                        else f"FCF/sh {_display_value(old_c.fact_bundle.fcf_per_share_ttm_usd, prefix='$')} -> {_display_value(target_c.fact_bundle.fcf_per_share_ttm_usd, prefix='$')}, Rev YoY {_display_value(old_c.fact_bundle.revenue_yoy_pct, suffix='%')} -> {_display_value(target_c.fact_bundle.revenue_yoy_pct, suffix='%')}."
                    )
                    proposals.append(
                        PendingJudgmentProposal(
                            target_claim_id=clm_id,
                            target_kind="confirmed_thesis" if clm.get("kind") != "holding_reason" else "holding_reason",
                            symbol=target_c.symbol,
                            old_statement=stmt,
                            proposed_statement=(
                                f"Reassess {target_c.symbol} thesis after {target_c.fact_bundle.period_label} update: {detail_str}"
                            ),
                            evidence_refs=list(target_c.fact_bundle.source_ids[:4]),
                            rationale=(
                                f"{target_c.fact_bundle.period_label} ({target_c.fact_bundle.accession}) shifted key operating/valuation inputs "
                                f"supporting the user-confirmed judgment."
                            ),
                        )
                    )
                    break

    expl_parts = []
    if not new_ranking:
        expl_parts.append("Relative ranking is pending verification of the missing inputs.")
    elif not parent.ranking_order:
        expl_parts.append(f"Verified inputs now support the ranking {' > '.join(new_ranking)}.")
    elif ranking_changed:
        expl_parts.append(f"Ranking shifted from {' > '.join(parent.ranking_order)} to {' > '.join(new_ranking)}.")
    else:
        expl_parts.append(f"Ranking maintained ({' > '.join(new_ranking)}).")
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

    new_snap = ContinuousResearchSnapshot(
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
    out: set[str] = set()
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
                "decisive_reasons": list(c.decisive_reasons),
                "strongest_counterpoint": c.strongest_counterpoint,
                "source_ids": list(c.fact_bundle.source_ids),
            }
            for c in snapshot.candidates
        ],
        "flip_conditions": [f.model_dump(mode="json") for f in snapshot.flip_conditions],
    }


def render_continuous_snapshot_markdown(snapshot: ContinuousResearchSnapshot) -> str:
    ranking = " > ".join(snapshot.ranking_order) or "pending verification"
    lines = [
        f"# Continuous Research Snapshot ({snapshot.snapshot_id})",
        "",
        f"- **Topic**: `{snapshot.topic_id}` | **As-Of**: `{snapshot.as_of}` | **Trigger**: `{snapshot.trigger_kind}`",
        f"- **Question**: {snapshot.question}",
        f"- **Horizon**: {snapshot.horizon_months}m | **Currency**: {snapshot.currency} | **Ranking**: `{ranking}`",
        f"- **Simulated Price Control**: `{snapshot.is_simulated}` | **Tracking**: `{snapshot.tracking_status}`",
        "",
    ]
    if snapshot.update_diff is not None:
        d = snapshot.update_diff
        lines.extend([
            "## Update Summary",
            f"- **Status**: `{d.check_status}` | **Ranking Changed**: `{d.ranking_changed}` (`{' > '.join(d.old_ranking)}` -> `{' > '.join(d.new_ranking)}`)",
            f"- **Explanation**: {d.explanation}",
            "",
        ])
    lines.append("## Candidates")
    for c in snapshot.candidates:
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
            f"- **Reference Price**: {px} | **1Y Base Return**: `{b_ret}%` | **Downside**: `{d_ret}%`",
            f"- **Counterpoint**: {c.strongest_counterpoint}",
        ])
        if c.missing_inputs:
            lines.append(f"- **Missing Inputs**: `{', '.join(c.missing_inputs)}`")
        lines.append("")
    if snapshot.flip_conditions:
        lines.append("## Flip Conditions")
        for f in snapshot.flip_conditions:
            lines.append(f"- **{f.target_symbol}** `{f.metric_key} {f.operator} {f.threshold_value} {f.unit}`: {f.description}")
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
