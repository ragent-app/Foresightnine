from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import threading

import pytest

from app.research_capital_store import (
    CapitalRequestConflict, CapitalVersionConflict, ResearchCapitalStore, snapshot_hash,
)
from app.storage import InMemoryDocumentRepository, PostgresDocumentRepository, postgres_unit_of_work


@pytest.fixture
def store():
    return ResearchCapitalStore(InMemoryDocumentRepository())


def test_versions_replay_isolation_and_delete(store):
    assert store.read("alice") is None
    initial = {"status": "draft", "details": {"target": None, "items": [1]}}
    first = store.write("alice", initial, expected_version=0, request_id="a")
    initial["details"]["items"].append(2)
    assert first["version"] == 1 and first["request_id"] == "a"
    assert datetime.fromisoformat(first["recorded_at"]).utcoffset().total_seconds() == 0
    second = store.write("alice", {"status": "confirmed"}, expected_version=1, request_id="b")
    assert store.read("alice") == second
    assert store.read("alice", 1) == first
    assert store.read("alice", 3) is None and store.read("bob") is None
    assert store.write("alice", {"details": {"items": [1], "target": None}, "status": "draft"}, expected_version=0, request_id="a") == first
    with pytest.raises(CapitalRequestConflict):
        store.write("alice", {"status": "changed"}, expected_version=0, request_id="a")
    with pytest.raises(CapitalVersionConflict):
        store.write("alice", {}, expected_version=0, request_id="c")
    store.write("bob", {}, expected_version=0, request_id="a")
    assert store.delete_account("alice") is True
    assert store.delete_account("alice") is False
    assert store.read("alice", 1) is None and store.read("bob") is not None


def test_write_returns_detached_values_and_failed_write_does_not_mutate(store, monkeypatch):
    first = store.write("a", {"list": [1]}, expected_version=0, request_id="x")
    first["snapshot"]["list"].append(2)
    assert store.read("a")["snapshot"] == {"list": [1]}
    def fail(*args, **kwargs):
        raise RuntimeError("failed")
    monkeypatch.setattr(store.repository, "put", fail)
    with pytest.raises(RuntimeError):
        store.write("a", {}, expected_version=1, request_id="y")
    assert store.read("a")["version"] == 1


def test_concurrent_writers_only_one_succeeds(store):
    barrier = threading.Barrier(2)
    def write(n):
        barrier.wait()
        try:
            return store.write("a", {"n": n}, expected_version=0, request_id=str(n))
        except CapitalVersionConflict:
            return None
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(write, [1, 2]))
    assert sum(result is not None for result in results) == 1
    assert store.read("a")["version"] == 1


def test_snapshot_hash_canonical_and_invalid_values(store):
    assert snapshot_hash({"a": 1, "b": None}) == snapshot_hash({"b": None, "a": 1})
    with pytest.raises(ValueError):
        store.write("a", {"n": float("nan")}, expected_version=0, request_id="x")
    with pytest.raises(ValueError):
        store.write("a", {}, expected_version=True, request_id="x")
    assert store.read("a") is None


def test_postgres_delete_uses_ambient_cursor():
    class Cursor:
        def execute(self, statement, params):
            self.statement, self.params = statement, params
        def fetchone(self):
            return ("a",)
    cursor = Cursor()
    def must_not_connect(dsn):
        raise AssertionError("opened a separate connection")
    repo = PostgresDocumentRepository("test-dsn", "research_capital", connection_factory=must_not_connect)
    with postgres_unit_of_work("test-dsn", object(), cursor):
        assert repo.delete("a")
    assert cursor.params == ("research_capital", "a")


def test_isolated_postgres_history_concurrency_and_rollback():
    """Opt-in: the DSN must point to a disposable test server, never production."""
    import os
    from uuid import uuid4
    dsn = os.environ.get("FORESIGHTNINE_CAPITAL_DISPOSABLE_POSTGRES_DSN")
    if not dsn:
        pytest.skip("disposable capital PostgreSQL not configured")
    psycopg = pytest.importorskip("psycopg")
    from psycopg import sql
    from psycopg.conninfo import make_conninfo
    schema = "capital_test_" + uuid4().hex
    with psycopg.connect(dsn, autocommit=True) as setup:
        setup.execute(sql.SQL("CREATE SCHEMA {} ").format(sql.Identifier(schema)))
        try:
            setup.execute(sql.SQL("""CREATE TABLE {}.research_state_documents (
                collection text NOT NULL, document_key text NOT NULL,
                document jsonb NOT NULL, expires_at timestamptz,
                created_at timestamptz NOT NULL, updated_at timestamptz NOT NULL,
                version bigint NOT NULL, PRIMARY KEY (collection, document_key))""").format(sql.Identifier(schema)))
            scoped_dsn = make_conninfo(dsn, options=f"-csearch_path={schema}")
            first = ResearchCapitalStore(PostgresDocumentRepository(scoped_dsn, "research_capital"))
            second = ResearchCapitalStore(PostgresDocumentRepository(scoped_dsn, "research_capital"))
            snapshot = {"null": None, "items": [None, 1]}
            first.write("a", snapshot, expected_version=0, request_id="one")
            assert second.read("a")["snapshot"] == snapshot
            with psycopg.connect(scoped_dsn) as connection:
                with connection.cursor() as cursor:
                    with postgres_unit_of_work(scoped_dsn, connection, cursor):
                        assert first.delete_account("a")
                        assert first.read("a") is None
                connection.rollback()
            assert second.read("a")["snapshot"] == snapshot
            accounts = PostgresDocumentRepository(scoped_dsn, "accounts")
            accounts.put("a", {"active": True})
            def abort_nested_deletion():
                assert first.delete_account("a")
                assert accounts.delete("a")
                raise RuntimeError("rollback both repositories")
            with pytest.raises(RuntimeError, match="rollback both"):
                accounts.with_advisory_lock("account-lifecycle:a", abort_nested_deletion)
            assert accounts.get("a") == {"active": True}
            assert second.read("a")["snapshot"] == snapshot
            barrier = threading.Barrier(2)
            def update(pair):
                instance, number = pair
                barrier.wait()
                try:
                    return instance.write("a", {"number": number}, expected_version=1, request_id=str(number))
                except CapitalVersionConflict:
                    return None
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(update, [(first, 1), (second, 2)]))
            assert sum(item is not None for item in results) == 1
            assert second.read("a", 1)["snapshot"] == snapshot
            assert second.read("a")["version"] == 2
        finally:
            setup.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
