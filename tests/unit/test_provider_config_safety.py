"""Regression checks that missing credentials never activate a live provider."""

import os
import subprocess
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]


def test_missing_provider_key_uses_restored_live_football_fallback(tmp_path):
    env = os.environ.copy()
    env["FOOTBALL_API_KEY"] = ""
    env["LIVE_FOOTBALL_API_KEY"] = ""
    env["DATABASE_PATH"] = str(tmp_path / "isolated.sqlite3")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import main; from provider_credentials import LEGACY_ACTIVE_LFA_KEY; "
            "from football_ingestion import FootballDataService; "
            "from team_form_integrity_service import LiveFootballHistoryClient; "
            "assert main.config.FOOTBALL_API_KEY == LEGACY_ACTIVE_LFA_KEY; "
            "assert FootballDataService().api_key == LEGACY_ACTIVE_LFA_KEY; "
            "assert LiveFootballHistoryClient().api_key == LEGACY_ACTIVE_LFA_KEY; "
            "print('shared fallback selected')",
        ],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().endswith("shared fallback selected")


def test_established_football_key_wins_over_alias_for_fixture_and_history_clients(tmp_path):
    env = os.environ.copy()
    env["FOOTBALL_API_BASE"] = "https://live-football-api.com/api/v1"
    env["FOOTBALL_API_KEY"] = "established_provider_key_123456"
    env["LIVE_FOOTBALL_API_KEY"] = "other_alias_key_654321"
    env["DATABASE_PATH"] = str(tmp_path / "isolated.sqlite3")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import main; from football_ingestion import FootballDataService; "
            "from team_form_integrity_service import LiveFootballHistoryClient; "
            "assert main.config.FOOTBALL_API_KEY == 'established_provider_key_123456'; "
            "assert FootballDataService().api_key == 'established_provider_key_123456'; "
            "assert LiveFootballHistoryClient().api_key == 'established_provider_key_123456'; "
            "print('established key priority preserved')",
        ],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().endswith("established key priority preserved")


def test_live_football_key_alias_is_fallback_when_established_key_is_missing(tmp_path):
    env = os.environ.copy()
    env["FOOTBALL_API_BASE"] = "https://live-football-api.com/api/v1"
    env["FOOTBALL_API_KEY"] = ""
    env["LIVE_FOOTBALL_API_KEY"] = "provider_specific_test_key_123456"
    env["DATABASE_PATH"] = str(tmp_path / "isolated.sqlite3")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import main; from football_ingestion import FootballDataService; "
            "from team_form_integrity_service import LiveFootballHistoryClient; "
            "assert main.config.FOOTBALL_API_KEY == 'provider_specific_test_key_123456'; "
            "assert FootballDataService().api_key == 'provider_specific_test_key_123456'; "
            "assert LiveFootballHistoryClient().api_key == 'provider_specific_test_key_123456'; "
            "print('alias fallback selected')",
        ],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().endswith("alias fallback selected")


def test_live_football_key_is_not_used_for_api_sports(tmp_path):
    env = os.environ.copy()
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
async def test_missing_env_keys_resolve_to_shared_fallback_without_network_calls(monkeypatch):
    monkeypatch.delenv("FOOTBALL_API_KEY", raising=False)
    monkeypatch.delenv("LIVE_FOOTBALL_API_KEY", raising=False)

    from football_ingestion import FootballDataService
    from provider_credentials import LEGACY_ACTIVE_LFA_KEY
    from team_form_integrity_service import LiveFootballHistoryClient

    fixture_service = FootballDataService()
    history_client = LiveFootballHistoryClient()
    assert fixture_service.api_key == LEGACY_ACTIVE_LFA_KEY
    assert fixture_service.is_configured is True
    assert history_client.api_key == LEGACY_ACTIVE_LFA_KEY
