"""Keep the test application isolated from developer and production databases."""
from __future__ import annotations

import os
import sqlite3
import tempfile
import json
from pathlib import Path
import pytest

from provider_credentials import staging_preflight_enabled
from staging_preflight import (
    mark_disposable_staging_database_initialized,
    validate_staging_database_paths,
)

if staging_preflight_enabled():
    _test_db_path = validate_staging_database_paths(
        os.environ.get("DATABASE_PATH"),
        os.environ.get("SPORTYMILL_TEST_DATABASE_PATH"),
        os.environ.get("DATABASE_URL", "").strip() or None,
        require_fresh=True,
    )
else:
    _test_db_dir = Path(tempfile.gettempdir()) / "sportymill-pytest"
    _test_db_dir.mkdir(parents=True, exist_ok=True)
    _test_db_path = Path(os.environ.get(
        "SPORTYMILL_TEST_DATABASE_PATH",
        str(_test_db_dir / f"sportymill-{os.getpid()}.sqlite3"),
    ))
os.environ["DATABASE_PATH"] = str(_test_db_path)


def pytest_sessionstart(session):
    """Build a fresh migrated DB from checked-in, sanitized audit snapshots.

    Tests must not depend on a developer/production database or call the live
    provider. The fixture and prediction rows below are source snapshots kept
    under reports/ and are loaded only into this per-run temporary database.
    """
    from migrations.migrator import upgrade_sqlite_all

    db_path = Path(os.environ["DATABASE_PATH"])
    if staging_preflight_enabled():
        validate_staging_database_paths(
            os.environ.get("DATABASE_PATH"),
            os.environ.get("SPORTYMILL_TEST_DATABASE_PATH"),
            os.environ.get("DATABASE_URL", "").strip() or None,
            require_fresh=True,
        )
    upgrade_sqlite_all(db_path)
    if staging_preflight_enabled():
        mark_disposable_staging_database_initialized(db_path)
        return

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

        # Preserve the audited historical ledger as an immutable regression
        # input. Assertions consume the snapshot's actual 437 rows rather than
        # old assumptions about a different 438-row production database.
        prediction_snapshot = Path(__file__).resolve().parents[1] / "reports" / "full_prediction_export.json"
        ledger_rows = json.loads(prediction_snapshot.read_text(encoding="utf-8"))
        prediction_columns = {row[1] for row in conn.execute("PRAGMA table_info(prediction_logs)")}
        if conn.execute("SELECT COUNT(*) FROM prediction_logs").fetchone()[0] == 0:
            for record in ledger_rows:
                values = {key: value for key, value in record.items() if key in prediction_columns}
                fields = ", ".join(f'"{field}"' for field in values)
                placeholders = ", ".join("?" for _ in values)
                conn.execute(
                    f"INSERT INTO prediction_logs ({fields}) VALUES ({placeholders})",
                    tuple(values.values()),
                )

        # Restore provider fixture facts used by the historical/date audit
        # tests from captured sanitized provider evidence, not from a stale
        # working-copy database. Duplicate IDs are resolved by first snapshot.
        evidence_paths = [
            Path(__file__).resolve().parents[1] / "reports" / name
            for name in (
                "november_10_audit_and_settlement_evidence.json",
                "november_10_twelve_fixtures_evidence.json",
                "november_10_disputed_fixtures_evidence.json",
            )
        ]
        fixture_records = []
        for evidence_path in evidence_paths:
            fixture_records.extend(json.loads(evidence_path.read_text(encoding="utf-8")))
        # The captured Nov 10 response also contains settlement fixtures not
        # transcribed into the audit tables (for example, the postponed cup
        # match). Restore those exact response rows into the isolated DB too.
        provider_response_path = Path(__file__).resolve().parents[1] / "reports" / "raw_provider_response_2026-11-10.json"
        provider_response = json.loads(provider_response_path.read_text(encoding="utf-8"))
        provider_data = provider_response.get("data") or {}
        for raw in provider_data.get("matches") or []:
            home, away = raw.get("home") or {}, raw.get("away") or {}
            league = raw.get("league") or {}
            fixture_records.append({
                "provider_fixture_id": raw.get("id"),
                "home_team": home.get("name"), "away_team": away.get("name"),
                "league_id": league.get("id") or "AUDIT",
                "match_date_stored_utc": f"{provider_data.get('date', '2026-11-10')} {str(raw.get('kickoff') or '00:00')[:5]}:00",
                "match_status": (raw.get("status") or {}).get("status") or "scheduled",
                "source_classification": "provider_verified", "raw_payload": raw,
            })
        fixture_columns = {row[1] for row in conn.execute("PRAGMA table_info(historical_matches)")}
        for record in fixture_records:
                fixture_id = record.get("provider_fixture_id")
                raw = record.get("raw_payload") or {}
                if not fixture_id or not raw:
                    continue
                status = record.get("match_status") or (record.get("provider_status") or {}).get("status") or "scheduled"
                home, away = raw.get("home") or {}, raw.get("away") or {}
                league = raw.get("league") or {}
                score = record.get("score")
                if score and "-" in str(score):
                    home_score, away_score = [int(value.strip()) for value in str(score).split("-", 1)]
                else:
                    home_score = home.get("score")
                    away_score = away.get("score")
                    home_score = int(home_score) if str(home_score or "").isdigit() else None
                    away_score = int(away_score) if str(away_score or "").isdigit() else None
                row = {
                    "external_id": fixture_id,
                    "home_team": record.get("home_team") or home.get("name"),
                    "away_team": record.get("away_team") or away.get("name"),
                    "home_score": home_score,
                    "away_score": away_score,
                    "league_id": record.get("league_id") or "AUDIT",
                    "match_date": record.get("match_date_stored_utc") or record.get("synced_at_utc"),
                    "status": status,
                    "source_classification": record.get("source_classification") or record.get("final_authenticity_classification") or "provider_verified",
                    "provider": "live-football-api",
                    "provider_fixture_id": fixture_id,
                    "provider_competition_id": str(league.get("id") or ""),
                    "home_team_id": str(home.get("id") or ""),
                    "away_team_id": str(away.get("id") or ""),
                    "provider_status": status,
                    "raw_payload": json.dumps(raw),
                }
                row = {key: value for key, value in row.items() if key in fixture_columns and value is not None}
                existing = conn.execute(
                    "SELECT 1 FROM historical_matches WHERE provider_fixture_id = ? LIMIT 1", (fixture_id,)
                ).fetchone()
                if not existing:
                    fields = ", ".join(f'"{field}"' for field in row)
                    placeholders = ", ".join("?" for _ in row)
                    conn.execute(
                        f"INSERT INTO historical_matches ({fields}) VALUES ({placeholders})",
                        tuple(row.values()),
                    )
        conn.commit()
    finally:
        conn.close()


@pytest.fixture
def frozen_prediction_ledger():
    """Restore the exact checked-in prediction export before audit assertions."""
    db_path = Path(os.environ["DATABASE_PATH"])
    snapshot = Path(__file__).resolve().parents[1] / "reports" / "full_prediction_export.json"
    records = json.loads(snapshot.read_text(encoding="utf-8"))
    conn = sqlite3.connect(db_path)
    try:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(prediction_logs)")}
        conn.execute("DELETE FROM prediction_logs")
        for record in records:
            values = {key: value for key, value in record.items() if key in columns}
            fields = ", ".join(f'"{field}"' for field in values)
            placeholders = ", ".join("?" for _ in values)
            conn.execute(
                f"INSERT INTO prediction_logs ({fields}) VALUES ({placeholders})",
                tuple(values.values()),
            )
        conn.commit()
    finally:
        conn.close()
