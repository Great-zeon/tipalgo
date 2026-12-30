import asyncio
import json
from datetime import datetime, timezone, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from main import (
    Base,
    HistoricalMatch,
    LeagueTable,
    PredictorService,
    ensure_recent_history_populated,
    format_fixture_cards_helper,
    get_both_teams_recent_matches,
    get_h2h_home_wins,
    get_team_recent_matches,
    get_team_venue_form,
    persist_finished_provider_records_to_history,
)
from team_form_integrity_service import (
    LiveFootballHistoryClient,
    TeamFormIntegrityEngine,
    compute_independent_h2h,
    compute_independent_team_form,
    validate_provider_historical_fixture,
)


def _lfa_match(
    fid: str,
    date_str: str,
    home_name: str,
    away_name: str,
    hs,
    as_,
    *,
    home_id: str = "100",
    away_id: str = "200",
    status: str = "FT",
    comp: str = "Serie A",
    country: str = "Brazil",
    league_id: str = "1165",
    provider: str = "live-football-api",
    source_classification: str = "provider_verified",
):
    return {
        "id": fid,
        "provider": provider,
        "source_classification": source_classification,
        # Synthetic fixtures explicitly identify ordinary home/away venues.
        "is_neutral": False,
        "date": date_str,
        "status": status,
        "league": {"id": league_id, "name": comp, "country": country},
        "home": {"id": home_id, "name": home_name, "score": hs},
        "away": {"id": away_id, "name": away_name, "score": as_},
    }


@pytest.fixture
async def async_db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    SessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with SessionLocal() as session:
        yield session
    await engine.dispose()


@pytest.mark.asyncio
async def test_predictor_uses_only_complete_verified_form_when_standings_are_missing(monkeypatch):
    import main

    async def no_standings(_db, _league_id):
        return {}

    monkeypatch.setattr(main, "fetch_league_table", no_standings)
    def records(prefix, scored, conceded):
        return [
            {"fixture_id": f"{prefix}-{i}", "team_goals": scored, "opp_goals": conceded, "status": "FT"}
            for i in range(5)
        ]

    bundle = {
        "home_form": ["W", "D", "W", "L", "W"],
        "away_form": ["L", "D", "W", "D", "L"],
        "home_venue_form": ["W", "D", "W", "L", "W"],
        "away_venue_form": ["L", "D", "W", "D", "L"],
        "home_form_details": records("ho", 2, 1),
        "away_form_details": records("ao", 1, 1),
        "home_venue_form_details": records("hv", 2, 0),
        "away_venue_form_details": records("av", 1, 2),
        "form_completeness": {},
    }

    result = await main.PredictorService().get_probabilities(
        object(), "Home FC", "Away FC", "NO_TABLE", allow_live_fetch=False,
        precomputed_form_bundle=bundle,
    )

    assert result["source"] == "verified_form_only"
    assert result["prediction_eligible"] is True
    assert result["confidence_capped"] is True
    assert result["home_pos"] == result["away_pos"] == 10  # neutral placeholder, not asserted standings
    assert result["expected_goals"]["home"] > result["expected_goals"]["away"]
    assert abs(sum(result["all_probs"][key] for key in ("home_win", "draw", "away_win")) - 1.0) < 1e-9

    bundle["away_venue_form_details"] = records("av", 1, 2)[:4]
    with pytest.raises(main.InsufficientDataError):
        await main.PredictorService().get_probabilities(
            object(), "Home FC", "Away FC", "NO_TABLE", allow_live_fetch=False,
            precomputed_form_bundle=bundle,
        )


# ==============================================================================
# A. Overall Form Cases
# ==============================================================================
def test_overall_form_all_wins_all_losses_all_draws_mixed_partial_and_empty():
    cutoff = datetime(2026, 11, 26, 15, 0, tzinfo=timezone.utc)

    # 5 Wins
    wins = [
        _lfa_match(f"w{i}", f"2026-11-{10 + i:02d} 20:00", "Alpha FC", f"Opp {i}", 2, 0, home_id="10", away_id=str(300 + i))
        for i in range(5)
    ]
    res_w = compute_independent_team_form(wins, team_name="Alpha FC", team_id="10", target_kickoff_utc=cutoff)
    assert res_w["symbols"] == ["W", "W", "W", "W", "W"]
    assert res_w["verified_count"] == 5
    assert res_w["status"] == "complete"

    # 5 Losses
    losses = [
        _lfa_match(f"l{i}", f"2026-11-{10 + i:02d} 20:00", "Alpha FC", f"Opp {i}", 0, 1, home_id="10", away_id=str(300 + i))
        for i in range(5)
    ]
    res_l = compute_independent_team_form(losses, team_name="Alpha FC", team_id="10", target_kickoff_utc=cutoff)
    assert res_l["symbols"] == ["L", "L", "L", "L", "L"]

    # 5 Draws
    draws = [
        _lfa_match(f"d{i}", f"2026-11-{10 + i:02d} 20:00", f"Opp {i}", "Alpha FC", 1, 1, home_id=str(300 + i), away_id="10")
        for i in range(5)
    ]
    res_d = compute_independent_team_form(draws, team_name="Alpha FC", team_id="10", target_kickoff_utc=cutoff)
    assert res_d["symbols"] == ["D", "D", "D", "D", "D"]

    # Mixed WDLWL ordered newest-to-oldest
    mixed = [
        _lfa_match("m1", "2026-11-24 20:00", "Alpha FC", "Opp1", 3, 1, home_id="10", away_id="11"),  # W
        _lfa_match("m2", "2026-11-20 20:00", "Opp2", "Alpha FC", 2, 2, home_id="12", away_id="10"),  # D
        _lfa_match("m3", "2026-11-16 20:00", "Alpha FC", "Opp3", 0, 2, home_id="10", away_id="13"),  # L
        _lfa_match("m4", "2026-11-12 20:00", "Opp4", "Alpha FC", 0, 1, home_id="14", away_id="10"),  # W
        _lfa_match("m5", "2026-11-08 20:00", "Alpha FC", "Opp5", 1, 2, home_id="10", away_id="15"),  # L
        _lfa_match("m0", "2026-11-01 20:00", "Alpha FC", "Opp0", 4, 0, home_id="10", away_id="16"),  # older
    ]
    res_m = compute_independent_team_form(mixed, team_name="Alpha FC", team_id="10", target_kickoff_utc=cutoff)
    assert res_m["symbols"] == ["W", "D", "L", "W", "L"]
    assert res_m["matches"][0]["fixture_id"] == "m1"
    assert res_m["matches"][-1]["fixture_id"] == "m5"

    # Partial (< 5 games -> never padded!)
    res_p = compute_independent_team_form(mixed[:3], team_name="Alpha FC", team_id="10", target_kickoff_utc=cutoff)
    assert res_p["symbols"] == ["W", "D", "L"]
    assert res_p["verified_count"] == 3
    assert res_p["status"] == "partial"
    assert "3/5" in res_p["label"]

    # Empty (0 games -> unavailable)
    res_empty = compute_independent_team_form([], team_name="Alpha FC", team_id="10", target_kickoff_utc=cutoff)
    assert res_empty["symbols"] == []
    assert res_empty["verified_count"] == 0
    assert res_empty["status"] == "unavailable"
    assert res_empty["audit_state"] == "EMPTY"
    assert res_empty["label"] == "Recent form unavailable"


@pytest.mark.asyncio
async def test_historical_match_season_survives_verified_cache_persistence(async_db):
    raw = _lfa_match("season_fixture_1", "2026-11-20T20:00:00Z", "Alpha FC", "Beta FC", 2, 1)
    raw["league"]["season"] = 2026
    record = validate_provider_historical_fixture(raw)
    assert record is not None
    assert record["season"] == 2026

    engine = TeamFormIntegrityEngine(LiveFootballHistoryClient(api_key=""))
    await engine._persist_verified_matches_to_db(async_db, [record])
    loaded = await engine._load_verified_db_matches(async_db, team_ids={"100"})
    assert len(loaded) == 1
    assert loaded[0]["fixture_id"] == "season_fixture_1"
    assert loaded[0]["season"] == 2026


@pytest.mark.asyncio
async def test_verified_history_refresh_updates_competition_identity(async_db):
    raw = _lfa_match("competition_update_1", "2026-11-20T20:00:00Z", "Alpha FC", "Beta FC", 2, 1)
    record = validate_provider_historical_fixture(raw)
    assert record is not None

    existing = HistoricalMatch(
        external_id=record["fixture_id"],
        home_team="Old Home",
        away_team="Old Away",
        home_team_id="900",
        away_team_id="901",
        home_score=1,
        away_score=0,
        league_id="OLD_LEAGUE",
        match_date=datetime(2026, 11, 20, 20, 0),
        status="finished",
        source_classification="provider_verified",
        provider="live-football-api",
    )
    async_db.add(existing)
    await async_db.flush()

    engine = TeamFormIntegrityEngine(LiveFootballHistoryClient(api_key=""))
    await engine._persist_verified_matches_to_db(async_db, [record])

    assert existing.provider_competition_id == "1165"
    assert (existing.home_team, existing.away_team) == ("Alpha FC", "Beta FC")
    assert (existing.home_team_id, existing.away_team_id) == ("100", "200")


@pytest.mark.asyncio
async def test_finished_provider_history_replaces_stale_identity_and_score(async_db):
    existing = HistoricalMatch(
        external_id="finished_update_1",
        home_team="Old Home",
        away_team="Old Away",
        home_score=0,
        away_score=0,
        league_id="OLD_LEAGUE",
        match_date=datetime(2026, 11, 20, 20, 0),
        status="live",
        provider="live-football-api",
        source_classification="provider_verified",
        provider_status="live",
    )
    async_db.add(existing)
    await async_db.flush()

    updated = await persist_finished_provider_records_to_history(async_db, [{
        "external_id": "finished_update_1",
        "home_team": "Alpha FC",
        "away_team": "Beta FC",
        "home_team_id": "100",
        "away_team_id": "200",
        "provider_competition_id": "1165",
        "home_score": 2,
        "away_score": 1,
        "league_id": "BRA_SERIE_A",
        "match_date": "2026-11-20T20:00:00Z",
        "status": "finished",
        "provider_status": "FT",
        "provider": "live-football-api",
        "source_classification": "provider_verified",
        "raw_payload": {"id": "finished_update_1", "status": "FT"},
    }])

    assert updated == 1
    assert (existing.home_team, existing.away_team) == ("Alpha FC", "Beta FC")
    assert (existing.home_score, existing.away_score) == (2, 1)
    assert existing.status == "finished"
    assert existing.provider_status == "FT"
    assert existing.provider_competition_id == "1165"
    assert existing.home_team_id == "100"
    assert existing.away_team_id == "200"
    assert json.loads(existing.raw_payload) == {"id": "finished_update_1", "status": "FT"}


# ==============================================================================
# B. Home & Away Venue Isolation and Team W/D/L Perspective
# ==============================================================================
def test_home_away_venue_isolation_and_perspective():
    cutoff = datetime(2026, 11, 26, 15, 0, tzinfo=timezone.utc)
    # Alpha FC loses at home every time, wins away every time -> home form != away form != overall form!
    matches = [
        _lfa_match("g6", "2026-11-24 20:00", "Opp1", "Alpha FC", 0, 2, home_id="21", away_id="10"),  # Away W
        _lfa_match("g5", "2026-11-20 20:00", "Alpha FC", "Opp2", 0, 1, home_id="10", away_id="22"),  # Home L
        _lfa_match("g4", "2026-11-16 20:00", "Opp3", "Alpha FC", 1, 3, home_id="23", away_id="10"),  # Away W
        _lfa_match("g3", "2026-11-12 20:00", "Alpha FC", "Opp4", 1, 2, home_id="10", away_id="24"),  # Home L
        _lfa_match("g2", "2026-11-08 20:00", "Opp5", "Alpha FC", 0, 1, home_id="25", away_id="10"),  # Away W
        _lfa_match("g1", "2026-11-04 20:00", "Alpha FC", "Opp6", 2, 2, home_id="10", away_id="26"),  # Home D
    ]

    overall = compute_independent_team_form(matches, team_name="Alpha FC", team_id="10", venue=None, target_kickoff_utc=cutoff)
    home_only = compute_independent_team_form(matches, team_name="Alpha FC", team_id="10", venue="home", target_kickoff_utc=cutoff)
    away_only = compute_independent_team_form(matches, team_name="Alpha FC", team_id="10", venue="away", target_kickoff_utc=cutoff)

    assert overall["symbols"] == ["W", "L", "W", "L", "W"]
    assert home_only["symbols"] == ["L", "L", "D"]
    assert all(m["venue"] == "home" for m in home_only["matches"])
    assert away_only["symbols"] == ["W", "W", "W"]
    assert all(m["venue"] == "away" for m in away_only["matches"])

    # Opposite perspective on the exact same match g6 (Opp1 0-2 Alpha FC) -> Opp1 got L!
    opp1_home = compute_independent_team_form(matches, team_name="Opp1", team_id="21", venue="home", target_kickoff_utc=cutoff)
    assert opp1_home["symbols"] == ["L"]
    assert opp1_home["matches"][0]["team_goals"] == 0
    assert opp1_home["matches"][0]["opp_goals"] == 2
    assert opp1_home["matches"][0]["opponent"] == "Alpha FC"


def test_explicit_neutral_fixture_is_excluded_from_home_and_away_form():
    cutoff = datetime(2026, 11, 26, 15, 0, tzinfo=timezone.utc)
    neutral = _lfa_match(
        "neutral_final", "2026-11-21T22:30:00Z", "Atl. Mineiro", "Boca Juniors",
        0, 2, home_id="1209", away_id="17958",
    )
    neutral["is_neutral"] = True
    parsed = validate_provider_historical_fixture(neutral)
    assert parsed is not None and parsed["is_neutral"] is True

    overall = compute_independent_team_form(
        [neutral], team_name="Atl. Mineiro", team_id="1209", venue=None,
        target_kickoff_utc=cutoff,
    )
    home = compute_independent_team_form(
        [neutral], team_name="Atl. Mineiro", team_id="1209", venue="home",
        target_kickoff_utc=cutoff,
    )
    away = compute_independent_team_form(
        [neutral], team_name="Boca Juniors", team_id="17958", venue="away",
        target_kickoff_utc=cutoff,
    )
    home_listed = compute_independent_team_form(
        [neutral], team_name="Atl. Mineiro", team_id="1209", venue="home",
        target_kickoff_utc=cutoff, include_unverified_venue=True,
    )
    assert overall["symbols"] == ["L"]
    assert overall["matches"][0]["venue"] == "neutral"
    assert home["symbols"] == []
    assert away["symbols"] == []
    assert home_listed["symbols"] == []


def test_venue_form_rejects_unknown_neutral_status():
    cutoff = datetime(2026, 11, 26, 15, 0, tzinfo=timezone.utc)
    raw = _lfa_match("unknown_venue", "2026-11-21T22:30:00Z", "Atl. Mineiro", "Boca Juniors", 0, 2, home_id="1209", away_id="17958")
    raw.pop("is_neutral")
    result = compute_independent_team_form(
        [raw], team_name="Atl. Mineiro", team_id="1209", venue="home",
        target_kickoff_utc=cutoff,
    )
    assert result["symbols"] == []

    listed = compute_independent_team_form(
        [raw], team_name="Atl. Mineiro", team_id="1209", venue="home",
        target_kickoff_utc=cutoff, include_unverified_venue=True,
    )
    assert listed["symbols"] == ["L"]
    assert listed["matches"][0]["venue_verified"] is False
    assert listed["matches"][0]["venue"] == "unknown"
    assert listed["venue_scope_verified"] is False


def test_venue_listed_display_is_separate_from_prediction_verified_form():
    from team_form_integrity_service import evaluate_form_readiness

    cutoff = datetime(2026, 11, 26, 15, 0, tzinfo=timezone.utc)
    raw = _lfa_match("display_only", "2026-11-21T22:30:00Z", "Atl. Mineiro", "Boca Juniors", 0, 2, home_id="1209", away_id="17958")
    raw.pop("is_neutral")
    overall = compute_independent_team_form(
        [raw], team_name="Atl. Mineiro", team_id="1209", venue=None, target_kickoff_utc=cutoff,
    )
    strict_home = compute_independent_team_form(
        [raw], team_name="Atl. Mineiro", team_id="1209", venue="home", target_kickoff_utc=cutoff,
    )
    listed_home = compute_independent_team_form(
        [raw], team_name="Atl. Mineiro", team_id="1209", venue="home", target_kickoff_utc=cutoff,
        include_unverified_venue=True,
    )
    empty = compute_independent_team_form([], team_name="Boca Juniors", team_id="17958", venue="away", target_kickoff_utc=cutoff)
    bundle = TeamFormIntegrityEngine._format_fixture_form_bundle(
        overall, strict_home, empty, empty, listed_home, empty,
    )
    assert bundle["home_form"] == ["L"]
    assert bundle["home_venue_form"] == []
    assert bundle["home_venue_listed_form"] == ["L"]
    assert bundle["home_venue_scope_verified"] is False
    assert evaluate_form_readiness(bundle)["readiness"] != "READY"


def test_complete_provider_listed_home_away_form_can_satisfy_role_readiness():
    from team_form_integrity_service import evaluate_form_readiness

    readiness = evaluate_form_readiness({
        "home_form": ["W", "D", "W", "L", "W"],
        "home_venue_form": [],
        "home_venue_listed_form": ["W", "W", "D", "W", "W"],
        "home_venue_scope_verified": False,
        "away_form": ["L", "D", "W", "L", "D"],
        "away_venue_form": [],
        "away_venue_listed_form": ["L", "L", "D", "L", "W"],
        "away_venue_scope_verified": False,
    })
    assert readiness["readiness"] == "READY"
    assert readiness["eligible_for_prediction"] is True
    assert readiness["venue_scope_verified"] == {"home_home": False, "away_away": False}
    assert readiness["venue_role_form_basis"] == {
        "home_home": "provider_listed_home", "away_away": "provider_listed_away"
    }


def test_youth_team_history_can_be_verified_without_making_youth_predictions_eligible():
    raw = _lfa_match(
        "youth-history-1", "2026-11-21T22:30:00Z", "Kairat U19", "H. Kralove U19", 1, 0,
        home_id="138058", away_id="71483", comp="UEFA Youth League", league_id="7976",
    )
    normalized = validate_provider_historical_fixture(raw)
    assert normalized is not None
    assert normalized["home_team_id"] == "138058"
    assert normalized["away_team_id"] == "71483"


# ==============================================================================
# C. Boundary, Exclusions, Timezone & Mixed Competitions
# ==============================================================================
def test_kickoff_boundary_exclusions_timezone_and_competitions():
    # Match in Brazil/Argentina at 2026-11-25 23:00 UTC (= 2026-11-26 00:00 WAT)
    target_ko = datetime(2026, 11, 25, 23, 0, tzinfo=timezone.utc)
    records = [
        # Target fixture itself -> must NEVER enter form even if already FT
        _lfa_match("target_99", "2026-11-25 23:00", "Atl. Mineiro", "Corinthians", 1, 1, home_id="1209", away_id="69157"),
        # Future completed match after kickoff -> must NEVER leak
        _lfa_match("future_1", "2026-11-29 22:30", "Atl. Mineiro", "Vasco", 3, 0, home_id="1209", away_id="999"),
        # Same UTC day later than cutoff -> excluded
        _lfa_match("later_same_day", "2026-11-25 23:30", "Atl. Mineiro", "Bahia", 2, 0, home_id="1209", away_id="888"),
        # Unfinished / postponed / cancelled / live matches -> excluded
        _lfa_match("live_1", "2026-11-24 20:00", "Atl. Mineiro", "Gremio", 1, 0, home_id="1209", away_id="777", status="1H"),
        _lfa_match("pst_1", "2026-11-23 20:00", "Atl. Mineiro", "Cruzeiro", 0, 0, home_id="1209", away_id="776", status="PST"),
        _lfa_match("canc_1", "2026-11-22 20:00", "Atl. Mineiro", "Palmeiras", 1, 0, home_id="1209", away_id="775", status="CANC"),
        # Non-senior U20 team -> excluded
        _lfa_match("u20_1", "2026-11-22 15:00", "Atl. Mineiro U20", "Corinthians U20", 4, 0, home_id="1209", away_id="774", comp="Brasileiro U20"),
        # Authentic completed senior matches across Cup, Sudamericana, and Serie A strictly before cutoff
        _lfa_match("1388261", "2026-11-21 22:30", "Atl. Mineiro", "Boca Juniors", 0, 2, home_id="1209", away_id="17958", comp="CONMEBOL Sudamericana"),
        _lfa_match("879527", "2026-11-14 21:30", "Mirassol", "Atl. Mineiro", 0, 0, home_id="5001", away_id="1209", comp="Serie A"),
        _lfa_match("887644", "2026-11-07 21:00", "Atl. Mineiro", "Grêmio", 1, 1, home_id="1209", away_id="5002", comp="Copa do Brasil"),
    ]

    form = compute_independent_team_form(
        records,
        team_name="Atl. Mineiro",
        team_id="1209",
        target_kickoff_utc=target_ko,
        exclude_fixture_id="target_99",
    )
    assert [m["fixture_id"] for m in form["matches"]] == ["1388261", "879527", "887644"]
    assert form["symbols"] == ["L", "D", "D"]
    assert [m["competition"] for m in form["matches"]] == [
        "CONMEBOL Sudamericana",
        "Serie A",
        "Copa do Brasil",
    ]


# ==============================================================================
# D. Validation, Provenance Exclusivity & Deduplication
# ==============================================================================
def test_validation_rejects_seed_espn_bad_scores_and_duplicates():
    # Reject ESPN, seed, manual, synthetic IDs, boolean scores, missing scores
    assert validate_provider_historical_fixture(_lfa_match("espn_1", "2026-11-20 15:00", "Arsenal", "Chelsea", 2, 1, provider="espn-public")) is None
    assert validate_provider_historical_fixture(_lfa_match("seed_1", "2026-11-20 15:00", "Arsenal", "Chelsea", 2, 1, provider="standings_seed", source_classification="seed")) is None
    assert validate_provider_historical_fixture(_lfa_match("SYN-123", "2026-11-20 15:00", "Arsenal", "Chelsea", 2, 1)) is None
    assert validate_provider_historical_fixture(_lfa_match("123456", "2026-11-20 15:00", "Arsenal", "Chelsea", None, 1)) is None
    assert validate_provider_historical_fixture(_lfa_match("123457", "2026-11-20 15:00", "Arsenal", "Chelsea", True, 1)) is None
    assert validate_provider_historical_fixture(_lfa_match("123458", "2026-11-20 15:00", "Arsenal", "Chelsea", -1, 1)) is None
    # Legacy 25-char base36 hex IDs lacking team IDs (ambiguous clubs + WAT-shifted dates) must be rejected
    assert validate_provider_historical_fixture(_lfa_match("dy4takngn3a54mps14x3ddi50", "2026-11-07 23:00", "Independiente", "Real Tomayapo", 0, 2, home_id="", away_id="")) is None

    # Deduplicate same fixture_id and same-day / ±48h legacy hex duplicate (numeric ID always wins)
    dups = [
        _lfa_match("55501", "2026-11-20 18:00", "Boca Juniors", "River Plate", 1, 0, home_id="17958", away_id="9122"),
        _lfa_match("55501", "2026-11-20 18:00", "Boca Juniors", "River Plate", 1, 0, home_id="17958", away_id="9122"),
        _lfa_match("55502", "2026-11-20 18:00", "Boca Juniors", "CA River Plate", 1, 0, home_id="17958", away_id="9122"),
        _lfa_match("f3muqo8nhjkxwqgv9kmrwnuhg", "2026-11-08 21:00", "Atl. Mineiro", "Grêmio", 1, 1, home_id="1209", away_id="5002"),
        _lfa_match("887644", "2026-11-07 21:00", "Atl. Mineiro", "Grêmio", 1, 1, home_id="1209", away_id="5002"),
    ]
    res = compute_independent_team_form(dups, team_name="Boca Juniors", team_id="17958")
    assert res["verified_count"] == 1
    assert res["symbols"] == ["W"]
    res_gremio = compute_independent_team_form(dups, team_name="Atl. Mineiro", team_id="1209")
    assert res_gremio["verified_count"] == 1
    assert res_gremio["matches"][0]["fixture_id"] == "887644"


def test_history_requires_explicit_provider_identity_and_completed_team_ids():
    valid = _lfa_match("123459", "2026-11-20 15:00", "Alpha FC", "Beta FC", 1, 0)
    assert validate_provider_historical_fixture(valid) is not None

    missing_provider = dict(valid)
    missing_provider.pop("provider")
    assert validate_provider_historical_fixture(missing_provider) is None

    missing_source = dict(valid)
    missing_source.pop("source_classification")
    assert validate_provider_historical_fixture(missing_source) is None

    missing_team_id = _lfa_match(
        "123460", "2026-11-20 15:00", "Alpha FC", "Beta FC", 1, 0, home_id=""
    )
    assert validate_provider_historical_fixture(missing_team_id) is None

    conflicting_status = {**valid, "provider_status": "live"}
    assert validate_provider_historical_fixture(conflicting_status) is None

    name_only_form = compute_independent_team_form(
        [valid], team_name="Alpha FC", target_kickoff_utc=datetime(2026, 11, 21, tzinfo=timezone.utc)
    )
    assert name_only_form["verified_count"] == 0


# ==============================================================================
# E. Provider Failure Handling & Season Fallback
# ==============================================================================
@pytest.mark.asyncio
async def test_provider_failure_modes_and_season_fallback(async_db):
    # 1. Zero credits -> INSUIFFICIENT_CREDITS surfaced, no fallback
    async def mock_zero_credits(url):
        return (403, {"success": False, "message": "Insufficient credits remaining"})

    eng_err = TeamFormIntegrityEngine(LiveFootballHistoryClient(api_key="a" * 48, http_get=mock_zero_credits))
    out_credits = await eng_err.get_team_form(async_db, team_name="Atl. Mineiro", team_id="1209")
    assert out_credits["status"] == "provider_error"
    assert out_credits["audit_state"] == "PROVIDER_ERROR"
    assert out_credits["error_code"] == "INSUFFICIENT_CREDITS"
    assert out_credits["symbols"] == []

    async def mock_ambiguous_access_denied(url):
        return (403, {"success": False, "message": "Access denied. Possible reasons: Invalid key, insufficient credits, daily limit exceeded, or inactive account."})

    eng_ambiguous = TeamFormIntegrityEngine(
        LiveFootballHistoryClient(api_key="a" * 48, http_get=mock_ambiguous_access_denied)
    )
    out_ambiguous = await eng_ambiguous.get_team_form(
        async_db, team_name="Atl. Mineiro", team_id="1209"
    )
    assert out_ambiguous["error_code"] == "PROVIDER_ACCESS_DENIED"
    assert "Credits are not confirmed exhausted" in out_ambiguous["error_message"]
    assert out_ambiguous["symbols"] == []

    # 2. Invalid auth key -> AUTH_FAILURE
    async def mock_auth_fail(url):
        return (401, {"success": False, "message": "Invalid API key"})

    eng_auth = TeamFormIntegrityEngine(LiveFootballHistoryClient(api_key="a" * 48, http_get=mock_auth_fail))
    out_auth = await eng_auth.get_team_form(async_db, team_name="Boca Juniors", team_id="17958")
    assert out_auth["status"] == "provider_error"
    assert out_auth["error_code"] == "AUTH_FAILURE"

    # 3. Malformed payload -> MALFORMED_PAYLOAD
    async def mock_malformed(url):
        return (200, "<<<NOT JSON>>>")

    eng_bad = TeamFormIntegrityEngine(LiveFootballHistoryClient(api_key="a" * 48, http_get=mock_malformed))
    out_bad = await eng_bad.get_team_form(async_db, team_name="Boca Juniors", team_id="17958")
    assert out_bad["status"] == "provider_error"
    assert out_bad["error_code"] == "MALFORMED_PAYLOAD"

    # 4. Timeout -> retries then PROVIDER_TIMEOUT
    calls = {"n": 0}
    async def mock_timeout(url):
        calls["n"] += 1
        raise TimeoutError("upstream timeout")

    eng_to = TeamFormIntegrityEngine(LiveFootballHistoryClient(api_key="a" * 48, http_get=mock_timeout))
    out_to = await eng_to.get_team_form(async_db, team_name="Boca Juniors", team_id="17958")
    assert calls["n"] == 3  # initial + 2 retries
    assert out_to["status"] == "provider_error"
    assert out_to["error_code"] == "PROVIDER_TIMEOUT"

    # 5. Season fallback ("2027" empty -> automatically fetches "2026")
    seen_urls = []
    async def mock_season_fallback(url):
        seen_urls.append(url)
        if "season=2026" in url:
            return (200, {
                "success": True,
                "credits_remaining": 50,
                "data": {
                    "team_id": 17958,
                    "season": "2026",
                    "available_seasons": ["2027", "2026"],
                    "matches": [
                        _lfa_match("1388261", "2026-11-21 22:30", "Atl. Mineiro", "Boca Juniors", 0, 2, home_id="1209", away_id="17958"),
                        _lfa_match("977867", "2026-11-14 22:00", "Banfield", "Boca Juniors", 0, 3, home_id="1190", away_id="17958"),
                    ],
                },
            })
        return (200, {
            "success": True,
            "credits_remaining": 51,
            "data": {
                "team_id": 17958,
                "season": "2027",
                "available_seasons": ["2027", "2026"],
                "matches": [],
            },
        })

    eng_fb = TeamFormIntegrityEngine(LiveFootballHistoryClient(api_key="a" * 48, http_get=mock_season_fallback))
    out_fb = await eng_fb.get_team_form(
        async_db, team_name="Boca Juniors", team_id="17958",
        before_utc=datetime(2026, 11, 26, 0, 0, tzinfo=timezone.utc),
    )
    assert len(seen_urls) == 2
    assert out_fb["symbols"] == ["W", "W"]
    assert out_fb["status"] == "partial"


# ==============================================================================
# F. Prediction Engine, Card Helper & DB Provenance Non-Leakage
# ==============================================================================
@pytest.mark.asyncio
async def test_db_seed_espn_rejected_and_prediction_uses_live_football_api_only(async_db, monkeypatch):
    # Insert toxic rows: seeded LeagueTable.last_5_form, espn-public HistoricalMatch, future match
    async_db.add(LeagueTable(
        league_id="BRA_SERI", team_name="Atl. Mineiro", position=5, played=30,
        wins=15, draws=8, losses=7, goals_for=45, goals_against=30, goal_difference=15,
        points=53, last_5_form="LLLLL",
    ))
    async_db.add(LeagueTable(
        league_id="BRA_SERI", team_name="Corinthians", position=8, played=30,
        wins=12, draws=9, losses=9, goals_for=35, goals_against=32, goal_difference=3,
        points=45, last_5_form="LLLLL",
    ))
    # Toxic ESPN row
    async_db.add(HistoricalMatch(
        external_id="espn_99911",
        home_team="Atl. Mineiro", away_team="Flamengo",
        home_team_id="espn_t_1", away_team_id="espn_t_2",
        home_score=5, away_score=0,
        league_id="BRA_SERI", match_date=datetime(2026, 11, 22, 18, 0),
        status="finished", provider="espn-public", source_classification="provider_verified",
    ))
    # Toxic seed row
    async_db.add(HistoricalMatch(
        external_id="SEED-888",
        home_team="Atl. Mineiro", away_team="Bahia",
        home_team_id="1209", away_team_id="888",
        home_score=4, away_score=0,
        league_id="BRA_SERI", match_date=datetime(2026, 11, 23, 18, 0),
        status="finished", provider="standings_seed", source_classification="seed",
    ))
    # Authentic Live Football API matches strictly before Nov 25 23:00 target kickoff
    async_db.add(HistoricalMatch(
        external_id="1388261",
        home_team="Atl. Mineiro", away_team="Boca Juniors",
        home_team_id="1209", away_team_id="17958",
        home_score=0, away_score=2,
        league_id="SOU_CONM", match_date=datetime(2026, 11, 21, 22, 30),
        status="finished", provider="live-football-api", source_classification="provider_verified",
        provider_status="FT", raw_payload=json.dumps({"is_neutral": True, "league": {"name": "CONMEBOL Sudamericana"}}),
    ))
    async_db.add(HistoricalMatch(
        external_id="879527",
        home_team="Mirassol", away_team="Atl. Mineiro",
        home_team_id="5001", away_team_id="1209",
        home_score=0, away_score=0,
        league_id="BRA_SERI", match_date=datetime(2026, 11, 14, 21, 30),
        status="finished", provider="live-football-api", source_classification="provider_verified",
        provider_status="FT", raw_payload=json.dumps({"is_neutral": False, "league": {"name": "Serie A"}}),
    ))
    # The target fixture itself (finished after kickoff) -> MUST NOT enter pre-match form
    async_db.add(HistoricalMatch(
        external_id="879546",
        home_team="Atl. Mineiro", away_team="Corinthians",
        home_team_id="1209", away_team_id="69157",
        home_score=1, away_score=1,
        league_id="BRA_SERI", match_date=datetime(2026, 11, 25, 23, 0),
        status="finished", provider="live-football-api", source_classification="provider_verified",
        provider_status="FT",
    ))
    await async_db.commit()

    # Point singleton engine to an unconfigured offline client so zero external requests happen
    import team_form_integrity_service as tfis
    offline_engine = TeamFormIntegrityEngine(LiveFootballHistoryClient(api_key=""))
    monkeypatch.setattr(tfis, "_shared_integrity_engine", offline_engine)

    # 1. PredictorService ignores LeagueTable.last_5_form ("LLLLL") and excludes ESPN/seed/self match!
    pred = PredictorService()
    probs = await pred.get_probabilities(
        async_db,
        "Atl. Mineiro",
        "Corinthians",
        "BRA_SERI",
        target_kickoff_utc=datetime(2026, 11, 25, 23, 0, tzinfo=timezone.utc),
        exclude_fixture_id="879546",
        home_team_id="1209",
        away_team_id="69157",
        allow_live_fetch=False,
    )
    assert probs["home_form_raw"] == "LD"  # strictly [Boca 0-2 (L), Mirassol 0-0 (D)], NEVER "LLLLL" or ESPN/seed
    assert probs["away_form_raw"] == ""
    assert probs["form_integrity"]["home_overall"]["verified"] == 2
    assert probs["form_integrity"]["away_overall"]["verified"] == 0

    # 2. Recent match helpers exclude ESPN and Seed
    rec_all = await get_team_recent_matches(
        async_db, "Atl. Mineiro", venue=None, limit=5,
        before_utc=datetime(2026, 11, 25, 23, 0, tzinfo=timezone.utc),
        exclude_fixture_id="879546",
        team_id="1209",
    )
    assert [r["fixture_id"] for r in rec_all] == ["1388261", "879527"]
    home_v = await get_team_venue_form(
        async_db, "Atl. Mineiro", "home", limit=5,
        before_utc=datetime(2026, 11, 25, 23, 0, tzinfo=timezone.utc),
        exclude_fixture_id="879546",
        team_id="1209",
    )
    assert home_v == ""  # Boca–Atlético was neutral; Mirassol was away

    # 3. format_fixture_cards_helper attaches verified details, never falls back to LeagueTable.last_5_form
    target_fx = SimpleNamespace(
        id=1, external_id="879546", league_id="BRA_SERI",
        provider_competition_id="live_comp_1",
        home_team="Atl. Mineiro", away_team="Corinthians",
        home_team_id="1209", away_team_id="69157",
        home_score=None, away_score=None, status="scheduled",
        provider_status="NS", provider_display_status="NS",
        source_classification="provider_verified",
        match_date=datetime(2026, 12, 20, 23, 0),
        home_odds=2.05, draw_odds=3.20, away_odds=3.60,
        home_logo=None, away_logo=None, raw_payload={"league": {"name": "Serie A", "country": "Brazil"}},
        provider_updated_at=None, synced_at=None,
    )
    cards, _ = await format_fixture_cards_helper(
        [target_fx], async_db, pred, "all", allow_live_form_fetch=False
    )
    assert len(cards) == 1
    card = cards[0]
    assert card["home_form"] == ["L", "D"]
    assert card["home_venue_form"] == []  # source snapshot has no venue/neutral confirmation
    assert card["away_form"] == []
    assert card["away_venue_form"] == []
    assert [d["fixture_id"] for d in card["home_form_details"]] == ["1388261", "879527"]
    assert card["form_provider"] == "live-football-api"


def test_h2h_calculation_respects_cutoff_and_perspective():
    cutoff = datetime(2026, 11, 26, 0, 0, tzinfo=timezone.utc)
    records = [
        _lfa_match("8434402", "2026-11-26 00:00", "Boca Juniors", "Independiente", 2, 0, home_id="17958", away_id="1189"),  # target -> exclude!
    ]
    h2h_api_rows = [
        {"date": "2025-08-17", "home": {"id": 1189, "name": "Independiente"}, "away": {"id": 17958, "name": "Boca Juniors"}, "score": "0-3"},
        {"date": "2025-02-11", "home": {"id": 17958, "name": "Boca Juniors"}, "away": {"id": 1189, "name": "Independiente"}, "score": "2-0"},
        {"date": "2024-08-10", "home": {"id": 1189, "name": "Independiente"}, "away": {"id": 17958, "name": "Boca Juniors"}, "score": "1-1"},
    ]
    h2h = compute_independent_h2h(
        records,
        home_team="Boca Juniors",
        away_team="Independiente",
        home_team_id="17958",
        away_team_id="1189",
        target_kickoff_utc=cutoff,
        exclude_fixture_id="8434402",
        extra_h2h_rows=h2h_api_rows,
    )
    assert h2h["total_matches"] == 3
    assert h2h["home_wins"] == 2
    assert h2h["draws"] == 1
    assert h2h["away_wins"] == 0


@pytest.mark.asyncio
async def test_404_team_id_fallback_and_per_side_error_isolation(async_db):
    async def mock_http(url):
        if "team_matches?team_id=999999" in url:
            return (404, {"success": False, "message": "Not found: unknown team_id 999999."})
        if "team_search?q=Gimn%20La%20Plata" in url or "team_search?q=Gimn La Plata" in url:
            return (200, {"success": True, "data": {"teams": [{"id": 69162, "name": "Gimn La Plata", "country": "Argentina"}]}})
        if "team_matches?team_id=69162" in url:
            return (200, {
                "success": True,
                "data": {
                    "season": "2026",
                    "matches": [
                        _lfa_match("9001", "2026-11-20 20:00", "Gimn La Plata", "Huracan", 2, 1, home_id="69162", away_id="501"),
                    ],
                    "available_seasons": ["2026"],
                },
            })
        if "team_matches?team_id=777777" in url:
            return (403, {"success": False, "message": "Endpoint forbidden for tier"})
        if "team_matches?team_id=17958" in url:
            return (200, {
                "success": True,
                "data": {
                    "season": "2026",
                    "matches": [
                        _lfa_match("9002", "2026-11-22 20:00", "Boca Juniors", "River Plate", 1, 0, home_id="17958", away_id="9122"),
                    ],
                    "available_seasons": ["2026"],
                },
            })
        return (404, {"success": False, "message": "Not found"})

    eng = TeamFormIntegrityEngine(LiveFootballHistoryClient(api_key="a" * 48, http_get=mock_http))

    # 1. Stale team_id 999999 falls back via team_search -> 69162
    recs, err = await eng.sync_team_history_if_needed(
        async_db,
        team_name="Gimn La Plata",
        team_id="999999",
        country="Argentina",
        persist_to_db=False,
    )
    assert err is None
    assert len(recs) == 1
    assert recs[0]["fixture_id"] == "9001"

    # 2. Single-team 403 does NOT trip global circuit breaker or bleed error onto opponent
    fixtures = [
        SimpleNamespace(
            external_id="fx_iso_1",
            home_team="Broken FC",
            away_team="Boca Juniors",
            home_team_id="777777",
            away_team_id="17958",
            league_id="ARG_LPA",
            country="Argentina",
            match_date=datetime(2026, 11, 30, 0, 30, tzinfo=timezone.utc),
        )
    ]
    res = await eng.hydrate_fixtures_batch(async_db, fixtures, allow_live_fetch=True, limit=5)
    assert eng._is_circuit_open() is None
    bundle = res["fx_iso_1"]
    assert bundle["away_form"] == ["W"]
    assert bundle["form_completeness"]["home_overall"]["status"] == "provider_error"
    assert bundle["form_completeness"]["away_overall"]["status"] != "provider_error"
    assert bundle["form_completeness"]["away_overall"]["error_code"] is None


@pytest.mark.asyncio
async def test_form_readiness_gate_and_prediction_integration(async_db):
    from main import PredictorService, LeagueTable, HistoricalMatch, format_fixture_cards_helper
    from team_form_integrity_service import evaluate_form_readiness

    # 1. Unit checks for evaluate_form_readiness
    r_ready = evaluate_form_readiness({
        "home_form": ["W", "D", "W", "L", "W"],
        "home_venue_form": ["W", "W", "D", "W", "W"],
        "away_form": ["L", "D", "W", "L", "D"],
        "away_venue_form": ["L", "L", "D", "L", "W"],
    })
    assert r_ready["readiness"] == "READY"
    assert r_ready["eligible_for_prediction"] is True
    assert r_ready["confidence_capped"] is False
    assert r_ready["missing_inputs"] == []

    r_partial = evaluate_form_readiness({
        "home_form": ["W", "D"],
        "home_venue_form": ["W"],
        "away_form": ["L", "W", "D", "W", "L"],
        "away_venue_form": [],
    })
    assert r_partial["readiness"] == "PARTIAL"
    assert r_partial["eligible_for_prediction"] is False
    assert r_partial["confidence_capped"] is False
    assert "home_overall (2/5)" in r_partial["missing_inputs"]
    assert "away_away (0/5)" in r_partial["missing_inputs"]

    r_unavail = evaluate_form_readiness({
        "home_form": [],
        "home_venue_form": [],
        "away_form": ["W", "W", "W", "W", "W"],
        "away_venue_form": ["W", "W", "W", "W", "W"],
    })
    assert r_unavail["readiness"] == "UNAVAILABLE"
    assert r_unavail["eligible_for_prediction"] is False
    assert r_unavail["confidence_capped"] is False

    # 2. Integration with PredictorService.get_probabilities & format_fixture_cards_helper
    async_db.add_all([
        LeagueTable(league_id="TST_L", team_name="Alpha FC", position=1, played=10, wins=8, draws=1, losses=1, goals_for=22, goals_against=6, goal_difference=16, points=25, last_5_form=""),
        LeagueTable(league_id="TST_L", team_name="Beta FC", position=12, played=10, wins=2, draws=2, losses=6, goals_for=8, goals_against=18, goal_difference=-10, points=8, last_5_form=""),
        HistoricalMatch(external_id="m_gate_1", league_id="TST_L", home_team="Alpha FC", away_team="Gamma", home_team_id="90001", away_team_id="90003", home_score=2, away_score=0, match_date=datetime(2026, 11, 20, 15, 0), status="finished", provider="live-football-api", source_classification="provider_verified", raw_payload=json.dumps({"is_neutral": False})),
        HistoricalMatch(external_id="m_gate_2", league_id="TST_L", home_team="Delta", away_team="Beta FC", home_team_id="90004", away_team_id="90002", home_score=3, away_score=0, match_date=datetime(2026, 11, 21, 15, 0), status="finished", provider="live-football-api", source_classification="provider_verified", raw_payload=json.dumps({"is_neutral": False})),
    ])
    await async_db.commit()

    pred = PredictorService()
    probs_partial = await pred.get_probabilities(
        async_db, "Alpha FC", "Beta FC", "TST_L",
        home_team_id="90001", away_team_id="90002",
        target_kickoff_utc=datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc),
        allow_live_fetch=False,
    )
    assert probs_partial["form_readiness"]["readiness"] == "PARTIAL"
    assert probs_partial["confidence_capped"] is False
    assert probs_partial["prediction_eligible"] is False
    assert probs_partial["home_venue_form_raw"] == "W"
    assert probs_partial["away_venue_form_raw"] == "L"
    assert "home_venue_form_score" in probs_partial["feature_vector"]

    fx_unavail = SimpleNamespace(
        id=99, external_id="fx_gate_unavail", league_id="TST_L",
        provider_competition_id="test_comp",
        home_team="Alpha FC", away_team="Unknown FC",
        home_team_id="90001", away_team_id="99998",
        home_score=None, away_score=None, status="scheduled",
        provider_status="NS", provider_display_status="NS",
        source_classification="provider_verified",
        match_date=datetime(2026, 12, 20, 15, 0),
        home_odds=1.25, draw_odds=5.50, away_odds=11.00,
        home_logo=None, away_logo=None, raw_payload={"league": {"name": "Test League", "country": "Testland"}},
        provider_updated_at=None, synced_at=None,
    )
    cards, _ = await format_fixture_cards_helper([fx_unavail], async_db, pred, "all", allow_live_form_fetch=False)
    assert len(cards) == 1
    assert cards[0]["form_readiness"]["readiness"] == "UNAVAILABLE"
    assert cards[0]["prediction_eligible"] is False
    assert cards[0]["is_banker_80"] is False
    assert cards[0]["top_prob"] is None
    assert cards[0]["tips"] == []


@pytest.mark.asyncio
async def test_historical_replay_ignores_current_standings(async_db, monkeypatch):
    import main
    async def forbidden_current_table(*args, **kwargs):
        raise AssertionError("Historical replay must not read current league standings")

    monkeypatch.setattr(main, "fetch_league_table", forbidden_current_table)

    def record(team_goals, opp_goals):
        return {"team_goals": team_goals, "opp_goals": opp_goals, "status": "finished"}

    bundle = {
        "home_form": ["W"] * 5,
        "home_venue_form": ["W"] * 5,
        "away_form": ["L"] * 5,
        "away_venue_form": ["L"] * 5,
        "home_form_details": [record(2, 0)] * 5,
        "home_venue_form_details": [record(2, 0)] * 5,
        "away_form_details": [record(0, 2)] * 5,
        "away_venue_form_details": [record(0, 2)] * 5,
        "form_completeness": {
            "home_overall": {"verified": 5, "requested": 5, "status": "complete"},
            "home_home": {"verified": 5, "requested": 5, "status": "complete"},
            "away_overall": {"verified": 5, "requested": 5, "status": "complete"},
            "away_away": {"verified": 5, "requested": 5, "status": "complete"},
        },
    }
    probs = await PredictorService().get_probabilities(
        async_db, "Home Alpha", "Away Beta", "TST_ASOF",
        precomputed_form_bundle=bundle,
        precomputed_h2h_bundle={"home_wins": 0},
        use_current_standings=False,
    )
    assert probs["source"] == "verified_form_only"
    assert probs["prediction_eligible"] is True


@pytest.mark.asyncio
async def test_complete_verified_fixture_can_predict_without_bookmaker_odds(async_db):
    """General reference prices support a model pick; they are never bookmaker quotes."""
    target = datetime.now(timezone.utc) + timedelta(days=1)
    async_db.add_all([
        LeagueTable(league_id="TST_PRICELESS", team_name="Home Alpha", position=2, played=10,
                    wins=7, draws=2, losses=1, goals_for=20, goals_against=7,
                    goal_difference=13, points=23, last_5_form=""),
        LeagueTable(league_id="TST_PRICELESS", team_name="Away Beta", position=8, played=10,
                    wins=4, draws=3, losses=3, goals_for=14, goals_against=12,
                    goal_difference=2, points=15, last_5_form=""),
    ])
    for i in range(5):
        async_db.add(HistoricalMatch(
            external_id=f"ha{i}", league_id="TST_PRICELESS", home_team="Home Alpha",
            away_team=f"Home Opponent {i}", home_team_id="91001", away_team_id=str(92000 + i),
            home_score=2 if i % 2 == 0 else 1, away_score=0, match_date=datetime(2026, 11, 1 + i, 15),
            status="finished", provider="live-football-api", source_classification="provider_verified",
            raw_payload=json.dumps({"is_neutral": False}),
        ))
        async_db.add(HistoricalMatch(
            external_id=f"ab{i}", league_id="TST_PRICELESS", home_team=f"Away Opponent {i}",
            away_team="Away Beta", home_team_id=str(93000 + i), away_team_id="91002",
            home_score=0, away_score=1 if i % 2 == 0 else 0, match_date=datetime(2026, 11, 11 + i, 15),
            status="finished", provider="live-football-api", source_classification="provider_verified",
            raw_payload=json.dumps({"is_neutral": False}),
        ))
    await async_db.commit()

    fixture = SimpleNamespace(
        id=101, external_id="991001", league_id="TST_PRICELESS", provider_competition_id="comp-price-less",
        home_team="Home Alpha", away_team="Away Beta", home_team_id="91001", away_team_id="91002",
        home_score=None, away_score=None, status="scheduled", provider_status="NS",
        provider_display_status="NS", source_classification="provider_verified", provider="live-football-api",
        match_date=target, home_odds=None, draw_odds=None, away_odds=None,
        home_logo=None, away_logo=None, raw_payload={"league": {"name": "Test League", "country": "Testland"}},
        odds_source="unavailable", provider_updated_at=None, synced_at=None,
    )
    cards, _ = await format_fixture_cards_helper(
        [fixture], async_db, PredictorService(), "all", allow_live_form_fetch=False,
    )
    assert len(cards) == 1
    card = cards[0]
    assert card["form_readiness"]["readiness"] == "READY"
    assert card["prediction_status"] == "READY"
    assert card["top_tip"]["odds_type"] == "estimated_reference"
    assert card["odds_status"] == "unavailable"
    assert card["model_price_status"] == "estimated_reference"
    assert card["odds_provider"] is None
    assert card["bookmaker_odds"]["home"] is None
    assert card["bookmaker_odds"]["odds_status"] == "unavailable"
    refs = card["model_reference_odds"]
    assert refs["home_win"] == card["endpoint_tips"]["home-win"]["odds"]
    assert refs["double_chance_1x"] > 1 and refs["double_chance_x2"] > 1
    assert refs["over_1_5"] > 1 and refs["btts_yes"] > 1
    assert card["bookmaker_odds"]["home"] is None, "general reference odds must not be exposed as bookmaker odds"
    assert card["top_tip"]["odds"] > 1
    assert card["top_tip"]["odds_is_bookmaker"] is False
    assert "not a bookmaker quote" in card["top_tip"]["odds_label"]
    assert card["model_fair_odds"] == round(100 / card["top_tip"]["prob_pct"], 2)
    assert card["fixture_status"] == "scheduled"
    assert not ({"value-screener", "sure-bet", "away-underdog", "underdog-trap"} & set(card["qualified_endpoints"]))


@pytest.mark.asyncio
async def test_rate_limit_429_retry_and_500_recovery(async_db):
    attempts = {"429": 0, "500": 0}

    async def mock_429_then_200(url):
        attempts["429"] += 1
        if attempts["429"] == 1:
            return (429, {"success": False, "message": "Rate limit exceeded"})
        return (200, {
            "success": True,
            "data": {
                "season": "2026",
                "matches": [_lfa_match("9101", "2026-11-22 18:00", "Boca Juniors", "Tigre", 2, 0, home_id="17958", away_id="510")],
                "available_seasons": ["2026"],
            },
        })

    eng = TeamFormIntegrityEngine(LiveFootballHistoryClient(api_key="a" * 48, http_get=mock_429_then_200))
    recs, err = await eng.sync_team_history_if_needed(async_db, team_name="Boca Juniors", team_id="17958", persist_to_db=False)
    assert err is None
    assert attempts["429"] == 2
    assert len(recs) == 1

    async def mock_500_then_200(url):
        attempts["500"] += 1
        if attempts["500"] == 1:
            return (500, {"success": False, "message": "Upstream error"})
        return (200, {
            "success": True,
            "data": {
                "season": "2026",
                "matches": [_lfa_match("9102", "2026-11-23 18:00", "Audax", "Palestino", 1, 1, home_id="1314", away_id="1317")],
                "available_seasons": ["2026"],
            },
        })

    eng2 = TeamFormIntegrityEngine(LiveFootballHistoryClient(api_key="a" * 48, http_get=mock_500_then_200))
    recs2, err2 = await eng2.sync_team_history_if_needed(async_db, team_name="Audax", team_id="1314", persist_to_db=False)
    assert err2 is None
    assert attempts["500"] == 2
    assert len(recs2) == 1


@pytest.mark.asyncio
async def test_batch_hydration_fetches_venue_history_when_overall_sample_is_cached(async_db):
    """A cached five-match overall sample must not suppress missing home form."""
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    for i in range(5):
        async_db.add(HistoricalMatch(
            external_id=f"cached_away_{i}",
            home_team=f"Opponent {i}", away_team="Venue FC",
            home_team_id=str(6000 + i), away_team_id="5000",
            home_score=0, away_score=1, league_id="TEST_L",
            match_date=datetime(2026, 11, 10 + i, 15, 0),
            status="finished", provider="live-football-api",
            source_classification="provider_verified", provider_status="FT",
            synced_at=now,
        ))
    await async_db.commit()

    provider_matches = []
    for i in range(5):
        provider_matches.append(_lfa_match(
            f"provider_home_{i}", f"2026-11-{1 + i:02d} 15:00",
            "Venue FC", f"Home Opponent {i}", 2, 0,
            home_id="5000", away_id=str(7000 + i),
        ))
        provider_matches.append(_lfa_match(
            f"provider_away_{i}", f"2026-11-{6 + i:02d} 15:00",
            f"Away Opponent {i}", "Venue FC", 0, 1,
            home_id=str(8000 + i), away_id="5000",
        ))

    calls = []

    async def mock_provider(url):
        calls.append(url)
        team_id = "9000" if "team_id=9000" in url else "5000"
        matches = [] if team_id == "9000" else provider_matches
        return (200, {
            "success": True,
            "data": {
                "team_id": team_id,
                "season": "2026",
                "available_seasons": ["2026"],
                "matches": matches,
            },
        })

    engine = TeamFormIntegrityEngine(LiveFootballHistoryClient(api_key="a" * 48, http_get=mock_provider))
    hydrated = await engine.hydrate_fixtures_batch(async_db, [{
        "external_id": "venue_target",
        "home_team": "Venue FC", "away_team": "Other FC",
        "home_team_id": "5000", "away_team_id": "9000",
        "league_id": "TEST_L", "provider": "live-football-api",
        "match_date": "2026-12-08T15:00:00Z",
    }], allow_live_fetch=True, limit=5)

    result = hydrated["venue_target"]
    assert len(result["home_form"]) == 5
    assert len(result["home_venue_form"]) == 5
    assert result["home_venue_form"] == ["W"] * 5
    assert sum("team_id=5000" in url for url in calls) == 1


@pytest.mark.asyncio
async def test_hydration_prefers_exact_team_id_over_name_alias_records(async_db):
    """A shared club name must not let ID-less history alter a known team's form."""
    for i in range(5):
        async_db.add(HistoricalMatch(
            external_id=f"atlas_exact_{i}", league_id="TEST_IDENTITY", home_team="Atlas FC",
            away_team=f"Exact Opponent {i}", home_team_id="100", away_team_id=str(300 + i),
            home_score=2, away_score=0, match_date=datetime(2026, 11, 1 + i, 15),
            status="finished", provider="live-football-api", source_classification="provider_verified",
            provider_status="FT", raw_payload=json.dumps({"is_neutral": False}),
        ))
        # These verified records share the display name but have no team IDs.
        # They may be a legacy alias or another same-name club, so they cannot
        # be mixed into the exact ID-backed sample.
        async_db.add(HistoricalMatch(
            external_id=f"atlas_alias_{i}", league_id="TEST_IDENTITY", home_team="Atlas FC",
            away_team=f"Alias Opponent {i}", home_team_id=None, away_team_id=None,
            home_score=0, away_score=2, match_date=datetime(2026, 11, 11 + i, 15),
            status="finished", provider="live-football-api", source_classification="provider_verified",
            provider_status="FT", raw_payload=json.dumps({"is_neutral": False}),
        ))
        async_db.add(HistoricalMatch(
            external_id=f"visitor_exact_{i}", league_id="TEST_IDENTITY", home_team=f"Visitor Opponent {i}",
            away_team="Visitor FC", home_team_id=str(400 + i), away_team_id="200",
            home_score=0, away_score=1, match_date=datetime(2026, 11, 21 + i, 15),
            status="finished", provider="live-football-api", source_classification="provider_verified",
            provider_status="FT", raw_payload=json.dumps({"is_neutral": False}),
        ))
    await async_db.commit()

    engine = TeamFormIntegrityEngine(client=LiveFootballHistoryClient(api_key=""))
    result = await engine.hydrate_fixtures_batch(async_db, [{
        "external_id": "identity_target", "home_team": "Atlas FC", "away_team": "Visitor FC",
        "home_team_id": "100", "away_team_id": "200", "league_id": "TEST_IDENTITY",
        "provider": "live-football-api", "match_date": "2026-12-10T15:00:00Z",
    }], allow_live_fetch=False, limit=5)

    assert result["identity_target"]["home_form"] == ["W"] * 5
    assert result["identity_target"]["away_form"] == ["W"] * 5


@pytest.mark.asyncio
async def test_explicit_history_refresh_revalidates_complete_cached_forms(async_db):
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    for i in range(5):
        async_db.add(HistoricalMatch(
            external_id=f"refresh_home_{i}", league_id="TEST_REFRESH", home_team="Fresh Home",
            away_team=f"Home Opponent {i}", home_team_id="61001", away_team_id=str(62000 + i),
            home_score=2, away_score=0, match_date=datetime(2026, 11, 1 + i, 15),
            status="finished", provider="live-football-api", source_classification="provider_verified",
            provider_status="FT", synced_at=now, raw_payload=json.dumps({"is_neutral": False}),
        ))
        async_db.add(HistoricalMatch(
            external_id=f"refresh_away_{i}", league_id="TEST_REFRESH", home_team=f"Away Opponent {i}",
            away_team="Fresh Away", home_team_id=str(63000 + i), away_team_id="61002",
            home_score=0, away_score=1, match_date=datetime(2026, 11, 11 + i, 15),
            status="finished", provider="live-football-api", source_classification="provider_verified",
            provider_status="FT", synced_at=now, raw_payload=json.dumps({"is_neutral": False}),
        ))
    await async_db.commit()

    engine = TeamFormIntegrityEngine(client=LiveFootballHistoryClient(api_key="a" * 48))
    synced_ids = []

    async def _fake_sync(_db, *, team_id=None, **kwargs):
        synced_ids.append(str(team_id))
        return [], None

    engine.sync_team_history_if_needed = _fake_sync
    result = await engine.hydrate_fixtures_batch(async_db, [{
        "external_id": "fresh_target", "home_team": "Fresh Home", "away_team": "Fresh Away",
        "home_team_id": "61001", "away_team_id": "61002", "league_id": "TEST_REFRESH",
        "provider": "live-football-api", "match_date": "2026-12-10T15:00:00Z",
    }], allow_live_fetch=True, limit=5, force_refresh_fixture_ids={"fresh_target"})

    assert result["fresh_target"]["home_form"] == ["W"] * 5
    assert result["fresh_target"]["away_form"] == ["W"] * 5
    assert set(synced_ids) == {"61001", "61002"}


@pytest.mark.asyncio
async def test_history_resolves_fixture_ids_from_other_provider_before_fetch(async_db):
    calls = []

    async def mock_provider(url):
        calls.append(url)
        if "/team_search?" in url:
            return (200, {
                "success": True,
                "data": {"teams": [{"id": 5000, "name": "Mapped FC", "country": "England"}]},
            })
        if "team_id=5000" in url:
            return (200, {
                "success": True,
                "data": {
                    "team_id": 5000,
                    "season": "2026/2027",
                    "available_seasons": ["2026/2027"],
                    "matches": [_lfa_match(
                        "mapped_fixture", "2026-11-21 15:00", "Mapped FC", "Other FC", 1, 0,
                        home_id="5000", away_id="8000",
                    )],
                },
            })
        pytest.fail(f"Unexpected request used the fixture provider's team ID: {url}")

    engine = TeamFormIntegrityEngine(LiveFootballHistoryClient(api_key="a" * 48, http_get=mock_provider))
    records, error = await engine.sync_team_history_if_needed(
        async_db,
        team_name="Mapped FC",
        team_id="9999",  # The fixture provider's ID namespace.
        team_id_provider="api-sports",
        country="England",
        persist_to_db=False,
        require_venue_coverage=False,
    )

    assert error is None
    assert records[0]["fixture_id"] == "mapped_fixture"
    assert "5000" in engine._resolved_team_ids.values()
    assert any("team_search" in url for url in calls)
    assert all("team_id=9999" not in url for url in calls)


@pytest.mark.asyncio
async def test_real_esteli_and_diriangen_multi_season_reconciliation_and_cache_reuse(async_db):
    """
    Regression test modeled directly on Dec 2, 2026 Real Estelí (8756) vs Diriangén (9149):
    - Split-season fallback (2026 -> 2026/2027 -> 2025/2026) retrieves full 5/5 overall, 5/5 home, 5/5 away
    - Target fixture (10187439), scheduled, live, future, and duplicate records are excluded
    - Cached verified history is reused on second call without redundant HTTP requests
    """
    from team_form_integrity_service import evaluate_form_readiness

    calls = []
    ko = datetime(2026, 12, 2, 2, 0, tzinfo=timezone.utc)

    async def mock_provider(url):
        calls.append(url)
        if "team_id=8756" in url and "season=" not in url:
            return (200, {
                "success": True,
                "data": {
                    "season": "2026",
                    "available_seasons": ["2026", "2026/2027", "2025", "2025/2026", "1991/1992"],
                    "matches": [
                        _lfa_match("10187439", "2026-12-02 02:00", "Real Estelí", "Diriangén", 2, 1, home_id="8756", away_id="9149", status="FT"),  # target -> exclude!
                        _lfa_match("999001", "2026-12-05 02:00", "Real Estelí", "UNAN", 3, 0, home_id="8756", away_id="100", status="FT"),  # future -> exclude!
                        _lfa_match("999002", "2026-12-01 02:00", "Real Estelí", "Managua", 1, 0, home_id="8756", away_id="101", status="1H"),  # live -> exclude!
                        _lfa_match("10175963", "2026-11-29 01:00", "Real Estelí", "H&H Export", 4, 0, home_id="8756", away_id="102"),
                        _lfa_match("10158751", "2026-11-22 01:00", "San Marcos", "Real Estelí", 0, 1, home_id="103", away_id="8756"),
                        _lfa_match("19667", "2026-11-01 01:00", "Real Estelí", "H&H Export", 4, 2, home_id="8756", away_id="102"),
                        _lfa_match("19667", "2026-11-01 01:00", "Real Estelí", "H&H Export", 4, 2, home_id="8756", away_id="102"),  # duplicate
                    ],
                },
            })
        if "team_id=8756" in url and "season=2026/2027" in url:
            return (200, {
                "success": True,
                "data": {
                    "season": "2026/2027",
                    "matches": [
                        _lfa_match("135145", "2026-10-29 01:00", "Diriangén", "Real Estelí", 1, 2, home_id="9149", away_id="8756"),
                        _lfa_match("8755", "2026-10-26 01:00", "Real Estelí", "Managua", 2, 1, home_id="8756", away_id="101"),
                    ],
                },
            })
        if "team_id=8756" in url and "season=2025" in url:
            return (200, {
                "success": True,
                "data": {
                    "season": "2025",
                    "matches": [
                        _lfa_match("172403", "2026-10-16 01:00", "Real Estelí", "Jalapa", 1, 1, home_id="8756", away_id="104"),
                        _lfa_match("208299", "2026-09-03 01:00", "Real Estelí", "San Marcos", 2, 0, home_id="8756", away_id="103"),
                    ],
                },
            })
        if "team_id=9149" in url and "season=" not in url:
            return (200, {
                "success": True,
                "data": {
                    "season": "2026",
                    "available_seasons": ["2026", "2026/2027", "2025", "1993/1994"],
                    "matches": [
                        _lfa_match("10169809", "2026-11-27 01:00", "Diriangén", "Matagalpa", 4, 0, home_id="9149", away_id="105"),
                        _lfa_match("10158558", "2026-11-23 01:00", "Diriangén", "Managua", 0, 1, home_id="9149", away_id="101"),
                        _lfa_match("9330894", "2026-10-31 01:00", "Jalapa", "Diriangén", 0, 2, home_id="104", away_id="9149"),
                        _lfa_match("135145", "2026-10-29 01:00", "Diriangén", "Real Estelí", 1, 2, home_id="9149", away_id="8756"),
                        _lfa_match("9148", "2026-10-26 01:00", "Diriangén", "H&H Export", 3, 1, home_id="9149", away_id="102"),
                    ],
                },
            })
        if "team_id=9149" in url and "season=2026/2027" in url:
            return (200, {
                "success": True,
                "data": {
                    "season": "2026/2027",
                    "matches": [
                        _lfa_match("173420", "2026-10-15 23:00", "UNAN", "Diriangén", 1, 3, home_id="100", away_id="9149"),
                        _lfa_match("2996854", "2026-10-07 01:00", "San Marcos", "Diriangén", 1, 2, home_id="103", away_id="9149"),
                    ],
                },
            })
        if "team_id=9149" in url and "season=2025" in url:
            return (200, {
                "success": True,
                "data": {
                    "season": "2025",
                    "matches": [
                        _lfa_match("202624", "2026-09-10 01:00", "H&H Export", "Diriangén", 0, 1, home_id="102", away_id="9149"),
                        _lfa_match("2996793", "2026-09-07 01:00", "Matagalpa", "Diriangén", 0, 3, home_id="105", away_id="9149"),
                    ],
                },
            })
        return (404, {"success": False, "message": "Unexpected season"})

    eng = TeamFormIntegrityEngine(LiveFootballHistoryClient(api_key="a" * 48, http_get=mock_provider))
    bundle = await eng.get_fixture_forms(
        async_db,
        home_team="Real Estelí",
        away_team="Diriangén",
        home_team_id="8756",
        away_team_id="9149",
        target_kickoff_utc=ko,
        target_external_id="10187439",
        allow_live_fetch=True,
        limit=5,
    )
    assert bundle["home_form"] == ["W", "W", "W", "W", "W"]
    assert bundle["home_venue_form"] == ["W", "W", "W", "D", "W"]
    assert [m["fixture_id"] for m in bundle["home_venue_form_details"]] == ["10175963", "19667", "8755", "172403", "208299"]
    assert bundle["away_form"] == ["W", "L", "W", "L", "W"]
    assert bundle["away_venue_form"] == ["W", "W", "W", "W", "W"]
    assert [m["fixture_id"] for m in bundle["away_venue_form_details"]] == ["9330894", "173420", "2996854", "202624", "2996793"]
    assert all(m["fixture_id"] not in ("10187439", "999001", "999002") for m in bundle["home_form_details"])
    assert evaluate_form_readiness(bundle)["readiness"] == "READY"
    # Verify dynamic season discovery stepped through available seasons when away_away < 5
    assert any("2026/2027" in u for u in calls)

    # Offline/cached mode (allow_live_fetch=False) reuses persisted DB/memory history with 0 extra requests;
    # while live mode refreshes without letting a 30-min TTL conceal newer completed matches.
    prev_call_count = len(calls)
    bundle2 = await eng.get_fixture_forms(
        async_db,
        home_team="Real Estelí",
        away_team="Diriangén",
        home_team_id="8756",
        away_team_id="9149",
        target_kickoff_utc=ko,
        target_external_id="10187439",
        allow_live_fetch=False,
        limit=5,
    )
    assert len(calls) == prev_call_count
    assert bundle2["home_form"] == bundle["home_form"]
    assert bundle2["away_venue_form"] == bundle["away_venue_form"]


@pytest.mark.asyncio
async def test_partial_snapshot_with_http_429_not_suppressed_and_finite_short_history(async_db):
    """
    1. A partial DB snapshot (e.g. 2/5 Real Estelí, 2/5 overall + 0/5 away Diriangén)
       followed by HTTP 429 MUST NOT suppress RATE_LIMITED or fake completeness.
    2. A team with genuinely <5 eligible matches across bounded seasons stops cleanly.
    """
    from main import HistoricalMatch

    async_db.add_all([
        HistoricalMatch(external_id="10175963", league_id="NIC", home_team="Real Estelí", away_team="H&H Export", home_team_id="8756", away_team_id="102", home_score=4, away_score=0, match_date=datetime(2026, 11, 29, 1, 0), status="finished", provider="live-football-api", source_classification="provider_verified"),
        HistoricalMatch(external_id="10158751", league_id="NIC", home_team="San Marcos", away_team="Real Estelí", home_team_id="103", away_team_id="8756", home_score=0, away_score=1, match_date=datetime(2026, 11, 22, 1, 0), status="finished", provider="live-football-api", source_classification="provider_verified"),
        HistoricalMatch(external_id="10169809", league_id="NIC", home_team="Diriangén", away_team="Matagalpa", home_team_id="9149", away_team_id="105", home_score=4, away_score=0, match_date=datetime(2026, 11, 27, 1, 0), status="finished", provider="live-football-api", source_classification="provider_verified"),
        HistoricalMatch(external_id="10158558", league_id="NIC", home_team="Diriangén", away_team="Managua", home_team_id="9149", away_team_id="101", home_score=0, away_score=1, match_date=datetime(2026, 11, 23, 1, 0), status="finished", provider="live-football-api", source_classification="provider_verified"),
    ])
    await async_db.commit()

    rate_calls = {"n": 0}
    async def always_429(url):
        rate_calls["n"] += 1
        return (429, {"success": False, "message": "Rate limit exceeded"})

    eng = TeamFormIntegrityEngine(LiveFootballHistoryClient(api_key="a" * 48, http_get=always_429))
    fx = SimpleNamespace(
        external_id="10187439",
        home_team="Real Estelí",
        away_team="Diriangén",
        home_team_id="8756",
        away_team_id="9149",
        league_id="NIC",
        country="Nicaragua",
        match_date=datetime(2026, 12, 2, 2, 0, tzinfo=timezone.utc),
    )
    res = await eng.hydrate_fixtures_batch(async_db, [fx], allow_live_fetch=True, limit=5)
    b = res["10187439"]
    # Partial snapshot + 429 must expose RATE_LIMITED on partial and unavailable rows (never suppressed!)
    assert b["form_completeness"]["home_overall"]["status"] == "partial"
    assert b["form_completeness"]["home_overall"]["retrieval_status"] == "partial_provider_error"
    assert b["form_completeness"]["home_overall"]["error_code"] == "RATE_LIMITED"
    assert b["form_completeness"]["away_away"]["status"] == "provider_error"
    assert b["form_completeness"]["away_away"]["error_code"] == "RATE_LIMITED"
    # Bounded HTTP 429 retries + follow-up re-queue respected (never infinite, never prematurely abandoned)
    assert 6 <= rate_calls["n"] <= 24

    # Genuinely short history (<5 matches) across bounded seasons stops cleanly
    short_calls = {"n": 0}
    async def short_history(url):
        short_calls["n"] += 1
        if "season=" not in url:
            return (200, {
                "success": True,
                "data": {
                    "season": "2026",
                    "available_seasons": ["2026", "2025", "2024", "2023", "2022"],
                    "matches": [_lfa_match("7101", "2026-11-20 15:00", "Small FC", "Other FC", 1, 0, home_id="55001", away_id="55002")],
                },
            })
        return (200, {"success": True, "data": {"season": "old", "matches": []}})

    eng_short = TeamFormIntegrityEngine(LiveFootballHistoryClient(api_key="a" * 48, http_get=short_history))
    ds = await eng_short.get_team_form(async_db, team_name="Small FC", team_id="55001", allow_live_fetch=True, limit=5)
    assert ds["verified_count"] == 1
    assert ds["status"] == "partial"
    assert ds["retrieval_status"] == "partial_genuine"
    assert ds["error_code"] is None
    assert short_calls["n"] == 5  # initial + all 4 earlier available_seasons checked dynamically


@pytest.mark.asyncio
async def test_batch_db_load_over_25_teams_never_truncates_and_prediction_determinism(async_db):
    """
    Ensure chunked _load_verified_db_matches (>25 teams) retrieves older matches for
    Real Estelí / Diriangén without truncation, and PredictorService output stays unchanged for complete inputs.
    """
    from main import HistoricalMatch, LeagueTable, PredictorService

    rows = [
        HistoricalMatch(external_id="real_old_1", league_id="NIC", home_team="Real Estelí", away_team="Jalapa", home_team_id="8756", away_team_id="104", home_score=1, away_score=1, match_date=datetime(2026, 10, 16, 1, 0), status="finished", provider="live-football-api", source_classification="provider_verified"),
        HistoricalMatch(external_id="dir_old_1", league_id="NIC", home_team="UNAN", away_team="Diriangén", home_team_id="100", away_team_id="9149", home_score=1, away_score=3, match_date=datetime(2026, 10, 15, 23, 0), status="finished", provider="live-football-api", source_classification="provider_verified"),
    ]
    async_db.add_all(rows)
    async_db.add_all([
        LeagueTable(league_id="NIC", team_name="Real Estelí", position=1, played=12, wins=9, draws=2, losses=1, goals_for=28, goals_against=9, goal_difference=19, points=29, last_5_form=""),
        LeagueTable(league_id="NIC", team_name="Diriangén", position=2, played=12, wins=8, draws=1, losses=3, goals_for=24, goals_against=11, goal_difference=13, points=25, last_5_form=""),
    ])
    await async_db.commit()

    eng = TeamFormIntegrityEngine()
    many_ids = {str(80000 + i) for i in range(40)} | {"8756", "9149"}
    many_names = {f"Club_{i}" for i in range(40)} | {"Real Estelí", "Diriangén"}
    loaded = await eng._load_verified_db_matches(async_db, team_ids=many_ids, team_names=many_names)
    loaded_ids = {r["fixture_id"] for r in loaded}
    assert "real_old_1" in loaded_ids
    assert "dir_old_1" in loaded_ids

    # Prediction determinism for identical complete inputs
    pred = PredictorService()
    complete_bundle = {
        "home_form": ["W", "W", "W", "W", "W"],
        "home_venue_form": ["W", "W", "W", "D", "W"],
        "away_form": ["W", "L", "W", "L", "W"],
        "away_venue_form": ["W", "W", "W", "W", "W"],
        "form_completeness": {
            "home_overall": {"verified": 5, "requested": 5, "status": "complete", "error_code": None},
            "home_home": {"verified": 5, "requested": 5, "status": "complete", "error_code": None},
            "away_overall": {"verified": 5, "requested": 5, "status": "complete", "error_code": None},
            "away_away": {"verified": 5, "requested": 5, "status": "complete", "error_code": None},
        },
    }
    p1 = await pred.get_probabilities(async_db, "Real Estelí", "Diriangén", "NIC", precomputed_form_bundle=complete_bundle)
    p2 = await pred.get_probabilities(async_db, "Real Estelí", "Diriangén", "NIC", precomputed_form_bundle=complete_bundle)
    assert p1["form_readiness"]["readiness"] == "READY"
    assert p1["confidence_capped"] is False
    assert p1["home_prob"] == p2["home_prob"]
    assert p1["draw_prob"] == p2["draw_prob"]
    assert p1["away_prob"] == p2["away_prob"]


@pytest.mark.asyncio
async def test_history_fallback_fetches_only_requested_venue_and_keeps_strict_gate():
    def rows(prefix, first_day, count, *, home_side):
        output = []
        for i in range(count):
            day = first_day + i
            raw = _lfa_match(
                f"{prefix}-{i}", f"2026-11-{day:02d} 12:00", "Target FC", f"Opponent {prefix}-{i}",
                2, 1, home_id="10", away_id=f"{prefix}-opp-{i}",
            ) if home_side else _lfa_match(
                f"{prefix}-{i}", f"2026-11-{day:02d} 12:00", f"Opponent {prefix}-{i}", "Target FC",
                1, 2, home_id=f"{prefix}-opp-{i}", away_id="10",
            )
            # Match the actual LFA /team_matches shape: no neutral-ground claim.
            raw.pop("is_neutral", None)
            output.append(validate_provider_historical_fixture(raw))
        return output

    class SeasonStubClient(LiveFootballHistoryClient):
        def __init__(self):
            super().__init__(api_key="a" * 48)
            self.season_calls = []

        async def fetch_team_matches_season(self, team_id, *, season=None):
            self.season_calls.append(season)
            if season is None:
                matches = rows("current-home", 1, 5, home_side=True) + rows("current-away", 10, 2, home_side=False)
                return {
                    "success": True, "matches": matches, "season": "2026",
                    "available_seasons": ["2026", "2025"], "pages_fetched": 1,
                    "raw_matches_count": len(matches), "error_code": None,
                }
            matches = rows("older-home", 20, 3, home_side=True) + rows("older-away", 25, 3, home_side=False)
            return {
                "success": True, "matches": matches, "season": str(season),
                "available_seasons": ["2026", "2025"], "pages_fetched": 1,
                "raw_matches_count": len(matches), "error_code": None,
            }

    cutoff = datetime(2026, 12, 1, tzinfo=timezone.utc)
    home_client = SeasonStubClient()
    home_result = await home_client.fetch_team_history_with_fallback(
        "10", team_name="Target FC", target_kickoff_utc=cutoff, required_venues={"home"}
    )
    assert home_client.season_calls == [None]
    assert home_result["display_coverage_complete"] is True
    assert home_result["strict_venue_coverage_complete"] is False

    away_client = SeasonStubClient()
    away_result = await away_client.fetch_team_history_with_fallback(
        "10", team_name="Target FC", target_kickoff_utc=cutoff, required_venues={"away"}
    )
    assert away_client.season_calls == [None, "2025"]
    assert away_result["display_coverage_complete"] is True
    assert away_result["strict_venue_coverage_complete"] is False


@pytest.mark.asyncio
async def test_legacy_pl_routes_resolve_provider_ids_without_matching_same_named_clubs(monkeypatch):
    verified = [
        validate_provider_historical_fixture(_lfa_match(
            "10001", "2026-11-01T12:00:00Z", "Arsenal", "Chelsea", 2, 1,
            home_id="17553", away_id="68805", league_id="1008",
            comp="Premier League", country="England",
        )),
        validate_provider_historical_fixture(_lfa_match(
            "10002", "2026-11-02T12:00:00Z", "Arsenal", "Chelsea", 1, 3,
            home_id="18144", away_id="18160", league_id="ENG_WSL",
            comp="Women's Super League", country="England",
        )),
    ]

    async def verified_records(*args, **kwargs):
        return verified

    engine = TeamFormIntegrityEngine()
    monkeypatch.setattr(engine, "_load_verified_db_matches", verified_records)

    async def form(**identity):
        return await engine.get_fixture_forms(
            None, home_team="Arsenal", away_team="Chelsea",
            league_id="PL", allow_live_fetch=False, **identity,
        )

    bundle = await form()
    assert bundle["resolved_home_team_id"] == "17553"
    assert bundle["resolved_away_team_id"] == "68805"
    assert [row["fixture_id"] for row in bundle["home_form_details"]] == ["10001"]
    assert [row["fixture_id"] for row in bundle["away_form_details"]] == ["10001"]

    explicit = await form(home_team_id="18144", away_team_id="18160")
    assert [row["fixture_id"] for row in explicit["home_form_details"]] == ["10002"]

    verified[1]["league_id"] = "1008"
    ambiguous = await form()
    assert not ambiguous["home_form_details"]
    assert not ambiguous["away_form_details"]
