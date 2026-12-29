"""Regression tests for the migration environment's log formatter (B-13).

The Alembic environment must not pull the application logging formatter in
unconditionally: importing it couples the migration scripts to the
application's logging configuration.  The gateway opts in around its own
upgrade call via ``DEER_FLOW_UNIFIED_LOG_FORMATTER=1``.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from deerflow.config.logging_config import TimestampedFormatter
from deerflow.persistence.engine import _run_pending_alembic_revisions

MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "packages" / "harness" / "deerflow" / "persistence" / "migrations"
FLAG = "DEER_FLOW_UNIFIED_LOG_FORMATTER"


def _alembic_config(url: str) -> Config:
    cfg = Config(str(MIGRATIONS_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


def _root_formatters() -> list[logging.Formatter]:
    return [handler.formatter for handler in logging.getLogger().handlers]


def _run_upgrade(url: str) -> None:
    command.upgrade(_alembic_config(url), "head")


def _seed_users_table(url: str) -> None:
    """The ``users`` table is created by ``create_all``, not by a migration.

    A migration-only database therefore misses it, and the soft-delete
    revision fails on it.  Seed the table the same way the application does
    before running the revisions.
    """
    import asyncio

    async def _seed() -> None:
        engine = create_async_engine(url)
        try:
            async with engine.begin() as conn:
                await conn.execute(text("CREATE TABLE IF NOT EXISTS users (user_id VARCHAR(64) PRIMARY KEY, created_at DATETIME)"))
        finally:
            await engine.dispose()

    asyncio.run(_seed())


def test_migration_env_leaves_the_formatter_alone_without_the_opt_in(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv(FLAG, raising=False)
    url = f"sqlite+aiosqlite:///{tmp_path / 'no-opt-in.db'}"
    _seed_users_table(url)

    _run_upgrade(url)

    assert not any(isinstance(formatter, TimestampedFormatter) for formatter in _root_formatters())


def test_migration_env_applies_the_unified_formatter_with_the_opt_in(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv(FLAG, "1")
    url = f"sqlite+aiosqlite:///{tmp_path / 'opt-in.db'}"
    _seed_users_table(url)

    _run_upgrade(url)

    assert any(isinstance(formatter, TimestampedFormatter) for formatter in _root_formatters())


def test_auto_migration_opts_in_and_restores_the_previous_flag(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv(FLAG, raising=False)
    url = f"sqlite+aiosqlite:///{tmp_path / 'auto.db'}"

    engine = create_async_engine(url)
    seen: list[str | None] = []

    def _fake_upgrade(cfg, revision):  # noqa: ANN001 - mirrors alembic's signature
        seen.append(os.environ.get(FLAG))

    monkeypatch.setattr(command, "upgrade", _fake_upgrade)

    import asyncio

    asyncio.run(_run_pending_alembic_revisions(engine, "sqlite"))

    assert seen == ["1"], "the migration run must opt into the unified formatter"
    assert os.environ.get(FLAG) is None, "the previous environment state must be restored"


def test_auto_migration_restores_a_previously_set_flag(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv(FLAG, "0")
    url = f"sqlite+aiosqlite:///{tmp_path / 'auto-preset.db'}"

    engine = create_async_engine(url)
    seen: list[str | None] = []

    def _fake_upgrade(cfg, revision):  # noqa: ANN001 - mirrors alembic's signature
        seen.append(os.environ.get(FLAG))

    monkeypatch.setattr(command, "upgrade", _fake_upgrade)

    import asyncio

    asyncio.run(_run_pending_alembic_revisions(engine, "sqlite"))

    assert seen == ["1"]
    assert os.environ.get(FLAG) == "0"
