"""Repair legacy SQLite/PostgreSQL table shapes whose migration versions lie.

Older SportyMill databases can have schema_migrations rows for 001-003 while
still retaining pre-v21 columns. This migration is additive and idempotent: it
preserves existing data, copies legacy equivalent fields, and creates indexes
required by the current ORM models.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Set


MIGRATION_VERSION = "004"


def _columns(conn: sqlite3.Connection, table: str) -> Set[str]:
    return {row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')}


def upgrade_sqlite(db_path: Path) -> bool:
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.cursor()

        if "authorized_devices" in {
            row[0] for row in cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }:
            cols = _columns(conn, "authorized_devices")
            if "username" not in cols:
                cur.execute("ALTER TABLE authorized_devices ADD COLUMN username VARCHAR(64)")
            if "user_agent" not in cols:
                cur.execute("ALTER TABLE authorized_devices ADD COLUMN user_agent VARCHAR(512) NOT NULL DEFAULT ''")
            if "last_login" not in cols:
                cur.execute("ALTER TABLE authorized_devices ADD COLUMN last_login DATETIME")
                source = "last_used" if "last_used" in cols else ("created_at" if "created_at" in cols else None)
                if source:
                    cur.execute(f'UPDATE authorized_devices SET last_login = "{source}" WHERE last_login IS NULL')
            if "device_id" not in cols:
                cur.execute("ALTER TABLE authorized_devices ADD COLUMN device_id VARCHAR(64) NOT NULL DEFAULT ''")
                source = "device_fingerprint" if "device_fingerprint" in cols else None
                if source:
                    cur.execute(
                        f"UPDATE authorized_devices SET device_id = COALESCE(NULLIF(\"{source}\", '') || ':' || id, 'legacy-device-' || id)"
                    )
                else:
                    cur.execute("UPDATE authorized_devices SET device_id = 'legacy-device-' || id")
            table_info = {row[1]: row for row in cur.execute('PRAGMA table_info("authorized_devices")')}
            # The v001 schema required `device_fingerprint`; current login
            # writes `device_id` instead. Adding columns alone leaves SQLite's
            # old NOT NULL constraint active and every new device insert fails.
            if "device_fingerprint" in table_info and table_info["device_fingerprint"][3] == 1:
                cur.execute("""
                    CREATE TABLE authorized_devices__v004 (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id INTEGER REFERENCES users(id),
                        username VARCHAR(64),
                        device_id VARCHAR(64) NOT NULL UNIQUE,
                        device_name VARCHAR(128) NOT NULL DEFAULT 'Authorized Device',
                        user_agent VARCHAR(512) NOT NULL DEFAULT '',
                        ip_address VARCHAR(64),
                        is_active BOOLEAN NOT NULL DEFAULT 1,
                        last_login DATETIME DEFAULT CURRENT_TIMESTAMP,
                        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                        device_fingerprint VARCHAR,
                        last_used DATETIME
                    )
                """)
                cur.execute("""
                    INSERT INTO authorized_devices__v004
                    (id, user_id, username, device_id, device_name, user_agent,
                     ip_address, is_active, last_login, created_at, device_fingerprint, last_used)
                    SELECT id, user_id, username, device_id,
                           COALESCE(NULLIF(device_name, ''), 'Authorized Device'),
                           COALESCE(user_agent, ''), ip_address, COALESCE(is_active, 1),
                           last_login, created_at, device_fingerprint, last_used
                    FROM authorized_devices
                """)
                cur.execute("DROP TABLE authorized_devices")
                cur.execute("ALTER TABLE authorized_devices__v004 RENAME TO authorized_devices")
                cur.execute("CREATE INDEX ix_authorized_devices_user_id ON authorized_devices(user_id)")
                cur.execute("CREATE INDEX ix_authorized_devices_username ON authorized_devices(username)")
            cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS ix_authorized_devices_device_id ON authorized_devices(device_id)")

        if "bet_slips" in {
            row[0] for row in cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }:
            cols = _columns(conn, "bet_slips")
            if "items" not in cols:
                cur.execute("ALTER TABLE bet_slips ADD COLUMN items TEXT NOT NULL DEFAULT '[]'")
                source = "selections_json" if "selections_json" in cols else None
                if source:
                    cur.execute(f"UPDATE bet_slips SET items = COALESCE(NULLIF(\"{source}\", ''), '[]')")
            if "slip_code" not in cols:
                cur.execute("ALTER TABLE bet_slips ADD COLUMN slip_code VARCHAR NOT NULL DEFAULT ''")
                source = "slip_id" if "slip_id" in cols else None
                if source:
                    cur.execute(
                        f"UPDATE bet_slips SET slip_code = COALESCE(NULLIF(\"{source}\", ''), 'legacy-slip-' || id)"
                    )
                else:
                    cur.execute("UPDATE bet_slips SET slip_code = 'legacy-slip-' || id")
            cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS ix_bet_slips_slip_code ON bet_slips(slip_code)")
            table_info = {row[1]: row for row in cur.execute('PRAGMA table_info("bet_slips")')}
            legacy_required = (
                ("slip_id" in table_info and table_info["slip_id"][3] == 1)
                or ("selections_json" in table_info and table_info["selections_json"][3] == 1)
            )
            if legacy_required:
                cur.execute("""
                    CREATE TABLE bet_slips__v004 (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id INTEGER NOT NULL REFERENCES users(id),
                        slip_code VARCHAR NOT NULL UNIQUE,
                        total_odds FLOAT NOT NULL,
                        stake FLOAT NOT NULL DEFAULT 1000.0,
                        potential_payout FLOAT NOT NULL,
                        items TEXT NOT NULL DEFAULT '[]',
                        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                        status VARCHAR NOT NULL DEFAULT 'active',
                        slip_id VARCHAR UNIQUE,
                        selections_json TEXT,
                        settled_at DATETIME
                    )
                """)
                cur.execute("""
                    INSERT INTO bet_slips__v004
                    (id, user_id, slip_code, total_odds, stake, potential_payout,
                     items, created_at, status, slip_id, selections_json, settled_at)
                    SELECT id, user_id, slip_code, total_odds, stake, potential_payout,
                           items, created_at, status, slip_id, selections_json, settled_at
                    FROM bet_slips
                """)
                cur.execute("DROP TABLE bet_slips")
                cur.execute("ALTER TABLE bet_slips__v004 RENAME TO bet_slips")
                cur.execute("CREATE INDEX ix_bet_slips_user_id ON bet_slips(user_id)")
                cur.execute("CREATE UNIQUE INDEX ix_bet_slips_slip_code ON bet_slips(slip_code)")
                cur.execute("CREATE UNIQUE INDEX ix_bet_slips_slip_id ON bet_slips(slip_id)")

        if "calibration_state" in {
            row[0] for row in cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }:
            cols = _columns(conn, "calibration_state")
            if "platt_coefficients" not in cols:
                cur.execute("ALTER TABLE calibration_state ADD COLUMN platt_coefficients TEXT NOT NULL DEFAULT '{}'" )
            if "brier_weight" not in cols:
                cur.execute("ALTER TABLE calibration_state ADD COLUMN brier_weight FLOAT NOT NULL DEFAULT 0.5")
            if "last_calibration" not in cols:
                cur.execute("ALTER TABLE calibration_state ADD COLUMN last_calibration DATETIME")
                source = "last_updated" if "last_updated" in cols else None
                if source:
                    cur.execute(f'UPDATE calibration_state SET last_calibration = "{source}" WHERE last_calibration IS NULL')
            if "total_samples" not in cols:
                cur.execute("ALTER TABLE calibration_state ADD COLUMN total_samples INTEGER NOT NULL DEFAULT 0")

        conn.commit()
        return True
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


async def upgrade_postgres(async_conn) -> bool:
    from sqlalchemy import text

    async def columns(table: str) -> Set[str]:
        rows = await async_conn.execute(text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = :table"
        ), {"table": table})
        return {row[0] for row in rows.fetchall()}

    await async_conn.execute(text("ALTER TABLE authorized_devices ADD COLUMN IF NOT EXISTS username VARCHAR(64)"))
    await async_conn.execute(text("ALTER TABLE authorized_devices ADD COLUMN IF NOT EXISTS user_agent VARCHAR(512) NOT NULL DEFAULT ''"))
    await async_conn.execute(text("ALTER TABLE authorized_devices ADD COLUMN IF NOT EXISTS last_login TIMESTAMP"))
    await async_conn.execute(text("ALTER TABLE authorized_devices ADD COLUMN IF NOT EXISTS device_id VARCHAR(64)"))
    device_cols = await columns("authorized_devices")
    device_source = "NULLIF(device_fingerprint, '')" if "device_fingerprint" in device_cols else "NULL"
    await async_conn.execute(text(
        "UPDATE authorized_devices SET device_id = COALESCE(NULLIF(device_id, ''), "
        f"({device_source} || ':' || id::text), 'legacy-device-' || id::text)"
    ))
    await async_conn.execute(text("ALTER TABLE authorized_devices ALTER COLUMN device_id SET NOT NULL"))
    if "device_fingerprint" in device_cols:
        await async_conn.execute(text("ALTER TABLE authorized_devices ALTER COLUMN device_fingerprint DROP NOT NULL"))
    await async_conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_authorized_devices_device_id ON authorized_devices(device_id)"))

    await async_conn.execute(text("ALTER TABLE bet_slips ADD COLUMN IF NOT EXISTS items TEXT NOT NULL DEFAULT '[]'"))
    await async_conn.execute(text("ALTER TABLE bet_slips ADD COLUMN IF NOT EXISTS slip_code VARCHAR"))
    slip_cols = await columns("bet_slips")
    items_source = "NULLIF(selections_json, '')" if "selections_json" in slip_cols else "NULL"
    code_source = "NULLIF(slip_id, '')" if "slip_id" in slip_cols else "NULL"
    await async_conn.execute(text(f"UPDATE bet_slips SET items = COALESCE(NULLIF(items, ''), {items_source}, '[]')"))
    await async_conn.execute(text(
        "UPDATE bet_slips SET slip_code = COALESCE(NULLIF(slip_code, ''), "
        f"{code_source}, 'legacy-slip-' || id::text)"
    ))
    await async_conn.execute(text("ALTER TABLE bet_slips ALTER COLUMN slip_code SET NOT NULL"))
    if "slip_id" in slip_cols:
        await async_conn.execute(text("ALTER TABLE bet_slips ALTER COLUMN slip_id DROP NOT NULL"))
    if "selections_json" in slip_cols:
        await async_conn.execute(text("ALTER TABLE bet_slips ALTER COLUMN selections_json DROP NOT NULL"))
    await async_conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_bet_slips_slip_code ON bet_slips(slip_code)"))

    await async_conn.execute(text("ALTER TABLE calibration_state ADD COLUMN IF NOT EXISTS platt_coefficients TEXT NOT NULL DEFAULT '{}'"))
    await async_conn.execute(text("ALTER TABLE calibration_state ADD COLUMN IF NOT EXISTS brier_weight FLOAT NOT NULL DEFAULT 0.5"))
    await async_conn.execute(text("ALTER TABLE calibration_state ADD COLUMN IF NOT EXISTS last_calibration TIMESTAMP"))
    await async_conn.execute(text("ALTER TABLE calibration_state ADD COLUMN IF NOT EXISTS total_samples INTEGER NOT NULL DEFAULT 0"))
    calibration_cols = await columns("calibration_state")
    if "last_updated" in calibration_cols:
        await async_conn.execute(text("UPDATE calibration_state SET last_calibration = COALESCE(last_calibration, last_updated)"))
    return True


def downgrade_sqlite(db_path: Path) -> bool:
    # This is a data-preserving compatibility migration. The new values may
    # have been written by the application, so destructive downgrade is unsafe.
    return True


async def downgrade_postgres(async_conn) -> bool:
    # Deliberately no-op for the same data-preservation reason as SQLite.
    return True
