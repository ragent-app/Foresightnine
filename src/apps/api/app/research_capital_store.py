"""Account-scoped, immutable history for user-confirmed capital snapshots.

All versions and request receipts live in one document so publication is one
atomic write. Callers must validate the domain and confirm a snapshot before
writing; this module intentionally knows nothing about financial semantics.
"""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
from typing import Any

from .storage import StorageConflictError


class CapitalVersionConflict(StorageConflictError):
    """The caller edited a stale snapshot."""


class CapitalRequestConflict(StorageConflictError):
    """An idempotency key was reused for different input."""


def canonical_json(value: Any) -> str:
    """Stable JSON representation used for snapshot hashes and persistence."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def snapshot_hash(snapshot: Any) -> str:
    return sha256(canonical_json(snapshot).encode("utf-8")).hexdigest()


def _key(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a nonblank string")
    return value


class ResearchCapitalStore:
    def __init__(self, repository: Any) -> None:
        self.repository = repository

    @staticmethod
    def _public(record: dict[str, Any]) -> dict[str, Any]:
        return {"version": record["version"], "snapshot": json.loads(record["snapshot_json"]),
                "recorded_at": record["recorded_at"], "request_id": record["request_id"]}

    def read(self, owner_id: str, version: int | None = None) -> dict[str, Any] | None:
        _key(owner_id, "owner_id")
        if version is not None and (type(version) is not int or version < 1):
            return None
        state = self.repository.get(owner_id)
        if state is None:
            return None
        records = state["history"]
        if version is None:
            return self._public(records[-1]) if records else None
        return self._public(records[version - 1]) if version <= len(records) else None

    def write(self, owner_id: str, snapshot: Any, *, expected_version: int, request_id: str) -> dict[str, Any]:
        _key(owner_id, "owner_id")
        _key(request_id, "request_id")
        if type(expected_version) is not int or expected_version < 0:
            raise ValueError("expected_version must be a non-negative integer")
        # Encode snapshots as JSON strings: the shared repository's legacy null
        # cleanup must not silently alter user-confirmed data on PostgreSQL reads.
        serialized = canonical_json(snapshot)
        fingerprint = sha256(canonical_json({"expected_version": expected_version, "snapshot": json.loads(serialized)}).encode("utf-8")).hexdigest()

        def commit() -> dict[str, Any]:
            state = self.repository.get(owner_id) or {"owner_id": owner_id, "history": [], "requests": {}}
            receipt = state["requests"].get(request_id)
            if receipt is not None:
                if receipt["fingerprint"] != fingerprint:
                    raise CapitalRequestConflict("Request ID was already used for different input.")
                return self._public(state["history"][receipt["version"] - 1])
            history = state["history"]
            if len(history) != expected_version:
                raise CapitalVersionConflict("Capital snapshot version conflict.")
            record = {"version": len(history) + 1, "snapshot_json": serialized,
                      "recorded_at": datetime.now(timezone.utc).isoformat(), "request_id": request_id}
            # Never mutate repository-owned values before the write succeeds.
            new_state = {"owner_id": owner_id, "history": [*history, record],
                         "requests": {**state["requests"], request_id: {"fingerprint": fingerprint, "version": record["version"]}}}
            self.repository.put(owner_id, new_state)
            return self._public(record)

        return self.repository.with_advisory_lock("research_capital:" + owner_id, commit)

    def delete_account(self, owner_id: str) -> bool:
        _key(owner_id, "owner_id")
        return self.repository.with_advisory_lock(
            "research_capital:" + owner_id, lambda: self.repository.delete(owner_id)
        )
