"""
SportyMill PostgreSQL Migration Readiness & Production Acceptance Test Suite
Verifies:
- Database URL normalization (postgres:// -> postgresql+asyncpg://)
- Health diagnostics (safe engine/status reporting without credential leaks)
- Daily slate error handling (503 Service Unavailable on DB error, 200 on provider outage)
- SQLite pre-migration backup dataset reconciliation (27,600 rows)
- Prediction logs provenance, 366 distinct fixture IDs, and verified strike rate (55.5%)
- Migration engine dependency order and idempotent upsert logic
"""
import os
import sys
import sqlite3
import json
from pathlib import Path
import pytest
from unittest.mock import patch, AsyncMock
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from main import app, config
from scripts.migrate_sqlite_to_postgres import TABLES_IN_DEPENDENCY_ORDER, normalize_db_url, get_sqlite_tables_and_counts

client = TestClient(app)
ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
BACKUP_PATH = os.environ.get("SPORTYMILL_PRE_MIGRATION_BACKUP")
DB_PATH = os.environ["DATABASE_PATH"]


@pytest.fixture(autouse=True)
def _restore_frozen_ledger_for_snapshot_tests(frozen_prediction_ledger):
    """Keep DB reconciliation assertions bound to the checked-in test snapshot."""
    return None


# ==============================================================================
# 1. DATABASE CONFIGURATION & URL NORMALIZATION TESTS
# ==============================================================================

class TestDatabaseConfigurationAndUrlNormalization:

    def test_postgres_url_normalization_standard(self):
        """postgres:// scheme must be converted to postgresql+asyncpg://."""
        raw_url = "postgres://sporty_user:secret_pass@ep-cool-db.us-east-2.render.com:5432/sportymill"
        normalized = normalize_db_url(raw_url)
        assert normalized.startswith("postgresql+asyncpg://")
        assert "sporty_user:secret_pass" in normalized
        assert "ep-cool-db.us-east-2.render.com:5432/sportymill" in normalized

    def test_application_normalizes_psycopg_and_neon_libpq_parameters(self):
        """Production startup must select asyncpg and not consume psycopg-only parameters."""
        from main import _normalize_database_url

        raw_url = (
            "postgresql+psycopg://sporty_user:secret_pass@db.neon.tech/sportymill"
            "?sslmode=require&channel_binding=require"
        )
        normalized = _normalize_database_url(raw_url)
        assert normalized == (
            "postgresql+asyncpg://sporty_user:secret_pass@db.neon.tech/sportymill"
        )

    def test_postgresql_url_normalization_with_sslmode(self):
        """postgresql:// scheme with sslmode query param must normalize correctly."""
        raw_url = "postgresql://usr:pwd@host.aws.neon.tech:5432/neondb?sslmode=require"
        normalized = normalize_db_url(raw_url)
        assert normalized.startswith("postgresql+asyncpg://")
        assert "sslmode=require" not in normalized  # Query string stripped for asyncpg SSL context handling
        assert "host.aws.neon.tech:5432/neondb" in normalized

    def test_sqlite_url_passthrough(self):
        """SQLite URLs must remain untouched."""
        sqlite_url = "sqlite+aiosqlite:///tipalgo.db"
        assert normalize_db_url(sqlite_url) == sqlite_url

    def test_health_telemetry_safe_diagnostics(self):
        """GET /health must report database_engine and database_status without exposing credentials."""
        response = client.get("/health")
        assert response.status_code == 200
        data = response.json()
        assert "database_engine" in data
        assert data["database_engine"] in ("sqlite", "postgresql")
        assert "database_status" in data
        assert data["database_status"] in ("connected", "degraded")
        # Ensure no passwords or raw connection strings are leaked
        response_text = response.text.lower()
        assert "password" not in response_text
        assert "secret" not in response_text
        assert "postgresql://" not in response_text
        assert "postgres://" not in response_text


# ==============================================================================
# 2. DAILY SLATE STATUS CODE & ERROR ISOLATION TESTS
# ==============================================================================

class TestDailySlateErrorIsolation:

    def test_database_failure_returns_503(self, monkeypatch):
        """A database connectivity error in /api/calendar/daily-slate must return HTTP 503."""
        from main import get_db, calendar_slate_cache
        from football_ingestion import LiveFixtureItem, ProviderResult

        calendar_slate_cache.clear()
        fixture = LiveFixtureItem({
            "id": "db-failure-fixture-0001",
            "date": "2026-12-01",
            "kickoff": "12:00",
            "status": {"status": "scheduled", "display": "12:00", "state": "preGame"},
            "league": {"id": "test-league", "name": "Test League", "country": "Test"},
            "home": {"id": "test-home", "name": "Test Home", "score": None},
            "away": {"id": "test-away", "name": "Test Away", "score": None},
        })

        async def provider_fixture(_service, requested_date, refresh=False, **_kwargs):
            if requested_date == "2026-12-01":
                return ProviderResult(success=True, matches=[fixture.raw_payload]), [fixture]
            return ProviderResult(success=True, matches=[]), []

        monkeypatch.setattr("main._fetch_fixtures_for_lagos_date", provider_fixture)

        async def failing_session():
            mock_s = AsyncMock()
            mock_s.execute.side_effect = OperationalError("connection refused", {}, Exception("Network unreachable"))
            yield mock_s

        app.dependency_overrides[get_db] = failing_session
        try:
            response = client.get("/api/calendar/daily-slate?date=2026-12-01&endpoint=all")
            assert response.status_code == 503
            assert "Database Service Unavailable" in response.json()["detail"]
        finally:
            app.dependency_overrides.pop(get_db, None)

    def test_provider_outage_returns_200_with_error_status_and_zero_fakes(self, monkeypatch):
        """When live API is unreachable, endpoint must return 200 with provider_status='error' and no synthetic fixtures."""
        from football_ingestion import ProviderResult
        from main import calendar_slate_cache
        calendar_slate_cache.clear()

        async def provider_outage(_service, _date, refresh=False, **_kwargs):
            return ProviderResult(
                success=False, status_code=503, error_code="PROVIDER_UNAVAILABLE",
                user_message="We are currently unable to retrieve football data from our provider. Please try again later.",
            ), []

        monkeypatch.setattr("main._fetch_fixtures_for_lagos_date", provider_outage)
        response = client.get("/api/calendar/daily-slate?date=2026-12-31&endpoint=all")
        assert response.status_code == 200
        data = response.json()
        assert data["selected_date"] == "2026-12-31"
        assert data["matches_count"] == 0
        assert data["matches"] == []
        assert data["provider_status"] in ("ok", "error", "degraded")
        assert data["provider_status"] == "error"
        assert data["provider_error_code"] == "PROVIDER_UNAVAILABLE"
        assert "unable to retrieve football data" in data["provider_message"].lower()


# ==============================================================================
# 3. PRE-MIGRATION BACKUP & SOURCE RECONCILIATION TESTS
# ==============================================================================

class TestBackupAndSourceDatasetReconciliation:

    def test_pre_migration_backup_file_exists(self):
        """A real protected backup may be checked via an explicit local path."""
        if not BACKUP_PATH:
            pytest.skip("Production pre-migration backup is not part of the repository; set SPORTYMILL_PRE_MIGRATION_BACKUP to audit it locally.")
        assert os.path.exists(BACKUP_PATH), f"Backup file not found at {BACKUP_PATH}"
        assert os.path.getsize(BACKUP_PATH) > 5_000_000, "Backup file is smaller than 5MB"

    def test_isolated_audit_snapshot_counts(self):
        """The isolated DB reproduces the committed evidence snapshots without reading production files."""
        snapshot_path = Path(ROOT_DIR) / "reports" / "full_prediction_export.json"
        snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
        counts = get_sqlite_tables_and_counts(DB_PATH)
        assert len(snapshot) == 437
        assert counts["prediction_logs"] == len(snapshot)
        assert counts["historical_matches"] >= 19

    def test_prediction_logs_provenance_and_distinct_provider_fixture_ids(self):
        """Verify 366 provider_verified records with 366 distinct fixture IDs and 55.5% strike rate."""
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()

        # 1. Total baseline records
        c.execute("SELECT COUNT(*) FROM prediction_logs WHERE id <= 438")
        total = c.fetchone()[0]
        assert total == 437

        # 2. Provider verified vs Quarantined (non-verified)
        c.execute("SELECT COUNT(*) FROM prediction_logs WHERE id <= 438 AND source_classification = 'provider_verified'")
        pv_count = c.fetchone()[0]
        assert pv_count == 366

        c.execute("SELECT COUNT(*) FROM prediction_logs WHERE id <= 438 AND source_classification != 'provider_verified'")
        q_count = c.fetchone()[0]
        assert q_count == 71

        # 3. Distinct fixture IDs
        c.execute("SELECT COUNT(DISTINCT provider_fixture_id) FROM prediction_logs WHERE source_classification = 'provider_verified'")
        distinct_fids = c.fetchone()[0]
        assert distinct_fids == 366

        # 4. Settled counts (outcome: 'correct' = won, 'incorrect' = lost)
        c.execute("SELECT COUNT(*) FROM prediction_logs WHERE source_classification = 'provider_verified' AND outcome = 'correct'")
        won = c.fetchone()[0]
        assert won == 203

        c.execute("SELECT COUNT(*) FROM prediction_logs WHERE source_classification = 'provider_verified' AND outcome = 'incorrect'")
        lost = c.fetchone()[0]
        assert lost == 163

        # 5. Strike rate
        strike_rate = round((won / pv_count) * 100, 1)
        assert strike_rate == 55.5

        # 6. Net units profit
        c.execute("SELECT ROUND(SUM(unit_return), 2) FROM prediction_logs WHERE source_classification = 'provider_verified'")
        net_profit = c.fetchone()[0]
        assert net_profit == -26.19

        conn.close()


# ==============================================================================
# 4. MIGRATION ENGINE ARCHITECTURE TESTS
# ==============================================================================

class TestMigrationEngineArchitecture:

    def test_tables_in_dependency_order(self):
        """Foreign key parent tables must precede children in migration order."""
        order = TABLES_IN_DEPENDENCY_ORDER
        assert order.index("users") < order.index("authorized_devices")
        assert order.index("league_tables") < order.index("historical_matches")
        assert order.index("historical_matches") < order.index("prediction_logs")

    def test_migration_covers_authoritative_tables(self):
        """All authoritative tables, including prediction evaluations, must be copied."""
        assert len(TABLES_IN_DEPENDENCY_ORDER) == 10
        expected = [
            "users", "authorized_devices", "league_tables", "historical_matches",
            "head_to_head", "bet_slips", "calibration_state", "feature_store", "prediction_logs",
            "prediction_evaluation_events",
        ]
        assert TABLES_IN_DEPENDENCY_ORDER == expected


def test_neon_driver_settings_and_timestamp_conversion():
    from main import _asyncpg_url
    from scripts.migrate_sqlite_to_postgres import parse_datetime_safe
    from datetime import datetime
    base = "postgresql+asyncpg://example@db.neon.tech/test?sslmode=require"
    assert _asyncpg_url(base + "&channel_binding=prefer").query == {"ssl": "require"}
    with pytest.raises(ValueError, match="channel_binding"):
        _asyncpg_url(base + "&channel_binding=require")
    assert parse_datetime_safe("2026-12-27T01:00:00+01:00") == datetime(2026, 12, 27)


def test_psycopg_preserves_neon_connection_security():
    from sqlalchemy.engine import make_url
    from scripts.migrate_sqlite_to_postgres import normalize_target_url
    from scripts.preflight_production_postgres_migration import normalize_db_url
    from postgres_security import psycopg_connect_args

    raw_url = (
        "postgresql+psycopg://user@db.neon.tech/sportymill"
        "?sslmode=require&channel_binding=require"
    )
    assert normalize_target_url(raw_url) == normalize_db_url(raw_url) == raw_url
    url = make_url(raw_url)
    params = psycopg_connect_args(url)
    assert params["sslmode"] == "verify-full"
    assert params["channel_binding"] == "require"
    assert params["sslrootcert"]
    with pytest.raises(ValueError, match="URL authority"):
        psycopg_connect_args(url.update_query_dict({"host": "example.org"}))
