import sys
import os
import json
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient, ASGITransport
from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from football_ingestion import LiveFixtureItem, ProviderResult
import main
from main import (
    ALL_33_ENDPOINTS_METADATA,
    Base,
    HistoricalMatch,
    LeagueTable,
    PredictionLog,
    PredictorService,
    User,
    app,
    create_access_token,
    format_fixture_cards_helper,
    get_db,
    hash_password,
)


class _DummyPredictor:
    async def get_probabilities(self, db, home_team, away_team, league_id, **kwargs):
        return {
            "home_prob": 0.66,
            "draw_prob": 0.21,
            "away_prob": 0.13,
            "home_pos": 2,
            "away_pos": 16,
            "home_form_raw": "WWDWW",
            "away_form_raw": "LLDWL",
            "h2h_wins": 3,
            "source": "test_poisson",
            "home_info": {"position": 2, "points": 28, "played": 12, "goal_difference": 18, "xg_for_home": 2.3, "home_clean_sheet_pct": 0.55},
            "away_info": {"position": 16, "points": 11, "played": 12, "goal_difference": -10, "xg_against_away": 2.2, "away_failed_to_score_pct": 0.45},
            "expected_goals": {"home": 2.15, "away": 0.72, "total": 2.87},
            "all_probs": {
                "home_win": 0.66,
                "draw": 0.21,
                "away_win": 0.13,
                "double_chance_1x": 0.87,
                "double_chance_x2": 0.34,
                "over_1_5": 0.81,
                "over_2_5": 0.57,
                "under_2_5": 0.43,
                "over_3_5": 0.34,
                "btts_yes": 0.54,
                "btts_no": 0.46,
                "home_clean_sheet": 0.48,
            },
        }


def test_copa_competition_name_is_excluded_by_main_py_policy():
    assert main.is_excluded_competition("ECU_COPA", "Copa", "Ecuador", "Independiente del Valle", "Universidad") is True
    assert main.is_excluded_competition("ECU_LEAGUE", "LigaPro Serie A", "Ecuador", "Independiente del Valle", "Universidad") is False


def test_missing_provider_kickoff_is_not_normalized_to_midnight():
    item = LiveFixtureItem({
        "id": "fixture-without-clock",
        "home": {"id": "11", "name": "Home FC"},
        "away": {"id": "12", "name": "Away FC"},
        "date": "2026-12-11",
        "league": {"id": "900", "name": "Test League", "country": "Testland"},
        "status": {"status": "NS"},
    })
    assert item.match_date is None


@pytest.mark.asyncio
async def test_missing_kickoff_fixture_is_visible_only_as_verification_diagnostic(isolated_db):
    db, _, _ = isolated_db
    fixture = LiveFixtureItem({
        "id": "fixture-without-clock-card",
        "home": {"id": "11", "name": "Home FC"},
        "away": {"id": "12", "name": "Away FC"},
        "date": "2026-12-11",
        "league": {"id": "900", "name": "Test League", "country": "Testland"},
        "status": {"status": "NS"},
    }, provider="live-football-api")

    cards, _ = await format_fixture_cards_helper(
        [fixture], db, _DummyPredictor(), endpoint="all", allow_live_form_fetch=False
    )

    assert len(cards) == 1
    assert cards[0]["status"] == "VERIFY"
    assert cards[0]["prediction_status"] == "BLOCKED"
    assert cards[0]["prediction_eligible"] is False
    assert any("kickoff timestamp" in reason for reason in cards[0]["verification_reasons"])
    assert cards[0]["match_date_utc"] is None
    assert cards[0]["top_tip"] is None


def test_mexico_womens_and_mens_competitions_have_distinct_codes():
    from football_ingestion import map_league_to_code
    assert map_league_to_code("Mexico", "Liga MX") == "MEX_MX"
    assert map_league_to_code("Mexico", "Liga MX Femenil") == "MEX_MX_FEM"


@pytest.fixture
async def isolated_db(monkeypatch):
    import team_form_integrity_service as tfis
    from team_form_integrity_service import LiveFootballHistoryClient, TeamFormIntegrityEngine
    monkeypatch.setattr(
        tfis,
        "_shared_integrity_engine",
        TeamFormIntegrityEngine(LiveFootballHistoryClient(api_key="")),
    )
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with session_maker() as db:
        user = User(
            email="audit_tester@sportymill.com",
            username="audit_tester",
            password_hash=hash_password("StrongTest123!"),
            subscription_tier="pro",
            subscription_expiry=datetime.now(timezone.utc) + timedelta(days=30),
            is_admin=True,
            bankroll=500000.0,
        )
        db.add(user)
        # Seed LeagueTable entries for Arsenal & Bournemouth with genuine distinct form/stats
        db.add_all([
            LeagueTable(
                league_id="PL",
                team_name="Arsenal",
                position=2,
                played=14,
                wins=10,
                draws=2,
                losses=2,
                goals_for=31,
                goals_against=11,
                goal_difference=20,
                points=32,
                last_5_form="WWDWW",
                home_corners_avg=6.8,
                away_corners_avg=5.4,
                home_cards_avg=1.6,
                away_cards_avg=1.9,
                xg_for_home=2.35,
                xg_against_away=0.95,
                home_clean_sheet_pct=0.58,
                away_failed_to_score_pct=0.20,
            ),
            LeagueTable(
                league_id="PL",
                team_name="Bournemouth",
                position=15,
                played=14,
                wins=3,
                draws=4,
                losses=7,
                goals_for=13,
                goals_against=24,
                goal_difference=-11,
                points=13,
                last_5_form="LLDWL",
                home_corners_avg=4.5,
                away_corners_avg=3.9,
                home_cards_avg=2.4,
                away_cards_avg=2.8,
                xg_for_home=1.15,
                xg_against_away=2.15,
                home_clean_sheet_pct=0.22,
                away_failed_to_score_pct=0.46,
            ),
        ])
        # Seed distinct Home-only vs General historical matches so Home != General != Away
        base_dt = datetime(2026, 11, 1, 15, 0)
        hist_rows = [
            # Arsenal last 5 general: most recent AWAY L, HOME W, AWAY D, HOME W, HOME W => Gen=[L,W,D,W,W], Home=[W,W,W]
            HistoricalMatch(external_id="hist_a1", league_id="PL", home_team="Chelsea", away_team="Arsenal", match_date=base_dt + timedelta(days=14), home_score=2, away_score=1, status="finished", provider="live-football-api", source_classification="provider_verified"),
            HistoricalMatch(external_id="hist_a2", league_id="PL", home_team="Arsenal", away_team="Fulham", match_date=base_dt + timedelta(days=11), home_score=3, away_score=0, status="finished", provider="live-football-api", source_classification="provider_verified"),
            HistoricalMatch(external_id="hist_a3", league_id="PL", home_team="Everton", away_team="Arsenal", match_date=base_dt + timedelta(days=8), home_score=1, away_score=1, status="finished", provider="live-football-api", source_classification="provider_verified"),
            HistoricalMatch(external_id="hist_a4", league_id="PL", home_team="Arsenal", away_team="Brentford", match_date=base_dt + timedelta(days=5), home_score=2, away_score=0, status="finished", provider="live-football-api", source_classification="provider_verified"),
            HistoricalMatch(external_id="hist_a5", league_id="PL", home_team="Arsenal", away_team="Wolves", match_date=base_dt + timedelta(days=2), home_score=4, away_score=1, status="finished", provider="live-football-api", source_classification="provider_verified"),
            # Bournemouth last 5 general: HOME W, AWAY L, AWAY L, HOME D, AWAY L => Gen=[W,L,L,D,L], Away=[L,L,L]
            HistoricalMatch(external_id="hist_b1", league_id="PL", home_team="Bournemouth", away_team="Ipswich", match_date=base_dt + timedelta(days=13), home_score=2, away_score=0, status="finished", provider="live-football-api", source_classification="provider_verified"),
            HistoricalMatch(external_id="hist_b2", league_id="PL", home_team="Liverpool", away_team="Bournemouth", match_date=base_dt + timedelta(days=10), home_score=3, away_score=0, status="finished", provider="live-football-api", source_classification="provider_verified"),
            HistoricalMatch(external_id="hist_b3", league_id="PL", home_team="Aston Villa", away_team="Bournemouth", match_date=base_dt + timedelta(days=7), home_score=2, away_score=1, status="finished", provider="live-football-api", source_classification="provider_verified"),
            HistoricalMatch(external_id="hist_b4", league_id="PL", home_team="Bournemouth", away_team="West Ham", match_date=base_dt + timedelta(days=4), home_score=1, away_score=1, status="finished", provider="live-football-api", source_classification="provider_verified"),
            HistoricalMatch(external_id="hist_b5", league_id="PL", home_team="Newcastle", away_team="Bournemouth", match_date=base_dt + timedelta(days=1), home_score=3, away_score=1, status="finished", provider="live-football-api", source_classification="provider_verified"),
        ]
        # Match the provider IDs used by the fixture under test.
        ids = {"Arsenal": "42", "Bournemouth": "43"}
        for row in hist_rows:
            row.home_team_id = ids.get(row.home_team, "home_" + row.external_id)
            row.away_team_id = ids.get(row.away_team, "away_" + row.external_id)
        db.add_all(hist_rows)
        await db.commit()
        yield db, session_maker, user
    await engine.dispose()


@pytest.mark.asyncio
async def test_live_fixture_item_status_dict_and_missing_date_parsing():
    # Live match with nested status dict (like live-football-api)
    live_raw = {
        "id": 900101,
        "home": {"name": "Arsenal"},
        "away": {"name": "Chelsea"},
        "kickoff": "19:45",
        "score": {"home": 2, "away": 1},
        "league": {"id": 47, "name": "Premier League", "country": "England"},
        "status": {"status": "84'", "display": "84'", "is_live": True, "state": "inprogress"},
    }
    item = LiveFixtureItem(live_raw, provider="live-football-api", fallback_date="2026-11-25")
    assert item.status == "live"
    assert item.provider_display_status == "84'"
    assert item.match_date == datetime(2026, 11, 25, 19, 45, tzinfo=timezone.utc)

    # Postponed match stays postponed
    pst_raw = {
        "id": 900102,
        "home": {"name": "Enyimba"},
        "away": {"name": "Kano Pillars"},
        "kickoff": "15:00",
        "league": {"id": 399, "name": "NPFL", "country": "Nigeria"},
        "status": {"status": "PST", "display": "Postponed", "is_live": False, "state": "postponed"},
    }
    pst_item = LiveFixtureItem(pst_raw, provider="live-football-api", fallback_date="2026-11-25")
    assert pst_item.status == "postponed"

    # Unparseable date yields None, never datetime.now()
    bad_raw = {"id": 900103, "home": {"name": "Team A"}, "away": {"name": "Team B"}, "kickoff": "TBD"}
    bad_item = LiveFixtureItem(bad_raw, provider="live-football-api", fallback_date=None)
    assert bad_item.match_date is None


def _future_lagos_date(days: int = 1) -> str:
    return (datetime.now(timezone.utc).astimezone(ZoneInfo("Africa/Lagos")).date() + timedelta(days=days)).isoformat()


@pytest.mark.asyncio
async def test_africa_lagos_calendar_midnight_uk_argentina_mexico_nigeria_and_yesterday(isolated_db):
    db, session_maker, _ = isolated_db
    day_n = datetime.now(timezone.utc).astimezone(ZoneInfo("Africa/Lagos")).date() + timedelta(days=1)
    day_n_str = day_n.isoformat()
    day_n_plus_1 = (day_n + timedelta(days=1)).isoformat()
    yesterday = (day_n - timedelta(days=2)).isoformat()
    # Keep the timezone boundary cases relative to the test date: 23:30 UTC
    # belongs to 00:30 WAT the following day.
    nov25_matches = [
        {"id": 1001, "home": {"id": 10001, "name": "Arsenal"}, "away": {"id": 10002, "name": "Bournemouth"}, "kickoff": "19:45", "league": {"id": 47, "name": "Premier League", "country": "England"}, "status": {"status": "NS", "state": "notstarted"}},
        {"id": 1002, "home": {"id": 10003, "name": "Remo Stars"}, "away": {"id": 10004, "name": "Shooting Stars"}, "kickoff": "15:00", "league": {"id": 399, "name": "NPFL", "country": "Nigeria"}, "status": {"status": "NS", "state": "notstarted"}},
        {"id": 1003, "home": {"id": 10005, "name": "Flamengo"}, "away": {"id": 10006, "name": "Palmeiras"}, "kickoff": "22:30", "league": {"id": 268, "name": "Serie A", "country": "Brazil"}, "status": {"status": "NS", "state": "notstarted"}},
        # LFA duplicates this time-only boundary fixture into the adjacent date response.
        {"id": 1004, "home": {"id": 10007, "name": "Boca Juniors"}, "away": {"id": 10008, "name": "River Plate"}, "kickoff": "23:30", "league": {"id": 112, "name": "Liga Profesional", "country": "Argentina"}, "status": {"status": "NS", "state": "notstarted"}},
    ]
    nov26_matches = [
        # The LFA date endpoint puts this boundary kickoff in the next query-day
        # response; its 23:30 UTC clock is normalized onto the prior UTC date.
        {"id": 1004, "home": {"id": 10007, "name": "Boca Juniors"}, "away": {"id": 10008, "name": "River Plate"}, "kickoff": "23:30", "league": {"id": 112, "name": "Liga Profesional", "country": "Argentina"}, "status": {"status": "NS", "state": "notstarted"}},
        {"id": 1005, "home": {"id": 10009, "name": "Club America"}, "away": {"id": 10010, "name": "Chivas"}, "kickoff": "03:00", "league": {"id": 230, "name": "Liga MX", "country": "Mexico"}, "status": {"status": "NS", "state": "notstarted"}},
    ]
    nov24_matches = [
        {"id": 1000, "home": {"id": 10011, "name": "Real Madrid"}, "away": {"id": 10012, "name": "Sevilla"}, "kickoff": "20:00", "league": {"id": 87, "name": "LaLiga", "country": "Spain"}, "status": {"status": "FT", "state": "finished"}, "score": {"home": 3, "away": 1}},
    ]

    async def fake_fetch(service, target_date, refresh=False):
        by_date = {yesterday: nov24_matches, day_n_str: nov25_matches, day_n_plus_1: nov26_matches}
        rows = by_date.get(target_date, [])
        return ProviderResult(success=True, status_code=200, matches=rows)

    async def override_db():
        async with session_maker() as s:
            yield s

    app.dependency_overrides[get_db] = override_db
    try:
        with patch.object(main, "_fetch_date_with_raw_cache", side_effect=fake_fetch):
            main.calendar_slate_cache.clear()
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                r25 = await client.get(f"/api/calendar/daily-slate?date={day_n_str}&endpoint=all")
                assert r25.status_code == 200
                d25 = r25.json()
                ids_25 = {m["external_id"] for m in d25["matches"]}
                assert ids_25 == {"1001", "1002", "1003"}
                uk_card = next(m for m in d25["matches"] if m["external_id"] == "1001")
                assert uk_card["time_wat"] == "20:45"
                assert uk_card["match_date_wat"] == day_n_str
                assert uk_card["status"] == "scheduled"

                r26 = await client.get(f"/api/calendar/daily-slate?date={day_n_plus_1}&endpoint=all")
                assert r26.status_code == 200
                d26 = r26.json()
                by_id_26 = {m["external_id"]: m for m in d26["matches"]}
                assert "1004" in by_id_26  # Argentina's 23:30 UTC boundary kickoff is 00:30 WAT this day.
                assert by_id_26["1004"]["time_wat"] == "00:30"
                assert by_id_26["1004"]["match_date_wat"] == day_n_plus_1
                assert "1005" in by_id_26  # Mexico 03:00 UTC Dec 13 -> 04:00 WAT Dec 13
                assert by_id_26["1005"]["time_wat"] == "04:00"

                r24 = await client.get(f"/api/calendar/daily-slate?date={yesterday}&endpoint=all")
                assert r24.status_code == 200
                d24 = r24.json()
                assert [m["external_id"] for m in d24["matches"]] == ["1000"]
                assert d24["matches"][0]["status"] == "finished"
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_lfa_time_only_2300_fixture_uses_query_lagos_date_not_next_day(monkeypatch):
    """Duplicated 23:00 boundary fixtures use the earliest confirmed query date."""
    raw_fixture = {
        "id": "10177220",
        "home": {"id": "1388", "name": "Blooming", "score": "0"},
        "away": {"id": "69743", "name": "Real Potosí", "score": "2"},
        "kickoff": "23:00",
        "league": {"id": 1379, "name": "Primera División", "country": "Bolivia"},
        "status": {"status": "finished", "display": "FT", "state": "postGame"},
    }
    calls = []

    async def fake_fetch(_service, query_date, refresh=False):
        calls.append(query_date)
        # The provider lists this same boundary fixture on both adjacent dates.
        matches = [raw_fixture] if query_date in {"2026-12-07", "2026-12-08"} else []
        return ProviderResult(success=True, status_code=200, matches=matches)

    monkeypatch.setattr(main, "_fetch_date_with_raw_cache", fake_fetch)
    service = type("Service", (), {"provider": "live-football-api"})()

    result, dec8_items = await main._fetch_fixtures_for_lagos_date(service, "2026-12-08")
    assert result.success is True
    assert [item.external_id for item in dec8_items] == ["10177220"]
    assert dec8_items[0].match_date == datetime(2026, 12, 7, 23, 0, tzinfo=timezone.utc)

    _, dec9_items = await main._fetch_fixtures_for_lagos_date(service, "2026-12-09")
    assert dec9_items == []
    assert sorted(calls) == sorted(["2026-12-07", "2026-12-08", "2026-12-08", "2026-12-09", "2026-12-07"])


@pytest.mark.asyncio
async def test_lfa_genuine_2300_fixture_is_not_shifted_to_previous_day(monkeypatch):
    """A one-day-shifted 23:00 scheduled match was the cause of the false VERIFY."""
    raw_fixture = {
        "id": "10199151",
        "home": {"id": "144864", "name": "Antofagasta", "score": None},
        "away": {"id": "152113", "name": "San Luis", "score": None},
        "kickoff": "23:00",
        "league": {"id": 7826, "name": "Primera B", "country": "Chile"},
        "status": {"status": "scheduled", "display": "23:00", "is_live": False, "state": "preGame"},
    }
    calls = []

    async def fake_fetch(_service, query_date, refresh=False):
        calls.append(query_date)
        matches = [raw_fixture] if query_date == "2026-12-09" else []
        return ProviderResult(success=True, status_code=200, matches=matches)

    monkeypatch.setattr(main, "_fetch_date_with_raw_cache", fake_fetch)
    service = type("Service", (), {"provider": "live-football-api"})()

    _, dec9_items = await main._fetch_fixtures_for_lagos_date(service, "2026-12-09")
    assert dec9_items == []

    _, dec10_items = await main._fetch_fixtures_for_lagos_date(service, "2026-12-10")
    assert len(dec10_items) == 1
    item = dec10_items[0]
    assert item.external_id == "10199151"
    assert item.match_date == datetime(2026, 12, 9, 23, 0, tzinfo=timezone.utc)
    assert item.status == "scheduled"
    assert item.provider_status == "scheduled"
    assert sorted(calls) == sorted(["2026-12-08", "2026-12-09", "2026-12-09", "2026-12-10", "2026-12-08"])


@pytest.mark.asyncio
async def test_recent_history_backfill_reads_provider_configuration_property(monkeypatch, isolated_db, tmp_path):
    db, _, _ = isolated_db
    calls = []

    class FakeFootballDataService:
        is_configured = True

        async def fetch_live_fixtures_with_provenance(self, target_date):
            calls.append(target_date)
            return ProviderResult(success=True, status_code=200, matches=[{
                "id": f"finished-{target_date}",
                "home": {"id": "home-1", "name": "Home FC", "score": 1},
                "away": {"id": "away-1", "name": "Away FC", "score": 0},
                "kickoff": "12:00",
                "league": {"id": 123, "name": "Test League", "country": "Testland"},
                "status": {"status": "finished", "display": "FT", "state": "postGame"},
            }])

    import football_ingestion
    monkeypatch.setattr(football_ingestion, "FootballDataService", FakeFootballDataService)
    monkeypatch.setattr(main, "BASE_DIR", tmp_path)
    monkeypatch.setattr(main, "_history_backfill_done", False)

    result = await main.ensure_recent_history_populated(db, days=3)
    assert result["backfilled_days"] == 3
    assert result["backfilled_matches"] == 3
    assert len(calls) == 3


@pytest.mark.asyncio
async def test_ineligible_youth_card_keeps_provider_team_ids_for_history(isolated_db):
    """Youth fixtures stay prediction-ineligible while history uses exact IDs."""
    db, _, _ = isolated_db
    fixture = LiveFixtureItem(
        {
            "id": "8434879",
            "home": {"id": "138058", "name": "Kairat U19", "score": "1"},
            "away": {"id": "71483", "name": "H. Kralove U19", "score": "0"},
            "kickoff": "09:00",
            "league": {"id": "7976", "name": "UEFA Youth League", "country": "Europe"},
            "status": {"status": "finished", "display": "FT", "state": "postGame"},
        },
        provider="live-football-api",
        fallback_date="2026-12-09",
    )

    cards, _ = await format_fixture_cards_helper(
        [fixture], db, _DummyPredictor(), endpoint="all", allow_live_form_fetch=False
    )

    assert len(cards) == 1
    card = cards[0]
    assert card["home_team_id"] == "138058"
    assert card["away_team_id"] == "71483"
    assert card["provider_competition_id"] == "7976"
    assert card["prediction_eligible"] is False
    assert card["odds_status"] == "exhibition_no_tips"
    assert card["prediction_status"] == "BLOCKED"
    assert card["readiness_reason"] == "COMPETITION_EXCLUDED_BY_SCRIPT"
    assert card["top_tip"]["prob_pct"] is None


@pytest.mark.parametrize("raw_status", [
    "full_time", "full-time", "full time", "STATUS_FULL_TIME", "completed", "postgame",
])
def test_live_fixture_item_normalizes_provider_final_status_aliases(raw_status):
    item = LiveFixtureItem({
        "id": "lifecycle-alias-1",
        "home": {"id": "h1", "name": "Home FC", "score": 2},
        "away": {"id": "a1", "name": "Away FC", "score": 0},
        "kickoff": "15:00",
        "league": {"id": "test", "name": "Test League", "country": "Testland"},
        "status": {"status": raw_status, "display": raw_status, "state": raw_status},
    }, provider="live-football-api", fallback_date="2026-12-10")
    assert item.status == "finished"


@pytest.mark.asyncio
async def test_independent_general_home_away_form_never_duplicated(isolated_db):
    db, _, _ = isolated_db
    item = LiveFixtureItem(
        {
                "id": 777101,
                "home": {"id": 42, "name": "Arsenal"},
                "away": {"id": 43, "name": "Bournemouth"},
            "kickoff": "15:00",
            "league": {"id": 47, "name": "Premier League", "country": "England"},
            "status": {"status": "NS", "state": "notstarted"},
            "odds": {"home": 1.43, "draw": 4.50, "away": 7.20},
        },
        provider="live-football-api",
        fallback_date=_future_lagos_date(),
    )
    cards, _ = await format_fixture_cards_helper([item], db, _DummyPredictor(), endpoint="all", allow_live_form_fetch=False)
    assert len(cards) == 1
    c = cards[0]
    assert c["home_form"] == ["L", "W", "D", "W", "W"]
    assert c["home_venue_form"] == []  # neutral-ground status is absent from stored provider evidence
    assert c["home_venue_listed_form"] == ["W", "W", "W"]
    assert c["home_venue_listed_form"] != c["home_form"]
    assert c["away_form"] == ["W", "L", "L", "D", "L"]
    assert c["away_venue_form"] == []  # neutral-ground status is absent from stored provider evidence
    assert c["away_venue_listed_form"] == ["L", "L", "L"]
    assert c["away_venue_listed_form"] != c["away_form"]

    # 3/5 venue form is PARTIAL and must be BLOCKED (never silently treated as 5/5)
    assert c["prediction_status"] == "BLOCKED"
    assert c["prediction_eligible"] is False
    assert c["endpoint_tips"]["home-win"]["odds"] is None
    assert c["endpoint_tips"]["home-win"]["prob_pct"] is None
    assert c["bookmaker_odds"]["home"] is None
    assert c["bookmaker_odds"]["odds_status"] == "unavailable"
    # Every single one of all 33 endpoints is present
    expected_ids = {ep["id"] for ep in ALL_33_ENDPOINTS_METADATA}
    assert set(c["endpoint_tips"].keys()) == expected_ids


@pytest.mark.asyncio
async def test_pre_match_prediction_locked_after_live_and_full_time(isolated_db):
    db, _, _ = isolated_db
    # 1. Incomplete-data fixture (3/5 venue form) must be BLOCKED and NOT locked
    incomplete_item = LiveFixtureItem(
        {
                "id": 888201,
                "home": {"id": 42, "name": "Arsenal"},
                "away": {"id": 43, "name": "Bournemouth"},
            "kickoff": "15:00",
            "league": {"id": 47, "name": "Premier League", "country": "England"},
            "status": {"status": "NS", "state": "notstarted"},
            "odds": {"home": 1.43, "draw": 4.50, "away": 7.20},
        },
        provider="live-football-api",
        fallback_date=_future_lagos_date(),
    )
    inc_cards, _ = await format_fixture_cards_helper([incomplete_item], db, _DummyPredictor(), endpoint="all")
    assert inc_cards[0]["prediction_status"] == "BLOCKED"
    assert inc_cards[0]["prediction_locked"] is False

    # 2. Genuinely READY fixture (5/5 overall, home, and away) must lock pre-match and settle after FT
    import team_form_integrity_service as tfi
    ready_bundle = {
        "home_form": ["W", "W", "D", "W", "W"],
        "home_venue_form": ["W", "W", "W", "D", "W"],
        "away_form": ["L", "L", "D", "L", "W"],
        "away_venue_form": ["L", "L", "L", "D", "L"],
        "form_completeness": {},
        "form_provider": "live-football-api",
    }

    class _ReadyIntegrity:
        async def hydrate_fixtures_batch(self, *args, **kwargs):
            return {"888202": ready_bundle}

    orig_get_engine = tfi.get_team_form_integrity_engine
    tfi.get_team_form_integrity_engine = lambda: _ReadyIntegrity()
    try:
        pre_item = LiveFixtureItem(
            {
                "id": 888202,
                "home": {"id": 42, "name": "Arsenal"},
                "away": {"id": 43, "name": "Bournemouth"},
                "kickoff": "15:00",
                "league": {"id": 47, "name": "Premier League", "country": "England"},
                "status": {"status": "NS", "state": "notstarted"},
                "odds": {"home": 1.43, "draw": 4.50, "away": 7.20},
            },
            provider="live-football-api",
            fallback_date=_future_lagos_date(),
        )
        class _ReadyDummyPredictor(_DummyPredictor):
            async def get_probabilities(self, db, home_team, away_team, league_id, **kwargs):
                return await super().get_probabilities(db, home_team, away_team, league_id)

        pre_cards, _ = await format_fixture_cards_helper([pre_item], db, _ReadyDummyPredictor(), endpoint="all")
        assert pre_cards[0]["prediction_status"] == "READY"
        locked_pick = pre_cards[0]["top_tip"]["label"]
        locked_odds = pre_cards[0]["top_tip"]["odds"]
        locked_prob = pre_cards[0]["top_tip"]["prob_pct"]

        class _PostMatchShiftedPredictor:
            async def get_probabilities(self, db, home_team, away_team, league_id, **kwargs):
                return {
                    "home_prob": 0.12,
                    "draw_prob": 0.18,
                    "away_prob": 0.70,
                    "home_pos": 2,
                    "away_pos": 15,
                    "home_info": {},
                    "away_info": {},
                    "expected_goals": {"home": 0.5, "away": 2.3, "total": 2.8},
                    "all_probs": {"home_win": 0.12, "draw": 0.18, "away_win": 0.70, "double_chance_1x": 0.30, "double_chance_x2": 0.88, "over_1_5": 0.85, "over_2_5": 0.62, "under_2_5": 0.38, "over_3_5": 0.35, "btts_yes": 0.45, "btts_no": 0.55, "home_clean_sheet": 0.10},
                }

        ft_item = LiveFixtureItem(
            {
                "id": 888202,
                "home": {"id": 42, "name": "Arsenal"},
                "away": {"id": 43, "name": "Bournemouth"},
                "kickoff": "15:00",
                "score": {"home": 0, "away": 2},
                "league": {"id": 47, "name": "Premier League", "country": "England"},
                "status": {"status": "FT", "state": "finished"},
                "odds": {"home": 5.50, "draw": 3.90, "away": 1.45},
            },
            provider="live-football-api",
            fallback_date=_future_lagos_date(),
        )
        ft_cards, _ = await format_fixture_cards_helper([ft_item], db, _PostMatchShiftedPredictor(), endpoint="all")
        assert ft_cards[0]["prediction_locked"] is True
        assert ft_cards[0]["top_tip"]["label"] == locked_pick
        assert ft_cards[0]["top_tip"]["odds"] == locked_odds
        assert ft_cards[0]["top_tip"]["prob_pct"] == locked_prob
        log_row = (await db.execute(select(PredictionLog).where(PredictionLog.provider_fixture_id == "888202"))).scalar_one()
        assert json.loads(log_row.market_probs_json)["odds"] == locked_odds
        assert log_row.confidence_percent == locked_prob
        assert log_row.outcome in ("LOST", "incorrect")
    finally:
        tfi.get_team_form_integrity_engine = orig_get_engine


@pytest.mark.asyncio
async def test_finished_eligible_fixture_shows_as_of_backtest_not_bettable(isolated_db, monkeypatch):
    db, _, _ = isolated_db
    import team_form_integrity_service as tfi

    ready_bundle = {
        "home_form": ["W", "W", "D", "W", "W"],
        "home_venue_form": ["W", "W", "W", "D", "W"],
        "away_form": ["L", "L", "D", "L", "W"],
        "away_venue_form": ["L", "L", "L", "D", "L"],
        "form_completeness": {},
        "form_provider": "live-football-api",
    }

    class _ReadyIntegrity:
        async def hydrate_fixtures_batch(self, *args, **kwargs):
            return {"888203": ready_bundle}

    monkeypatch.setattr(tfi, "get_team_form_integrity_engine", lambda: _ReadyIntegrity())
    fixture = LiveFixtureItem(
        {
            "id": 888203,
            "home": {"id": 42, "name": "Arsenal"},
            "away": {"id": 43, "name": "Bournemouth"},
            "kickoff": "15:00",
            "score": {"home": 2, "away": 1},
            "league": {"id": 47, "name": "Premier League", "country": "England"},
            "status": {"status": "FT", "state": "finished"},
        },
        provider="live-football-api",
        fallback_date=datetime.now(timezone.utc) - timedelta(days=1),
    )

    cards, _ = await format_fixture_cards_helper(
        [fixture], db, _DummyPredictor(), endpoint="all", allow_live_form_fetch=False
    )

    card = cards[0]
    assert card["prediction_status"] == "BACKTEST"
    assert card["prediction_mode"] == "retrospective_backtest"
    assert card["prediction_eligible"] is True
    assert card["top_tip"]["prediction_mode"] == "retrospective_backtest"
    assert card["top_tip"]["bettable"] is False
    assert card["prediction_provenance"]["probability_source"] == "test_poisson"
    assert card["prediction_provenance"]["retrospective"] is True
    assert card["prediction_provenance"]["published_pre_match"] is False
    assert card["home_score"] == 2 and card["away_score"] == 1
    # Replay results must not be mixed into the pre-match prediction record.
    assert (await db.execute(select(PredictionLog).where(PredictionLog.provider_fixture_id == "888203"))).scalar_one_or_none() is None


@pytest.mark.asyncio
async def test_finished_fixture_with_incomplete_form_reports_missing_form(isolated_db, monkeypatch):
    db, _, _ = isolated_db
    import team_form_integrity_service as tfi

    class _EmptyIntegrity:
        async def hydrate_fixtures_batch(self, *args, **kwargs):
            return {"888204": {"form_completeness": {}, "form_provider": "live-football-api"}}

    monkeypatch.setattr(tfi, "get_team_form_integrity_engine", lambda: _EmptyIntegrity())
    fixture = LiveFixtureItem({
        "id": 888204,
        "home": {"id": 142, "name": "Unseen Home FC"},
        "away": {"id": 143, "name": "Unseen Away FC"},
        "kickoff": "15:00",
        "score": {"home": 1, "away": 0},
        "league": {"id": 948, "name": "Test League", "country": "Testland"},
        "status": {"status": "FT", "state": "finished"},
    }, provider="live-football-api", fallback_date=datetime.now(timezone.utc) - timedelta(days=1))

    cards, _ = await format_fixture_cards_helper(
        [fixture], db, _DummyPredictor(), endpoint="all", allow_live_form_fetch=False
    )
    assert len(cards) == 1
    assert cards[0]["prediction_status"] == "BLOCKED"
    assert cards[0]["readiness_reason"] == "MISSING_VERIFIED_FORM"
    assert cards[0]["top_tip"]["prob_pct"] is None


@pytest.mark.asyncio
async def test_match_analytics_uses_main_card_output_without_fabricated_quote(isolated_db, monkeypatch):
    db, _, _ = isolated_db
    fixture = HistoricalMatch(
        external_id="analytics-fixture-1",
        home_team="Real Home FC",
        away_team="Real Away FC",
        league_id="PL",
        match_date=datetime.now(timezone.utc) + timedelta(days=1),
        provider="live-football-api",
        provider_fixture_id="analytics-fixture-1",
        source_classification="provider_verified",
        status="scheduled",
        home_logo="https://provider.test/home.png",
        away_logo="https://provider.test/away.png",
        home_team_id="home-id",
        away_team_id="away-id",
    )
    db.add(fixture)
    await db.commit()

    card = {
        "home_team": "Real Home FC", "away_team": "Real Away FC",
        "home_team_id": "home-id", "away_team_id": "away-id",
        "home_logo": "https://provider.test/home.png", "away_logo": "https://provider.test/away.png",
        "league_id": "PL", "provider_competition_id": "comp-1", "league_name": "Premier League", "country": "England",
        "fixture_status": "scheduled", "match_date_utc": fixture.match_date.isoformat(),
        "home_probability": 0.62, "draw_probability": 0.23, "away_probability": 0.15,
        "model_probabilities": {"over_2_5": 0.58}, "expected_goals": {"home": 1.8, "away": 0.9},
        "prediction_status": "READY", "prediction_eligible": True,
        "prediction_provenance": {"probability_source": "test_poisson", "retrospective": False},
        "readiness_reason": None, "form_readiness": {"readiness": "READY", "counts": {"home_overall": 5}},
        "top_tip": {"label": "Over 1.5 Goals", "market": "Over 1.5 Goals", "prob_pct": 81, "odds": 1.31},
        "tips": [{"label": "Over 1.5 Goals", "market": "Over 1.5 Goals", "prob_pct": 81, "odds": 1.31}],
        "home_form": ["W", "D", "W", "L", "W"], "away_form": ["D", "L", "W", "W", "D"],
        "home_venue_form": ["W"] * 5, "away_venue_form": ["D"] * 5,
        "home_form_details": [], "home_venue_form_details": [], "away_form_details": [], "away_venue_form_details": [],
        "home_venue_scope_verified": True, "away_venue_scope_verified": True,
    }

    async def fake_cards(*args, **kwargs):
        return [card], {}

    monkeypatch.setattr(main, "format_fixture_cards_helper", fake_cards)
    data = await main.get_match_analytics(
        home_team="Real Home FC", away_team="Real Away FC", external_id="analytics-fixture-1",
        home_team_id="home-id", away_team_id="away-id", db=db, predictor=_DummyPredictor(),
    )

    assert data["match_info"]["home_logo"] == "https://provider.test/home.png"
    assert data["match_info"]["prediction_status"] == "READY"
    assert data["probs"]["over_2_5"] == 0.58
    assert data["recommended_tickets"][0]["selection"] == "Over 1.5 Goals"
    assert data["match_info"]["home_odds"] is None
    assert data["match_info"]["away_odds"] is None


@pytest.mark.asyncio
async def test_postponed_fixture_stays_blocked_after_form_hydration(isolated_db):
    db, _, _ = isolated_db
    import team_form_integrity_service as tfi
    ready_bundle = {
        "home_form": ["W", "W", "D", "W", "W"],
        "home_venue_form": ["W", "W", "W", "D", "W"],
        "away_form": ["L", "L", "D", "L", "W"],
        "away_venue_form": ["L", "L", "L", "D", "L"],
        "form_completeness": {},
        "form_provider": "live-football-api",
    }

    class _ReadyIntegrity:
        async def hydrate_fixtures_batch(self, *args, **kwargs):
            return {"888203": ready_bundle}

    orig_get_engine = tfi.get_team_form_integrity_engine
    tfi.get_team_form_integrity_engine = lambda: _ReadyIntegrity()
    try:
        postponed = LiveFixtureItem({
            "id": 888203,
            "home": {"id": 42, "name": "Arsenal"},
            "away": {"id": 43, "name": "Bournemouth"},
            "kickoff": "15:00",
            "league": {"id": 47, "name": "Premier League", "country": "England"},
            "status": {"status": "PST", "display": "Postponed", "state": "postponed"},
        }, provider="live-football-api", fallback_date=_future_lagos_date())
        cards, _ = await format_fixture_cards_helper(
            [postponed], db, _DummyPredictor(), endpoint="all", allow_live_form_fetch=False
        )
        assert cards[0]["fixture_status"] == "postponed"
        assert cards[0]["prediction_status"] == "BLOCKED"
        assert cards[0]["prediction_eligible"] is False
        assert cards[0]["readiness_reason"] == "FIXTURE_POSTPONED"
    finally:
        tfi.get_team_form_integrity_engine = orig_get_engine


@pytest.mark.asyncio
async def test_all_33_predict_endpoints_independently_and_contact_form(isolated_db):
    db, session_maker, user = isolated_db
    token = create_access_token({"sub": str(user.id)})
    headers = {"Authorization": f"Bearer {token}"}

    async def override_db():
        async with session_maker() as s:
            yield s

    app.dependency_overrides[get_db] = override_db
    app.state.predictor = PredictorService()
    app.state.screener = None
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # Verify Structured Contact Form Validation
            bad_contact = await client.post("/api/support/contact", json={"name": "A", "email": "bad-email", "phone": "123", "message": "short"})
            assert bad_contact.status_code == 422

            ok_contact = await client.post(
                "/api/support/contact",
                json={"name": "Tunde Adeyemi", "email": "tunde@example.com", "phone": "+234 803 123 4567", "message": "Please check Premier League odds sync for Arsenal match."},
            )
            assert ok_contact.status_code == 200
            assert ok_contact.json()["status"] == "received"
            assert ok_contact.json()["ticket_id"].startswith("SM-")

            # Independently query ALL 33 /predict/* endpoints with strict domain parameters
            base = {"home_team": "Arsenal", "away_team": "Bournemouth", "league_id": "PL", "bankroll": 100000.0}
            endpoint_payloads = [
                ("/predict/home-win", {**base, "home_odds": 1.65}),
                ("/predict/draw", {**base, "draw_odds": 4.20}),
                ("/predict/away-win", {**base, "away_odds": 5.50}),
                ("/predict/double-chance", {**base, "home_odds": 1.43, "draw_odds": 4.50, "away_odds": 7.20, "double_chance_1x_odds": 1.12, "double_chance_x2_odds": 1.43}),
                ("/predict/over-1-5", {**base, "over_odds": 1.28}),
                ("/predict/over-2-5", {**base, "over_odds": 1.95}),
                ("/predict/over-3-5", {**base, "over_odds": 3.40}),
                ("/predict/btts-yes", {**base, "btts_odds": 2.05}),
                ("/predict/btts-no", {**base, "btts_no_odds": 1.90}),
                ("/predict/ht-result", {**base, "h_odds": 2.30, "d_odds": 2.25, "a_odds": 5.00}),
                ("/predict/win-to-nil", {**base, "odds": 2.85}),
                ("/predict/correct-score", dict(base)),
                ("/predict/corners-total", {**base, "line": 9.5, "over_odds": 1.90, "under_odds": 1.90}),
                ("/predict/corners-1x2", dict(base)),
                ("/predict/cards-total", {**base, "line": 3.5, "over_odds": 1.85, "under_odds": 1.95}),
                ("/predict/cards-1x2", {**base, "home_odds": 2.10, "draw_odds": 4.00, "away_odds": 2.50}),
                ("/predict/goal-both-halves", {**base, "odds": 1.85}),
                ("/predict/team-total-goals", {**base, "target_team": "Arsenal", "venue": "home", "line": 1.5, "over_odds": 1.85, "under_odds": 1.95}),
                ("/predict/btts-over-2-5", {**base, "odds": 2.35}),
                ("/predict/away-underdog", {**base, "away_odds": 5.50}),
                ("/predict/fade-underdog", {**base, "home_odds": 1.55, "away_odds": 6.00}),
                ("/predict/form-gap", {**base, "home_odds": 1.65, "away_odds": 5.50}),
                ("/predict/underdog-trap", {**base, "home_odds": 2.20, "away_odds": 3.10}),
                ("/predict/ml-predictor", {**base, "home_odds": 1.65, "draw_odds": 4.20, "away_odds": 5.50}),
                ("/predict/super-tips", {**base, "home_odds": 1.65, "draw_odds": 4.20, "away_odds": 5.50}),
                ("/predict/sure-bet", {**base, "market_odds": {"home_win": 1.43, "draw": 4.50, "away_win": 7.20}, "min_edge": 0.01}),
                ("/predict/straight-home-win", {**base, "home_odds": 2.15, "away_odds": 3.20}),
                ("/predict/team-to-score", {**base, "home_odds": 1.43, "away_odds": 7.20}),
                ("/predict/batch-scan", {"matches": [{**base, "home_odds": 1.65, "draw_odds": 4.20, "away_odds": 5.50}], "min_edge": 0.01}),
                ("/predict/accumulator", {"target_odds": 2.5, "max_legs": 3, "min_edge": 0.01, "min_probability": 0.50}),
                ("/predict/no-three-goals", {**base, "home_odds": 1.95, "away_odds": 3.80, "no_three_odds": 1.95}),
                ("/predict/strong-home-dc", {**base, "home_odds": 1.43, "draw_odds": 4.50, "away_odds": 7.20, "double_chance_1x_odds": 1.12}),
                ("/predict/value-screener", {**base, "home_odds": 1.65, "draw_odds": 4.20, "away_odds": 5.50, "min_edge": 0.02}),
            ]
            assert len(endpoint_payloads) == 33

            dc_odd_seen = None
            tts_odd_seen = None
            for path, payload in endpoint_payloads:
                if path == "/predict/accumulator":
                    # Avoid live API call inside accumulator during offline test
                    with patch.object(main, "_fetch_fixtures_for_lagos_date", AsyncMock(return_value=(ProviderResult(success=True, status_code=200, matches=[]), []))):
                        resp = await client.post(path, json=payload, headers=headers)
                else:
                    resp = await client.post(path, json=payload, headers=headers)
                assert resp.status_code == 200, f"{path} failed with {resp.status_code}: {resp.text}"
                body = resp.json()
                assert isinstance(body, dict), f"{path} non-dict body"
                if path == "/predict/double-chance" and body.get("pattern_matched"):
                    dc_odd_seen = body.get("odds")
                if path == "/predict/team-to-score" and body.get("pattern_matched"):
                    tts_odd_seen = body.get("odds")
                if path in ("/predict/correct-score", "/predict/corners-1x2") and body.get("pattern_matched"):
                    assert float(body.get("odds") or 0) > 1.0, f"{path} returned 0 odds"
                    assert float(body.get("probability") or 0) > 0.0, f"{path} returned 0 probability"

            if dc_odd_seen is not None:
                assert dc_odd_seen in (1.12, 1.43)
            if tts_odd_seen is not None:
                assert tts_odd_seen != 1.43
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_auto_persist_finished_history_and_club_disambiguation(isolated_db):
    db, _, _ = isolated_db
    # Seed ambiguous same-name club ("Inter") across two completely different countries/leagues:
    # - El Salvador (EL_PRIM) Inter lost 0-2 at home vs Alianza
    # - Italy (SA) Inter won 3-0 at home vs Bologna
    base_dt = datetime(2026, 11, 20, 18, 0)
    db.add_all([
        HistoricalMatch(
            external_id="hist_sv_inter_1", league_id="EL_PRIM",
            home_team="Inter", away_team="Alianza",
            home_team_id="sv_inter_99", away_team_id="sv_ali_88",
            match_date=base_dt, home_score=0, away_score=2,
            status="finished", provider="live-football-api", source_classification="provider_verified",
            raw_payload=json.dumps({"is_neutral": False}),
        ),
        HistoricalMatch(
            external_id="hist_it_inter_1", league_id="SA",
            home_team="Inter", away_team="Bologna",
            home_team_id="it_inter_1", away_team_id="it_bol_2",
            match_date=base_dt + timedelta(hours=1), home_score=3, away_score=0,
            status="finished", provider="live-football-api", source_classification="provider_verified",
            raw_payload=json.dumps({"is_neutral": False}),
        ),
    ])
    await db.commit()

    # Upcoming fixture for El Salvador Inter MUST show ['L'], NEVER Inter Milan's ['W']!
    sv_fixture = LiveFixtureItem(
        {
            "id": 991234,
            "home": {"id": "sv_inter_99", "name": "Inter"},
            "away": {"id": "sv_aguila_77", "name": "Águila"},
            "kickoff": "20:00",
            "league": {"id": 999, "name": "Primera Division", "country": "El Salvador"},
            "status": {"status": "NS", "state": "notstarted"},
        },
        provider="live-football-api",
        fallback_date="2026-11-26",
    )
    cards, _ = await format_fixture_cards_helper([sv_fixture], db, _DummyPredictor(), endpoint="all")
    assert len(cards) == 1
    assert cards[0]["home_form"] == ["L"]
    assert cards[0]["home_venue_form"] == ["L"]

    # Rendering a finished fixture automatically persists it into historical_matches
    ft_fixture = LiveFixtureItem(
        {
            "id": 995678,
            "home": {"id": "pan_udelas_1", "name": "UDELAS", "score": 2},
            "away": {"id": "pan_chor_2", "name": "Chorrillo", "score": 1},
            "kickoff": "16:00",
            "league": {"id": 888, "name": "Liga Prom", "country": "Panama"},
            "status": {"status": "FT", "state": "finished"},
        },
        provider="live-football-api",
        fallback_date="2026-11-25",
    )
    await format_fixture_cards_helper([ft_fixture], db, _DummyPredictor(), endpoint="all")
    saved_hm = (await db.execute(select(HistoricalMatch).where(HistoricalMatch.external_id == "995678"))).scalar_one_or_none()
    assert saved_hm is not None
    assert saved_hm.home_score == 2
    assert saved_hm.away_score == 1
    assert saved_hm.home_team_id == "pan_udelas_1"
    assert saved_hm.source_classification == "provider_verified"

    # Canonical cross-feed name matching: "Atl. Mineiro" matches "Atlético Mineiro" (BSA) & "Medellín" matches "Independiente Medellín" (COL)
    main._invalidate_history_form_index()
    base_d = datetime(2026, 10, 1, 20, 0)
    db.add_all([
        HistoricalMatch(external_id="lfa_bra_1", home_team_id="opta_1", away_team_id="opta_5", league_id="BSA", home_team="Atlético Mineiro", away_team="Flamengo", match_date=base_d + timedelta(days=5), home_score=2, away_score=1, status="finished", provider="live-football-api", source_classification="provider_verified", raw_payload=json.dumps({"is_neutral": False})),
        HistoricalMatch(external_id="live_bra_1", home_team_id="opta_1", away_team_id="opta_5", league_id="BSA", home_team="Atl. Mineiro", away_team="Flamengo", match_date=base_d + timedelta(days=5), home_score=2, away_score=1, status="finished", provider="live-football-api", source_classification="provider_verified", raw_payload=json.dumps({"is_neutral": False})),  # duplicate signature across feeds must dedup!
        HistoricalMatch(external_id="lfa_bra_2", home_team_id="opta_2", away_team_id="opta_1", league_id="BSA", home_team="Palmeiras", away_team="Atlético Mineiro", match_date=base_d + timedelta(days=10), home_score=1, away_score=1, status="finished", provider="live-football-api", source_classification="provider_verified", raw_payload=json.dumps({"is_neutral": False})),
        HistoricalMatch(external_id="lfa_col_1", home_team_id="opta_3", away_team_id="opta_4", league_id="COL", home_team="Independiente Medellín", away_team="Cali", match_date=base_d + timedelta(days=8), home_score=3, away_score=0, status="finished", provider="live-football-api", source_classification="provider_verified", raw_payload=json.dumps({"is_neutral": False})),
    ])
    await db.commit()
    main._invalidate_history_form_index()
    bra_col_fixtures = [
        LiveFixtureItem({"id": 996001, "home": {"id": "opta_1", "name": "Atl. Mineiro"}, "away": {"id": "opta_2", "name": "Palmeiras"}, "kickoff": "23:00", "league": {"id": 630, "name": "Serie A", "country": "Brazil"}, "status": {"status": "NS", "state": "notstarted"}}, provider="live-football-api", fallback_date="2026-11-26"),
        LiveFixtureItem({"id": 996002, "home": {"id": "opta_3", "name": "Medellín"}, "away": {"id": "opta_4", "name": "Cali"}, "kickoff": "23:30", "league": {"id": 650, "name": "Primera A", "country": "Colombia"}, "status": {"status": "NS", "state": "notstarted"}}, provider="live-football-api", fallback_date="2026-11-26"),
    ]
    bra_col_cards, _ = await format_fixture_cards_helper(bra_col_fixtures, db, _DummyPredictor(), endpoint="all")
    assert bra_col_cards[0]["home_form"] == ["D", "W"]  # deduplicated + canonicalized!
    assert bra_col_cards[0]["home_venue_form"] == ["W"]
    assert bra_col_cards[1]["home_form"] == ["W"]
    assert bra_col_cards[1]["home_venue_form"] == ["W"]



@pytest.mark.asyncio
async def test_calendar_details_without_historical_row(isolated_db, monkeypatch):
    import team_form_integrity_service as tfi
    db, _, _ = isolated_db
    day = _future_lagos_date()
    raw = {
        "id": 888202, "home": {"id": 42, "name": "Arsenal"},
        "away": {"id": 43, "name": "Bournemouth"}, "kickoff": "15:00",
        "league": {"id": 47, "name": "Premier League", "country": "England"},
        "status": {"status": "NS", "state": "notstarted"},
    }
    async def cached(service, date, refresh=False):
        return ProviderResult(success=True, matches=[raw] if date == day else [])

    monkeypatch.setattr(main, "_fetch_date_with_raw_cache", cached)
    monkeypatch.setattr(main, "fetch_league_table", AsyncMock(return_value={}))
    integrity = tfi.get_team_form_integrity_engine()
    monkeypatch.setattr(integrity, "hydrate_fixtures_batch", AsyncMock(return_value={
        "888202": {
            "home_form": list("WWDWW"), "home_venue_form": list("WWWDW"),
            "away_form": list("LLDLW"), "away_venue_form": list("LLLDL"),
            "form_completeness": {}, "form_provider": "live-football-api",
        }}))
    monkeypatch.setattr(integrity, "get_head_to_head", AsyncMock(return_value={}))
    kwargs = dict(home_team="Arsenal", away_team="Bournemouth", home_team_id="42",
                  away_team_id="43", external_id="888202", match_date=day+"T15:00:00Z",
                  db=db, predictor=_DummyPredictor())
    slate = await main.get_calendar_daily_slate(date=day, limit=25, db=db, predictor=kwargs["predictor"])
    assert slate.status_code == 200, slate.body
    card, = json.loads(slate.body)["matches"]
    assert str(card["external_id"]) == kwargs["external_id"]
    assert str(card["home_team_id"]) == kwargs["home_team_id"]
    assert str(card["away_team_id"]) == kwargs["away_team_id"]
    assert datetime.fromisoformat(card["match_date_utc"]) == datetime.fromisoformat(kwargs["match_date"])
    data = await main.get_match_analytics(**kwargs)
    assert data["match_info"]["prediction_status"] == "READY"
    assert data["probs"]["home_win"] == 0.66
    assert data["probs"]["cards_over_35"] > 0
    rows = {row["endpoint_id"]: row for row in data["audit_endpoints"]}
    assert set(rows) == set(card["qualified_endpoints"])
    assert rows["double-chance"]["model_prob"] == "87%"
    assert rows["over-2-5"]["model_prob"] == "57%"
    assert not {"away-win", "cards-total", "corners-total"}.intersection(rows)
    assert "straight-home-win" in rows
    selected = await main.get_match_analytics(prediction_endpoint="over-2-5", **kwargs)
    assert selected["match_info"]["prediction"] == card["endpoint_tips"]["over-2-5"]
    assert selected["recommended_tickets"][0]["probability"] == "57%"
    unqualified = await main.get_match_analytics(prediction_endpoint="away-win", **kwargs)
    assert unqualified["match_info"]["prediction"] is None
    assert unqualified["recommended_tickets"] == []
    assert "no longer available" in unqualified["prediction_reason"]
    kwargs["external_id"] = "888203"
    missing = await main.get_match_analytics(**kwargs)
    assert missing["audit_endpoints"] == [] and not missing["probs"]


def test_runtime_neon_sslmode():
    from sqlalchemy.dialects.postgresql.asyncpg import PGDialect_asyncpg
    url = main._asyncpg_url("postgresql+asyncpg://user@db.neon.tech/sports?sslmode=require")
    _, options = PGDialect_asyncpg().create_connect_args(url)
    assert options["ssl"] == "require" and "sslmode" not in options
