import asyncio

import pytest

from football_ingestion import FootballDataService
from team_form_integrity_service import LiveFootballHistoryClient


@pytest.mark.asyncio
@pytest.mark.parametrize("first_kind", ["fixture", "history"])
async def test_production_429_stops_queued_fixture_and_history_calls(monkeypatch, first_kind):
    monkeypatch.delenv("SPORTYMILL_STAGING_PREFLIGHT", raising=False)
    key = "offline-provider-credential"
    entered = asyncio.Event()
    release = asyncio.Event()
    calls = []

    class MockResponse:
        status = 429
        headers = {"Retry-After": "120"}

        async def __aenter__(self):
            entered.set()
            await release.wait()
            return self

        async def __aexit__(self, *args):
            return None

        async def text(self):
            return '{"success": false, "message": "Rate limited"}'

    class MockSession:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        def get(self, url, **kwargs):
            calls.append(url.split("?")[0])
            assert not kwargs["allow_redirects"]
            return MockResponse()

    monkeypatch.setattr("aiohttp.ClientSession", MockSession)

    async def fixture():
        result = await FootballDataService(api_key=key).fetch_live_fixtures_with_provenance("2026-12-30")
        return result.status_code, result.error_code

    async def history():
        result = await LiveFootballHistoryClient(api_key=key)._request_json("/team_matches?team_id=12")
        return result["status_code"], result["error_code"]

    first = asyncio.create_task((fixture if first_kind == "fixture" else history)())
    await entered.wait()
    pending = [asyncio.create_task(fn()) for fn in (fixture, history, fixture, history)]
    await asyncio.sleep(0)
    assert len(calls) == 1
    release.set()
    assert await asyncio.gather(first, *pending) == [(429, "RATE_LIMITED")] * 5
    assert await fixture() == await history() == (429, "RATE_LIMITED")
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_rate_limited_candidate_scan_is_not_cached_as_empty(monkeypatch):
    import main
    from fastapi import HTTPException
    from football_ingestion import ProviderResult

    cache = {}
    monkeypatch.setattr(main, "_candidate_cache", cache)

    async def limited(*args, **kwargs):
        return ProviderResult(success=False, status_code=429, error_code="RATE_LIMITED"), []

    monkeypatch.setattr(main, "_fetch_fixtures_for_lagos_date", limited)
    with pytest.raises(HTTPException, match="rate-limited") as error:
        await main.get_all_candidate_bets(None, None)
    assert error.value.status_code == 503
    assert not cache
