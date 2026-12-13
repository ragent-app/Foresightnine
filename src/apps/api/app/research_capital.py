"""User-supplied capital ledger and deterministic allocation projections.

The ledger records quantities, not valuations or investment recommendations.
Persistence, authorization and version history belong to the calling service.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
import re
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator


def _no_float(value: object) -> object:
    if isinstance(value, (float, bool)):
        raise ValueError("decimal values must be supplied as strings or integers, not floats")
    return value


Amount = Annotated[Decimal, BeforeValidator(_no_float, json_schema_input_type=str | int), Field(allow_inf_nan=False, ge=0, max_digits=20, decimal_places=8)]
PositiveAmount = Annotated[Decimal, BeforeValidator(_no_float, json_schema_input_type=str | int), Field(allow_inf_nan=False, gt=0, max_digits=20, decimal_places=8)]
Identifier = Annotated[str, Field(min_length=1, max_length=160)]


def _calendar_date(value: object) -> object:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return value
    raise ValueError("date must be a calendar date in YYYY-MM-DD format")


CalendarDate = Annotated[date, BeforeValidator(_calendar_date)]


class CapitalModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, str_max_length=2000)


class InvestmentProfile(CapitalModel):
    """Optional user statements; confirmation is recorded by the version service."""
    risk_tolerance: str | None = None
    loss_capacity: str | None = None
    cash_needs: str | None = None
    concentration_constraints: str | None = None
    restrictions: str | None = None
    loss_capacity_amount: Amount | None = None
    loss_capacity_currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")] | None = None


class CapitalHolding(CapitalModel):
    holding_id: Identifier
    # IDs and units are opaque, case-sensitive and only trimmed; no market is inferred.
    security_id: Identifier
    quantity: Amount | None = None
    unit: Identifier = "share"
    # Weight-only entries are useful but cannot be allocated by quantity.
    weight_pct: Amount | None = Field(default=None, le=100)

    @model_validator(mode="after")
    def require_quantity_or_weight(self) -> CapitalHolding:
        if self.quantity is None and self.weight_pct is None:
            raise ValueError("holding requires quantity or weight")
        return self


class CapitalCash(CapitalModel):
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
    amount: Amount


class CapitalAccount(CapitalModel):
    account_id: Identifier
    name: Identifier
    holdings: list[CapitalHolding] = Field(default_factory=list, max_length=1000)
    cash: list[CapitalCash] = Field(default_factory=list, max_length=1000)
    as_of_date: CalendarDate | None = None
    coverage_complete: bool = Field(default=False, strict=True)

    @model_validator(mode="after")
    def validate_ledger(self) -> CapitalAccount:
        _unique((h.holding_id for h in self.holdings), "holding ID in account")
        _unique(((h.security_id, h.unit) for h in self.holdings), "security and unit in account")
        _unique((c.currency for c in self.cash), "cash currency in account")
        if sum((h.weight_pct for h in self.holdings if h.weight_pct is not None), Decimal(0)) > 100:
            raise ValueError("holding weights exceed 100 percent")
        return self


class CapitalGoal(CapitalModel):
    goal_id: Identifier
    name: Identifier
    purpose: str | None = None
    horizon: str | None = None
    cash_needs: str | None = None
    loss_capacity: str | None = None
    risk_tolerance: str | None = None
    target_amount: Amount | None = None
    target_currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")] | None = None
    target_date: CalendarDate | None = None
    loss_capacity_amount: Amount | None = None
    loss_capacity_currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")] | None = None


class CapitalAllocation(CapitalModel):
    allocation_id: Identifier
    goal_id: Identifier
    account_id: Identifier
    kind: Literal["holding", "cash"]
    holding_id: Identifier | None = None
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")] | None = None
    amount: PositiveAmount

    @model_validator(mode="after")
    def validate_reference(self) -> CapitalAllocation:
        if self.kind == "holding" and (self.holding_id is None or self.currency is not None):
            raise ValueError("holding allocation requires holding_id only")
        if self.kind == "cash" and (self.currency is None or self.holding_id is not None):
            raise ValueError("cash allocation requires currency only")
        return self


def _unique(values: object, label: str) -> None:
    seen: set = set()
    for value in values:
        if value in seen:
            raise ValueError(f"duplicate {label}: {value}")
        seen.add(value)


class CapitalState(CapitalModel):
    profile: InvestmentProfile | None = None
    accounts: list[CapitalAccount] = Field(default_factory=list, max_length=1000)
    goals: list[CapitalGoal] = Field(default_factory=list, max_length=1000)
    allocations: list[CapitalAllocation] = Field(default_factory=list, max_length=1000)

    @model_validator(mode="after")
    def validate_allocations(self) -> CapitalState:
        _unique((a.account_id for a in self.accounts), "account ID")
        _unique((g.goal_id for g in self.goals), "goal ID")
        _unique((a.allocation_id for a in self.allocations), "allocation ID")
        _unique(((a.goal_id, a.account_id, a.kind, a.holding_id, a.currency) for a in self.allocations), "goal allocation")
        accounts = {a.account_id: a for a in self.accounts}
        goals = {g.goal_id for g in self.goals}
        totals: dict[tuple[str, str, str], Decimal] = defaultdict(Decimal)
        for allocation in self.allocations:
            account = accounts.get(allocation.account_id)
            if account is None or allocation.goal_id not in goals:
                raise ValueError("allocation references unknown account or goal")
            if allocation.kind == "holding":
                holding = next((h for h in account.holdings if h.holding_id == allocation.holding_id), None)
                if holding is None or holding.quantity is None:
                    raise ValueError("allocation requires an existing holding with known quantity")
                key = (account.account_id, "holding", holding.holding_id)
                available = holding.quantity
            else:
                cash = next((c for c in account.cash if c.currency == allocation.currency), None)
                if cash is None:
                    raise ValueError("allocation references unknown cash currency")
                key = (account.account_id, "cash", cash.currency)
                available = cash.amount
            totals[key] += allocation.amount
            if totals[key] > available:
                raise ValueError("allocation exceeds available quantity or cash")
        return self


class CapitalRemainder(CapitalModel):
    account_id: str
    kind: Literal["holding", "cash"]
    holding_id: str | None = None
    security_id: str | None = None
    unit: str | None = None
    currency: str | None = None
    available: Decimal | None
    allocated: Decimal
    unallocated: Decimal | None


class SecurityTotal(CapitalModel):
    security_id: str
    unit: str
    known_quantity: Decimal
    account_ids: list[str]
    incomplete: bool


class CurrencyTotal(CapitalModel):
    currency: str
    available: Decimal
    allocated: Decimal
    unallocated: Decimal


class CapitalProjection(CapitalModel):
    goal_allocations: dict[str, list[CapitalAllocation]]
    remainders: list[CapitalRemainder]
    securities: list[SecurityTotal]
    cash_totals: list[CurrencyTotal]
    gaps: list[str]


def _money_gaps(gaps: list[str], label: str, amount: Decimal | None, currency: str | None) -> None:
    if amount is not None and currency is None:
        gaps.append(f"{label} currency is missing")
    elif currency is not None and amount is None:
        gaps.append(f"{label} amount is missing")


def project_capital(state: CapitalState) -> CapitalProjection:
    """Project real ledger balances without converting currencies or inventing prices."""
    allocations: dict[str, list[CapitalAllocation]] = {g.goal_id: [] for g in state.goals}
    totals: dict[tuple[str, str, str], Decimal] = defaultdict(Decimal)
    for a in state.allocations:
        allocations[a.goal_id].append(a)
        totals[(a.account_id, a.kind, a.holding_id if a.kind == "holding" else a.currency)] += a.amount
    remainders: list[CapitalRemainder] = []
    securities: dict[tuple[str, str], SecurityTotal] = {}
    gaps: list[str] = []
    if state.profile is None:
        gaps.append("investment profile is missing")
    else:
        profile = state.profile
        for field in ("risk_tolerance", "cash_needs", "concentration_constraints", "restrictions"):
            if not getattr(profile, field):
                gaps.append(f"investment profile {field} is missing")
        if not profile.loss_capacity and not (profile.loss_capacity_amount is not None and profile.loss_capacity_currency):
            gaps.append("investment profile loss capacity is missing")
        _money_gaps(gaps, "investment profile loss capacity", profile.loss_capacity_amount, profile.loss_capacity_currency)
    if not state.accounts:
        gaps.append("no accounts recorded")
    if not state.goals:
        gaps.append("no goals recorded")
    for goal in state.goals:
        if not goal.purpose or not (goal.horizon or goal.target_date) or not (goal.loss_capacity or (goal.loss_capacity_amount is not None and goal.loss_capacity_currency)):
            gaps.append(f"goal {goal.goal_id} is missing purpose, horizon or loss capacity")
        _money_gaps(gaps, f"goal {goal.goal_id} target", goal.target_amount, goal.target_currency)
        _money_gaps(gaps, f"goal {goal.goal_id} loss capacity", goal.loss_capacity_amount, goal.loss_capacity_currency)
    cash_totals: dict[str, CurrencyTotal] = {}
    if len({a.as_of_date for a in state.accounts if a.as_of_date}) > 1:
        gaps.append("account balance dates differ")
    for account in state.accounts:
        if account.as_of_date is None:
            gaps.append(f"account {account.account_id} balance date is missing")
        if not account.coverage_complete:
            gaps.append(f"account {account.account_id} coverage is incomplete")
        for holding in account.holdings:
            allocated = totals[(account.account_id, "holding", holding.holding_id)]
            remainders.append(CapitalRemainder(account_id=account.account_id, kind="holding", holding_id=holding.holding_id, security_id=holding.security_id, unit=holding.unit, available=holding.quantity, allocated=allocated, unallocated=None if holding.quantity is None else holding.quantity - allocated))
            key = (holding.security_id, holding.unit)
            if key not in securities:
                securities[key] = SecurityTotal(security_id=holding.security_id, unit=holding.unit, known_quantity=Decimal(0), account_ids=[], incomplete=False)
            total = securities[key]
            total.account_ids.append(account.account_id)
            if holding.quantity is None:
                total.incomplete = True
                gaps.append(f"holding {account.account_id}/{holding.holding_id} quantity is unknown")
            else:
                total.known_quantity += holding.quantity
        for cash in account.cash:
            allocated = totals[(account.account_id, "cash", cash.currency)]
            remainders.append(CapitalRemainder(account_id=account.account_id, kind="cash", currency=cash.currency, available=cash.amount, allocated=allocated, unallocated=cash.amount - allocated))
            if cash.currency not in cash_totals:
                cash_totals[cash.currency] = CurrencyTotal(currency=cash.currency, available=Decimal(0), allocated=Decimal(0), unallocated=Decimal(0))
            total_cash = cash_totals[cash.currency]
            total_cash.available += cash.amount
            total_cash.allocated += allocated
            total_cash.unallocated += cash.amount - allocated
    if state.accounts:
        gaps.append("prices, exchange rates and execution constraints are not recorded")
    return CapitalProjection(goal_allocations=allocations, remainders=remainders, securities=list(securities.values()), cash_totals=list(cash_totals.values()), gaps=gaps)
