"""Regression checks that missing credentials never activate a live provider."""

import os
import subprocess
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]


def _normal_test_env():
    env = os.environ.copy()
    env.pop("SPORTYMILL_STAGING_PREFLIGHT", None)
    env.pop("SPORTYMILL_STAGING_LFA_API_KEY", None)
    env.pop("SPORTYMILL_STAGING_MAX_PROVIDER_REQUESTS", None)
    return env


def test_missing_provider_key_leaves_lfa_unconfigured(tmp_path):
    env = _normal_test_env()
    env["FOOTBALL_API_KEY"] = ""
    env["LIVE_FOOTBALL_API_KEY"] = ""
    env["DATABASE_PATH"] = str(tmp_path / "isolated.sqlite3")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import main; "
            "from football_ingestion import FootballDataService; "
            "from team_form_integrity_service import LiveFootballHistoryClient; "
            "assert main.config.FOOTBALL_API_KEY == ''; "
            "assert FootballDataService().api_key == ''; "
            "assert LiveFootballHistoryClient().api_key == ''; "
            "print('provider unconfigured')",
        ],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().endswith("provider unconfigured")


def test_lfa_prefers_provider_specific_key(tmp_path):
    env = _normal_test_env()
    env["FOOTBALL_API_BASE"] = "https://live-football-api.com/api/v1"
    env["FOOTBALL_API_KEY"] = "established_provider_key_123456"
    env["LIVE_FOOTBALL_API_KEY"] = "other_alias_key_654321"
    env["DATABASE_PATH"] = str(tmp_path / "isolated.sqlite3")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import main; "
            "from football_ingestion import FootballDataService; "
            "from team_form_integrity_service import LiveFootballHistoryClient; "
            "assert main.config.FOOTBALL_API_KEY == 'other_alias_key_654321'; "
            "assert FootballDataService().api_key == 'other_alias_key_654321'; "
            "assert LiveFootballHistoryClient().api_key == 'other_alias_key_654321'; "
            "print('provider-specific key selected')",
        ],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().endswith("provider-specific key selected")


def test_lfa_accepts_provider_specific_key(tmp_path):
    env = _normal_test_env()
    env["FOOTBALL_API_BASE"] = "https://live-football-api.com/api/v1"
    env["FOOTBALL_API_KEY"] = ""
    env["LIVE_FOOTBALL_API_KEY"] = "provider_specific_test_key_123456"
    env["DATABASE_PATH"] = str(tmp_path / "isolated.sqlite3")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import main; "
            "from football_ingestion import FootballDataService; "
            "from team_form_integrity_service import LiveFootballHistoryClient; "
            "assert main.config.FOOTBALL_API_KEY == 'provider_specific_test_key_123456'; "
            "assert FootballDataService().api_key == 'provider_specific_test_key_123456'; "
            "assert LiveFootballHistoryClient().api_key == 'provider_specific_test_key_123456'; "
            "print('provider key selected consistently')",
        ],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().endswith("provider key selected consistently")


def test_live_football_key_is_not_used_for_api_sports(tmp_path):
    env = _normal_test_env()
    env["FOOTBALL_API_BASE"] = "https://v3.football.api-sports.io"
    env["FOOTBALL_API_KEY"] = ""
    env["LIVE_FOOTBALL_API_KEY"] = "provider_specific_test_key_123456"
    env["DATABASE_PATH"] = str(tmp_path / "isolated.sqlite3")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import main; from football_ingestion import FootballDataService; "
            "assert main.config.FOOTBALL_API_KEY == ''; "
            "assert FootballDataService().api_key == ''; print('provider credentials isolated')",
        ],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().endswith("provider credentials isolated")


@pytest.mark.asyncio
async def test_missing_env_keys_leave_both_clients_unconfigured(monkeypatch):
    monkeypatch.delenv("FOOTBALL_API_KEY", raising=False)
    monkeypatch.delenv("LIVE_FOOTBALL_API_KEY", raising=False)
    monkeypatch.delenv("SPORTYMILL_STAGING_PREFLIGHT", raising=False)
    monkeypatch.delenv("SPORTYMILL_STAGING_LFA_API_KEY", raising=False)

    from football_ingestion import FootballDataService
    from team_form_integrity_service import LiveFootballHistoryClient

    fixture_service = FootballDataService()
    history_client = LiveFootballHistoryClient()
    assert fixture_service.api_key == ""
    assert fixture_service.is_configured is False
    assert history_client.api_key == ""
