import asyncio
import json
import os
import shutil
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.schema import CreateTable

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import main as m
from migrations import migrator
from team_form_integrity_service import evaluate_form_readiness


ROOT_DIR = Path(__file__).resolve().parent.parent
LIVE_SQLITE_DB = ROOT_DIR / "tipalgo.db"


class TestVersionedMigrationsAndPostgresCompatibility:
    def test_fresh_sqlite_upgrade_and_reversible_downgrade(self, tmp_path: Path):
        db_path = tmp_path / "fresh.db"
        applied = migrator.upgrade_sqlite_all(db_path)
        assert applied == ["001", "002", "003", "004", "005"]
        assert migrator.get_applied_sqlite_versions(db_path) == ["001", "002", "003", "004", "005"]

        conn = sqlite3.connect(db_path)
        try:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            assert {"prediction_logs", "prediction_evaluation_events", "schema_migrations"}.issubset(tables)
            cols = {r[1] for r in conn.execute("PRAGMA table_info(prediction_logs)").fetchall()}
            assert {"parent_prediction_id", "evaluation_seq", "readiness_state", "readiness_reason", "input_provenance_json"}.issubset(cols)
            assert "superseded_by" not in cols
            indexes = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()}
            assert "uq_prediction_logs_eval_seq" in indexes
            assert "uq_prediction_logs_live_fid_endpoint" in indexes
        finally:
            conn.close()

        reverted = migrator.downgrade_sqlite_to(db_path, target_version="002")
        assert reverted == ["005", "004", "003"]
        assert migrator.get_applied_sqlite_versions(db_path) == ["001", "002"]

        conn = sqlite3.connect(db_path)
        try:
            cols_after = {r[1] for r in conn.execute("PRAGMA table_info(prediction_logs)").fetchall()}
            assert "parent_prediction_id" not in cols_after
            assert "evaluation_seq" not in cols_after
            tables_after = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            assert "prediction_evaluation_events" not in tables_after
        finally:
            conn.close()

    def test_populated_sqlite_migration_preserves_all_historical_prediction_logs(self, tmp_path: Path):
        if not LIVE_SQLITE_DB.exists():
            pytest.skip("tipalgo.db not present locally")
        copy_db = tmp_path / "populated_copy.db"
        shutil.copy2(LIVE_SQLITE_DB, copy_db)

        conn_before = sqlite3.connect(copy_db)
        before_count = conn_before.execute("SELECT COUNT(*) FROM prediction_logs").fetchone()[0]
        before_sample = conn_before.execute(
            "SELECT id, prediction_id, endpoint, fixture_json, raw_probs_json, confidence_percent "
            "FROM prediction_logs ORDER BY id ASC LIMIT 25"
        ).fetchall()
        conn_before.close()

        mod_001 = __import__("migrations.001_initial_schema", fromlist=["*"])
        mod_003 = __import__("migrations.003_prediction_provenance_and_versioning", fromlist=["*"])
        mod_001.upgrade_sqlite(copy_db)
        mod_003.upgrade_sqlite(copy_db)

        conn_after = sqlite3.connect(copy_db)
        after_count = conn_after.execute("SELECT COUNT(*) FROM prediction_logs").fetchone()[0]
        after_sample = conn_after.execute(
            "SELECT id, prediction_id, endpoint, fixture_json, raw_probs_json, confidence_percent "
            "FROM prediction_logs ORDER BY id ASC LIMIT 25"
        ).fetchall()
        conn_after.close()

        assert after_count == before_count
        assert after_sample == before_sample

        mod_004 = __import__("migrations.004_legacy_table_shape_reconciliation", fromlist=["*"])
        mod_004.upgrade_sqlite(copy_db)
        conn_reconciled = sqlite3.connect(copy_db)
        try:
            assert conn_reconciled.execute("SELECT COUNT(*) FROM prediction_logs").fetchone()[0] == before_count
            for table, required in {
                "bet_slips": {"slip_code", "items"},
                "authorized_devices": {"device_id", "last_login", "username", "user_agent"},
                "calibration_state": {"platt_coefficients", "brier_weight", "last_calibration", "total_samples"},
            }.items():
                actual = {r[1] for r in conn_reconciled.execute(f'PRAGMA table_info("{table}")')}
                assert required <= actual
        finally:
            conn_reconciled.close()

        # Downgrade 003 must also preserve all historical rows untouched
        mod_003.downgrade_sqlite(copy_db)
        conn_down = sqlite3.connect(copy_db)
        down_count = conn_down.execute("SELECT COUNT(*) FROM prediction_logs").fetchone()[0]
        down_sample = conn_down.execute(
            "SELECT id, prediction_id, endpoint, fixture_json, raw_probs_json, confidence_percent "
            "FROM prediction_logs ORDER BY id ASC LIMIT 25"
        ).fetchall()
        conn_down.close()
        assert down_count == before_count
        assert down_sample == before_sample

    def test_postgres_ddl_compilation_and_migration_statements(self):
        mig_001 = __import__("migrations.001_initial_schema", fromlist=["*"])
        mig_003 = __import__("migrations.003_prediction_provenance_and_versioning", fromlist=["*"])

        for stmt in mig_001.POSTGRES_CREATE_STATEMENTS:
            assert "AUTOINCREMENT" not in stmt
            assert "DATETIME" not in stmt

        assert "AUTOINCREMENT" not in mig_003.POSTGRES_EVENTS_DDL
        assert "SERIAL PRIMARY KEY" in mig_003.POSTGRES_EVENTS_DDL
        assert "TIMESTAMP DEFAULT NOW()" in mig_003.POSTGRES_EVENTS_DDL

        pg_dialect = postgresql.dialect()
        for table in m.Base.metadata.sorted_tables:
            ddl = str(CreateTable(table).compile(dialect=pg_dialect))
            assert table.name in ddl

    def test_legacy_bet_slips_migration_preserves_rows_and_allows_current_inserts(self, tmp_path: Path):
        db_path = tmp_path / "legacy-slips.db"
        mod_001 = __import__("migrations.001_initial_schema", fromlist=["*"])
        mod_002 = __import__("migrations.002_live_prediction_idempotency", fromlist=["*"])
        mod_003 = __import__("migrations.003_prediction_provenance_and_versioning", fromlist=["*"])
        mod_004 = __import__("migrations.004_legacy_table_shape_reconciliation", fromlist=["*"])
        mod_001.upgrade_sqlite(db_path)
        mod_002.upgrade_sqlite(db_path)
        mod_003.upgrade_sqlite(db_path)

        conn = sqlite3.connect(db_path)
        try:
            conn.execute(
                """INSERT INTO users (id, email, username, password_hash)
                   VALUES (1, 'legacy@example.test', 'legacy', 'test-hash')"""
            )
            conn.execute(
                """INSERT INTO bet_slips
                   (id, slip_id, user_id, selections_json, total_odds, stake, potential_payout, status)
                   VALUES (7, 'LEGACY-7', 1, '[{"market":"Home Win"}]', 1.8, 10, 18, 'active')"""
            )
            conn.commit()
        finally:
            conn.close()

        mod_004.upgrade_sqlite(db_path)
        conn = sqlite3.connect(db_path)
        try:
            old_row = conn.execute(
                "SELECT slip_code, items, slip_id, selections_json FROM bet_slips WHERE id = 7"
            ).fetchone()
            assert old_row == ("LEGACY-7", '[{"market":"Home Win"}]', "LEGACY-7", '[{"market":"Home Win"}]')
            conn.execute(
                """INSERT INTO bet_slips
                   (user_id, slip_code, total_odds, stake, potential_payout, items)
                   VALUES (1, 'CURRENT-8', 2.0, 10, 20, '[]')"""
            )
            conn.commit()
            assert conn.execute("SELECT COUNT(*) FROM bet_slips").fetchone()[0] == 2
        finally:
            conn.close()

    def test_legacy_device_migration_allows_current_device_id_inserts(self, tmp_path: Path):
        db_path = tmp_path / "legacy-devices.db"
        mod_001 = __import__("migrations.001_initial_schema", fromlist=["*"])
        mod_002 = __import__("migrations.002_live_prediction_idempotency", fromlist=["*"])
        mod_003 = __import__("migrations.003_prediction_provenance_and_versioning", fromlist=["*"])
        mod_004 = __import__("migrations.004_legacy_table_shape_reconciliation", fromlist=["*"])
        mod_001.upgrade_sqlite(db_path)
        mod_002.upgrade_sqlite(db_path)
        mod_003.upgrade_sqlite(db_path)

        conn = sqlite3.connect(db_path)
        try:
            conn.execute(
                "INSERT INTO users (id, email, username, password_hash) VALUES (1, 'device@example.test', 'device', 'hash')"
            )
            conn.execute(
                "INSERT INTO authorized_devices (id, user_id, device_fingerprint, device_name) VALUES (3, 1, 'old-fingerprint', 'Old laptop')"
            )
            conn.commit()
        finally:
            conn.close()

        mod_004.upgrade_sqlite(db_path)
        conn = sqlite3.connect(db_path)
        try:
            legacy = conn.execute(
                "SELECT device_id, device_fingerprint, device_name FROM authorized_devices WHERE id = 3"
            ).fetchone()
            assert legacy == ("old-fingerprint:3", "old-fingerprint", "Old laptop")
            conn.execute(
                "INSERT INTO authorized_devices (user_id, username, device_id, device_name, user_agent, is_active) "
                "VALUES (1, 'device', 'new-device-id', 'New laptop', '', 1)"
            )
            conn.commit()
            assert conn.execute("SELECT COUNT(*) FROM authorized_devices").fetchone()[0] == 2
        finally:
            conn.close()


class TestAppendOnlyPredictionVersioningAndConcurrency:
    @pytest.mark.asyncio
    async def test_append_only_versioning_and_concurrent_sequence_uniqueness(self, tmp_path: Path):
        db_path = tmp_path / "versioned.db"
        migrator.upgrade_sqlite_all(db_path)

        engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
        SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

        async with SessionLocal() as db:
            first = await m.insert_versioned_prediction_log(
                db,
                endpoint="home-win",
                home_team="Alpha FC",
                away_team="Beta FC",
                match_date=datetime(2026, 12, 5, 15, 0),
                fixture_json=json.dumps({"selection": "Alpha FC: Home Win"}),
                raw_probs_json=json.dumps({"probability": 62.0}),
                market_probs_json=json.dumps({"odds": 1.85}),
                confidence_percent=62.0,
                source_classification="live_recorded",
                provider_fixture_id="999001",
                readiness_state="READY",
                input_provenance={"form_counts": {"home_overall": 5}},
            )
            assert first.evaluation_seq == 1
            assert first.parent_prediction_id is None

            second = await m.insert_versioned_prediction_log(
                db,
                endpoint="home-win",
                home_team="Alpha FC",
                away_team="Beta FC",
                match_date=datetime(2026, 12, 5, 15, 0),
                fixture_json=json.dumps({"selection": "Alpha FC: Home Win"}),
                raw_probs_json=json.dumps({"probability": 65.0}),
                market_probs_json=json.dumps({"odds": 1.90}),
                confidence_percent=65.0,
                source_classification="provider_verified",
                provider_fixture_id="999001",
                readiness_state="READY",
                input_provenance={"form_counts": {"home_overall": 5}},
            )
            assert second.evaluation_seq == 2
            assert second.parent_prediction_id == first.prediction_id

            # Verify first row remained 100% immutable
            refreshed_first = (
                await db.execute(m.select(m.PredictionLog).where(m.PredictionLog.prediction_id == first.prediction_id))
            ).scalar_one()
            assert refreshed_first.confidence_percent == 62.0
            assert refreshed_first.evaluation_seq == 1

            # Verify blocked predictions cannot be locked
            with pytest.raises(ValueError):
                await m.insert_versioned_prediction_log(
                    db,
                    endpoint="home-win",
                    home_team="Alpha FC",
                    away_team="Beta FC",
                    match_date=datetime(2026, 12, 5, 15, 0),
                    fixture_json="{}",
                    raw_probs_json="{}",
                    market_probs_json=None,
                    confidence_percent=None,
                    source_classification="live_recorded",
                    provider_fixture_id="999002",
                    readiness_state="PARTIAL",
                    readiness_reason="PARTIAL_VERIFIED_FORM",
                )

        # Concurrent evaluations on same (provider_fixture_id, endpoint, model_version)
        async def _worker(idx: int):
            async with SessionLocal() as w_db:
                row = await m.insert_versioned_prediction_log(
                    w_db,
                    endpoint="over-2-5",
                    home_team="Concurrent Home",
                    away_team="Concurrent Away",
                    match_date=datetime(2026, 12, 5, 18, 0),
                    fixture_json=json.dumps({"selection": "Over 2.5 Goals"}),
                    raw_probs_json=json.dumps({"probability": 60.0 + idx}),
                    market_probs_json=json.dumps({"odds": 1.95}),
                    confidence_percent=60.0 + idx,
                    source_classification="provider_verified",
                    provider_fixture_id="999003",
                    readiness_state="READY",
                )
                return row.evaluation_seq

        seqs = await asyncio.gather(*[_worker(i) for i in range(4)])
        assert sorted(seqs) == [1, 2, 3, 4]
        await engine.dispose()


class TestReadinessGatingAndFallbackRemoval:
    def test_partial_is_blocked_and_genuinely_new_team_is_distinguished(self):
        r_partial = evaluate_form_readiness({
            "home_form": ["W", "D"],
            "home_venue_form": ["W"],
            "away_form": ["L", "W", "D", "W", "L"],
            "away_venue_form": [],
        })
        assert r_partial["readiness"] == "PARTIAL"
        assert r_partial["eligible_for_prediction"] is False
        assert r_partial["confidence_capped"] is False
        assert r_partial["readiness_reason"] == "PARTIAL_VERIFIED_FORM"

        r_short_genuine = evaluate_form_readiness({
            "home_form": ["W", "D", "L"],
            "home_venue_form": ["W", "D"],
            "away_form": ["L", "W", "D", "W", "L"],
            "away_venue_form": ["L", "W", "D", "W", "L"],
            "form_completeness": {
                "home_overall": {"retrieval_status": "partial_genuine", "error_code": None},
                "home_home": {"retrieval_status": "partial_genuine", "error_code": None},
                "away_overall": {"retrieval_status": "complete", "error_code": None},
                "away_away": {"retrieval_status": "complete", "error_code": None},
            },
        })
        assert r_short_genuine["readiness"] == "PARTIAL"
        assert r_short_genuine["eligible_for_prediction"] is False
        assert r_short_genuine["verified_short_history"] is False

        r_short_error = evaluate_form_readiness({
            "home_form": ["W", "D", "L"],
            "home_venue_form": ["W", "D"],
            "away_form": ["L", "W", "D", "W", "L"],
            "away_venue_form": ["L", "W", "D", "W", "L"],
            "form_completeness": {
                "home_overall": {"retrieval_status": "partial_provider_error", "error_code": "HTTP_429"},
                "home_home": {"retrieval_status": "partial_provider_error", "error_code": "HTTP_429"},
                "away_overall": {"retrieval_status": "complete", "error_code": None},
                "away_away": {"retrieval_status": "complete", "error_code": None},
            },
        })
        assert r_short_error["readiness"] == "PARTIAL"
        assert r_short_error["eligible_for_prediction"] is False
        assert r_short_error["readiness_reason"] == "FORM_PROVIDER_ERROR"

    def test_all_33_endpoint_contracts_enforced_with_null_blocked_values(self):
        assert len(m.ENDPOINT_READINESS_CONTRACTS) == 33
        for ep, contract in m.ENDPOINT_READINESS_CONTRACTS.items():
            # When required standings/form/specialized stats are missing, must block with null values
            blocked = m.evaluate_endpoint_readiness(
                ep,
                "Home FC vs Away FC",
                probs={
                    "prediction_eligible": False,
                    "form_readiness": {
                        "readiness": "PARTIAL",
                        "missing_inputs": ["home_overall (1/5)", "home_home (1/5)"],
                        "readiness_reason": "PARTIAL_VERIFIED_FORM",
                    },
                    "home_info": {},
                    "away_info": {},
                },
                home_s={},
                away_s={},
                required_odds={"odds": None} if contract.get("odds") else None,
            )
            assert blocked is not None, f"Endpoint {ep} failed to block on missing inputs"
            assert blocked["prediction_status"] == "BLOCKED"
            assert blocked["probability"] is None
            assert blocked["odds"] is None
            assert blocked["model_fair_odds"] is None
            assert blocked["readiness_reason"]

            # Specialized corners endpoint must NOT require overall_form
            if ep == "corners_1x2":
                ready_corners = m.evaluate_endpoint_readiness(
                    ep,
                    "Home FC vs Away FC",
                    probs={"prediction_eligible": False, "form_readiness": {"readiness": "UNAVAILABLE"}},
                    home_s={"played": 10, "home_corners_avg": 5.8, "home_corners_source": "provider_verified"},
                    away_s={"played": 10, "away_corners_avg": 4.2, "away_corners_source": "provider_verified"},
                )
                assert ready_corners is None

    def test_all_33_endpoint_contracts_positive_ready_when_inputs_present(self):
        assert len(m.ENDPOINT_READINESS_CONTRACTS) == 33
        ready_home_s = {
            "played": 12,
            "goals_for": 20,
            "goals_against": 10,
            "home_corners_avg": 5.6,
            "home_cards_avg": 1.9,
            "home_corners_source": "provider_verified",
            "home_cards_source": "provider_verified",
        }
        ready_away_s = {
            "played": 12,
            "goals_for": 15,
            "goals_against": 14,
            "away_corners_avg": 4.4,
            "away_cards_avg": 2.3,
            "away_corners_source": "provider_verified",
            "away_cards_source": "provider_verified",
        }
        ready_probs = {
            "prediction_eligible": True,
            "form_readiness": {
                "readiness": "READY",
                "eligible_for_prediction": True,
                "missing_inputs": [],
                "counts": {"home_overall": 5, "home_home": 5, "away_overall": 5, "away_away": 5},
            },
            "home_info": ready_home_s,
            "away_info": ready_away_s,
        }
        for ep, contract in m.ENDPOINT_READINESS_CONTRACTS.items():
            res = m.evaluate_endpoint_readiness(
                ep,
                "Home FC vs Away FC",
                probs=ready_probs,
                home_s=ready_home_s,
                away_s=ready_away_s,
                required_odds={"odds": 1.95} if contract.get("odds") else None,
            )
            assert res is None, f"Endpoint {ep} unexpectedly blocked with complete READY inputs: {res}"

    @pytest.mark.asyncio
    async def test_format_fixture_cards_helper_blocks_missing_standings_and_partial_without_md5(self, tmp_path: Path):
        db_path = tmp_path / "cards_gate.db"
        migrator.upgrade_sqlite_all(db_path)
        engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
        SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        future_kickoff = datetime.now() + timedelta(days=2)

        class _FakeMatch:
            id = 1
            external_id = "888001"
            home_team = "Once Caldas"
            away_team = "Medellin"
            home_team_id = "1334"
            away_team_id = "1323"
            league_id = "L_COL"
            match_date = future_kickoff
            status = "scheduled"
            home_score = None
            away_score = None
            home_odds = 2.40
            draw_odds = 3.10
            away_odds = 2.90
            provider = "live-football-api"
            provider_status = "scheduled"

        fake_bundle = {
            "home_form": ["L", "D", "D"],
            "home_venue_form": ["D"],
            "away_form": ["L", "W", "W"],
            "away_venue_form": ["L", "W"],
            "form_completeness": {},
            "form_provider": "live-football-api",
        }

        class _FakeIntegrity:
            async def hydrate_fixtures_batch(self, *args, **kwargs):
                return {"888001": fake_bundle}

        import team_form_integrity_service as tfi
        orig_get_engine = tfi.get_team_form_integrity_engine
        tfi.get_team_form_integrity_engine = lambda: _FakeIntegrity()
        try:
            async with SessionLocal() as db:
                cards, _ = await m.format_fixture_cards_helper(
                    [_FakeMatch()],
                    db,
                    m.PredictorService(),
                    allow_live_form_fetch=False,
                )
                assert len(cards) == 1
                card = cards[0]
                assert card["prediction_status"] == "BLOCKED"
                assert card["prediction_eligible"] is False
                assert card["top_prob"] is None
                assert card["model_probability"] is None
                assert card["model_fair_odds"] is None
                assert card["top_tip"]["prob_pct"] is None
                assert card["top_tip"]["odds"] is None
                assert card["bookmaker_odds"]["home"] is None
                assert card["bookmaker_odds"]["odds_status"] == "unavailable"
                assert card["readiness_reason"] in ("MISSING_STANDINGS_OR_MODEL_INPUTS", "PARTIAL_VERIFIED_FORM")

                # Verify nothing was locked into PredictionLog
                log_cnt = (await db.execute(m.select(m.func.count(m.PredictionLog.id)))).scalar()
                assert log_cnt == 0
        finally:
            tfi.get_team_form_integrity_engine = orig_get_engine
            await engine.dispose()
