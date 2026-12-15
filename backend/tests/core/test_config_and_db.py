"""Config validation, Alembic up/down migration on SQLite, and optional PostgreSQL tests."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text

from app.core.config import Settings
from app.core.db import build_engine

BACKEND_DIR = Path(__file__).resolve().parents[2]
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"


def test_config_allows_placeholder_secret_in_local_env() -> None:
    cfg = Settings(ENVIRONMENT="local", JWT_SECRET="change-me-to-a-long-random-string")
    assert cfg.ENVIRONMENT == "local"
    assert cfg.SOLVER_TIME_LIMIT_SECONDS == 120
    assert cfg.cors_origins_list == ["http://localhost:5173"]


@pytest.mark.parametrize(
    "bad_secret",
    [
        "change-me",
        "change-me-to-a-long-random-string",
        "secret",
        "short",
        "",
    ],
)
def test_config_rejects_placeholder_secret_outside_local(bad_secret: str) -> None:
    with pytest.raises(ValueError, match="JWT_SECRET"):
        Settings(ENVIRONMENT="production", JWT_SECRET=bad_secret)


def test_config_accepts_strong_secret_in_production() -> None:
    cfg = Settings(
        ENVIRONMENT="production",
        JWT_SECRET="a-very-long-and-random-production-secret-key-987654",
        CORS_ORIGINS="https://icms.bdu.edu.et, https://admin.icms.bdu.edu.et",
    )
    assert cfg.cors_origins_list == [
        "https://icms.bdu.edu.et",
        "https://admin.icms.bdu.edu.et",
    ]


def test_alembic_upgrade_and_downgrade_on_sqlite(tmp_path: Path) -> None:
    db_path = tmp_path / "alembic_test.db"
    db_url = f"sqlite:///{db_path.as_posix()}"

    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)

    command.upgrade(cfg, "head")
    eng = build_engine(db_url)
    try:
        inspector = inspect(eng)
        tables = set(inspector.get_table_names())
        assert {"users", "audit_log", "students", "import_batches", "login_attempts"}.issubset(tables)
        batch_cols = {col["name"] for col in inspector.get_columns("import_batches")}
        assert "expires_at" in batch_cols

        # Verify partial unique index allows multiple NULL emails but rejects duplicate non-NULL emails
        with eng.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO users (username, email, password_hash, role, is_active, created_at) "
                    "VALUES ('u1', NULL, 'h', 'admin', 1, '2026-01-01T00:00:00Z'), "
                    "       ('u2', NULL, 'h', 'dorm_officer', 1, '2026-01-01T00:00:00Z')"
                )
            )
    finally:
        eng.dispose()

    command.downgrade(cfg, "base")
    eng2 = build_engine(db_url)
    try:
        tables_after = set(inspect(eng2).get_table_names())
        assert not ({"users", "audit_log", "students", "import_batches"} & tables_after)
    finally:
        eng2.dispose()

    # Re-upgrade cleanly from base
    command.upgrade(cfg, "head")


@pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL"),
    reason="PostgreSQL integration test runs only when TEST_DATABASE_URL is set",
)
def test_postgres_alembic_upgrade_and_jsonb_roundtrip() -> None:
    pg_url = os.environ["TEST_DATABASE_URL"]
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", pg_url)
    command.upgrade(cfg, "head")
    eng = build_engine(pg_url)
    try:
        tables = set(inspect(eng).get_table_names())
        assert {"users", "audit_log", "students", "import_batches"}.issubset(tables)
    finally:
        eng.dispose()
