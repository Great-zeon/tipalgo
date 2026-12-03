"""
SportyMill Database Migration 003: Prediction Provenance & Append-Only Versioning
Adds immutable evaluation provenance and sequence uniqueness to prediction_logs,
and creates append-only prediction_evaluation_events for auditability.

Design invariants:
- Existing prediction_logs rows are NEVER updated or rewritten.
- No superseded_by column on prediction_logs; supersession is represented via
  parent_prediction_id and append-only prediction_evaluation_events.
- Unique partial index uq_prediction_logs_eval_seq guarantees evaluation_seq
  uniqueness under concurrent requests for (provider_fixture_id, endpoint,
  model_version, evaluation_seq).

Compatible with SQLite (3.35+) and PostgreSQL (12+).
"""
import logging
import sqlite3
from pathlib import Path
from typing import List, Set

logger = logging.getLogger("migration_003")

INDEX_EVAL_SEQ = "uq_prediction_logs_eval_seq"
INDEX_PARENT_PRED = "ix_prediction_logs_parent_prediction_id"
EVENTS_TABLE = "prediction_evaluation_events"

ADDED_COLUMNS = [
    ("parent_prediction_id", "VARCHAR(64)", "VARCHAR(64)"),
    ("evaluation_seq", "INTEGER NOT NULL DEFAULT 1", "INTEGER NOT NULL DEFAULT 1"),
    ("readiness_state", "VARCHAR(32)", "VARCHAR(32)"),
    ("readiness_reason", "VARCHAR(128)", "VARCHAR(128)"),
    ("input_provenance_json", "TEXT", "TEXT"),
]

SQLITE_EVENTS_DDL = f"""
CREATE TABLE IF NOT EXISTS {EVENTS_TABLE} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id VARCHAR(64) NOT NULL UNIQUE,
    prediction_id VARCHAR(64) NOT NULL,
    parent_prediction_id VARCHAR(64),
    provider_fixture_id VARCHAR(64),
    endpoint VARCHAR(64) NOT NULL,
    model_version VARCHAR(32) NOT NULL DEFAULT 'v2.1',
    evaluation_seq INTEGER NOT NULL DEFAULT 1,
    event_type VARCHAR(48) NOT NULL,
    readiness_state VARCHAR(32) NOT NULL,
    readiness_reason VARCHAR(128),
    provenance_json TEXT,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);
"""

POSTGRES_EVENTS_DDL = f"""
CREATE TABLE IF NOT EXISTS {EVENTS_TABLE} (
    id SERIAL PRIMARY KEY,
    event_id VARCHAR(64) NOT NULL UNIQUE,
    prediction_id VARCHAR(64) NOT NULL,
    parent_prediction_id VARCHAR(64),
    provider_fixture_id VARCHAR(64),
    endpoint VARCHAR(64) NOT NULL,
    model_version VARCHAR(32) NOT NULL DEFAULT 'v2.1',
    evaluation_seq INTEGER NOT NULL DEFAULT 1,
    event_type VARCHAR(48) NOT NULL,
    readiness_state VARCHAR(32) NOT NULL,
    readiness_reason VARCHAR(128),
    provenance_json TEXT,
    created_at TIMESTAMP DEFAULT NOW()
);
"""

EVENTS_INDEXES: List[str] = [
    f"CREATE INDEX IF NOT EXISTS ix_{EVENTS_TABLE}_prediction_id ON {EVENTS_TABLE}(prediction_id);",
    f"CREATE INDEX IF NOT EXISTS ix_{EVENTS_TABLE}_parent_prediction_id ON {EVENTS_TABLE}(parent_prediction_id);",
    f"CREATE INDEX IF NOT EXISTS ix_{EVENTS_TABLE}_provider_fixture_id ON {EVENTS_TABLE}(provider_fixture_id);",
    f"CREATE INDEX IF NOT EXISTS ix_{EVENTS_TABLE}_endpoint ON {EVENTS_TABLE}(endpoint);",
]

UNIQUE_EVAL_SEQ_DDL = f"""
CREATE UNIQUE INDEX IF NOT EXISTS {INDEX_EVAL_SEQ}
ON prediction_logs(provider_fixture_id, endpoint, model_version, evaluation_seq)
WHERE provider_fixture_id IS NOT NULL AND readiness_state = 'READY';
"""

PARENT_PRED_INDEX_DDL = f"""
CREATE INDEX IF NOT EXISTS {INDEX_PARENT_PRED}
ON prediction_logs(parent_prediction_id);
"""


def _sqlite_existing_columns(cur: sqlite3.Cursor, table: str) -> Set[str]:
    cur.execute(f"PRAGMA table_info({table})")
    return {row[1] for row in cur.fetchall()}


def upgrade_sqlite(db_path: Path) -> bool:
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.cursor()
        existing = _sqlite_existing_columns(cur, "prediction_logs")
        for col_name, sqlite_type, _ in ADDED_COLUMNS:
            if col_name not in existing:
                cur.execute(f"ALTER TABLE prediction_logs ADD COLUMN {col_name} {sqlite_type};")
        cur.execute(PARENT_PRED_INDEX_DDL)
        cur.execute(UNIQUE_EVAL_SEQ_DDL)
        cur.execute(SQLITE_EVENTS_DDL)
        for idx_sql in EVENTS_INDEXES:
            cur.execute(idx_sql)
        conn.commit()
        return True
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def downgrade_sqlite(db_path: Path) -> bool:
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.cursor()
        cur.execute(f"DROP INDEX IF EXISTS {INDEX_EVAL_SEQ};")
        cur.execute(f"DROP INDEX IF EXISTS {INDEX_PARENT_PRED};")
        cur.execute(f"DROP TABLE IF EXISTS {EVENTS_TABLE};")
        existing = _sqlite_existing_columns(cur, "prediction_logs")
        for col_name, _, _ in reversed(ADDED_COLUMNS):
            if col_name in existing:
                cur.execute(f"ALTER TABLE prediction_logs DROP COLUMN {col_name};")
        conn.commit()
        return True
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


async def upgrade_postgres(async_conn) -> bool:
    from sqlalchemy import text
    for col_name, _, pg_type in ADDED_COLUMNS:
        await async_conn.execute(
            text(f"ALTER TABLE prediction_logs ADD COLUMN IF NOT EXISTS {col_name} {pg_type};")
        )
    await async_conn.execute(text(PARENT_PRED_INDEX_DDL))
    await async_conn.execute(text(UNIQUE_EVAL_SEQ_DDL))
    await async_conn.execute(text(POSTGRES_EVENTS_DDL))
    for idx_sql in EVENTS_INDEXES:
        await async_conn.execute(text(idx_sql))
    return True


async def downgrade_postgres(async_conn) -> bool:
    from sqlalchemy import text
    await async_conn.execute(text(f"DROP INDEX IF EXISTS {INDEX_EVAL_SEQ};"))
    await async_conn.execute(text(f"DROP INDEX IF EXISTS {INDEX_PARENT_PRED};"))
    await async_conn.execute(text(f"DROP TABLE IF EXISTS {EVENTS_TABLE};"))
    for col_name, _, _ in reversed(ADDED_COLUMNS):
        await async_conn.execute(
            text(f"ALTER TABLE prediction_logs DROP COLUMN IF EXISTS {col_name};")
        )
    return True
