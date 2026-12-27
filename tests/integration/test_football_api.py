import pytest
import asyncio
import os
from datetime import date
from unittest.mock import patch, MagicMock
from football_ingestion import FootballDataService

@pytest.mark.asyncio
async def test_api_service_unconfigured():
    """Verify that unconfigured service returns empty results safely without crashing."""
    service = FootballDataService(api_key="", base_url="https://v3.football.api-sports.io")
    assert service.is_configured is False
    
    fixtures = await service.fetch_live_fixtures_by_date("2026-10-14")
    assert fixtures == []
    
    odds = await service.fetch_live_odds_by_date("2026-10-14")
    assert odds == {}
    
    standings = await service.fetch_standings("PL", 2024)
    assert standings is None

@pytest.mark.asyncio
async def test_api_service_timeout_handling():
    """Verify that HTTP timeout is caught and returns empty list safely."""
    service = FootballDataService(api_key="dummy_key_for_test")
    assert service.is_configured is True
    
    # Mock aiohttp ClientSession to raise asyncio.TimeoutError
    with patch("aiohttp.ClientSession.get", side_effect=asyncio.TimeoutError("Connection timed out")):
        fixtures = await service.fetch_live_fixtures_by_date("2026-10-14")
        assert fixtures == []
        
        odds = await service.fetch_live_odds_by_date("2026-10-14")
        assert odds == {}

@pytest.mark.asyncio
async def test_api_service_rate_limit_429():
    """Verify that HTTP 429 rate limit returns empty safely."""
    service = FootballDataService(api_key="dummy_key_for_test")
    
    mock_resp = MagicMock()
    mock_resp.status = 429
    
    class MockContextManager:
        async def __aenter__(self):
            return mock_resp
        async def __aexit__(self, exc_type, exc_val, exc_tb):
            pass

    with patch("aiohttp.ClientSession.get", return_value=MockContextManager()):
        fixtures = await service.fetch_live_fixtures_by_date("2026-10-14")
        assert fixtures == []

@pytest.mark.asyncio
async def test_api_service_server_error_500():
    """Verify that HTTP 500 server error returns empty safely."""
    service = FootballDataService(api_key="dummy_key_for_test")
    
    mock_resp = MagicMock()
    mock_resp.status = 500
    mock_resp.text = MagicMock(return_value=asyncio.Future())
    mock_resp.text.return_value.set_result("Internal Server Error")
    
    class MockContextManager:
        async def __aenter__(self):
            return mock_resp
        async def __aexit__(self, exc_type, exc_val, exc_tb):
            pass

    with patch("aiohttp.ClientSession.get", return_value=MockContextManager()):
        fixtures = await service.fetch_live_fixtures_by_date("2026-10-14")
        assert fixtures == []

@pytest.mark.asyncio
async def test_live_api_connectivity():
    """Run a single explicitly staged fixture lookup only after opt-in."""
    if os.getenv("SPORTYMILL_RUN_LIVE_PROVIDER_TESTS") != "1":
        pytest.skip("Set SPORTYMILL_RUN_LIVE_PROVIDER_TESTS=1 to authorize live provider calls")
    if os.getenv("SPORTYMILL_STAGING_PREFLIGHT") != "1":
        pytest.fail("Live provider tests require fail-closed staging preflight mode.")
    if os.getenv("SPORTYMILL_STAGING_LIVE_REQUESTS") != "1":
        pytest.fail("Live provider tests require explicit staging live-request authorization.")
    target_date = os.getenv("SPORTYMILL_STAGING_FIXTURE_DATE", "").strip()
    if not target_date:
        pytest.fail("Set SPORTYMILL_STAGING_FIXTURE_DATE to the approved fixture date.")
    try:
        date.fromisoformat(target_date)
    except ValueError:
        pytest.fail("SPORTYMILL_STAGING_FIXTURE_DATE must use YYYY-MM-DD.")
    service = FootballDataService()
    if not service.is_configured:
        pytest.fail("Staging provider key was not configured.")
    
    result = await service.fetch_live_fixtures_with_provenance(target_date)
    assert result.success and result.status_code == 200, (
        f"Live fixture lookup failed (HTTP {result.status_code}, {result.error_code})"
    )
    assert result.matches, "The selected staging date returned no verified fixtures."
    print(f"Verified live fixtures received: {len(result.matches)}")
