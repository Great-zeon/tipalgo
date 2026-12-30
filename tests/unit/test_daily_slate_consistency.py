import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from migrations.migrator import upgrade_sqlite_all

import main
from main import app


FIXED_NOW = datetime(2026, 12, 24, 12, 0, tzinfo=ZoneInfo("Africa/Lagos"))
SLATE_DATE = "2026-12-24"


def _fixture(fixture_id, status="NS", kickoff=None, home_score=None, away_score=None):
    return SimpleNamespace(
        id=fixture_id,
        external_id=str(fixture_id),
        home_team=f"Home {fixture_id}",
        away_team=f"Away {fixture_id}",
        home_team_id=f"h-{fixture_id}",
        away_team_id=f"a-{fixture_id}",
        league_id="TEST",
        match_date=kickoff or datetime(2026, 12, 24, 16, 0, tzinfo=ZoneInfo("Africa/Lagos")),
        status=status,
        provider_status=status,
        home_score=home_score,
        away_score=away_score,
        provider_updated_at=FIXED_NOW,
        home_odds=None,
        away_odds=None,
        draw_odds=None,
    )


def _card(fixture):
    return {
        "id": fixture.id,
        "external_id": fixture.external_id,
        "home_team_id": fixture.home_team_id,
        "away_team_id": fixture.away_team_id,
        "status": fixture.status,
        "fixture_status": fixture.status,
        "match_date_utc": fixture.match_date.astimezone(timezone.utc).isoformat(),
        "home_score": fixture.home_score,
        "away_score": fixture.away_score,
        "prediction_eligible": True,
        "prediction_status": "READY",
        "readiness_reason": None,
        "top_tip": {"label": "Home Win", "prob_pct": 61, "endpoint_id": "home-win"},
        "prediction_provenance": {"probability_source": "offline-test-model"},
    }


@pytest.fixture(autouse=True)
async def clear_slate_state(monkeypatch, tmp_path):
    path = tmp_path / "slate.sqlite3"
    upgrade_sqlite_all(path)
    engine = create_async_engine(f"sqlite+aiosqlite:///{path}")
    monkeypatch.setattr(main, "AsyncSessionLocal", async_sessionmaker(engine, expire_on_commit=False))
    main.calendar_slate_cache.clear()
    main.upcoming_fixtures_cache.clear()
    main._daily_slate_generations.clear()
    monkeypatch.setattr(main, "now_lagos", lambda: FIXED_NOW)
    yield
    await engine.dispose()


@pytest.mark.asyncio
async def test_cold_initial_request_returns_evaluated_eligible_slate(monkeypatch):
    fixtures = [_fixture("cold-1")]
    calls = []

    async def fake_fetch(_service, date, refresh=False, **_kwargs):
        calls.append((date, refresh))
        return SimpleNamespace(success=True, matches=[{}], user_message="offline provider"), fixtures

    async def fake_format(items, _db, _predictor, _endpoint, **_kwargs):
        return ([_card(item) for item in items], {})

    monkeypatch.setattr(main, "_fetch_fixtures_for_lagos_date", fake_fetch)
    monkeypatch.setattr(main, "format_fixture_cards_helper", fake_format)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get(f"/api/calendar/daily-slate?date={SLATE_DATE}&endpoint=all")

    assert response.status_code == 200
    data = response.json()
    assert [item["external_id"] for item in data["matches"]] == ["cold-1"]
    assert data["matches"][0]["prediction_eligible"] is True
    assert calls == [(SLATE_DATE, False)]
    assert data["slate_version"]


@pytest.mark.asyncio
async def test_eligible_calendar_filters_before_pagination_and_reuses_evaluations(monkeypatch):
    fixtures = [_fixture(str(10000 + i), kickoff=FIXED_NOW + timedelta(hours=i + 1)) for i in range(4)]
    provider = AsyncMock(return_value=(SimpleNamespace(success=True, user_message="OK"), fixtures))
    monkeypatch.setattr(main, "_fetch_fixtures_for_lagos_date", provider)
    cards = [_card(fixture) for fixture in fixtures]
    cards[0].update(prediction_eligible=False, prediction_status="BLOCKED")
    for card, probability in zip(cards[1:], [65, 91, 82]):
        card["top_tip"] = {**card["top_tip"], "prob_pct": probability}
        card["qualified_endpoints"] = ["home-win", "over-1-5"]
        card["endpoint_tips"] = {"over-1-5": {"endpoint_id": "over-1-5", "label": "Over 1.5", "prob_pct": probability - 5}}
    evaluate = AsyncMock(return_value=(cards, {}))
    monkeypatch.setattr(main, "format_fixture_cards_helper", evaluate)

    async with main.AsyncSessionLocal() as db:
        common = dict(date=SLATE_DATE, limit=2, eligible_only=True, db=db, predictor=None)
        first = json.loads((await main.get_calendar_daily_slate(**common)).body)
        second = json.loads((await main.get_calendar_daily_slate(**common, page=2)).body)
        filtered = json.loads((await main.get_calendar_daily_slate(
            **common, markets="over-1-5", min_probability=75, sort="confidence",
        )).body)
        no_picks = json.loads((await main.get_calendar_daily_slate(
            **common, markets="over-1-5", min_probability=90,
        )).body)
    assert first["eligibility_filtered"] and first["total_fixtures"] == 3
    assert [card["external_id"] for card in first["matches"] + second["matches"]] == ["10001", "10002", "10003"]
    assert filtered["total_fixtures"] == 2
    assert [card["top_tip"]["prob_pct"] for card in filtered["matches"]] == [86, 77]
    assert all(card["top_tip"]["endpoint_id"] == "over-1-5" for card in filtered["matches"])
    assert no_picks["matches"] == [] and no_picks["total_fixtures"] == 0
    assert no_picks["dates_covered"] == [SLATE_DATE]
    assert evaluate.await_count == 1


@pytest.mark.asyncio
async def test_auckland_uses_verified_lagos_day_from_previous_provider_batch(monkeypatch):
    from football_ingestion import ProviderResult

    raw = {
        "id": 1007879, "kickoff": "04:00", "status": "NS",
        "home": {"id": 123225, "name": "Auckland"},
        "away": {"id": 17807, "name": "Adelaide Utd"},
        "league": {"id": 7590, "name": "A-League", "country": "Australia"},
    }

    async def provider(service, day, refresh=False):
        return ProviderResult(success=True, matches=[raw] if day == "2026-12-31" else [])

    monkeypatch.setattr(main, "_fetch_date_with_raw_cache", provider)
    service = SimpleNamespace(provider="live-football-api")
    _, wrong_day = await main._fetch_fixtures_for_lagos_date(service, "2026-12-31")
    _, correct_day = await main._fetch_fixtures_for_lagos_date(service, "2027-01-01")
    assert wrong_day == []
    fixture, = correct_day
    assert main.utc_to_lagos(fixture.match_date).isoformat() == "2027-01-01T05:00:00+01:00"
    assert fixture.kickoff_source.startswith("https://aleagues.com.au/")

    monkeypatch.setattr(main, "now_lagos", lambda: datetime(2026, 12, 31, 12, tzinfo=ZoneInfo("Africa/Lagos")))
    monkeypatch.setattr(main, "format_fixture_cards_helper", AsyncMock(return_value=([], {})))
    async with main.AsyncSessionLocal() as db:
        slate = json.loads((await main.get_calendar_daily_slate(
            date="next-5-days", eligible_only=True, db=db, predictor=None,
        )).body)
    assert slate["dates_covered"] == ["2027-01-01"]
    assert slate["matches"] == []


@pytest.mark.asyncio
async def test_today_prepared_page_reuses_provider_until_freshness_window_expires(monkeypatch):
    fixture = _fixture("prepared")
    payload = {"selected_date": SLATE_DATE, "matches": [_card(fixture)]}
    timestamp = main.time.time()
    provider = AsyncMock(
        return_value=(SimpleNamespace(success=True, matches=[{}], user_message="fresh"), [fixture])
    )
    monkeypatch.setattr(main, "_fetch_fixtures_for_lagos_date", provider)
    monkeypatch.setattr(main, "format_fixture_cards_helper",
                        AsyncMock(return_value=([_card(fixture)], {})))
    async with main.AsyncSessionLocal() as db:
        await main._store_prepared_calendar_page(db, SLATE_DATE, payload, timestamp)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get(f"/api/calendar/daily-slate?date={SLATE_DATE}")).json() == payload
        provider.assert_not_awaited()
        monkeypatch.setattr(main.time, "time", lambda: timestamp + main.calendar_slate_cache.ttl)
        refreshed = await client.get(f"/api/calendar/daily-slate?date={SLATE_DATE}")
    assert refreshed.json()["provider_message"] == "fresh"
    provider.assert_awaited_once()


@pytest.mark.asyncio
async def test_same_date_requests_preserve_fixture_and_eligibility_results(monkeypatch):
    fixtures = [_fixture("stable-1"), _fixture("stable-2")]
    fetch_calls = []

    async def fake_fetch(_service, date, refresh=False, **_kwargs):
        fetch_calls.append((date, refresh))
        return SimpleNamespace(success=True, matches=[{}], user_message="offline provider"), fixtures

    async def fake_format(items, _db, _predictor, _endpoint, **_kwargs):
        return ([_card(item) for item in items], {})

    monkeypatch.setattr(main, "_fetch_fixtures_for_lagos_date", fake_fetch)
    monkeypatch.setattr(main, "format_fixture_cards_helper", fake_format)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        first = (await client.get(f"/api/calendar/daily-slate?date={SLATE_DATE}")).json()
        cached = (await client.get(f"/api/calendar/daily-slate?date={SLATE_DATE}")).json()
        refreshed = (await client.get(f"/api/calendar/daily-slate?date={SLATE_DATE}&refresh=true")).json()

    def result_signature(payload):
        return (
            [(m["external_id"], m["home_team_id"], m["away_team_id"]) for m in payload["matches"]],
            [(m["prediction_eligible"], m["prediction_status"], m["readiness_reason"]) for m in payload["matches"]],
            payload["slate_version"],
        )

    assert result_signature(first) == result_signature(cached) == result_signature(refreshed)
    assert fetch_calls == [(SLATE_DATE, False), (SLATE_DATE, True)]


@pytest.mark.asyncio
async def test_genuine_fixture_or_eligibility_change_creates_new_version(monkeypatch):
    current_fixture = [_fixture("change-1")]

    async def fake_fetch(_service, _date, refresh=False, **_kwargs):
        return SimpleNamespace(success=True, matches=[{}], user_message="offline provider"), current_fixture

    async def fake_format(items, _db, _predictor, _endpoint, **_kwargs):
        cards = [_card(item) for item in items]
        if items[0].home_team_id == "h-change-2":
            cards[0]["prediction_eligible"] = False
            cards[0]["prediction_status"] = "BLOCKED"
            cards[0]["readiness_reason"] = "MISSING_VERIFIED_FORM"
        return cards, {}

    monkeypatch.setattr(main, "_fetch_fixtures_for_lagos_date", fake_fetch)
    monkeypatch.setattr(main, "format_fixture_cards_helper", fake_format)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        first = (await client.get(f"/api/calendar/daily-slate?date={SLATE_DATE}")).json()
        current_fixture[:] = [_fixture("change-1")]
        current_fixture[0].home_team_id = "h-change-2"
        changed = (await client.get(f"/api/calendar/daily-slate?date={SLATE_DATE}&refresh=true")).json()

    assert first["slate_version"] != changed["slate_version"]
    assert first["matches"][0]["prediction_eligible"] is True
    assert changed["matches"][0]["prediction_eligible"] is False


@pytest.mark.asyncio
async def test_incomplete_provider_refresh_does_not_replace_last_complete_raw_slate():
    previous = SimpleNamespace(success=True, matches=[{"id": "previous"}])
    main.calendar_slate_cache.set("raw_prov:2026-12-24", previous)

    class FailedProvider:
        async def fetch_live_fixtures_with_provenance(self, _date):
            return SimpleNamespace(success=False, matches=[], error_code="PROVIDER_UNAVAILABLE")

    result = await main._fetch_date_with_raw_cache(FailedProvider(), SLATE_DATE, refresh=True)

    assert result.success is False
    assert main.calendar_slate_cache.get("raw_prov:2026-12-24") == previous


@pytest.mark.asyncio
async def test_daily_boundary_lookup_failure_blocks_partial_fixture_population(monkeypatch):
    fixture_response = SimpleNamespace(success=True, matches=[{"id": "primary"}])
    failure = SimpleNamespace(success=False, matches=[], error_code="PROVIDER_UNAVAILABLE")

    async def fake_fetch(_service, date, refresh=False, **_kwargs):
        return fixture_response if date == SLATE_DATE else failure

    monkeypatch.setattr(main, "_fetch_date_with_raw_cache", fake_fetch)
    result, items = await main._fetch_fixtures_for_lagos_date(
        SimpleNamespace(provider="live-football-api"),
        SLATE_DATE,
    )

    assert result is failure
    assert items == []


@pytest.mark.asyncio
async def test_multi_day_partial_provider_retrieval_is_not_published(monkeypatch):
    previous = {
        "status": "ok",
        "provider_status": "ok",
        "matches": [{
            "external_id": "previous-upcoming",
            "status": "NS",
            "fixture_status": "NS",
            "match_date_utc": (FIXED_NOW + timedelta(days=2)).astimezone(timezone.utc).isoformat(),
        }],
    }
    key = "slate:upcoming:all:p1:l25"
    main.calendar_slate_cache.set(key, previous)

    async def fake_fetch(_service, date, refresh=False, **_kwargs):
        if date == SLATE_DATE:
            return SimpleNamespace(
                success=False,
                error_code="PROVIDER_UNAVAILABLE",
                user_message="Provider unavailable",
                matches=[],
            )
        return SimpleNamespace(success=True, matches=[], matches_count=0)

    monkeypatch.setattr(main, "_fetch_date_with_raw_cache", fake_fetch)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/calendar/daily-slate?date=upcoming&refresh=true")

    assert response.json()["status"] == "error"
    assert main.calendar_slate_cache.get(key) == previous


@pytest.mark.asyncio
async def test_multi_day_second_wave_failure_is_not_published(monkeypatch):
    previous = {"status": "ok", "provider_status": "ok", "matches": [{"external_id": "prior"}]}
    key = "slate:upcoming:all:p1:l25"
    main.calendar_slate_cache.set(key, previous)

    async def fake_fetch(_service, date, refresh=False, **_kwargs):
        if date == "2026-12-31":
            return SimpleNamespace(
                success=False,
                error_code="PROVIDER_UNAVAILABLE",
                user_message="Provider unavailable",
                matches=[],
            )
        return SimpleNamespace(
            success=True,
            matches=[{}] if date in {"2026-12-29", "2026-12-30"} else [],
        )

    monkeypatch.setattr(main, "_fetch_date_with_raw_cache", fake_fetch)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/calendar/daily-slate?date=upcoming&refresh=true")

    assert response.json()["status"] == "error"
    assert main.calendar_slate_cache.get(key) == previous


@pytest.mark.asyncio
async def test_failed_refresh_keeps_last_completed_response_cache(monkeypatch):
    fixture = _fixture("last-complete")
    calls = 0

    async def fake_fetch(_service, _date, refresh=False, **_kwargs):
        nonlocal calls
        calls += 1
        if refresh:
            failure = SimpleNamespace(
                success=False,
                error_code="PROVIDER_UNAVAILABLE",
                user_message="Provider unavailable",
                matches=[],
            )
            return failure, []
        return SimpleNamespace(success=True, matches=[{}], user_message="ok"), [fixture]

    async def fake_format(items, _db, _predictor, _endpoint, **_kwargs):
        return ([_card(item) for item in items], {})

    monkeypatch.setattr(main, "_fetch_fixtures_for_lagos_date", fake_fetch)
    monkeypatch.setattr(main, "format_fixture_cards_helper", fake_format)
    key = f"slate:{SLATE_DATE}:all:p1:l25"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        complete = (await client.get(f"/api/calendar/daily-slate?date={SLATE_DATE}")).json()
        failed = (await client.get(f"/api/calendar/daily-slate?date={SLATE_DATE}&refresh=true")).json()
        cached = (await client.get(f"/api/calendar/daily-slate?date={SLATE_DATE}")).json()

    assert failed["status"] == "error"
    assert cached["matches"] == complete["matches"]
    assert main.calendar_slate_cache.get(key)["matches"] == complete["matches"]
    assert calls == 2


@pytest.mark.asyncio
async def test_concurrent_refresh_cannot_publish_older_evaluation(monkeypatch):
    first_started = asyncio.Event()
    release_first = asyncio.Event()
    call_count = 0

    async def fake_fetch(_service, _date, refresh=False, **_kwargs):
        nonlocal call_count
        call_count += 1
        current = call_count
        if current == 1:
            first_started.set()
            await release_first.wait()
        fixture = _fixture(f"version-{current}")
        return SimpleNamespace(success=True, matches=[{}], user_message="offline provider"), [fixture]

    async def fake_format(items, _db, _predictor, _endpoint, **_kwargs):
        return ([_card(item) for item in items], {})

    monkeypatch.setattr(main, "_fetch_fixtures_for_lagos_date", fake_fetch)
    monkeypatch.setattr(main, "format_fixture_cards_helper", fake_format)
    url = f"/api/calendar/daily-slate?date={SLATE_DATE}&refresh=true"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        older_request = asyncio.create_task(client.get(url))
        await first_started.wait()
        newer_response = await client.get(url)
        release_first.set()
        older_response = await older_request
        cached = await client.get(f"/api/calendar/daily-slate?date={SLATE_DATE}")

    assert newer_response.json()["matches"][0]["external_id"] == "version-2"
    assert older_response.json()["matches"][0]["external_id"] == "version-1"
    assert cached.json()["matches"][0]["external_id"] == "version-2"


@pytest.mark.asyncio
async def test_today_schedule_shows_known_statuses_while_market_filter_excludes_non_actionable(monkeypatch):
    fixtures = [
        _fixture("scheduled", kickoff=FIXED_NOW + timedelta(hours=3)),
        _fixture("live", "1H", FIXED_NOW - timedelta(minutes=10), 1, 0),
        _fixture("finished", "FT", FIXED_NOW - timedelta(hours=1), 2, 1),
        _fixture("postponed", "PST", FIXED_NOW + timedelta(hours=4)),
        _fixture("cancelled", "CANC", FIXED_NOW + timedelta(hours=5)),
        _fixture("unknown", "VERIFY", FIXED_NOW + timedelta(hours=6)),
    ]

    raw = [{
        "id": str(99001 + index),
        "date": item.match_date.astimezone(timezone.utc).date().isoformat(),
        "kickoff": item.match_date.astimezone(timezone.utc).strftime("%H:%M"),
        "home": {"id": 11 + index * 2, "name": item.home_team, "score": item.home_score},
        "away": {"id": 12 + index * 2, "name": item.away_team, "score": item.away_score},
        "league": {"id": 70, "name": "Example League"},
        "status": {"status": item.status},
    } for index, item in enumerate(fixtures)]

    async def fake_raw_fetch(_service, date, refresh=False):
        return SimpleNamespace(success=True, matches=raw if date == SLATE_DATE else [],
                               user_message="offline provider", observed_at=FIXED_NOW)

    async def fake_format(items, _db, _predictor, _endpoint, **_kwargs):
        cards = [_card(item) for item in items]
        for card in cards:
            if card["external_id"] != "99001":
                card["prediction_eligible"] = False
                card["prediction_status"] = "BLOCKED"
                card["top_tip"] = {"label": "Prediction Unavailable", "endpoint_id": "gated"}
        return cards, {}

    monkeypatch.setattr(main, "_fetch_date_with_raw_cache", fake_raw_fetch)
    monkeypatch.setattr(main, "format_fixture_cards_helper", fake_format)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get(f"/api/calendar/daily-slate?date={SLATE_DATE}")
        prediction_feed = await client.get(f"/api/calendar/daily-slate?date={SLATE_DATE}&endpoint=home-win")

    matches = response.json()["matches"]
    assert {item["external_id"] for item in matches} == {"99001", "99002", "99003", "99004", "99005"}
    assert [item["external_id"] for item in prediction_feed.json()["matches"]] == ["99001"]
    live_detail = await main._calendar_detail_fixture("99002", fixtures[1].match_date)
    finished_detail = await main._calendar_detail_fixture("99003", fixtures[2].match_date)
    assert live_detail.home_score == 1 and live_detail.away_score == 0
    assert finished_detail.home_score == 2 and finished_detail.away_score == 1
    assert await main._calendar_detail_fixture("99002", fixtures[1].match_date + timedelta(minutes=1)) is None
    assert [
        item["external_id"] for item in matches if item["prediction_eligible"]
    ] == ["99001"]


@pytest.mark.asyncio
async def test_cached_slate_is_revalidated_after_kickoff(monkeypatch):
    now = [FIXED_NOW]
    monkeypatch.setattr(main, "now_lagos", lambda: now[0])
    fetch_calls = []

    async def fake_fetch(_service, _date, refresh=False, **_kwargs):
        fetch_calls.append(refresh)
        if len(fetch_calls) == 1:
            fixtures = [_fixture("lifecycle-cache", kickoff=FIXED_NOW + timedelta(hours=1))]
        else:
            fixtures = [
                _fixture(
                    "lifecycle-cache",
                    "FT",
                    FIXED_NOW + timedelta(hours=1),
                    1,
                    0,
                )
            ]
        return SimpleNamespace(success=True, matches=[{}], user_message="offline provider"), fixtures

    async def fake_format(items, _db, _predictor, _endpoint, **_kwargs):
        cards = [_card(item) for item in items]
        for card in cards:
            if card["status"] == "FT":
                card["prediction_eligible"] = False
                card["prediction_status"] = "BACKTEST"
                card["bettable"] = False
        return cards, {}

    monkeypatch.setattr(main, "_fetch_fixtures_for_lagos_date", fake_fetch)
    monkeypatch.setattr(main, "format_fixture_cards_helper", fake_format)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        first = await client.get(f"/api/calendar/daily-slate?date={SLATE_DATE}")
        assert len(first.json()["matches"]) == 1
        now[0] = FIXED_NOW + timedelta(hours=2)
        after_kickoff = await client.get(f"/api/calendar/daily-slate?date={SLATE_DATE}")

    assert fetch_calls == [False, False]
    [finished] = after_kickoff.json()["matches"]
    assert finished["status"] == "FT" and not finished["prediction_eligible"]
    assert after_kickoff.json()["total_fixtures"] == 1


@pytest.mark.asyncio
async def test_upcoming_fixtures_endpoint_revalidates_stale_cached_entries(monkeypatch):
    stale_kickoff = FIXED_NOW.astimezone(timezone.utc) - timedelta(hours=1)
    stale_cache = [{
        "external_id": "stale-cache",
        "status": "NS",
        "provider_status": "NS",
        "match_date_utc": stale_kickoff.isoformat(),
    }]
    main.upcoming_fixtures_cache.set("all", json.dumps(stale_cache))
    fixture = _fixture("current-upcoming", kickoff=FIXED_NOW + timedelta(hours=3))
    calls = []

    async def fake_fetch(_service, date, refresh=False, **_kwargs):
        calls.append(date)
        return SimpleNamespace(success=True, matches=[{}], user_message="offline provider"), [fixture]

    monkeypatch.setattr(main, "_fetch_fixtures_for_lagos_date", fake_fetch)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/upcoming-fixtures")

    assert response.status_code == 200
    assert [item["external_id"] for item in response.json()] == ["current-upcoming"]
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_warmer_populates_browser_page_after_history_refresh(monkeypatch):
    calls = []
    fixture = _fixture("123456")

    async def fake_fetch(_service, day, refresh=False, **_kwargs):
        calls.append(day)
        return SimpleNamespace(success=True, matches=[{}], user_message="offline provider"), [fixture]

    async def fake_format(items, *_args, **kwargs):
        card = _card(items[0])
        card["prediction_eligible"] = len(calls) > 1
        return [card], {}

    async def fake_hydrate(payload, tasks, db):
        assert payload["fixtures"][0]["external_id"] == "123456"
        tasks.add_task(main.calendar_slate_cache.delete_prefix, f"slate:{SLATE_DATE}:")

    monkeypatch.setattr(main, "_fetch_fixtures_for_lagos_date", fake_fetch)
    monkeypatch.setattr(main, "format_fixture_cards_helper", fake_format)
    monkeypatch.setattr(main, "hydrate_calendar_fixture_forms", fake_hydrate)
    await main._warm_calendar_page(SLATE_DATE)
    assert calls == [SLATE_DATE, SLATE_DATE]
    result = main.calendar_slate_cache.get(f"slate:{SLATE_DATE}:all:p1:l25")
    assert result["matches"][0]["prediction_eligible"] is True


@pytest.mark.asyncio
async def test_search_timeout_reports_only_completed_dates_and_cancels_pending_checks(monkeypatch):
    from football_ingestion import ProviderResult

    cancelled = set()

    async def fetch_date(service, day):
        if day == SLATE_DATE:
            return ProviderResult(success=True, matches=[])
        try:
            await asyncio.Future()
        finally:
            cancelled.add(day)

    monkeypatch.setattr(main, "now_lagos", lambda: FIXED_NOW)
    monkeypatch.setattr(main, "_TEAM_SEARCH_PROVIDER_SECONDS", 0.02)
    monkeypatch.setattr(main, "_fetch_date_with_raw_cache", fetch_date)
    monkeypatch.setattr(main, "calendar_slate_cache", main.TTLCache())
    response = await main.search_team_all_dates("Brisbane", db=None, predictor=None)
    data = json.loads(response.body)
    assert data["coverage"] == {"checked_dates": [SLATE_DATE], "requested_dates": 11, "complete": False}
    assert data["matches"] == []
    assert len(cancelled) == 10
    assert main.calendar_slate_cache.get(f"calendar-search:{SLATE_DATE}:brisbane:all") is None


@pytest.mark.asyncio
async def test_shared_provider_fetch_survives_one_cancel_and_stops_when_last_waiter_leaves(monkeypatch):
    started = asyncio.Event()
    stopped = asyncio.Event()

    async def fetch_date(service, day):
        started.set()
        try:
            await asyncio.Future()
        finally:
            stopped.set()

    monkeypatch.setattr(main, "_fetch_provider_date", fetch_date)
    first = asyncio.create_task(main._fetch_date_with_raw_cache(None, SLATE_DATE, refresh=True))
    second = asyncio.create_task(main._fetch_date_with_raw_cache(None, SLATE_DATE, refresh=True))
    await asyncio.wait_for(started.wait(), timeout=1)

    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    assert not stopped.is_set()
    second.cancel()
    with pytest.raises(asyncio.CancelledError):
        await second
    await asyncio.wait_for(stopped.wait(), timeout=1)


@pytest.mark.asyncio
async def test_calendar_provider_timeout_is_retryable_and_never_claims_empty_schedule(monkeypatch):
    stopped = asyncio.Event()

    async def slow_fetch(*args, **kwargs):
        try:
            await asyncio.Future()
        finally:
            stopped.set()

    monkeypatch.setattr(main, "_CALENDAR_PROVIDER_TIMEOUT_SECONDS", 0.02)
    monkeypatch.setattr(main, "_fetch_fixtures_for_lagos_date", slow_fetch)
    monkeypatch.setattr(main, "calendar_slate_cache", main.TTLCache())
    response = await main.get_calendar_daily_slate(
        date="2026-11-30", refresh=True, db=None, predictor=None,
    )
    payload = json.loads(response.body)
    assert payload["selected_date"] == "2026-11-30"
    assert payload["provider_status"] == "error"
    assert payload["provider_error_code"] == "TIMEOUT"
    assert payload["matches"] == []
    assert stopped.is_set()
    assert main.calendar_slate_cache.get("slate:2026-11-30:all:p1:l25") is None
