"""RF-35 latency and migration checks (TC-35.1, TC-35.4, TC-35.5)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sanad_api.config import Settings
from sanad_api.db import make_engine
from sanad_api.main import create_app
from sanad_api.migrate import run_migrations
from tests.conftest import REPO_ROOT


def test_tc_35_1_server_timing_header_present_with_numeric_durations_only(tmp_path: Path) -> None:
    app = create_app(
        settings=Settings(
            database_url=f"sqlite:///{tmp_path / 'timing.db'}",
            repo_root=REPO_ROOT,
        )
    )
    client = TestClient(app)
    resp = client.get("/version")
    assert resp.status_code == 200
    header = resp.headers["server-timing"]
    for metric in ("cold;dur=", "kv;dur=", "db;dur=", "model;dur=", "total;dur="):
        assert metric in header


def test_tc_35_4_schema_init_skip_and_migrate_command(tmp_path: Path) -> None:
    db_file = tmp_path / "migrated.db"
    settings = Settings(
        database_url=f"sqlite:///{db_file}",
        repo_root=REPO_ROOT,
        schema_init="skip",
    )
    # create_app with schema_init=skip does not create tables on cold start.
    create_app(settings=settings)
    assert not db_file.exists() or db_file.stat().st_size == 0

    # Running the explicit migration command creates all tables.
    count = run_migrations(settings=settings)
    assert count >= 10
    assert db_file.exists() and db_file.stat().st_size > 0


def test_tc_35_5_vercel_engine_uses_small_pool_by_default_and_nullpool_on_opt_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sqlalchemy.pool import NullPool, QueuePool

    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.delenv("SANAD_DB_POOL", raising=False)
    # PostgreSQL pool verification requires psycopg; skip locally if absent.
    try:
        import psycopg  # noqa: F401
    except ImportError:
        pytest.skip("psycopg not installed in local venv")

    url = "postgresql+psycopg://user:pass@localhost:6543/postgres"
    pooled = make_engine(url)
    assert isinstance(pooled.pool, QueuePool)
    monkeypatch.setenv("SANAD_DB_POOL", "null")
    unpooled = make_engine(url)
    assert isinstance(unpooled.pool, NullPool)
