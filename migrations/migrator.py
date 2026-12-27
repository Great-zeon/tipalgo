"""
SportyMill Versioned & Reversible Schema Migration Runner.
Tracks applied migrations in `schema_migrations` and executes upgrade/downgrade
steps cleanly on both SQLite and PostgreSQL.
"""
import hashlib
import importlib
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

MIGRATIONS = [
    ("001", "initial_schema", "migrations.001_initial_schema"),
    ("002", "live_prediction_idempotency", "migrations.002_live_prediction_idempotency"),
    ("003", "prediction_provenance_and_versioning", "migrations.003_prediction_provenance_and_versioning"),
    ("004", "legacy_table_shape_reconciliation", "migrations.004_legacy_table_shape_reconciliation"),
    ("005", "prepared_calendar_pages", "migrations.005_prepared_calendar_pages"),
]


def _module_checksum(module_path: Path) -> str:
    data = module_path.read_bytes()
    return hashlib.sha256(data).hexdigest()[:16]


def _ensure_sqlite_tracking(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version VARCHAR(32) PRIMARY KEY,
            name VARCHAR(128) NOT NULL,
            checksum VARCHAR(64) NOT NULL,
            applied_at VARCHAR(64) NOT NULL
        );
        """
    )
    conn.commit()


def get_applied_sqlite_versions(db_path: Path) -> List[str]:
    conn = sqlite3.connect(db_path)
    try:
        _ensure_sqlite_tracking(conn)
        rows = conn.execute("SELECT version FROM schema_migrations ORDER BY version ASC").fetchall()
        return [r[0] for r in rows]
    finally:
        conn.close()


def upgrade_sqlite_all(db_path: Path, target_version: Optional[str] = None) -> List[str]:
    """Apply pending migrations up to target_version (or latest) on SQLite."""
    applied = set(get_applied_sqlite_versions(db_path))
    newly_applied: List[str] = []
    migrations_dir = Path(__file__).resolve().parent

    for ver, name, mod_name in MIGRATIONS:
        if target_version is not None and ver > target_version:
            break
        if ver in applied:
            continue
        mod = importlib.import_module(mod_name)
        try:
            mod.upgrade_sqlite(db_path)
        except sqlite3.IntegrityError as exc:
            if ver == "002":
                import logging
                logging.getLogger("migrator").warning(
                    "Migration 002 partial unique index skipped on legacy populated DB (%s)", exc
                )
            else:
                raise
        mod_file = migrations_dir / f"{ver}_{name}.py"
        checksum = _module_checksum(mod_file) if mod_file.exists() else ver
        conn = sqlite3.connect(db_path)
        try:
            _ensure_sqlite_tracking(conn)
            conn.execute(
                "INSERT INTO schema_migrations(version, name, checksum, applied_at) VALUES (?, ?, ?, ?)",
                (ver, name, checksum, datetime.now(timezone.utc).isoformat()),
            )
            conn.commit()
        finally:
            conn.close()
        newly_applied.append(ver)
    return newly_applied


def downgrade_sqlite_to(db_path: Path, target_version: Optional[str] = None) -> List[str]:
    """Revert applied migrations down to (but not including) target_version on SQLite."""
    applied = set(get_applied_sqlite_versions(db_path))
    reverted: List[str] = []

    for ver, name, mod_name in reversed(MIGRATIONS):
        if target_version is not None and ver <= target_version:
            break
        if ver not in applied:
            continue
        mod = importlib.import_module(mod_name)
        mod.downgrade_sqlite(db_path)
        conn = sqlite3.connect(db_path)
        try:
            conn.execute("DELETE FROM schema_migrations WHERE version = ?", (ver,))
            conn.commit()
        finally:
            conn.close()
        reverted.append(ver)
    return reverted


async def _ensure_postgres_tracking(async_conn: Any) -> None:
    from sqlalchemy import text
    await async_conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version VARCHAR(32) PRIMARY KEY,
                name VARCHAR(128) NOT NULL,
                checksum VARCHAR(64) NOT NULL,
                applied_at VARCHAR(64) NOT NULL
            );
            """
        )
    )


async def upgrade_postgres_all(async_engine: Any, target_version: Optional[str] = None) -> List[str]:
    """Apply pending migrations up to target_version (or latest) on PostgreSQL."""
    from sqlalchemy import text
    migrations_dir = Path(__file__).resolve().parent
    newly_applied: List[str] = []

    async with async_engine.begin() as conn:
        await _ensure_postgres_tracking(conn)
        rows = (await conn.execute(text("SELECT version FROM schema_migrations ORDER BY version ASC"))).fetchall()
        applied = {r[0] for r in rows}

        for ver, name, mod_name in MIGRATIONS:
            if target_version is not None and ver > target_version:
                break
            if ver in applied:
                continue
            mod = importlib.import_module(mod_name)
            if hasattr(mod, "upgrade_postgres"):
                await mod.upgrade_postgres(conn)
            elif hasattr(mod, "POSTGRES_UPGRADE_SQL"):
                await conn.execute(text(mod.POSTGRES_UPGRADE_SQL))
            mod_file = migrations_dir / f"{ver}_{name}.py"
            checksum = _module_checksum(mod_file) if mod_file.exists() else ver
            await conn.execute(
                text(
                    "INSERT INTO schema_migrations(version, name, checksum, applied_at) "
                    "VALUES (:ver, :name, :checksum, :applied_at)"
                ),
                {
                    "ver": ver,
                    "name": name,
                    "checksum": checksum,
                    "applied_at": datetime.now(timezone.utc).isoformat(),
                },
            )
            newly_applied.append(ver)
    return newly_applied


async def downgrade_postgres_to(async_engine: Any, target_version: Optional[str] = None) -> List[str]:
    """Revert applied migrations down to (but not including) target_version on PostgreSQL."""
    from sqlalchemy import text
    reverted: List[str] = []

    async with async_engine.begin() as conn:
        await _ensure_postgres_tracking(conn)
        rows = (await conn.execute(text("SELECT version FROM schema_migrations ORDER BY version ASC"))).fetchall()
        applied = {r[0] for r in rows}

        for ver, name, mod_name in reversed(MIGRATIONS):
            if target_version is not None and ver <= target_version:
                break
            if ver not in applied:
                continue
            mod = importlib.import_module(mod_name)
            if hasattr(mod, "downgrade_postgres"):
                await mod.downgrade_postgres(conn)
            elif hasattr(mod, "POSTGRES_DOWNGRADE_SQL"):
                await conn.execute(text(mod.POSTGRES_DOWNGRADE_SQL))
            await conn.execute(text("DELETE FROM schema_migrations WHERE version = :ver"), {"ver": ver})
            reverted.append(ver)
    return reverted
