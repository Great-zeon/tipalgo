from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

import sportmonks_odds as odds
from main import _verified_1x2_quote_for_prediction


def _fixture():
    return SimpleNamespace(
        external_id="lfa-123",
        home_team="Arsenal FC",
        away_team="Chelsea",
        league_name="Premier League",
        match_date=datetime(2026, 12, 10, 20, 0, tzinfo=timezone.utc),
        status="scheduled",
        home_odds=None,
        draw_odds=None,
        away_odds=None,
    )


def _provider_fixture(fixture_id="sm-987", kickoff="2026-12-10T20:00:00Z"):
    return {
        "id": fixture_id,
        "starting_at": kickoff,
        "participants": [
            {"name": "Arsenal FC", "meta": {"location": "home"}},
            {"name": "Chelsea", "meta": {"location": "away"}},
        ],
        "league": {"name": "Premier League", "country": {"name": "England"}},
    }


def _market_odds(fixture_id="sm-987", timestamp=None):
    timestamp = timestamp or datetime.now(timezone.utc).isoformat()
    entries = []
    for selection, price in (("Home", 1.9), ("Draw", 3.6), ("Away", 4.2)):
        entries.append({
            "fixture_id": fixture_id,
            "name": selection,
            "value": price,
            "updated_at": timestamp,
            "stopped": False,
            "market": {"id": 1, "name": "Match Winner"},
            "bookmaker": {"id": 8, "name": "Test Bookmaker"},
        })
    return entries


def test_exact_fixture_identity_rejects_wrong_league_and_ambiguous_matches():
    primary = _fixture()
    assert odds._match_fixture(primary, [odds._sportmonks_fixture_identity(_provider_fixture())])["fixture_id"] == "sm-987"
    wrong_league = _provider_fixture()
    wrong_league["league"]["name"] = "FA Cup"
    assert odds._match_fixture(primary, [odds._sportmonks_fixture_identity(wrong_league)]) is None
    assert odds._match_fixture(primary, [
        odds._sportmonks_fixture_identity(_provider_fixture()),
        odds._sportmonks_fixture_identity(_provider_fixture("sm-988")),
    ]) is None


def test_only_fresh_complete_same_bookmaker_1x2_quotes_are_accepted():
    quotes = odds._extract_fresh_1x2(_market_odds(), "sm-987")
    assert set(quotes) == {"home", "draw", "away"}
    assert quotes["home"]["price"] == 1.9
    assert all(item["bookmaker"] == "Test Bookmaker" for item in quotes.values())

    old = (datetime.now(timezone.utc) - timedelta(hours=8)).isoformat()
    assert odds._extract_fresh_1x2(_market_odds(timestamp=old), "sm-987") == {}
    assert odds._extract_fresh_1x2(_market_odds(fixture_id="other-id"), "sm-987") == {}
    assert odds._extract_fresh_1x2(_market_odds()[:2], "sm-987") == {}


def test_prediction_market_must_resolve_to_its_exact_verified_selection():
    quote_set = {
        side: {
            "price": price, "provider": "sportmonks", "bookmaker": "Test Bookmaker",
            "market_id": "1", "observed_at": datetime.now(timezone.utc).isoformat(),
            "fixture_id": "lfa-123", "sportmonks_fixture_id": "sm-987", "selection": side,
        }
        for side, price in (("home", 1.9), ("draw", 3.6), ("away", 4.2))
    }
    home = _verified_1x2_quote_for_prediction("home-win", {"market": "Arsenal Win"}, quote_set, "Arsenal", "Chelsea")
    assert home["price"] == 1.9
    assert _verified_1x2_quote_for_prediction("over-2-5", {"market": "Over 2.5 Goals"}, quote_set, "Arsenal", "Chelsea") is None
    assert _verified_1x2_quote_for_prediction("value-screener", {"market": "Draw"}, quote_set, "Arsenal", "Chelsea") is None


@pytest.mark.asyncio
async def test_enrichment_keeps_primary_fixture_id_and_separate_sportmonks_id(monkeypatch):
    fixture = _fixture()
    monkeypatch.setenv("SPORTMONKS_API_TOKEN", "unit-test-token")
    async def fake_fetch(start, end, token):
        assert token == "unit-test-token"
        return [{**_provider_fixture(), "odds": _market_odds()}], "ok"
    monkeypatch.setattr(odds, "_fetch_schedule", fake_fetch)

    result = await odds.enrich_primary_fixtures_with_sportmonks_odds([fixture])

    assert result == {"status": "ok", "matched": 1, "priced": 1}
    assert fixture.odds_source == "sportmonks_verified"
    assert fixture.home_odds == 1.9
    quote = fixture.endpoint_quotes["1x2"]["home"]
    assert quote["fixture_id"] == "lfa-123"
    assert quote["sportmonks_fixture_id"] == "sm-987"


@pytest.mark.asyncio
async def test_provider_denial_is_transparent_and_does_not_claim_credit_exhaustion(monkeypatch):
    fixture = _fixture()
    monkeypatch.setenv("SPORTMONKS_API_TOKEN", "unit-test-token")
    async def denied(start, end, token):
        return [], "access_denied"
    monkeypatch.setattr(odds, "_fetch_schedule", denied)

    result = await odds.enrich_primary_fixtures_with_sportmonks_odds([fixture])
    assert result["status"] == "access_denied"
    assert fixture.home_odds is None
    assert not hasattr(fixture, "endpoint_quotes")
