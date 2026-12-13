"""Stage 3C offline controls. No portfolio, recommendation, write or network path."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from .research_clock import us_equity_instant
from .research_continuous_coverage import price_state
from .research_continuous import (
    CompanyFactBundleRef, ReferencePriceAnchor, ScenarioFactors,
    compute_bank_holding_period_scenarios, compute_corp_holding_period_scenarios,
)


class _Record(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False, str_strip_whitespace=True)


class StudyAnchor(_Record):
    """Immutable inputs for one 12-month USD valuation. Never a future FY label."""
    schema_version: Literal["valuation_study_v1"] = "valuation_study_v1"
    issuer: str = Field(min_length=1)
    symbol: str = Field(min_length=1)
    origin_version: str = Field(min_length=1)
    cutoff: AwareDatetime
    evidence_hash: str = Field(pattern="^[a-f0-9]{64}$")
    source_ids: tuple[str, ...] = Field(min_length=1)
    mode: Literal["captured", "reconstructed"]
    formula: Literal["corp_fcf_total_return_v2", "bank_total_return_v2"]
    basis: Literal["fcf_per_share_ttm", "eps_ttm", "tbvps"]
    metric: Decimal = Field(gt=0)
    exit_multiple: Decimal = Field(gt=0)
    dividend: Decimal = Field(ge=0)
    price: Decimal = Field(gt=0)
    price_date: date
    price_ref: str = Field(min_length=1)
    license_scope: str = Field(min_length=1)
    exportable: bool
    price_disclosure_order: str
    split_basis: str = Field(min_length=1)
    dividend_basis: str = Field(min_length=1)
    horizon_months: Literal[12] = 12
    currency: Literal["USD"] = "USD"
    assumptions: tuple[str, ...] = Field(min_length=1)
    production_return_pct: Decimal

    @model_validator(mode="after")
    def validate_baseline(self) -> "StudyAnchor":
        if (self.basis == "tbvps") != (self.formula == "bank_total_return_v2"):
            raise ValueError("Mismatched valuation basis")
        if self.price_date > self.cutoff.date() or any(not sid.strip() for sid in self.source_ids):
            raise ValueError("Future price or missing source")
        expected = self.total_return(self.metric, self.exit_multiple)
        if expected.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) != self.production_return_pct:
            raise ValueError("Control does not reproduce production")
        return self

    def total_return(self, metric: Decimal, multiple: Decimal) -> Decimal:
        return (metric * multiple - self.price + self.dividend) / self.price * 100

    def fingerprint(self) -> str:
        return sha256(self.model_dump_json().encode()).hexdigest()


def freeze_control(bundle: CompanyFactBundleRef, price: ReferencePriceAnchor, *,
                   cutoff: datetime, version: str) -> StudyAnchor:
    if cutoff.utcoffset() is None or price.is_simulated or price.symbol != bundle.symbol:
        raise ValueError("Expected an aligned, non-simulated price and aware cutoff")
    if not price.price_date or not price.price_usd or not price.source_ref:
        raise ValueError("Missing price evidence")
    if price.provider.strip().lower() in {"manual", "manual_input", "manual_reference", "simulated_control"}:
        raise ValueError("Manual control quote")
    if (price.status != "current_close"
            or price_state(price.price_date, cutoff.isoformat(), price.exchange, False) != "current_close"):
        raise ValueError("Missing or stale session quote")
    if price.license_scope in ("manual", "simulated") or not bundle.source_ids:
        raise ValueError("Missing evidence or manual price")
    for instant in (bundle.disclosed_at, bundle.revised_at, price.published_at,
                    price.session_close_at):
        if instant and us_equity_instant(instant) > cutoff:
            raise ValueError("Input after cutoff")
    if price.session_close_at and us_equity_instant(price.session_close_at).date() != date.fromisoformat(price.price_date):
        raise ValueError("Price session mismatch")
    if date.fromisoformat(bundle.period_end_date) > cutoff.date():
        raise ValueError("Future period")
    mode = "reconstructed" if bundle.historical_reconstruction or us_equity_instant(bundle.obtained_at) > cutoff else "captured"
    factors: list[ScenarioFactors] = []
    if bundle.valuation_model == "bank_total_return_v1":
        calc = compute_bank_holding_period_scenarios
        assumptions = ("illustrative_cost_of_equity", "illustrative_terminal_growth",
                       "distribution_capacity_not_established")
    elif bundle.valuation_model == "corp_fcf_total_return_v1":
        calc = compute_corp_holding_period_scenarios
        assumptions = ("illustrative_exit_multiple", "revenue_growth_proxy" if bundle.revenue_yoy_pct is not None
                       else "illustrative_default_growth")
    else:
        raise ValueError("Industry or method unknown")
    scenarios, _, missing = calc(bundle, price, _base_factors=factors)
    if missing or len(factors) != 1:
        raise ValueError("Unavailable baseline: " + ",".join(missing))
    base = next(s for s in scenarios if s.scenario_name == "base")
    raw = factors[0]
    return StudyAnchor(
        issuer=bundle.entity_id, symbol=bundle.symbol, origin_version=version, cutoff=cutoff,
        mode=mode, evidence_hash=sha256(bundle.model_dump_json(exclude={"bundle_id"}).encode()).hexdigest(),
        source_ids=tuple(bundle.source_ids), basis=base.valuation_basis or "tbvps", formula=base.formula_version,
        metric=raw.metric_per_share, exit_multiple=raw.multiple, dividend=raw.dividend,
        price=Decimal(price.price_usd), price_date=date.fromisoformat(price.price_date),
        price_ref=price.source_ref, license_scope=price.license_scope, exportable=price.exportable and bundle.exportable,
        price_disclosure_order=price.price_disclosure_order, split_basis=price.split_basis, dividend_basis=price.dividend_basis,
        assumptions=assumptions, production_return_pct=Decimal(base.total_return_pct),
    )


class StudyVariant(_Record):
    """Change exactly one estimated ending metric or one exit multiple."""
    control_sha256: str = Field(pattern="^[a-f0-9]{64}$")
    arm: Literal["forecast", "multiple"]
    method_id: str = Field(min_length=1)
    value: Decimal = Field(gt=0)
    evidence: tuple[str, ...] = Field(min_length=1)
    evidence_available_at: AwareDatetime
    provenance: Literal["historical", "peer", "hypothesis", "illustration"]

    def evaluate(self, control: StudyAnchor) -> Decimal:
        if self.control_sha256 != control.fingerprint() or self.evidence_available_at > control.cutoff:
            raise ValueError("Variant belongs to another control or uses future evidence")
        if any(not source.strip() for source in self.evidence):
            raise ValueError("Missing hypothesis locator")
        metric = self.value if self.arm == "forecast" else control.metric
        multiple = self.value if self.arm == "multiple" else control.exit_multiple
        return control.total_return(metric, multiple)


class ComparisonDesign(_Record):
    """A complete common-basis set, not a published ranking."""
    controls: tuple[StudyAnchor, ...] = Field(min_length=2)
    candidate_ids: tuple[str, ...] = Field(min_length=2)
    primary_alternative: str = Field(min_length=1)
    cash_return_pct: Decimal = Field(ge=-100)
    cash_basis_ref: str = Field(min_length=1)
    cash_available_at: AwareDatetime
    fee_basis: Literal["gross_before_fees"]
    joint_shocks: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def check_scope(self) -> "ComparisonDesign":
        identities = {r.issuer for r in self.controls}
        if (len(identities) != len(self.controls) or len(identities) != len(self.candidate_ids)
                or identities != set(self.candidate_ids) or self.primary_alternative not in identities):
            raise ValueError("Incomplete candidate set, duplicate issuer, or missing alternative")
        bases = {(r.cutoff, r.price_date, r.dividend_basis, r.split_basis, r.mode) for r in self.controls}
        if len(bases) != 1 or self.cash_available_at > self.controls[0].cutoff:
            raise ValueError("Inconsistent comparison basis")
        if any(not s.strip() for s in self.joint_shocks) or len(set(self.joint_shocks)) != len(self.joint_shocks):
            raise ValueError("Invalid common shocks")
        return self


class AnnualForecastDesign(_Record):
    """Annual operating task, separate from the market-date return experiment.

    No field for realized values is accepted. Unknown/missing phases keep their
    opportunity and reason in the evaluator, rather than imputing a forecast.
    """
    schema_version: Literal["annual_operating_v1"] = "annual_operating_v1"
    opportunity_id: str = Field(min_length=1)
    evidence_hash: str = Field(pattern="^[a-f0-9]{64}$")
    origin_filing: str = Field(min_length=1)
    origin_end: date
    cutoff: AwareDatetime
    mode: Literal["captured", "reconstructed"]
    family: Literal["corporate_cash_v1", "bank_capital_v1"]
    target: Literal["next_original_10k"] = "next_original_10k"
    metric: Literal["fcf_per_share", "tbvps", "rotce", "cet1_buffer"]
    unit: Literal["USD/share", "percent", "bps"]
    route: Literal["production_proxy", "flat", "fixed6", "own_trend", "peer_median",
                   "revenue_mix", "working_capital", "capex", "dilution", "capital_bridge"]
    reference_periods: tuple[date, ...] = Field(min_length=1)
    peer_pool_hash: str | None = Field(default=None, pattern="^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def scope(self) -> "AnnualForecastDesign":
        bank = self.family == "bank_capital_v1"
        if bank == (self.metric == "fcf_per_share"):
            raise ValueError("Industry and target mismatch")
        if bank and self.route not in ("flat", "own_trend", "peer_median", "capital_bridge"):
            raise ValueError("Cash growth proxies cannot project bank capital")
        if not bank and self.route == "capital_bridge":
            raise ValueError("Capital bridge requires bank evidence")
        expected = {"rotce":"percent", "cet1_buffer":"bps"}.get(self.metric, "USD/share")
        if self.unit != expected or self.origin_end >= self.cutoff.date():
            raise ValueError("Unit or filing cutoff mismatch")
        if self.reference_periods != tuple(sorted(set(self.reference_periods))) or self.reference_periods[-1] != self.origin_end:
            raise ValueError("Periods must be unique and end at the origin")
        if (self.route == "peer_median") != bool(self.peer_pool_hash):
            raise ValueError("Peer pool must be separately frozen for the peer control")
        return self
