from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.research_capital import CapitalState, project_capital


def ledger():
    return {
        "accounts": [
            {"account_id": "a", "name": "A", "holdings": [{"holding_id": "h", "security_id": "XNYS:ABC", "quantity": "10"}], "cash": [{"currency": "USD", "amount": "100"}, {"currency": "EUR", "amount": "20"}]},
            {"account_id": "b", "name": "B", "holdings": [{"holding_id": "h", "security_id": "XNYS:ABC", "quantity": "3"}, {"holding_id": "u", "security_id": "XNYS:ABC2", "weight_pct": "20"}]},
        ],
        "goals": [{"goal_id": "g1", "name": "First"}, {"goal_id": "g2", "name": "Second"}],
        "allocations": [
            {"allocation_id": "x", "goal_id": "g1", "account_id": "a", "kind": "holding", "holding_id": "h", "amount": "4"},
            {"allocation_id": "y", "goal_id": "g2", "account_id": "a", "kind": "holding", "holding_id": "h", "amount": "3"},
            {"allocation_id": "z", "goal_id": "g2", "account_id": "a", "kind": "cash", "currency": "USD", "amount": "25"},
        ],
    }


def test_projection_preserves_currencies_and_unallocated_and_unknown():
    view = project_capital(CapitalState.model_validate(ledger()))
    holding, usd, eur, other, unknown = view.remainders
    assert (holding.allocated, holding.unallocated) == (Decimal("7"), Decimal("3"))
    assert (usd.currency, usd.unallocated) == ("USD", Decimal("75"))
    assert (eur.currency, eur.unallocated) == ("EUR", Decimal("20"))
    assert other.unallocated == Decimal("3")
    assert unknown.unallocated is None
    assert view.securities[0].known_quantity == Decimal("13")
    assert view.securities[0].account_ids == ["a", "b"]
    assert len(view.goal_allocations["g2"]) == 2
    assert [(c.currency, c.allocated, c.unallocated) for c in view.cash_totals] == [("USD", Decimal("25"), Decimal("75")), ("EUR", Decimal("0"), Decimal("20"))]
    assert any("quantity is unknown" in gap for gap in view.gaps)


@pytest.mark.parametrize("mutation", ["over", "duplicate", "missing", "unknown_quantity", "float", "precision", "empty_holding"])
def test_reject_invalid_allocations_and_inexact_numbers(mutation):
    data = ledger()
    if mutation == "over":
        data["allocations"][1]["amount"] = "7"
    elif mutation == "duplicate":
        data["allocations"].append({**data["allocations"][0], "allocation_id": "new"})
    elif mutation == "missing":
        data["allocations"][0]["goal_id"] = "missing"
    elif mutation == "unknown_quantity":
        data["allocations"][0].update(account_id="b", holding_id="u")
    elif mutation == "float":
        data["accounts"][0]["holdings"][0]["quantity"] = 0.1
    elif mutation == "precision":
        data["accounts"][0]["holdings"][0]["quantity"] = "1e100"
    else:
        del data["accounts"][0]["holdings"][0]["quantity"]
    with pytest.raises(ValidationError):
        CapitalState.model_validate(data)


def test_partial_user_statements_and_confirmation_metadata():
    state = CapitalState.model_validate({"profile": {"risk_tolerance": "low"}, "goals": [{"goal_id": "g", "name": "Home", "target_amount": "1000", "target_currency": "USD", "target_date": "2030-01-01"}]})
    assert state.profile.risk_tolerance == "low"
    assert project_capital(state).gaps
    with pytest.raises(ValidationError):
        CapitalState.model_validate({"profile": {"confirmed_fields": ["loss_capacity"]}})


def test_boundary_missing_profile_accounts_goals_and_partial_profile():
    empty = project_capital(CapitalState())
    assert "investment profile is missing" in empty.gaps
    assert "no accounts recorded" in empty.gaps
    assert "no goals recorded" in empty.gaps
    partial = project_capital(CapitalState.model_validate({"profile": {"risk_tolerance": "low"}}))
    assert "investment profile is missing" not in partial.gaps
    assert "investment profile cash_needs is missing" in partial.gaps
    assert "investment profile loss capacity is missing" in partial.gaps
    blank = project_capital(CapitalState.model_validate({"profile": {}}))
    assert "investment profile risk_tolerance is missing" in blank.gaps


@pytest.mark.parametrize("field,value,expected", [
    ("target_amount", "100", "goal g target currency is missing"),
    ("target_currency", "USD", "goal g target amount is missing"),
    ("loss_capacity_amount", "0", "goal g loss capacity currency is missing"),
    ("loss_capacity_currency", "USD", "goal g loss capacity amount is missing"),
])
def test_boundary_goal_partial_money(field, value, expected):
    goal = {"goal_id": "g", "name": "G", "purpose": "home", "horizon": "5 years", field: value}
    gaps = project_capital(CapitalState.model_validate({"goals": [goal]})).gaps
    assert expected in gaps
    assert "goal g is missing purpose, horizon or loss capacity" in gaps


@pytest.mark.parametrize("field,value,expected", [
    ("loss_capacity_amount", "0", "investment profile loss capacity currency is missing"),
    ("loss_capacity_currency", "USD", "investment profile loss capacity amount is missing"),
])
def test_boundary_profile_partial_loss_money(field, value, expected):
    gaps = project_capital(CapitalState.model_validate({"profile": {field: value}})).gaps
    assert expected in gaps
    assert "investment profile loss capacity is missing" in gaps


def test_boundary_complete_zero_loss_and_money_pairs():
    state = CapitalState.model_validate({"profile": {"loss_capacity_amount": "0", "loss_capacity_currency": "USD"}, "goals": [{"goal_id": "g", "name": "G", "purpose": "home", "horizon": "5 years", "loss_capacity_amount": "0", "loss_capacity_currency": "USD", "target_amount": "100", "target_currency": "USD"}]})
    gaps = project_capital(state).gaps
    assert "investment profile loss capacity is missing" not in gaps
    assert "goal g is missing purpose, horizon or loss capacity" not in gaps
    assert not any("currency is missing" in gap or "amount is missing" in gap for gap in gaps)


@pytest.mark.parametrize("value", [0, 1, "true", "false", None])
def test_boundary_coverage_strict_boolean(value):
    with pytest.raises(ValidationError):
        CapitalState.model_validate({"accounts": [{"account_id": "a", "name": "A", "coverage_complete": value}]})


@pytest.mark.parametrize("value", [0, 1704067200, "1704067200", "2024-01-01T00:00:00Z"])
def test_boundary_target_date_no_timestamp(value):
    with pytest.raises(ValidationError):
        CapitalState.model_validate({"goals": [{"goal_id": "g", "name": "G", "target_date": value}]})


def test_boundary_security_and_unit_are_case_sensitive_opaque_ids():
    state = CapitalState.model_validate({"accounts": [{"account_id": "a", "name": "A", "holdings": [
        {"holding_id": "1", "security_id": " XNYS:ABC ", "unit": "share", "quantity": "1"},
        {"holding_id": "2", "security_id": "XNAS:ABC", "unit": "share", "quantity": "2"},
        {"holding_id": "3", "security_id": "xnys:ABC", "unit": "share", "quantity": "3"},
        {"holding_id": "4", "security_id": "XNYS:ABC", "unit": "Share", "quantity": "4"},
    ]}]})
    totals = project_capital(state).securities
    assert [(x.security_id, x.unit, x.known_quantity) for x in totals] == [("XNYS:ABC", "share", Decimal(1)), ("XNAS:ABC", "share", Decimal(2)), ("xnys:ABC", "share", Decimal(3)), ("XNYS:ABC", "Share", Decimal(4))]
