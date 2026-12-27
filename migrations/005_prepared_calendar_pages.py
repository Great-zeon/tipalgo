"""Store short-lived verified calendar pages across application restarts."""
import sqlite3
from pathlib import Path

from sqlalchemy import text


CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS prepared_calendar_pages (
    match_day VARCHAR(10) PRIMARY KEY,
    started_at DOUBLE PRECISION NOT NULL,
    expires_at DOUBLE PRECISION NOT NULL,
    payload TEXT NOT NULL
)
"""


def upgrade_sqlite(db_path: Path) -> bool:
    with sqlite3.connect(db_path) as connection:
        connection.execute(CREATE_TABLE)
    return True


async def upgrade_postgres(connection) -> bool:
    await connection.execute(text(CREATE_TABLE))
    return True


def downgrade_sqlite(db_path: Path) -> bool:
    with sqlite3.connect(db_path) as connection:
        connection.execute("DROP TABLE IF EXISTS prepared_calendar_pages")
    return True


async def downgrade_postgres(connection) -> bool:
    await connection.execute(text("DROP TABLE IF EXISTS prepared_calendar_pages"))
    return True
