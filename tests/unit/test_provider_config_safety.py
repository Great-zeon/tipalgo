"""Regression checks that missing credentials never activate a live provider."""

import os
import subprocess
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]


def test_missing_provider_key_does_not_enable_embedded_fallback(tmp_path):
    env = os.environ.copy()
    env["FOOTBALL_API_KEY"] = ""
    env["DATABASE_PATH"] = str(tmp_path / "isolated.sqlite3")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    result = subprocess.run(
        [sys.executable, "-c", "import main; assert main.config.FOOTBALL_API_KEY == ''; print('unconfigured')"],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().endswith("unconfigured")


@pytest.mark.asyncio
async def test_empty_key_disables_fixture_and_history_provider_calls(monkeypatch):
    monkeypatch.delenv("FOOTBALL_API_KEY", raising=False)
    monkeypatch.delenv("LIVE_FOOTBALL_API_KEY", raising=False)

    from football_ingestion import FootballDataService
    from team_form_integrity_service import LiveFootballHistoryClient

    fixture_service = FootballDataService()
    history_client = LiveFootballHistoryClient()
    assert fixture_service.api_key == ""
    assert fixture_service.is_configured is False
    assert history_client.api_key == ""

    result = await fixture_service.fetch_live_fixtures_with_provenance("2026-12-08")
    assert result.success is False
    assert result.error_code == "AUTH_FAILURE"
