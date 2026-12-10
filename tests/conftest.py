"""Keep the test application isolated from developer and production databases."""
from __future__ import annotations

import os
import sqlite3
import tempfile
from pathlib import Path


_test_db_dir = Path(tempfile.gettempdir()) / "sportymill-pytest"
_test_db_dir.mkdir(parents=True, exist_ok=True)
_test_db_path = Path(os.environ.get(
    "SPORTYMILL_TEST_DATABASE_PATH",
    str(_test_db_dir / f"sportymill-{os.getpid()}.sqlite3"),
))
os.environ["DATABASE_PATH"] = str(_test_db_path)


def pytest_sessionstart(session):
    """Build a fresh migrated DB with controlled standings for route contracts."""
    from migrations.migrator import upgrade_sqlite_all

    db_path = Path(os.environ["DATABASE_PATH"])
    upgrade_sqlite_all(db_path)

    # These rows are test fixtures only. They let directory endpoints verify
    # their response shape without relying on or fabricating production data.
    conn = sqlite3.connect(db_path)
    try:
        count = conn.execute("SELECT COUNT(*) FROM league_tables").fetchone()[0]
        if count == 0:
            conn.executemany(
                """INSERT INTO league_tables
                   (league_id, team_name, position, played, wins, draws, losses,
                    goals_for, goals_against, goal_difference, points, last_5_form)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    ("TEST_LEAGUE", "Test United", 1, 1, 1, 0, 0, 2, 0, 2, 3, "W"),
                    ("TEST_LEAGUE", "Sample Athletic", 2, 1, 0, 0, 1, 0, 2, -2, 0, "L"),
                ],
            )
        conn.commit()
    finally:
        conn.close()
