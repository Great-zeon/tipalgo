"""
Regression tests for:
A. Endpoint-specific prediction readiness contracts across all 33 standalone /predict/* routes
   (including removal of legacy hardcoded corners/cards/team-to-score defaults and 0.0 preservation).
B. Historical recency and stale-five synchronization (Diriangén 9149 / 10169809 / 10187439).
"""

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import main
import team_form_integrity_service as tfi


@pytest.fixture
async def isolated_db(tmp_path):
    db_file = tmp_path / "test_readiness_recency.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(main.Base.metadata.create_all)
    Session = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    try:
        yield Session
    finally:
        await engine.dispose()


def _seed_verified_5_for_both(db, *, end_dt=datetime(2026, 11, 29, 15, 0)):
    """Seed 5 overall + 5 home/away verified HistoricalMatch rows for HomeClub & AwayClub."""
    rows = []
    for i in range(5):
        dt = end_dt - timedelta(days=i * 4)
        rows.append(
            main.HistoricalMatch(
                external_id=f"hm_home_{i}",
                league_id="TST_LG",
                home_team="HomeClub",
                away_team=f"OppH{i}",
                home_team_id="1001",
                away_team_id=f"200{i}",
                home_score=2 if i < 4 else 1,
                away_score=0 if i < 4 else 1,
                match_date=dt,
                status="finished",
                provider_status="FT",
                provider="live-football-api",
                source_classification="provider_verified",
                raw_payload=json.dumps({"is_neutral": False}),
            )
        )
        rows.append(
            main.HistoricalMatch(
                external_id=f"hm_away_{i}",
                league_id="TST_LG",
                home_team=f"OppA{i}",
                away_team="AwayClub",
                home_team_id=f"300{i}",
                away_team_id="1002",
                home_score=3 if i < 4 else 1,
                away_score=0 if i < 4 else 1,
                match_date=dt,
                status="finished",
                provider_status="FT",
                provider="live-football-api",
                source_classification="provider_verified",
                raw_payload=json.dumps({"is_neutral": False}),
            )
        )
    db.add_all(rows)


def _seed_league_table(db, *, include_corners=True, include_cards=True, zero_stats=False):
    hc = 0.0 if zero_stats else (6.5 if include_corners else None)
    ac = 0.0 if zero_stats else (4.2 if include_corners else None)
    hca = 0.0 if zero_stats else (3.5 if include_cards else None)
    aca = 0.0 if zero_stats else (1.8 if include_cards else None)
    db.add_all([
        main.LeagueTable(
            league_id="TST_LG",
            team_name="HomeClub",
            position=1,
            played=12,
            wins=9,
            draws=2,
            losses=1,
            goals_for=28,
            goals_against=9,
            goal_difference=19,
            points=29,
            last_5_form="",
            home_corners_avg=hc,
            away_corners_avg=3.0 if include_corners else None,
            home_cards_avg=hca,
            away_cards_avg=1.5 if include_cards else None,
        ),
        main.LeagueTable(
            league_id="TST_LG",
            team_name="AwayClub",
            position=14,
            played=12,
            wins=2,
            draws=2,
            losses=8,
            goals_for=10,
            goals_against=24,
            goal_difference=-14,
            points=8,
            last_5_form="",
            home_corners_avg=4.0 if include_corners else None,
            away_corners_avg=ac,
            home_cards_avg=2.0 if include_cards else None,
            away_cards_avg=aca,
        ),
    ])


ALL_33_REQUESTS = [
    ("home-win", {"home_team": "HomeClub", "away_team": "AwayClub", "league_id": "TST_LG", "home_odds": 2.10}),
    ("draw", {"home_team": "HomeClub", "away_team": "AwayClub", "league_id": "TST_LG", "draw_odds": 3.40}),
    ("away-win", {"home_team": "HomeClub", "away_team": "AwayClub", "league_id": "TST_LG", "away_odds": 4.20}),
    ("double-chance", {"home_team": "HomeClub", "away_team": "AwayClub", "league_id": "TST_LG", "home_odds": 2.10, "draw_odds": 3.40, "away_odds": 4.20, "double_chance_1x_odds": 1.25, "double_chance_x2_odds": 1.60}),
    ("over-1-5", {"home_team": "HomeClub", "away_team": "AwayClub", "league_id": "TST_LG", "over_odds": 1.35}),
    ("over-2-5", {"home_team": "HomeClub", "away_team": "AwayClub", "league_id": "TST_LG", "over_odds": 1.95}),
    ("over-3-5", {"home_team": "HomeClub", "away_team": "AwayClub", "league_id": "TST_LG", "over_odds": 3.20}),
    ("btts-yes", {"home_team": "HomeClub", "away_team": "AwayClub", "league_id": "TST_LG", "btts_odds": 1.90}),
    ("btts-no", {"home_team": "HomeClub", "away_team": "AwayClub", "league_id": "TST_LG", "btts_no_odds": 2.00}),
    ("ht-result", {"home_team": "HomeClub", "away_team": "AwayClub", "league_id": "TST_LG", "h_odds": 2.30, "d_odds": 2.10, "a_odds": 4.50}),
    ("win-to-nil", {"home_team": "HomeClub", "away_team": "AwayClub", "league_id": "TST_LG", "odds": 2.40}),
    ("correct-score", {"home_team": "HomeClub", "away_team": "AwayClub", "league_id": "TST_LG"}),
    ("corners-total", {"home_team": "HomeClub", "away_team": "AwayClub", "league_id": "TST_LG", "line": 8.5, "over_odds": 1.90}),
    ("corners-1x2", {"home_team": "HomeClub", "away_team": "AwayClub", "league_id": "TST_LG"}),
    ("cards-total", {"home_team": "HomeClub", "away_team": "AwayClub", "league_id": "TST_LG", "line": 3.5, "over_odds": 1.85}),
    ("cards-1x2", {"home_team": "HomeClub", "away_team": "AwayClub", "league_id": "TST_LG", "home_odds": 2.10, "draw_odds": 4.00, "away_odds": 3.40}),
    ("goal-both-halves", {"home_team": "HomeClub", "away_team": "AwayClub", "league_id": "TST_LG", "odds": 1.80}),
    ("team-total-goals", {"home_team": "HomeClub", "away_team": "AwayClub", "league_id": "TST_LG", "target_team": "HomeClub", "venue": "home", "line": 1.5, "over_odds": 1.85}),
    ("btts-over-2-5", {"home_team": "HomeClub", "away_team": "AwayClub", "league_id": "TST_LG", "odds": 2.25}),
    ("away-underdog", {"home_team": "HomeClub", "away_team": "AwayClub", "league_id": "TST_LG", "away_odds": 4.20}),
    ("fade-underdog", {"home_team": "HomeClub", "away_team": "AwayClub", "league_id": "TST_LG", "home_odds": 2.10, "away_odds": 4.20}),
    ("form-gap", {"home_team": "HomeClub", "away_team": "AwayClub", "league_id": "TST_LG", "home_odds": 2.10, "away_odds": 4.20}),
    ("underdog-trap", {"home_team": "HomeClub", "away_team": "AwayClub", "league_id": "TST_LG", "home_odds": 2.10, "away_odds": 4.20}),
    ("ml-predictor", {"home_team": "HomeClub", "away_team": "AwayClub", "league_id": "TST_LG", "home_odds": 2.10, "draw_odds": 3.40, "away_odds": 4.20}),
    ("super-tips", {"home_team": "HomeClub", "away_team": "AwayClub", "league_id": "TST_LG", "home_odds": 2.10, "draw_odds": 3.40, "away_odds": 4.20}),
    ("sure-bet", {"home_team": "HomeClub", "away_team": "AwayClub", "league_id": "TST_LG", "market_odds": {"home_win": 1.50, "double_chance_1x": 1.25}}),
    ("straight-home-win", {"home_team": "HomeClub", "away_team": "AwayClub", "league_id": "TST_LG", "home_odds": 2.10, "away_odds": 4.20}),
    ("team-to-score", {"home_team": "HomeClub", "away_team": "AwayClub", "league_id": "TST_LG", "home_odds": 2.10, "away_odds": 4.20}),
    ("batch-scan", {"matches": [{"home_team": "HomeClub", "away_team": "AwayClub", "league_id": "TST_LG", "home_odds": 2.10, "draw_odds": 3.40, "away_odds": 4.20}], "min_edge": 0.01}),
    ("accumulator", {"target_odds": 3.0, "max_legs": 3, "min_edge": 0.01, "min_probability": 0.50}),
    ("no-three-goals", {"home_team": "HomeClub", "away_team": "AwayClub", "league_id": "TST_LG", "home_odds": 2.10, "away_odds": 4.20, "no_three_odds": 2.10}),
    ("strong-home-dc", {"home_team": "HomeClub", "away_team": "AwayClub", "league_id": "TST_LG", "home_odds": 2.10, "draw_odds": 3.40, "away_odds": 4.20, "double_chance_1x_odds": 1.25}),
    ("value-screener", {"home_team": "HomeClub", "away_team": "AwayClub", "league_id": "TST_LG", "home_odds": 2.10, "draw_odds": 3.40, "away_odds": 4.20}),
]


def _make_client_overrides(Session):
    async def _get_db_override():
        async with Session() as db:
            yield db

    fake_user = main.User(
        id=999,
        email="audit@tipalgo.com",
        username="auditor",
        password_hash="x",
        bankroll=100000.0,
        subscription_tier="pro",
        is_admin=True,
        personality_mode="PROFESSIONAL",
        locale="NG",
    )
    main.app.dependency_overrides[main.get_db] = _get_db_override
    main.app.dependency_overrides[main.get_current_user] = lambda: fake_user
    main.app.dependency_overrides[main.rate_limit_dependency] = lambda: None


def _clear_overrides():
    main.app.dependency_overrides.clear()
    main.league_table_cache.clear()
    main._candidate_cache.clear()


def _assert_rejected_cleanly(ep_slug: str, body: dict):
    if ep_slug == "batch-scan":
        assert body["total_qualifying"] == 0
        tip = body["results"][0]["tip"]
        assert tip["pattern_matched"] is False
        assert tip["status"] == "unavailable"
        assert tip["selection"] is None
        assert tip["probability"] is None
        assert tip["missing_inputs"]
    elif ep_slug == "accumulator":
        assert body["pattern_matched"] is False
        assert body["legs"] == []
    else:
        assert body["pattern_matched"] is False
        assert body["status"] == "unavailable"
        assert body["prediction_eligible"] is False
        assert body["selection"] is None
        assert body["probability"] is None
        assert body["edge"] is None
        assert body["odds"] is None
        assert body["confidence"] is None
        assert body["missing_inputs"]


@pytest.mark.asyncio
async def test_all_33_endpoints_complete_and_independent_vs_form_contracts(isolated_db, monkeypatch):
    assert len(ALL_33_REQUESTS) == 33
    assert len(main.ENDPOINT_READINESS_CONTRACTS) == 33

    async with isolated_db() as db:
        _seed_league_table(db, include_corners=True, include_cards=True)
        _seed_verified_5_for_both(db)
        await db.commit()

    # Prevent real network calls
    eng = tfi.TeamFormIntegrityEngine()
    eng.client.is_configured = lambda: False
    monkeypatch.setattr(tfi, "_shared_integrity_engine", eng)
    monkeypatch.setattr(main, "get_all_candidate_bets", AsyncMock(return_value=[]))

    _make_client_overrides(isolated_db)
    try:
        async with AsyncClient(transport=ASGITransport(app=main.app), base_url="http://test") as ac:
            # 1. All 33 respond cleanly; props remain unavailable without verified event provenance.
            for slug, payload in ALL_33_REQUESTS:
                resp = await ac.post(f"/predict/{slug}", json=payload)
                assert resp.status_code == 200, f"{slug} failed: {resp.text}"
                body = resp.json()
                if slug in {"corners-total", "corners-1x2", "cards-total", "cards-1x2"}:
                    assert body.get("status") == "unavailable", f"{slug} accepted unverified event averages: {body}"
                    assert body.get("readiness_reason") in {
                        "MISSING_VERIFIED_CORNERS_EVENTS", "MISSING_VERIFIED_CARD_EVENTS"
                    }
                    continue
                assert body.get("status") != "unavailable", f"{slug} unexpectedly unavailable: {body}"
    finally:
        _clear_overrides()


@pytest.mark.asyncio
async def test_33_endpoints_missing_form_provider_429_and_independent_bypass(isolated_db, monkeypatch):
    """
    With LeagueTable populated (including corners & cards) and 0 verified matches + HTTP 429:
    - All 19 form-dependent endpoints MUST reject cleanly with status='unavailable' and error_code='RATE_LIMITED'.
    - Goals endpoints can operate without W/D/L form. Corners/cards remain blocked until
      the data has provider-verified event provenance.
    """
    async with isolated_db() as db:
        _seed_league_table(db, include_corners=True, include_cards=True)
        await db.commit()

    eng = tfi.TeamFormIntegrityEngine()
    eng.client.is_configured = lambda: True
    eng.sync_team_history_if_needed = AsyncMock(
        return_value=([], {"error_code": "RATE_LIMITED", "error_message": "HTTP 429"})
    )
    monkeypatch.setattr(tfi, "_shared_integrity_engine", eng)
    from football_ingestion import ProviderResult
    main_result = ProviderResult(success=True)
    monkeypatch.setattr(
        main,
        "_fetch_fixtures_for_lagos_date",
        AsyncMock(return_value=(main_result, [
            SimpleNamespace(
                external_id="acc_1", home_team="HomeClub", away_team="AwayClub",
                league_id="TST_LG", match_date=datetime(2026, 12, 2, 18, 0),
                status="scheduled", home_odds=2.1, draw_odds=3.4, away_odds=4.2, raw_payload=None,
            )
        ])),
    )

    form_dependent = {
        "home-win", "draw", "away-win", "double-chance", "ht-result",
        "away-underdog", "fade-underdog", "form-gap", "underdog-trap",
        "ml-predictor", "super-tips", "sure-bet", "straight-home-win",
        "team-to-score", "batch-scan", "accumulator", "no-three-goals",
        "strong-home-dc", "value-screener",
    }
    independent = {
        "over-1-5", "over-2-5", "over-3-5", "btts-yes", "btts-no",
        "win-to-nil", "correct-score", "goal-both-halves", "team-total-goals", "btts-over-2-5",
    }
    event_data_blocked = {"corners-total", "corners-1x2", "cards-total", "cards-1x2"}
    assert len(form_dependent | independent | event_data_blocked) == 33

    _make_client_overrides(isolated_db)
    try:
        async with AsyncClient(transport=ASGITransport(app=main.app), base_url="http://test") as ac:
            for slug, payload in ALL_33_REQUESTS:
                resp = await ac.post(f"/predict/{slug}", json=payload)
                assert resp.status_code == 200, f"{slug} HTTP {resp.status_code}: {resp.text}"
                body = resp.json()
                if slug in form_dependent:
                    _assert_rejected_cleanly(slug, body)
                    if slug not in ("batch-scan", "accumulator"):
                        assert body["error_code"] == "RATE_LIMITED"
                        assert body["readiness"] == "PROVIDER_ERROR"
                elif slug in event_data_blocked:
                    assert body.get("status") == "unavailable"
                    assert body.get("readiness_reason") in {
                        "MISSING_VERIFIED_CORNERS_EVENTS", "MISSING_VERIFIED_CARD_EVENTS"
                    }
                else:
                    assert body.get("status") != "unavailable", f"Independent {slug} was wrongly blocked: {body}"
    finally:
        _clear_overrides()


@pytest.mark.asyncio
async def test_legacy_defaults_removed_and_genuine_zero_preserved(isolated_db, monkeypatch):
    """
    - Missing corners/cards columns MUST reject cleanly (no 5.2, 4.6, 2.1, 2.2 fallback).
    - Genuine 0.0 league averages are preserved, but do not bypass the requirement
      for provider-verified event provenance at prediction time.
    - Missing odds MUST reject cleanly on odds-requiring endpoints.
    - team-to-score MUST reject when verified form is unavailable even if LeagueTable.last_5_form is populated.
    """
    eng = tfi.TeamFormIntegrityEngine()
    eng.client.is_configured = lambda: False
    monkeypatch.setattr(tfi, "_shared_integrity_engine", eng)

    # 1. Missing corners & cards + stale LeagueTable.last_5_form
    async with isolated_db() as db:
        _seed_league_table(db, include_corners=False, include_cards=False)
        await db.commit()

    _make_client_overrides(isolated_db)
    try:
        async with AsyncClient(transport=ASGITransport(app=main.app), base_url="http://test") as ac:
            for slug in ("corners-total", "corners-1x2", "cards-total", "cards-1x2", "team-to-score"):
                payload = dict(dict(ALL_33_REQUESTS)[slug])
                resp = await ac.post(f"/predict/{slug}", json=payload)
                assert resp.status_code == 200
                _assert_rejected_cleanly(slug, resp.json())

            # Missing / invalid odds on over-2-5 (Pydantic 422) and sure-bet with empty market_odds (unavailable)
            resp_bad_odds = await ac.post("/predict/over-2-5", json={
                "home_team": "HomeClub", "away_team": "AwayClub", "league_id": "TST_LG", "over_odds": 1.0,
            })
            assert resp_bad_odds.status_code == 422
            resp_empty_odds = await ac.post("/predict/sure-bet", json={
                "home_team": "HomeClub", "away_team": "AwayClub", "league_id": "TST_LG", "market_odds": {},
            })
            assert resp_empty_odds.status_code == 200
            _assert_rejected_cleanly("sure-bet", resp_empty_odds.json())
    finally:
        _clear_overrides()

    # 2. Genuine 0.0 corners & cards MUST NOT be rejected as missing
    async with isolated_db() as db:
        await db.execute(main.LeagueTable.__table__.delete())
        _seed_league_table(db, zero_stats=True)
        await db.commit()
        table = await main.fetch_league_table(db, "TST_LG")
        assert table["HomeClub"]["home_corners_avg"] == 0.0
        assert table["HomeClub"]["home_cards_avg"] == 0.0

    _make_client_overrides(isolated_db)
    try:
        async with AsyncClient(transport=ASGITransport(app=main.app), base_url="http://test") as ac:
            for slug in ("corners-total", "corners-1x2", "cards-total", "cards-1x2"):
                payload = dict(dict(ALL_33_REQUESTS)[slug])
                resp = await ac.post(f"/predict/{slug}", json=payload)
                assert resp.status_code == 200
                body = resp.json()
                assert body.get("status") == "unavailable", f"{slug} accepted unproven event data: {body}"
                assert body.get("readiness_reason") in {
                    "MISSING_VERIFIED_CORNERS_EVENTS", "MISSING_VERIFIED_CARD_EVENTS"
                }
    finally:
        _clear_overrides()


@pytest.mark.asyncio
async def test_stale_five_short_circuit_and_diriangen_10169809_regression(isolated_db):
    """
    Exact reproduction of Real Estelí vs Diriangén (10187439, 2026-12-02T02:00:00Z):
    - DB has 5 older eligible overall AND 5 older eligible away records for Diriangén (9149) ending Nov 23.
    - Provider has newer fixture 10169809 (Diriangén 4-0 Matagalpa, 2026-11-27T00:00:00Z, FT)
      plus a post-cutoff fixture (2026-12-05T00:00:00Z).
    - Verify sync IS triggered despite 5 existing DB rows, 10169809 is persisted and placed #1,
      does not leak into Real Estelí, away history stays independent, and post-cutoff is excluded.
    """
    older_diriangen = [
        ("10158558", datetime(2026, 11, 23, 0, 0), "9149", "Diriangén", "8756", "Real Estelí", 1, 2),
        ("9330894", datetime(2026, 10, 31, 0, 0), "9150", "UNAN", "9149", "Diriangén", 0, 2),
        ("135145", datetime(2026, 10, 29, 0, 0), "9149", "Diriangén", "8756", "Real Estelí", 0, 1),
        ("9148", datetime(2026, 10, 25, 0, 0), "9149", "Diriangén", "9151", "Walter Ferretti", 3, 1),
        ("173420", datetime(2026, 10, 14, 0, 0), "9152", "Ocotal", "9149", "Diriangén", 0, 1),
        ("2996854", datetime(2026, 10, 7, 0, 0), "9153", "Jalapa", "9149", "Diriangén", 0, 1),
        ("202624", datetime(2026, 9, 10, 0, 0), "9154", "Managua", "9149", "Diriangén", 1, 2),
        ("2996793", datetime(2026, 9, 7, 0, 0), "9155", "Sébaco", "9149", "Diriangén", 0, 3),
    ]
    fresh_real_esteli = [
        ("10175963", datetime(2026, 12, 1, 0, 0), "8756", "Real Estelí", "9153", "Jalapa", 3, 0),
        ("10158751", datetime(2026, 11, 22, 0, 0), "9154", "Managua", "8756", "Real Estelí", 0, 2),
        ("19667", datetime(2026, 11, 1, 0, 0), "8756", "Real Estelí", "9150", "UNAN", 2, 0),
        ("8755", datetime(2026, 10, 26, 0, 0), "8756", "Real Estelí", "9151", "Walter Ferretti", 2, 1),
        ("172403", datetime(2026, 10, 16, 0, 0), "8756", "Real Estelí", "9152", "Ocotal", 1, 1),
        ("208299", datetime(2026, 9, 3, 0, 0), "8756", "Real Estelí", "9155", "Sébaco", 4, 0),
    ]
    async with isolated_db() as db:
        for fid, dt, hid, hn, aid, an, hs, as_ in older_diriangen + fresh_real_esteli:
            db.add(
                main.HistoricalMatch(
                    external_id=fid, league_id="1615", match_date=dt,
                    home_team_id=hid, home_team=hn, away_team_id=aid, away_team=an,
                    home_score=hs, away_score=as_, status="finished", provider_status="FT",
                    provider="live-football-api", source_classification="provider_verified",
                        raw_payload=json.dumps({"is_neutral": False}),
                )
            )
        await db.commit()

    nov27 = {
        "fixture_id": "10169809", "provider": "live-football-api", "source_classification": "provider_verified",
        "home_team": "Diriangén", "away_team": "Matagalpa", "home_team_id": "9149", "away_team_id": "135144",
        "home_full_canon": "diriangen", "home_short_canon": "diriangen",
        "away_full_canon": "matagalpa", "away_short_canon": "matagalpa",
        "home_score": 4, "away_score": 0, "status": "finished", "status_display": "FT",
        "is_neutral": False,
        "kickoff_utc": datetime(2026, 11, 27, 0, 0, tzinfo=timezone.utc),
        "kickoff_utc_iso": "2026-11-27T00:00:00+00:00", "kickoff_wat_iso": "2026-11-27T01:00:00+01:00",
        "date_display": "Nov 27", "competition": "Liga Primera", "country": "Nicaragua", "league_id": "1615",
    }
    post_cutoff = dict(nov27, fixture_id="99999999", kickoff_utc=datetime(2026, 12, 5, 0, 0, tzinfo=timezone.utc),
                       kickoff_utc_iso="2026-12-05T00:00:00+00:00")

    eng = tfi.TeamFormIntegrityEngine(team_sync_ttl_seconds=1800, recency_stale_hours=36)
    eng.client.is_configured = lambda: True
    eng.client.fetch_team_history_with_fallback = AsyncMock(
        return_value={"success": True, "status_code": 200, "matches": [nov27, nov27, post_cutoff]}
    )

    async with isolated_db() as db:
        bundle = await eng.get_fixture_forms(
            db,
            home_team="Real Estelí",
            away_team="Diriangén",
            home_team_id="8756",
            away_team_id="9149",
            league_id="1615",
            country="Nicaragua",
            target_kickoff_utc="2026-12-02T02:00:00Z",
            target_external_id="10187439",
            allow_live_fetch=True,
        )
        # Both teams are verified on provider (neither <36h age nor 5 existing DB rows suppress refresh)
        assert eng.client.fetch_team_history_with_fallback.await_count == 2
        assert [d["fixture_id"] for d in bundle["away_form_details"]] == [
            "10169809", "10158558", "9330894", "135145", "9148"
        ]
        assert bundle["away_form"] == ["W", "L", "W", "L", "W"]
        assert "10169809" not in [d["fixture_id"] for d in bundle["home_form_details"]]
        assert "99999999" not in [d["fixture_id"] for d in bundle["away_form_details"]]
        # Away-only history remains independently correct (all 5 away matches)
        assert [d["fixture_id"] for d in bundle["away_venue_form_details"]] == [
            "9330894", "173420", "2996854", "202624", "2996793"
        ]

        # Subsequent request where provider now has an even newer Nov 30 match -> 30m TTL does NOT conceal it!
        nov30 = dict(nov27, fixture_id="10180001", kick="2026-11-30",
                     kickoff_utc=datetime(2026, 11, 30, 0, 0, tzinfo=timezone.utc),
                     kickoff_utc_iso="2026-11-30T00:00:00+00:00")
        eng.client.fetch_team_history_with_fallback = AsyncMock(
            return_value={"success": True, "status_code": 200, "matches": [nov30, nov27]}
        )
        bundle_next = await eng.get_fixture_forms(
            db,
            home_team="Real Estelí",
            away_team="Diriangén",
            home_team_id="8756",
            away_team_id="9149",
            league_id="1615",
            country="Nicaragua",
            target_kickoff_utc="2026-12-02T02:00:00Z",
            target_external_id="10187439",
            allow_live_fetch=True,
        )
        assert bundle_next["away_form_details"][0]["fixture_id"] == "10180001"

        # Earlier target kickoff (2026-11-25) excludes 10169809 (Nov 27)
        early_bundle = await eng.get_fixture_forms(
            db,
            home_team="Real Estelí",
            away_team="Diriangén",
            home_team_id="8756",
            away_team_id="9149",
            league_id="1615",
            country="Nicaragua",
            target_kickoff_utc="2026-11-25T02:00:00Z",
            target_external_id="early_fx",
            allow_live_fetch=True,
        )
        assert "10169809" not in [d["fixture_id"] for d in early_bundle["away_form_details"]]


@pytest.mark.asyncio
async def test_stale_history_with_429_is_never_marked_complete(isolated_db):
    older_5 = [
        ("st_1", datetime(2026, 11, 20, 0, 0), "9149", "Diriangén", "9150", "UNAN", 1, 0),
        ("st_2", datetime(2026, 11, 15, 0, 0), "9151", "Walter", "9149", "Diriangén", 0, 1),
        ("st_3", datetime(2026, 11, 10, 0, 0), "9149", "Diriangén", "9152", "Ocotal", 2, 0),
        ("st_4", datetime(2026, 11, 5, 0, 0), "9153", "Jalapa", "9149", "Diriangén", 1, 2),
        ("st_5", datetime(2026, 11, 1, 0, 0), "9154", "Managua", "9149", "Diriangén", 0, 2),
        ("st_6", datetime(2026, 10, 25, 0, 0), "9155", "Sébaco", "9149", "Diriangén", 0, 1),
        ("st_7", datetime(2026, 10, 20, 0, 0), "9156", "Export", "9149", "Diriangén", 1, 1),
    ]
    async with isolated_db() as db:
        for fid, dt, hid, hn, aid, an, hs, as_ in older_5:
            db.add(
                main.HistoricalMatch(
                    external_id=fid, league_id="1615", match_date=dt,
                    home_team_id=hid, home_team=hn, away_team_id=aid, away_team=an,
                    home_score=hs, away_score=as_, status="finished", provider_status="FT",
                    provider="live-football-api", source_classification="provider_verified",
                )
            )
        await db.commit()

    eng = tfi.TeamFormIntegrityEngine(team_sync_ttl_seconds=1800, recency_stale_hours=36)
    eng.client.is_configured = lambda: True
    eng.client.fetch_team_history_with_fallback = AsyncMock(
        return_value={"success": False, "status_code": 429, "error_code": "RATE_LIMITED", "error_message": "HTTP 429"}
    )

    async with isolated_db() as db:
        bundle = await eng.get_fixture_forms(
            db,
            home_team="Diriangén",
            away_team="UNAN",
            home_team_id="9149",
            away_team_id="9150",
            league_id="1615",
            target_kickoff_utc="2026-12-02T02:00:00Z",
            target_external_id="stale_429_fx",
            allow_live_fetch=True,
        )
        assert bundle["form_completeness"]["home_overall"]["retrieval_status"] == "stale_provider_error"
        assert bundle["form_completeness"]["home_overall"]["error_code"] == "RATE_LIMITED"
        readiness = tfi.evaluate_form_readiness(bundle)
        assert readiness["stale_unconfirmed"] is True
        assert readiness["eligible_for_prediction"] is False
        assert readiness["readiness"] == "UNAVAILABLE"


@pytest.mark.asyncio
async def test_missing_standings_and_stale_with_no_newer_matches(isolated_db):
    # 1. Missing standings on corners-1x2 / cards-1x2 -> unavailable with home_standings/away_standings
    _make_client_overrides(isolated_db)
    try:
        async with AsyncClient(transport=ASGITransport(app=main.app), base_url="http://test") as ac:
            for slug in ("corners-1x2", "cards-1x2"):
                resp = await ac.post(f"/predict/{slug}", json=dict(dict(ALL_33_REQUESTS)[slug]))
                assert resp.status_code == 200
                body = resp.json()
                _assert_rejected_cleanly(slug, body)
                assert "home_standings" in body["missing_inputs"]
    finally:
        _clear_overrides()

    # 2. Stale history where provider succeeds with no newer matches -> marks synced within TTL, stays complete
    async with isolated_db() as db:
        for i in range(5):
            dt = datetime(2026, 11, 20, 0, 0) - timedelta(days=i * 4)
            db.add(
                main.HistoricalMatch(
                    external_id=f"no_new_{i}", league_id="1615", match_date=dt,
                    home_team_id="9149", home_team="Diriangén", away_team_id=f"920{i}", away_team=f"Opp{i}",
                    home_score=2, away_score=1, status="finished", provider_status="FT",
                    provider="live-football-api", source_classification="provider_verified",
                )
            )
        await db.commit()

    eng = tfi.TeamFormIntegrityEngine(team_sync_ttl_seconds=1800, recency_stale_hours=36)
    eng.client.is_configured = lambda: True
    eng.client.fetch_team_history_with_fallback = AsyncMock(
        return_value={"success": True, "status_code": 200, "matches": []}
    )
    async with isolated_db() as db:
        bundle = await eng.get_fixture_forms(
            db,
            home_team="Diriangén", away_team="Opp0",
            home_team_id="9149", away_team_id="9200",
            league_id="1615",
            target_kickoff_utc="2026-12-02T02:00:00Z",
            target_external_id="stale_no_new_fx",
            allow_live_fetch=True,
        )
        assert bundle["form_completeness"]["home_overall"]["retrieval_status"] == "complete"
        assert eng.client.fetch_team_history_with_fallback.await_count == 2


@pytest.mark.asyncio
async def test_pagination_unlimited_seasons_and_batch_dedup(isolated_db):
    """
    Verify:
    - Multi-page /team_matches pagination retrieves all pages (page 1 -> page 2 -> page 3).
    - More than 3 extra seasons (5 seasons) are queried when needed to establish 5/5+5/5.
    - hydrate_fixtures_batch deduplicates repeated teams across a large slate (>24 fixtures)
      so each unique team is fetched once per hydration run.
    """
    calls = []

    def _mk(fid, dt_s, hid, hname, aid, aname, hs, as_):
        return {
            "id": fid, "date": dt_s, "status": "FT",
            "is_neutral": False,
            "league": {"id": 1615, "name": "Liga", "country": "Nicaragua"},
            "home": {"id": hid, "name": hname, "score": str(hs)},
            "away": {"id": aid, "name": aname, "score": str(as_)},
        }

    async def mock_http(url):
        calls.append(url)
        if "team_id=5001" in url:
            if "page=2" in url:
                return (200, {
                    "success": True,
                    "data": {
                        "season": "2026", "page": 2, "total_pages": 3,
                        "matches": [_mk("p2_1", "2026-11-20 00:00", "5001", "PageFC", "6002", "B", 1, 0)],
                    },
                })
            if "page=3" in url:
                return (200, {
                    "success": True,
                    "data": {
                        "season": "2026", "page": 3, "total_pages": 3,
                        "matches": [
                            _mk("p3_1", "2026-11-15 00:00", "6003", "C", "5001", "PageFC", 0, 2),
                            _mk("p3_2", "2026-11-10 00:00", "6004", "D", "5001", "PageFC", 1, 3),
                        ],
                    },
                })
            if "season=2025" in url:
                return (200, {
                    "success": True,
                    "data": {
                        "season": "2025",
                        "matches": [_mk("s25_1", "2025-11-01 00:00", "5001", "PageFC", "6005", "E", 2, 0)],
                    },
                })
            if "season=2024" in url:
                return (200, {"success": True, "data": {"season": "2024", "matches": [_mk("s24_1", "2024-11-01 00:00", "5001", "PageFC", "6006", "F", 2, 0)]}})
            if "season=2023" in url:
                return (200, {"success": True, "data": {"season": "2023", "matches": [_mk("s23_1", "2023-11-01 00:00", "5001", "PageFC", "6007", "G", 2, 0)]}})
            if "season=2022" in url:
                return (200, {
                    "success": True,
                    "data": {
                        "season": "2022",
                        "matches": [
                            _mk("s22_1", "2022-11-01 00:00", "6008", "H", "5001", "PageFC", 0, 1),
                            _mk("s22_2", "2022-10-20 00:00", "6009", "I", "5001", "PageFC", 0, 1),
                            _mk("s22_3", "2022-10-10 00:00", "6010", "J", "5001", "PageFC", 0, 1),
                        ],
                    },
                })
            return (200, {
                "success": True,
                "data": {
                    "season": "2026",
                    "available_seasons": ["2026", "2025", "2024", "2023", "2022"],
                    "page": 1, "total_pages": 3,
                    "matches": [_mk("p1_1", "2026-11-28 00:00", "5001", "PageFC", "6001", "A", 3, 1)],
                },
            })
        return (200, {"success": True, "data": {"season": "2026", "available_seasons": [], "matches": []}})

    client = tfi.LiveFootballHistoryClient(api_key="a" * 48, http_get=mock_http)
    eng = tfi.TeamFormIntegrityEngine(client=client)
    res = await client.fetch_team_history_with_fallback(
        "5001", team_name="PageFC", target_kickoff_utc=datetime(2026, 12, 2, 0, 0, tzinfo=timezone.utc)
    )
    assert res["success"] is True
    assert res["pages_fetched"] >= 7  # 3 pages of 2026 + 4 extra seasons (2025, 2024, 2023, 2022)
    assert "2022" in res["seasons_checked"]

    # Batch dedup across 26 fixtures sharing team 5001 & 5002 -> fetched once per unique team!
    calls.clear()
    fixtures = [
        {
            "external_id": f"fx_{i}",
            "home_team": "PageFC", "away_team": "OtherFC",
            "home_team_id": "5001", "away_team_id": "5002",
            "league_id": "1615", "match_date": "2026-12-02T18:00:00Z",
        }
        for i in range(26)
    ]
    async with isolated_db() as db:
        hydrated = await eng.hydrate_fixtures_batch(db, fixtures, allow_live_fetch=True)
        assert len(hydrated) == 26
        # Fixture #25 (beyond old [:24] cap) ALSO gets full 5/5+5/5 form!
        assert len(hydrated["fx_25"]["home_form"]) == 5
        assert len(hydrated["fx_25"]["home_venue_form"]) == 5
        # Only 1 fetch chain for 5001 and 1 call for 5002 across all 26 fixtures
        assert sum(1 for u in calls if "team_id=5002" in u) == 1
