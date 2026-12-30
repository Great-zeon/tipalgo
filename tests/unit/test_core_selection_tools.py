import json
import time
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest

import main
from football_ingestion import LiveFixtureItem, ProviderResult


def test_u22_remains_information_only_and_old_predictions_are_not_reused():
    card = {
        "league_id": "HOL_HKPL",
        "league_name": "HKPL U22 League",
        "home_team": "Southern U22",
        "away_team": "HKFC U22",
        "prediction_eligible": True,
    }
    assert main.is_excluded_competition(card["league_id"], card["league_name"])
    assert main.is_excluded_competition(card["league_id"], home_team=card["home_team"])
    assert main.classify_competition_category(card["league_id"], card["league_name"])[0] == "youth"
    assert not main._calendar_evaluations_current([card])
    assert main._calendar_evaluations_current([{**card, "prediction_eligible": False}])


def fixture(fixture_id, kickoff, status="NS"):
    return LiveFixtureItem({
        "id": fixture_id,
        "date": kickoff.date().isoformat(), "kickoff": kickoff.strftime("%H:%M"),
        "home": {"id": 42, "name": "Arsenal"},
        "away": {"id": 43, "name": "Bournemouth"},
        "league": {"id": 47, "name": "Premier League", "country": "England"},
        "status": {"status": status},
    })


@pytest.mark.asyncio
async def test_tool_candidates_keep_identity_and_exclude_kicked_off_fixtures(monkeypatch):
    now = datetime.now(timezone.utc)
    upcoming = fixture(123456, now + timedelta(hours=2))
    started = fixture(123457, now - timedelta(hours=1))
    live = fixture(123458, now + timedelta(hours=1), status="LIVE")
    monkeypatch.setattr(main, "_candidate_cache", {})
    fetch = AsyncMock(return_value=(ProviderResult(success=True), [upcoming, started, live]))
    monkeypatch.setattr(main, "_fetch_fixtures_for_lagos_date", fetch)
    blocked = [fixture(fixture_id, now + timedelta(hours=2)) for fixture_id in (10227078, 887086, 10234841)]
    fetch.return_value = ProviderResult(success=True), [upcoming, started, live, *blocked]
    monkeypatch.setattr(main, "calendar_slate_cache", main.TTLCache())

    def card(item, eligible):
        return {
            "external_id": item.external_id,
            "provider": item.provider,
            "home_team_id": item.home_team_id,
            "away_team_id": item.away_team_id,
            "league_id": item.league_id,
            "fixture_status": "scheduled",
            "match_date_utc": main.parse_to_utc(item.match_date).isoformat(),
            "prediction_status": "READY" if eligible else "BLOCKED",
            "prediction_eligible": eligible,
            "readiness_reason": None if eligible else "MISSING_STANDINGS_OR_MODEL_INPUTS",
            "model_probabilities": {"home_win": 0.81, "over_2_5": 0.72} if eligible else {},
        }

    ready = card(upcoming, True)
    main._remember_upcoming_evaluations([ready], 1)
    formatter = AsyncMock(return_value=([card(item, False) for item in blocked], {}))
    monkeypatch.setattr(main, "format_fixture_cards_helper", formatter)
    predictor = object()
    [bet] = await main.get_all_candidate_bets(None, predictor, min_prob=0.8)
    assert bet["external_id"] == "123456" and bet["home_team_id"] == "42"
    assert bet["market_id"] == "home_win"
    assert bet["odds"] is None and bet["edge"] is None
    formatter.assert_awaited_once_with(blocked, None, predictor, endpoint="all")
    assert len(await main.get_all_candidate_bets(None, predictor, min_prob=0.7)) == 2

    prior = card(blocked[0], False)
    refreshed = card(blocked[0], True)
    prior_started = time.time()
    main._remember_upcoming_evaluations([prior], prior_started)
    main.calendar_slate_cache.set(f"slate:{main.utc_to_lagos(main.parse_to_utc(prior['match_date_utc'])).date()}:all", {"matches": [prior]})
    main._remember_upcoming_evaluations([refreshed], prior_started + 1)
    main._remember_upcoming_evaluations([prior], prior_started)
    assert not main._calendar_evaluations_current([prior])
    assert main._calendar_evaluations_current([refreshed])
    assert not main._candidate_cache
    assert fetch.await_count == 2


@pytest.mark.asyncio
async def test_banker_enforces_threshold_and_accu_preserves_unpriced_selections(monkeypatch):
    kickoff = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
    pool = [
        {"external_id": "123456", "market_id": "home_win", "model_prob": .81,
         "odds_status": "unavailable", "odds": None, "match_date": kickoff},
        {"external_id": "123457", "market_id": "away_win", "model_prob": .72,
         "odds_status": "unavailable", "odds": None, "match_date": kickoff},
    ]
    candidates = AsyncMock(return_value=pool)
    monkeypatch.setattr(main, "get_all_candidate_bets", candidates)
    banker = await main.get_banker_slate(min_prob=.8, db=None, predictor=None)
    assert json.loads(banker.body) == pool[:1]
    assert candidates.await_count == 1
    request = main.AccumulatorRequest(target_odds=10, max_legs=1, min_probability=.8)
    accu = await main.ep_accumulator(request, db=None, user=None, predictor=None)
    assert accu["selection_only"] and accu["pattern_matched"] is False
    assert "achieved_odds" not in accu
    assert [leg["external_id"] for leg in accu["legs"]] == ["123456"]
    assert accu["legs"][0]["odds"] is None


@pytest.mark.asyncio
async def test_prepared_page_survives_reconnect_and_rejects_older_write(tmp_path):
    import time

    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from migrations.migrator import upgrade_sqlite_all

    path = tmp_path / "prepared.sqlite3"
    upgrade_sqlite_all(path)
    engine = create_async_engine(f"sqlite+aiosqlite:///{path}")
    sessions = async_sessionmaker(engine)
    lagos_now = main.now_lagos()
    kickoff = lagos_now + timedelta(days=1)
    day = kickoff.date().isoformat()
    payload = {"selected_date": day, "matches": [
        {"external_id": "123456", "status": "scheduled", "match_date_utc": kickoff.isoformat(),
         "prediction_status": "READY"}
    ]}
    timestamp = time.time()
    try:
        async with sessions() as db:
            await main._store_prepared_calendar_page(db, day, payload, timestamp)
            await main._store_prepared_calendar_page(db, day, {}, timestamp - 1)
        await engine.dispose()
        async with sessions() as db:
            assert await main._read_prepared_calendar_page(db, day, lagos_now) == payload
        async with sessions() as db:
            assert await main._read_prepared_calendar_page(db, day, kickoff) is None
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_calendar_settles_only_existing_prematch_score_markets(tmp_path):
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from migrations.migrator import upgrade_sqlite_all

    path = tmp_path / "settlement.sqlite3"
    upgrade_sqlite_all(path)
    engine = create_async_engine(f"sqlite+aiosqlite:///{path}")
    sessions = async_sessionmaker(engine)
    now = datetime.now(timezone.utc)
    kickoff = now - timedelta(hours=3)
    cards = [
        {"external_id": fixture_id, "provider": "live-football-api", "status": "finished",
         "match_date_utc": kickoff.isoformat(), "home_score": 3, "away_score": 0,
         "prediction_status": "BACKTEST"}
        for fixture_id in ("123456", "123457", "123458", "123459")
    ]
    try:
        async with sessions() as db:
            for fixture_id, endpoint, created in (
                ("123456", "btts-over-2-5", kickoff - timedelta(hours=1)),
                ("123457", "cards-total", kickoff - timedelta(hours=1)),
                ("123458", "home-win", kickoff + timedelta(hours=1)),
            ):
                db.add(main.PredictionLog(
                    prediction_id=f"offline-{fixture_id}", raw_probs_json="{}",
                    endpoint=endpoint, home_team="Arsenal", away_team="Bournemouth",
                    provider_fixture_id=fixture_id, source_classification="live_recorded",
                    match_date=kickoff.replace(tzinfo=None), created_at=created.replace(tzinfo=None),
                    confidence_percent=70, outcome="PENDING",
                    fixture_json='{"selection":"BTTS and Over 2.5"}',
                    market_probs_json='{"odds":1.6,"odds_type":"model_fair"}',
                ))
            await db.commit()
            assert await main.persist_and_settle_verified_cards(db, cards) == 1
            rows = list((await db.scalars(select(main.PredictionLog).order_by(main.PredictionLog.id))).all())
            assert [row.outcome for row in rows] == ["incorrect", "PENDING", "PENDING"]
            assert rows[0].unit_return is None
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_selection_budget_cancels_an_unfinished_scan(monkeypatch):
    import asyncio

    from fastapi import HTTPException

    stopped = asyncio.Event()

    async def slow_scan(*args):
        try:
            await asyncio.Future()
        finally:
            stopped.set()

    monkeypatch.setattr(main, "_SELECTION_SCAN_TIMEOUT_SECONDS", 0.02)
    monkeypatch.setattr(main, "_scan_candidate_bets", slow_scan)

    with pytest.raises(HTTPException, match="timed out") as error:
        await main.get_all_candidate_bets(None, None)
    assert error.value.status_code == 503
    assert stopped.is_set()


@pytest.mark.asyncio
async def test_selection_scan_rejects_partial_fixture_coverage(monkeypatch):
    from fastapi import HTTPException

    cache = {}
    fetch = AsyncMock(side_effect=[
        (ProviderResult(success=True), []),
        (ProviderResult(success=False, status_code=504), []),
    ])
    format_cards = AsyncMock()
    monkeypatch.setattr(main, "_candidate_cache", cache)
    monkeypatch.setattr(main, "_fetch_fixtures_for_lagos_date", fetch)
    monkeypatch.setattr(main, "format_fixture_cards_helper", format_cards)

    with pytest.raises(HTTPException, match="could not verify the full schedule"):
        await main.get_all_candidate_bets(None, None)
    assert not cache
    format_cards.assert_not_awaited()
