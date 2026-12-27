import asyncio
import pytest
import json
from unittest.mock import patch, AsyncMock
from datetime import datetime, timezone
from httpx import AsyncClient, ASGITransport
from sqlalchemy import select, text

from main import (
    app,
    config,
    AsyncSessionLocal,
    HistoricalMatch,
    PredictionLog,
    calendar_slate_cache,
    purge_synthetic_records_on_startup,
    _fetch_date_with_raw_cache,
)
from football_ingestion import FootballDataService, ProviderResult, LiveFixtureItem


@pytest.mark.asyncio
async def test_parallel_empty_fixture_fetches_share_one_retry_result():
    target_date = "2099-01-01"
    cache_key = f"raw_prov:{target_date}"
    calendar_slate_cache.delete(cache_key)
    calls = 0

    class IntermittentProvider:
        async def fetch_live_fixtures_with_provenance(self, requested_date):
            nonlocal calls
            calls += 1
            await asyncio.sleep(0.01)
            if calls == 1:
                return ProviderResult(
                    success=True,
                    status_code=200,
                    error_code="NO_MATCHES",
                    user_message="No fixtures returned.",
                )
            return ProviderResult(
                success=False,
                status_code=503,
                error_code="PROVIDER_UNAVAILABLE",
                user_message="Provider retry failed.",
            )

    try:
        results = await asyncio.gather(
            _fetch_date_with_raw_cache(IntermittentProvider(), target_date),
            _fetch_date_with_raw_cache(IntermittentProvider(), target_date),
        )
        assert calls == 2
        assert all(not result.success for result in results)
        assert all(result.error_code == "PROVIDER_UNAVAILABLE" for result in results)
    finally:
        calendar_slate_cache.delete(cache_key)


@pytest.mark.asyncio
async def test_ambiguous_provider_403_does_not_claim_credits_exhausted():
    """
    Forensic Verification:
    A generic 403 lists several possible causes. The app must not tell the user that
    credits are exhausted unless the provider confirms that specific cause.
    """
    service = FootballDataService(api_key="mock_key_test", base_url="https://live-football-api.com/api/v1")
    
    mock_403_body = json.dumps({
        "success": False,
        "message": "Access denied. Possible reasons: Invalid key, insufficient credits, daily limit exceeded, or inactive account."
    })
    
    mock_resp = AsyncMock()
    mock_resp.status = 403
    mock_resp.text = AsyncMock(return_value=mock_403_body)
    mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
    mock_resp.__aexit__ = AsyncMock(return_value=None)
    
    with patch("aiohttp.ClientSession.get", return_value=mock_resp):
        res = await service.fetch_live_fixtures_with_provenance("2026-11-24")
        
        assert res.success is False
        assert res.status_code == 403
        assert res.error_code == "PROVIDER_ACCESS_DENIED"
        assert "Credits are not confirmed exhausted" in res.user_message
        assert res.matches == []
        assert len(res.matches) == 0


@pytest.mark.asyncio
async def test_calendar_daily_slate_reports_ambiguous_provider_access_denial(monkeypatch):
    """
    Executive Directive Verification:
    The calendar daily slate endpoint must return honest error metadata and ZERO matches
    when the provider returns an ambiguous access denial. It MUST NOT fall back to database records.
    """
    calendar_slate_cache.clear()
    monkeypatch.setattr(config, "FOOTBALL_API_KEY", "mock_test_provider_key_1234567890")
    
    mock_403_body = json.dumps({
        "success": False,
        "message": "Access denied. Possible reasons: Invalid key, insufficient credits, daily limit exceeded, or inactive account."
    })
    mock_resp = AsyncMock()
    mock_resp.status = 403
    mock_resp.text = AsyncMock(return_value=mock_403_body)
    mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
    mock_resp.__aexit__ = AsyncMock(return_value=None)
    
    transport = ASGITransport(app=app)
    with patch("aiohttp.ClientSession.get", return_value=mock_resp):
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            resp = await client.get("/api/calendar/daily-slate?date=2026-11-24")
            assert resp.status_code == 200
            data = resp.json()
            
            assert data["status"] == "error"
            assert data["provider_status"] == "error"
            assert data["provider_error_code"] == "PROVIDER_ACCESS_DENIED"
            assert "Credits are not confirmed exhausted" in data["provider_message"]
            assert data["total_fixtures"] == 0
            assert data["matches_count"] == 0
            assert data["matches"] == []


@pytest.mark.asyncio
async def test_database_is_never_used_as_fallback_for_daily_slate():
    """
    Strict Database Separation:
    Even if synthetic or residual fixtures exist in historical_matches,
    /api/calendar/daily-slate must NEVER read or serve them.
    """
    calendar_slate_cache.clear()
    target_date = "2026-11-29"
    fake_ext_id = "ext_test_fabricated_fixture_99"

    async with AsyncSessionLocal() as session:
        # Insert a deliberate fake record
        session.add(HistoricalMatch(
            external_id=fake_ext_id,
            home_team="Fake United",
            away_team="Fabricated FC",
            league_id="PL",
            match_date=datetime.fromisoformat(f"{target_date} 20:00:00"),
            home_odds=1.50,
            draw_odds=4.00,
            away_odds=6.00,
            status="scheduled",
            source_classification="provider_verified",
            provider="test-fabricator"
        ))
        await session.commit()

    # Provider returns an ambiguous access denial
    mock_403_body = json.dumps({
        "success": False,
        "message": "Access denied. Possible reasons: Invalid key, insufficient credits, daily limit exceeded, or inactive account."
    })
    mock_resp = AsyncMock()
    mock_resp.status = 403
    mock_resp.text = AsyncMock(return_value=mock_403_body)
    mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
    mock_resp.__aexit__ = AsyncMock(return_value=None)

    try:
        transport = ASGITransport(app=app)
        with patch("aiohttp.ClientSession.get", return_value=mock_resp):
            async with AsyncClient(transport=transport, base_url="http://testserver") as client:
                resp = await client.get(f"/api/calendar/daily-slate?date={target_date}")
                assert resp.status_code == 200
                data = resp.json()

                # Verify NO fake match from DB is returned!
                assert data["status"] == "error"
                assert data["matches"] == []
                assert not any(m.get("external_id") == fake_ext_id for m in data.get("matches", []))
    finally:
        # Clean up test row
        async with AsyncSessionLocal() as session:
            await session.execute(text(f"DELETE FROM historical_matches WHERE external_id = '{fake_ext_id}'"))
            await session.commit()


@pytest.mark.asyncio
async def test_startup_purge_permanently_cleans_synthetic_rows():
    """
    Production Hardening Verification:
    Startup purge routine removes all synthetic, ext_, SYN-, and auto_ records from persistent storage.
    """
    async with AsyncSessionLocal() as session:
        # Seed test synthetic matches
        session.add(HistoricalMatch(
            external_id="ext_pl_test_fake_001",
            home_team="Team A",
            away_team="Team B",
            league_id="PL",
            match_date=datetime(2026, 11, 24, 20, 0, tzinfo=timezone.utc),
            status="scheduled",
            source_classification="seed"
        ))
        session.add(HistoricalMatch(
            external_id="SYN-TEST-999",
            home_team="Team C",
            away_team="Team D",
            league_id="PD",
            match_date=datetime(2026, 11, 24, 21, 0, tzinfo=timezone.utc),
            status="scheduled",
            source_classification="unverified"
        ))
        await session.commit()

        # Run startup purge
        await purge_synthetic_records_on_startup(session)

        # Verify rows were deleted
        res1 = await session.execute(select(HistoricalMatch).where(HistoricalMatch.external_id == "ext_pl_test_fake_001"))
        assert res1.scalar_one_or_none() is None

        res2 = await session.execute(select(HistoricalMatch).where(HistoricalMatch.external_id == "SYN-TEST-999"))
        assert res2.scalar_one_or_none() is None


@pytest.mark.asyncio
async def test_authentic_provider_fixtures_render_but_block_unverified_predictions():
    """
    End-to-End Positive Provenance:
    When the provider successfully returns authentic fixtures with genuine IDs,
    the slate renders them, but one fixture without verified form cannot produce a pick.
    """
    calendar_slate_cache.clear()
    
    genuine_matches = [
        {
            "id": "genuine_prov_fixture_101",
            "date": "2026-11-24",
            "kickoff": "20:00",
            "status": "NS",
            "home": {"id": "1", "name": "Arsenal", "score": None, "logo": "https://example.com/ars.png"},
            "away": {"id": "2", "name": "Chelsea", "score": None, "logo": "https://example.com/che.png"},
            "league": {"id": "39", "name": "Premier League", "country": "England"},
            "odds": {"home": 1.90, "draw": 3.50, "away": 4.10}
        }
    ]
    
    mock_200_body = json.dumps({
        "success": True,
        "credits_remaining": 850,
        "data": {
            "matches": genuine_matches
        }
    })
    
    mock_resp = AsyncMock()
    mock_resp.status = 200
    mock_resp.text = AsyncMock(return_value=mock_200_body)
    mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
    mock_resp.__aexit__ = AsyncMock(return_value=None)
    
    transport = ASGITransport(app=app)
    with patch("aiohttp.ClientSession.get", return_value=mock_resp):
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            resp = await client.get("/api/calendar/daily-slate?date=2026-11-24")
            assert resp.status_code == 200
            data = resp.json()
            
            assert data["status"] == "ok"
            assert data["provider_status"] == "ok"
            assert data["total_fixtures"] == 1
            assert len(data["matches"]) == 1
            
            card = data["matches"][0]
            assert card["external_id"] == "genuine_prov_fixture_101"
            assert card["home_team"] == "Arsenal"
            assert card["away_team"] == "Chelsea"
            assert card["is_synthetic"] is False
            assert "top_tip" in card
            assert card["prediction_eligible"] is False
            assert card["prediction_status"] == "BLOCKED"
            assert card["top_prob"] is None


@pytest.mark.asyncio
async def test_retry_bypasses_cache_and_errors_are_not_cached():
    """
    Verification of Retry & Cache-Busting:
    1. A provider error must NOT be cached in calendar_slate_cache.
    2. Calling with refresh=True forcefully re-queries the provider.
    3. If credits are replenished on retry, the authentic matches return immediately.
    """
    calendar_slate_cache.clear()
    target_date = "2026-11-25"

    # Step 1: Simulate 403 insufficient credits
    mock_403_body = json.dumps({
        "success": False,
        "message": "Access denied. Possible reasons: Invalid key, insufficient credits."
    })
    mock_resp_403 = AsyncMock()
    mock_resp_403.status = 403
    mock_resp_403.text = AsyncMock(return_value=mock_403_body)
    mock_resp_403.__aenter__ = AsyncMock(return_value=mock_resp_403)
    mock_resp_403.__aexit__ = AsyncMock(return_value=None)

    transport = ASGITransport(app=app)
    with patch("aiohttp.ClientSession.get", return_value=mock_resp_403):
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            resp1 = await client.get(f"/api/calendar/daily-slate?date={target_date}")
            assert resp1.status_code == 200
            assert resp1.json()["status"] == "error"

    # Verify error payload was NOT cached
    cache_key = f"slate:{target_date}:all:p1:l100"
    assert calendar_slate_cache.get(cache_key) is None

    # Step 2: Now simulate replenished credits on user clicking "Retry Provider"
    genuine_matches = [
        {
            "id": "replenished_match_77",
            "date": target_date,
            "kickoff": "19:00",
            "status": "NS",
            "home": {"id": "10", "name": "Real Madrid", "score": None},
            "away": {"id": "20", "name": "Barcelona", "score": None},
            "league": {"id": "140", "name": "La Liga", "country": "Spain"},
            "odds": {"home": 2.10, "draw": 3.40, "away": 3.20}
        }
    ]
    mock_200_body = json.dumps({
        "success": True,
        "credits_remaining": 500,
        "data": {"matches": genuine_matches}
    })
    mock_resp_200 = AsyncMock()
    mock_resp_200.status = 200
    mock_resp_200.text = AsyncMock(return_value=mock_200_body)
    mock_resp_200.__aenter__ = AsyncMock(return_value=mock_resp_200)
    mock_resp_200.__aexit__ = AsyncMock(return_value=None)

    with patch("aiohttp.ClientSession.get", return_value=mock_resp_200):
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            resp2 = await client.get(f"/api/calendar/daily-slate?date={target_date}&refresh=true")
            assert resp2.status_code == 200
            data2 = resp2.json()
            assert data2["status"] == "ok"
            assert data2["total_fixtures"] == 1
            assert data2["matches"][0]["external_id"] == "replenished_match_77"


@pytest.mark.asyncio
async def test_dashboard_stats_never_pulls_past_matches_as_today_fixtures():
    """
    Verification of Dashboard Stats Integrity:
    Dashboard endpoint must not select past historical matches to represent today's fixtures.
    """
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.get("/api/dashboard/stats")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "success"
        # Since no future fixtures have been ingested from provider yet, sample_fixtures must be empty
        assert isinstance(data["sample_fixtures"], list)
        for f in data["sample_fixtures"]:
            assert f["match_date"] is not None
            # Every sample fixture must be scheduled for today or the future, never in the past
            today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            assert f["match_date"][:10] >= today_str


@pytest.mark.asyncio
async def test_incomplete_lagos_date_does_not_publish_partial_slate(monkeypatch):
    import main
    failure = ProviderResult(success=False, status_code=503, error_code="PROVIDER_DOWN")

    async def fetch(service, day, refresh=False):
        if day == "2099-02-01":
            return failure
        return ProviderResult(success=True, matches=[{"id": 123456}])

    monkeypatch.setattr(main, "_fetch_date_with_raw_cache", fetch)
    result, fixtures = await main._fetch_fixtures_for_lagos_date(FootballDataService(), "2099-02-02")
    assert result is failure and fixtures == []
