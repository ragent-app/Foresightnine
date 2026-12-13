"""Owner-only review and confirmation of a complete personal capital ledger."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from secrets import token_urlsafe
from typing import Annotated, Literal

from fastapi import FastAPI, Header, Query, Response
from pydantic import Field, StrictBool

from .operations import ApiProblem
from .research_capital import (
    CapitalAllocation, CapitalModel, CapitalProjection, CapitalState, Identifier, project_capital,
)
from .research_capital_store import ResearchCapitalStore, snapshot_hash
from .storage import StorageConflictError


class CapitalChange(CapitalModel):
    expected_version: Annotated[int, Field(strict=True, ge=0)]
    request_id: Identifier
    state: CapitalState


class CapitalConfirm(CapitalChange):
    preview_id: Identifier
    decision: Literal["confirm"]
    confirm_reallocation: StrictBool = False


class CapitalPreview(CapitalChange):
    preview_id: str
    expires_at: datetime
    previous_state: CapitalState
    changed_sections: list[str]
    affected_allocations: list[CapitalAllocation]
    requires_reallocation_confirmation: bool
    projection: CapitalProjection


class CapitalView(CapitalModel):
    version: int
    source: Literal["empty", "user_confirmed"]
    recorded_at: datetime | None
    request_id: str | None
    reallocation_confirmed: bool
    state: CapitalState
    projection: CapitalProjection


def _state(record: dict | None) -> CapitalState:
    return CapitalState.model_validate(record["snapshot"]["state"]) if record else CapitalState()


def _view(record: dict | None) -> CapitalView:
    state = _state(record)
    return CapitalView(
        version=record["version"] if record else 0,
        source="user_confirmed" if record else "empty",
        recorded_at=record["recorded_at"] if record else None,
        request_id=record["request_id"] if record else None,
        reallocation_confirmed=record["snapshot"]["confirm_reallocation"] if record else False,
        state=state, projection=project_capital(state),
    )


def _affected(before: CapitalState, after: CapitalState) -> list[CapitalAllocation]:
    """Compare economic bindings even when allocation identifiers are replaced."""
    def bindings(state):
        holdings = {(a.account_id, h.holding_id): (h.security_id, h.unit)
                    for a in state.accounts for h in a.holdings}
        goals = {g.goal_id: (g.name, g.purpose) for g in state.goals}
        return {(a.account_id, a.goal_id, goals[a.goal_id], a.kind, a.currency, a.holding_id,
                 holdings.get((a.account_id, a.holding_id))): a for a in state.allocations}

    new = bindings(after)
    return [a for key, a in bindings(before).items() if key not in new or new[key].amount < a.amount]


def _change_hash(change: CapitalChange) -> str:
    return snapshot_hash(change.model_dump(mode="json", include={"expected_version", "request_id", "state"}))


def register_capital_routes(app: FastAPI, *, authenticate, store: ResearchCapitalStore, previews, errors):
    routes = dict(include_in_schema=False, responses=errors)
    path = "/v2/research/capital"

    def mutate(authorization, operation):
        owner = authenticate(authorization).account_id

        def run():
            # Recheck the session after acquiring the same lock as account deletion.
            if authenticate(authorization).account_id != owner:
                raise ApiProblem(401, "bad_request", "Account changed.")
            return operation(owner)

        try:
            return store.repository.with_advisory_lock("account_lifecycle:" + owner, run)
        except StorageConflictError as error:
            raise ApiProblem(409, "lifecycle_conflict", "Version or request conflict. Reload the ledger.") from error

    @app.get(path, response_model=CapitalView, **routes)
    def get_capital(response: Response, version: int | None = Query(default=None, ge=1),
                    authorization: str | None = Header(default=None)) -> CapitalView:
        response.headers["Cache-Control"] = "no-store"
        owner = authenticate(authorization).account_id
        record = store.read(owner, version)
        if version is not None and record is None:
            raise ApiProblem(404, "not_found", "Capital version not found.")
        return _view(record)

    @app.post(path + "/preview", response_model=CapitalPreview, **routes)
    def preview_capital(change: CapitalChange, response: Response,
                        authorization: str | None = Header(default=None)) -> CapitalPreview:
        response.headers["Cache-Control"] = "no-store"

        def preview(owner):
            record = store.read(owner)
            if change.expected_version != (record["version"] if record else 0):
                raise ApiProblem(409, "lifecycle_conflict", "Capital ledger changed. Reload before preview.")
            previous = _state(record)
            changed = [k for k in CapitalState.model_fields if getattr(previous, k) != getattr(change.state, k)]
            if not changed or set(changed) - change.state.model_fields_set:
                raise ApiProblem(422, "validation_error", "Supply changed sections explicitly, including removals.")
            affected = _affected(previous, change.state)
            now = datetime.now(timezone.utc)
            expires = now + timedelta(minutes=30)
            token = token_urlsafe(32)
            # Persist only short-lived hashes. A preview never publishes unconfirmed financial data.
            entries = [e for e in (previews.get(owner) or {}).get("entries", []) if e["until"] > now.timestamp()]
            entries.append({"token": snapshot_hash(token), "digest": _change_hash(change), "until": expires.timestamp()})
            previews.put(owner, {"owner_id": owner, "entries": entries[-16:]})
            return CapitalPreview(
                expected_version=change.expected_version, request_id=change.request_id,
                state=change.state, previous_state=previous, projection=project_capital(change.state),
                changed_sections=changed, affected_allocations=affected,
                requires_reallocation_confirmation=bool(affected), preview_id=token, expires_at=expires,
            )

        return mutate(authorization, preview)

    @app.post(path + "/confirm", response_model=CapitalView, **routes)
    def confirm_capital(change: CapitalConfirm, response: Response,
                        authorization: str | None = Header(default=None)) -> CapitalView:
        response.headers["Cache-Control"] = "no-store"

        def confirm(owner):
            current = store.read(owner)
            version = current["version"] if current else 0
            token = snapshot_hash(change.preview_id)
            if change.expected_version == version:
                entries = (previews.get(owner) or {}).get("entries", [])
                digest = _change_hash(change)
                now = datetime.now(timezone.utc).timestamp()
                if not any(e["token"] == token and e["digest"] == digest and e["until"] > now for e in entries):
                    raise ApiProblem(409, "lifecycle_conflict", "Preview missing, expired or changed. Preview again.")
                if bool(_affected(_state(current), change.state)) != change.confirm_reallocation:
                    raise ApiProblem(409, "lifecycle_conflict", "Confirm the indicated allocation changes explicitly.")
            else:
                # Only already-published requests may bypass preview expiry. The store
                # verifies the complete payload against the original request receipt.
                old = store.read(owner, change.expected_version + 1)
                if not old or old["request_id"] != change.request_id:
                    raise ApiProblem(409, "lifecycle_conflict", "Capital ledger changed. Reload before confirming.")
            saved = store.write(owner, {
                "state": change.state.model_dump(mode="json"), "preview_hash": token,
                "confirm_reallocation": change.confirm_reallocation,
            }, expected_version=change.expected_version, request_id=change.request_id)
            if change.expected_version == version:
                previews.delete(owner)
            return _view(saved)

        return mutate(authorization, confirm)
