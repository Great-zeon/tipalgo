"""
SportyMill Database Migration 001: Baseline Schema
Creates all core SportyMill tables and baseline indexes on a fresh database
without modifying existing tables or rows on a populated database.

Compatible with SQLite (3.35+) and PostgreSQL (12+).
"""
import logging
import sqlite3
from pathlib import Path
from typing import List

logger = logging.getLogger("migration_001")

CORE_TABLES = [
    "users",
    "authorized_devices",
    "league_tables",
    "historical_matches",
    "head_to_head",
    "feature_store",
    "prediction_logs",
    "bet_slips",
    "calibration_state",
]

SQLITE_CREATE_STATEMENTS: List[str] = [
    """
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        email VARCHAR NOT NULL UNIQUE,
        username VARCHAR NOT NULL UNIQUE,
        phone_number VARCHAR,
        password_hash VARCHAR NOT NULL,
        bankroll FLOAT NOT NULL DEFAULT 1000000.0,
        subscription_tier VARCHAR NOT NULL DEFAULT 'free',
        subscription_expiry DATETIME,
        daily_tips_used INTEGER NOT NULL DEFAULT 0,
        daily_reset_date DATETIME DEFAULT CURRENT_TIMESTAMP,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        is_admin BOOLEAN NOT NULL DEFAULT 0,
        personality_mode VARCHAR NOT NULL DEFAULT 'PROFESSIONAL',
        locale VARCHAR NOT NULL DEFAULT 'NG'
    );
    """,
    "CREATE INDEX IF NOT EXISTS ix_users_email ON users(email);",
    "CREATE INDEX IF NOT EXISTS ix_users_username ON users(username);",
    "CREATE INDEX IF NOT EXISTS ix_users_phone_number ON users(phone_number);",
    """
    CREATE TABLE IF NOT EXISTS authorized_devices (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        device_fingerprint VARCHAR NOT NULL,
        device_name VARCHAR,
        ip_address VARCHAR,
        last_used DATETIME DEFAULT CURRENT_TIMESTAMP,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        is_active BOOLEAN NOT NULL DEFAULT 1
    );
    """,
    "CREATE INDEX IF NOT EXISTS ix_authorized_devices_user_id ON authorized_devices(user_id);",
    """
    CREATE TABLE IF NOT EXISTS league_tables (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        league_id VARCHAR NOT NULL,
        team_name VARCHAR NOT NULL,
        position INTEGER NOT NULL,
        played INTEGER NOT NULL,
        wins INTEGER NOT NULL,
        draws INTEGER NOT NULL,
        losses INTEGER NOT NULL,
        goals_for INTEGER NOT NULL,
        goals_against INTEGER NOT NULL,
        goal_difference INTEGER NOT NULL,
        points INTEGER NOT NULL,
        last_5_form VARCHAR NOT NULL,
        home_played INTEGER NOT NULL DEFAULT 0,
        home_wins INTEGER NOT NULL DEFAULT 0,
        home_draws INTEGER NOT NULL DEFAULT 0,
        home_losses INTEGER NOT NULL DEFAULT 0,
        home_goals_for INTEGER NOT NULL DEFAULT 0,
        home_goals_against INTEGER NOT NULL DEFAULT 0,
        away_played INTEGER NOT NULL DEFAULT 0,
        away_wins INTEGER NOT NULL DEFAULT 0,
        away_draws INTEGER NOT NULL DEFAULT 0,
        away_losses INTEGER NOT NULL DEFAULT 0,
        away_goals_for INTEGER NOT NULL DEFAULT 0,
        away_goals_against INTEGER NOT NULL DEFAULT 0,
        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        home_clean_sheet_pct FLOAT NOT NULL DEFAULT 0.0,
        away_clean_sheet_pct FLOAT NOT NULL DEFAULT 0.0,
        home_failed_to_score_pct FLOAT NOT NULL DEFAULT 0.0,
        away_failed_to_score_pct FLOAT NOT NULL DEFAULT 0.0,
        home_corners_avg FLOAT,
        away_corners_avg FLOAT,
        home_cards_avg FLOAT,
        away_cards_avg FLOAT,
        xg_for_home FLOAT NOT NULL DEFAULT 0.0,
        xg_against_home FLOAT NOT NULL DEFAULT 0.0,
        xg_for_away FLOAT NOT NULL DEFAULT 0.0,
        xg_against_away FLOAT NOT NULL DEFAULT 0.0
    );
    """,
    "CREATE INDEX IF NOT EXISTS ix_league_tables_league_id ON league_tables(league_id);",
    "CREATE INDEX IF NOT EXISTS ix_league_tables_team_name ON league_tables(team_name);",
    """
    CREATE TABLE IF NOT EXISTS historical_matches (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        external_id VARCHAR NOT NULL UNIQUE,
        home_team VARCHAR NOT NULL,
        away_team VARCHAR NOT NULL,
        home_logo VARCHAR,
        away_logo VARCHAR,
        home_score INTEGER,
        away_score INTEGER,
        league_id VARCHAR NOT NULL,
        match_date DATETIME NOT NULL,
        home_odds FLOAT NOT NULL DEFAULT 2.0,
        away_odds FLOAT NOT NULL DEFAULT 3.5,
        draw_odds FLOAT NOT NULL DEFAULT 3.2,
        venue VARCHAR,
        status VARCHAR NOT NULL DEFAULT 'scheduled',
        home_possession_avg FLOAT NOT NULL DEFAULT 50.0,
        away_possession_avg FLOAT NOT NULL DEFAULT 50.0,
        home_shots_per_game FLOAT NOT NULL DEFAULT 12.0,
        away_shots_per_game FLOAT NOT NULL DEFAULT 12.0,
        home_shots_conceded_per_game FLOAT NOT NULL DEFAULT 12.0,
        away_shots_conceded_per_game FLOAT NOT NULL DEFAULT 12.0,
        home_home_scoring_rate FLOAT NOT NULL DEFAULT 0.75,
        away_away_scoring_rate FLOAT NOT NULL DEFAULT 0.65,
        home_home_conceding_rate FLOAT NOT NULL DEFAULT 0.60,
        away_away_conceding_rate FLOAT NOT NULL DEFAULT 0.70,
        home_recent_goals_scored TEXT NOT NULL DEFAULT '[0,0,0,0,0]',
        away_recent_goals_scored TEXT NOT NULL DEFAULT '[0,0,0,0,0]',
        home_recent_goals_conceded TEXT NOT NULL DEFAULT '[0,0,0,0,0]',
        away_recent_goals_conceded TEXT NOT NULL DEFAULT '[0,0,0,0,0]',
        home_league_position INTEGER,
        away_league_position INTEGER,
        home_goals_for_season INTEGER,
        away_goals_for_season INTEGER,
        home_goals_against_season INTEGER,
        away_goals_against_season INTEGER,
        home_corners FLOAT NOT NULL DEFAULT 5.0,
        away_corners FLOAT NOT NULL DEFAULT 5.0,
        home_cards FLOAT NOT NULL DEFAULT 2.0,
        away_cards FLOAT NOT NULL DEFAULT 2.0,
        home_penalties INTEGER NOT NULL DEFAULT 0,
        away_penalties INTEGER NOT NULL DEFAULT 0,
        source_classification VARCHAR DEFAULT 'unverified',
        provider VARCHAR DEFAULT 'manual',
        provider_fixture_id VARCHAR,
        provider_competition_id VARCHAR,
        home_team_id VARCHAR,
        away_team_id VARCHAR,
        provider_status VARCHAR,
        provider_updated_at DATETIME,
        synced_at DATETIME,
        raw_payload TEXT
    );
    """,
    "CREATE INDEX IF NOT EXISTS ix_historical_matches_external_id ON historical_matches(external_id);",
    "CREATE INDEX IF NOT EXISTS ix_historical_matches_home_team ON historical_matches(home_team);",
    "CREATE INDEX IF NOT EXISTS ix_historical_matches_away_team ON historical_matches(away_team);",
    "CREATE INDEX IF NOT EXISTS ix_historical_matches_league_id ON historical_matches(league_id);",
    "CREATE INDEX IF NOT EXISTS ix_historical_matches_provider_fixture_id ON historical_matches(provider_fixture_id);",
    """
    CREATE TABLE IF NOT EXISTS head_to_head (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        home_team VARCHAR NOT NULL,
        away_team VARCHAR NOT NULL,
        match_date DATETIME NOT NULL,
        home_score INTEGER NOT NULL,
        away_score INTEGER NOT NULL,
        league VARCHAR NOT NULL,
        home_scored BOOLEAN NOT NULL DEFAULT 1,
        away_scored BOOLEAN NOT NULL DEFAULT 1,
        venue VARCHAR
    );
    """,
    "CREATE INDEX IF NOT EXISTS ix_head_to_head_home_team ON head_to_head(home_team);",
    "CREATE INDEX IF NOT EXISTS ix_head_to_head_away_team ON head_to_head(away_team);",
    """
    CREATE TABLE IF NOT EXISTS feature_store (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        match_id VARCHAR NOT NULL,
        features VARCHAR NOT NULL,
        label INTEGER NOT NULL,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP
    );
    """,
    "CREATE INDEX IF NOT EXISTS ix_feature_store_match_id ON feature_store(match_id);",
    """
    CREATE TABLE IF NOT EXISTS prediction_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        prediction_id VARCHAR NOT NULL UNIQUE,
        endpoint VARCHAR NOT NULL,
        home_team VARCHAR NOT NULL,
        away_team VARCHAR NOT NULL,
        match_date DATETIME DEFAULT CURRENT_TIMESTAMP,
        fixture_json TEXT NOT NULL,
        raw_probs_json TEXT NOT NULL,
        market_probs_json TEXT,
        processed BOOLEAN NOT NULL DEFAULT 0,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        sub_strategies_json TEXT,
        confidence_percent FLOAT,
        criteria_breakdown_json TEXT,
        playbook_adjustments_applied BOOLEAN NOT NULL DEFAULT 0,
        outcome VARCHAR,
        actual_home_score INTEGER,
        actual_away_score INTEGER,
        unit_return FLOAT,
        settled_at DATETIME,
        feedback_notes TEXT,
        source_classification VARCHAR DEFAULT 'unverified',
        provider_fixture_id VARCHAR,
        model_version VARCHAR DEFAULT 'v2.1'
    );
    """,
    "CREATE INDEX IF NOT EXISTS ix_prediction_logs_prediction_id ON prediction_logs(prediction_id);",
    "CREATE INDEX IF NOT EXISTS ix_prediction_logs_endpoint ON prediction_logs(endpoint);",
    "CREATE INDEX IF NOT EXISTS ix_prediction_logs_provider_fixture_id ON prediction_logs(provider_fixture_id);",
    """
    CREATE TABLE IF NOT EXISTS bet_slips (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        slip_id VARCHAR NOT NULL UNIQUE,
        user_id INTEGER NOT NULL,
        selections_json TEXT NOT NULL,
        total_odds FLOAT NOT NULL,
        stake FLOAT NOT NULL,
        potential_payout FLOAT NOT NULL,
        status VARCHAR NOT NULL DEFAULT 'pending',
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        settled_at DATETIME
    );
    """,
    "CREATE INDEX IF NOT EXISTS ix_bet_slips_slip_id ON bet_slips(slip_id);",
    "CREATE INDEX IF NOT EXISTS ix_bet_slips_user_id ON bet_slips(user_id);",
    """
    CREATE TABLE IF NOT EXISTS calibration_state (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        endpoint VARCHAR NOT NULL UNIQUE,
        total_predictions INTEGER NOT NULL DEFAULT 0,
        wins INTEGER NOT NULL DEFAULT 0,
        losses INTEGER NOT NULL DEFAULT 0,
        pushes INTEGER NOT NULL DEFAULT 0,
        cumulative_roi FLOAT NOT NULL DEFAULT 0.0,
        confidence_multiplier FLOAT NOT NULL DEFAULT 1.0,
        edge_threshold_adjustment FLOAT NOT NULL DEFAULT 0.0,
        last_updated DATETIME DEFAULT CURRENT_TIMESTAMP
    );
    """,
    "CREATE INDEX IF NOT EXISTS ix_calibration_state_endpoint ON calibration_state(endpoint);",
]


def _sqlite_to_postgres_ddl(stmt: str) -> str:
    pg = stmt.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "SERIAL PRIMARY KEY")
    pg = pg.replace("DATETIME DEFAULT CURRENT_TIMESTAMP", "TIMESTAMP DEFAULT NOW()")
    pg = pg.replace("DATETIME", "TIMESTAMP")
    pg = pg.replace("FLOAT", "DOUBLE PRECISION")
    pg = pg.replace("BOOLEAN NOT NULL DEFAULT 1", "BOOLEAN NOT NULL DEFAULT TRUE")
    pg = pg.replace("BOOLEAN NOT NULL DEFAULT 0", "BOOLEAN NOT NULL DEFAULT FALSE")
    return pg


POSTGRES_CREATE_STATEMENTS: List[str] = [_sqlite_to_postgres_ddl(s) for s in SQLITE_CREATE_STATEMENTS]


def upgrade_sqlite(db_path: Path) -> bool:
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.cursor()
        for stmt in SQLITE_CREATE_STATEMENTS:
            try:
                cur.execute(stmt)
            except sqlite3.OperationalError as exc:
                if stmt.strip().upper().startswith("CREATE INDEX") and "no such column" in str(exc).lower():
                    logger.warning("Skipping legacy index creation (%s): %s", stmt.strip(), exc)
                else:
                    raise
        conn.commit()
        return True
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def downgrade_sqlite(db_path: Path) -> bool:
    """Baseline migration downgrade is a safe no-op to prevent accidental data destruction."""
    logger.info("Migration 001 downgrade is a no-op to preserve baseline tables.")
    return True


async def upgrade_postgres(async_conn) -> bool:
    from sqlalchemy import text
    for stmt in POSTGRES_CREATE_STATEMENTS:
        await async_conn.execute(text(stmt))
    return True


async def downgrade_postgres(async_conn) -> bool:
    logger.info("Migration 001 downgrade is a no-op to preserve baseline tables.")
    return True
