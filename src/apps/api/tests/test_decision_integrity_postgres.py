"""Run decision boundary tests against a fresh disposable PostgreSQL database."""
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

import pytest


def test_postgres_decisions_isolated():
    dsn = os.getenv('FORESIGHTNINE_DISPOSABLE_POSTGRES_DSN')
    if not dsn:
        pytest.skip('disposable PostgreSQL not configured')
    import psycopg
    from psycopg import sql
    from psycopg.conninfo import make_conninfo
    database = 'f9_decisions_' + uuid4().hex
    with psycopg.connect(dsn, autocommit=True) as admin:
        admin.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(database)))
    target = make_conninfo(dsn, dbname=database)
    try:
        migrations = Path(__file__).resolve().parents[3] / 'infra/migrations'
        with psycopg.connect(target) as connection:
            for filename in ('001_research_state.sql', '002_operation_state.sql', '003_radar_due.sql'):
                connection.execute((migrations / filename).read_text())
        env = dict(os.environ, FORESIGHTNINE_STORAGE_MODE='postgres', FORESIGHTNINE_POSTGRES_DSN=target,
                   FORESIGHTNINE_LOCAL_AUTH_MODE='mock', PYTHONDONTWRITEBYTECODE='1')
        paths = ['tests/test_decision_integrity_v1.py::test_concurrent_same_request_replays_one_decision',
                 'tests/test_decision_integrity_v1.py::test_concurrent_independent_decisions',
                 'tests/test_decision_integrity_v1.py::test_independent_decisions_defer_and_replay',
                 'tests/test_decision_integrity_v1.py::test_correction_and_replay_after_decision',
                 'tests/test_decision_integrity_v1.py::test_interrupted_decision_rolls_back']
        selected = os.getenv('FORESIGHTNINE_PG_DECISION_FILTER')
        if selected:
            paths = [path for path in paths if selected in path]
            assert paths, 'unknown PostgreSQL decision test filter'
        result = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider', *paths],
                                env=env, text=True, capture_output=True, timeout=300)
        assert result.returncode == 0, result.stdout + result.stderr
    finally:
        with psycopg.connect(dsn, autocommit=True) as admin:
            admin.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(database)))
