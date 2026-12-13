"""Decision and account boundaries of the personal capital API. No providers."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import Barrier
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

import app.main as api

URL = "/v2/research/capital"


def register(client):
    result = client.post("/v1/auth/local/register", json={
        "email": f"{uuid4().hex}@capital.test", "password": "capital isolated test account",
    })
    assert result.status_code == 201, result.text
    data = result.json()
    return {"Authorization": "Bearer " + data["access_token"]}, data["account"]["account_id"]


@pytest.fixture
def user(monkeypatch):
    monkeypatch.setenv("FORESIGHTNINE_LOCAL_AUTH_MODE", "mock")
    client = TestClient(api.app)
    return client, *register(client)


def ledger():
    return {
        "profile": {"risk_tolerance": "limited"},
        "accounts": [{"account_id": "broker", "name": "Broker",
                      "holdings": [{"holding_id": "lot", "security_id": "XNAS:EXAMPLE", "quantity": "8"}],
                      "cash": [{"currency": "USD", "amount": "600"}]}],
        "goals": [{"goal_id": "home", "name": "House", "purpose": "deposit"},
                  {"goal_id": "long", "name": "Retirement"}],
        "allocations": [
            {"allocation_id": "a", "goal_id": "home", "account_id": "broker", "kind": "cash",
             "currency": "USD", "amount": "400"},
            {"allocation_id": "b", "goal_id": "long", "account_id": "broker", "kind": "holding",
             "holding_id": "lot", "amount": "3"},
        ],
    }


def preview(client, headers, state, version=0, request_id="initial"):
    resp = client.post(URL + "/preview", headers=headers, json=dict(
        expected_version=version, request_id=request_id, state=state))
    assert resp.status_code == 200, resp.text
    data = resp.json()
    submit = {key: data[key] for key in ("expected_version", "request_id", "state", "preview_id")}
    return data, dict(submit, decision="confirm")


def test_preview_bound_to_user_state_and_decision(user):
    client, h, owner = user
    assert client.get(URL).status_code == 401
    initial = client.get(URL, headers=h)
    assert initial.headers["cache-control"] == "no-store"
    assert initial.json()["version"] == 0 and initial.json()["source"] == "empty"
    result, body = preview(client, h, ledger())
    assert result["projection"]["cash_totals"][0]["unallocated"] == "200"
    assert result["projection"]["remainders"][0]["unallocated"] == "5"
    assert not result["requires_reallocation_confirmation"]
    assert api.CAPITAL_STORE.read(owner) is None
    assert "deposit" not in str(api.CAPITAL_PREVIEWS.get(owner))
    other, _ = register(client)
    assert client.post(URL + "/confirm", headers=other, json=body).status_code == 409
    assert client.post(URL + "/confirm", headers=h, json=dict(body, decision="skip")).status_code == 422
    altered = deepcopy(body)
    altered["state"]["accounts"][0]["cash"][0]["amount"] = "900"
    assert client.post(URL + "/confirm", headers=h, json=altered).status_code == 409
    assert client.post(URL + "/confirm", headers=h, json=dict(body, request_id="wrong")).status_code == 409
    assert client.get(URL, headers=h).json() == initial.json()
    published = client.post(URL + "/confirm", headers=h, json=body)
    assert published.status_code == 200, published.text
    assert published.json()["source"] == "user_confirmed"
    assert client.get(URL, headers=other).json() == initial.json()
    assert client.get(URL + "?version=1", headers=other).status_code == 404
    assert api.CAPITAL_PREVIEWS.get(owner) is None
    assert not list(api.PORTFOLIO_SNAPSHOTS.items())
    assert not list(api.WATCH_SUBSCRIPTIONS.items())


def test_reassignment_is_explicit_and_replay_returns_original_version(user):
    client, h, owner = user
    _, first = preview(client, h, ledger())
    old = client.post(URL + "/confirm", headers=h, json=first).json()
    new = ledger()
    new["allocations"][0].update(goal_id="long", allocation_id="new")
    result, body = preview(client, h, new, 1, "move")
    assert result["changed_sections"] == ["allocations"]
    assert result["requires_reallocation_confirmation"]
    assert [a["goal_id"] for a in result["affected_allocations"]] == ["home"]
    assert client.post(URL + "/confirm", headers=h, json=body).status_code == 409
    assert client.post(URL + "/confirm", headers=h, json=dict(body, confirm_reallocation="yes")).status_code == 422
    approved = client.post(URL + "/confirm", headers=h, json=dict(body, confirm_reallocation=True))
    assert approved.status_code == 200 and approved.json()["version"] == 2
    assert approved.json()["reallocation_confirmed"] is True
    assert client.post(URL + "/confirm", headers=h, json=first).json() == old
    assert client.get(URL + "?version=1", headers=h).json() == old
    assert client.get(URL, headers=h).json() == approved.json()
    assert client.post(URL + "/confirm", headers=h, json=dict(first, state=new)).status_code == 409
    assert client.post(URL + "/preview", headers=h, json=dict(
        expected_version=2, request_id="omit", state={"profile": None})).status_code == 422
    changed_security = deepcopy(new)
    changed_security["accounts"][0]["holdings"][0]["security_id"] = "XNYS:ANOTHER"
    assert preview(client, h, changed_security, 2, "replace")[0]["requires_reallocation_confirmation"]
    assert api.CAPITAL_STORE.read(owner)["version"] == 2


def test_invalid_currency_overdraft_and_owner_injection(user):
    client, h, owner = user
    state = ledger()
    base = dict(expected_version=0, request_id="x", state=state)
    assert client.post(URL + "/preview", headers=h, json=dict(base, owner_id="other")).status_code == 422
    state["allocations"][0]["currency"] = "CNY"
    assert client.post(URL + "/preview", headers=h, json=base).status_code == 422
    state["allocations"][0].update(currency="USD", amount="600.00000001")
    assert client.post(URL + "/preview", headers=h, json=base).status_code == 422
    assert api.CAPITAL_STORE.read(owner) is None and api.CAPITAL_PREVIEWS.get(owner) is None


def test_expired_preview(user):
    client, h, owner = user
    _, body = preview(client, h, {"profile": {"cash_needs": "fixed"}})
    saved = api.CAPITAL_PREVIEWS.get(owner)
    saved["entries"][0]["until"] = 1
    api.CAPITAL_PREVIEWS.put(owner, saved)
    assert client.post(URL + "/confirm", headers=h, json=body).status_code == 409
    assert api.CAPITAL_STORE.read(owner) is None


def test_competing_capital_updates(user):
    client, h, owner = user
    proposals = [preview(client, h, {"profile": {"cash_needs": key}}, 0, key)[1] for key in ("one", "two")]
    barrier = Barrier(2)

    def submit(body):
        barrier.wait(timeout=15)
        return client.post(URL + "/confirm", headers=h, json=body)

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(submit, proposals))
    assert sorted(r.status_code for r in results) == [200, 409]
    assert api.CAPITAL_STORE.read(owner)["version"] == 1
    winner = next(r for r in results if r.status_code == 200)
    assert winner.json() == client.get(URL, headers=h).json()


@pytest.mark.parametrize("route", ["/v1/auth/account", "/v1/auth/local/account"])
def test_delete_removes_confirmed_history_and_unpublished_preview(user, route):
    client, h, owner = user
    _, body = preview(client, h, ledger())
    assert client.post(URL + "/confirm", headers=h, json=body).status_code == 200
    new = ledger()
    new["profile"] = None
    _, pending = preview(client, h, new, 1, "two")
    assert client.delete(route, headers=h).status_code == 200
    assert api.CAPITAL_STORE.read(owner) is None and api.CAPITAL_PREVIEWS.get(owner) is None
    assert client.post(URL + "/confirm", headers=h, json=pending).status_code == 401


def test_goal_rename_and_mixed_balance_dates(user):
    client, h, owner = user
    original = ledger()
    original["accounts"][0]["as_of_date"] = "2026-12-10"
    original["accounts"].append({"account_id": "savings", "name": "Savings", "as_of_date": "2026-12-11"})
    data, first = preview(client, h, original)
    assert "account balance dates differ" in data["projection"]["gaps"]
    assert client.post(URL + "/confirm", headers=h, json=first).status_code == 200
    assert client.post(URL + "/confirm", headers=h, json=first).json()["version"] == 1
    original["goals"][1]["name"] = "Education"
    updated, second = preview(client, h, original, 1, "rename")
    assert updated["requires_reallocation_confirmation"]
    assert client.post(URL + "/confirm", headers=h, json=second).status_code == 409
    assert client.post(URL + "/confirm", headers=h, json=dict(second, expected_version=3)).status_code == 409
    assert api.CAPITAL_STORE.read(owner)["version"] == 1


def test_publication_rollback_keeps_preview_and_no_phantom_version(user, monkeypatch):
    client, h, owner = user
    _, body = preview(client, h, ledger())

    def interrupt(_):
        raise RuntimeError("injected interruption after write")

    with monkeypatch.context() as patch:
        patch.setattr(api.CAPITAL_PREVIEWS, "delete", interrupt)
        with pytest.raises(RuntimeError, match="injected interruption"):
            client.post(URL + "/confirm", headers=h, json=body)
    assert api.CAPITAL_STORE.read(owner) is None
    assert api.CAPITAL_PREVIEWS.get(owner) is not None
    retry = client.post(URL + "/confirm", headers=h, json=body)
    assert retry.status_code == 200 and retry.json()["version"] == 1
