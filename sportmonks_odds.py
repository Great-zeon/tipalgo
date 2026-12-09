"""SportMonks pre-match 1X2 odds adapter for verified calendar fixtures.

Fixture identity remains owned by the primary fixture provider. This adapter
only enriches an already verified fixture after an unambiguous identity match.
It deliberately fails closed when a team, league, kickoff, bookmaker or price is
missing or ambiguous.
"""
from __future__ import annotations

import asyncio
import os
import re
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

import aiohttp

API_BASE = "https://api.sportmonks.com/v3/football"
REQUEST_TIMEOUT_SECONDS = 12
MAX_PAGES = 10
ODDS_CACHE_TTL_SECONDS = 90
MAX_QUOTE_AGE_SECONDS = int(os.getenv("SPORTMONKS_MAX_ODDS_AGE_SECONDS", "21600"))
_schedule_cache: Dict[str, Tuple[float, List[Dict[str, Any]], str]] = {}
_cache_lock = asyncio.Lock()


def _norm(value: Any) -> str:
    raw = unicodedata.normalize("NFKD", str(value or "").casefold())
    raw = "".join(ch for ch in raw if not unicodedata.combining(ch))
    raw = re.sub(r"[^a-z0-9]+", " ", raw)
    tokens = [t for t in raw.split() if t not in {"fc", "cf", "sc", "afc", "club"}]
    return " ".join(tokens)


def _parse_utc(value: Any) -> Optional[datetime]:
    if not value:
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        text = str(value).strip().replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(text)
        except ValueError:
            try:
                dt = datetime.strptime(text[:19], "%Y-%m-%d %H:%M:%S")
            except ValueError:
                return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _sportmonks_fixture_identity(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    participants = item.get("participants") or []
    home = away = None
    for participant in participants:
        meta = participant.get("meta") if isinstance(participant.get("meta"), dict) else {}
        location = str(meta.get("location") or "").casefold()
        if location == "home":
            home = participant.get("name")
        elif location == "away":
            away = participant.get("name")
    # Some API responses expose participants in positional order only.
    if (not home or not away) and len(participants) == 2:
        home = home or participants[0].get("name")
        away = away or participants[1].get("name")
    league = item.get("league") if isinstance(item.get("league"), dict) else {}
    country = league.get("country") if isinstance(league.get("country"), dict) else {}
    return {
        "fixture_id": str(item.get("id") or ""),
        "home": str(home or ""),
        "away": str(away or ""),
        "league": str(league.get("name") or ""),
        "country": str(country.get("name") or league.get("country_name") or ""),
        "kickoff": _parse_utc(item.get("starting_at")),
        "odds": item.get("odds") or [],
    }


def _match_fixture(primary: Any, candidates: Iterable[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    p_home = _norm(getattr(primary, "home_team", ""))
    p_away = _norm(getattr(primary, "away_team", ""))
    p_league = ""
    raw_payload = getattr(primary, "raw_payload", None)
    try:
        if isinstance(raw_payload, str):
            import json
            raw_payload = json.loads(raw_payload)
        if isinstance(raw_payload, dict):
            league = raw_payload.get("league") or {}
            p_league = _norm(league.get("name") if isinstance(league, dict) else league)
    except (TypeError, ValueError):
        pass
    p_league = p_league or _norm(getattr(primary, "league_name", ""))
    p_kickoff = _parse_utc(getattr(primary, "match_date", None))
    if not p_home or not p_away or not p_league or not p_kickoff:
        return None

    matches = []
    for candidate in candidates:
        if not candidate.get("fixture_id") or not candidate.get("kickoff"):
            continue
        if _norm(candidate.get("home")) != p_home or _norm(candidate.get("away")) != p_away:
            continue
        if _norm(candidate.get("league")) != p_league:
            continue
        if abs((candidate["kickoff"] - p_kickoff).total_seconds()) > 600:
            continue
        matches.append(candidate)
    return matches[0] if len(matches) == 1 else None


def _market_kind(odd: Dict[str, Any]) -> Optional[str]:
    market_obj = odd.get("market") if isinstance(odd.get("market"), dict) else {}
    desc = _norm(odd.get("market_description") or market_obj.get("name"))
    if any(s in desc for s in ("match winner", "full time result", "fulltime result", "1x2", "match result")):
        return "1x2"
    # Standard market IDs are intentionally not used as a fallback; names are
    # required so ID changes cannot silently misprice.
    return None


def _selection_key(value: Any) -> Optional[str]:
    norm = _norm(value)
    if norm in {"1", "home", "home win", "1 home"}:
        return "home"
    if norm in {"x", "draw", "tie", "draw x"}:
        return "draw"
    if norm in {"2", "away", "away win", "2 away"}:
        return "away"
    return None


def _quote_timestamp(odd: Dict[str, Any]) -> Optional[datetime]:
    return _parse_utc(
        odd.get("latest_bookmaker_update")
        or odd.get("updated_at")
        or odd.get("created_at")
    )


def _extract_fresh_1x2(odds: Any, fixture_id: str, now: Optional[datetime] = None) -> Dict[str, Dict[str, Any]]:
    now = now or datetime.now(timezone.utc)
    by_bookmaker: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for odd in odds if isinstance(odds, list) else []:
        if not isinstance(odd, dict) or odd.get("stopped") is True:
            continue
        if _market_kind(odd) != "1x2":
            continue
        selection = _selection_key(odd.get("name")) or _selection_key(odd.get("label"))
        try:
            price = float(odd.get("value") or odd.get("dp3"))
        except (TypeError, ValueError):
            continue
        observed = _quote_timestamp(odd)
        if not selection or not (1.0 < price < 1000.0) or not observed:
            continue
        age = (now - observed).total_seconds()
        if age < -300 or age > MAX_QUOTE_AGE_SECONDS:
            continue
        bookmaker_obj = odd.get("bookmaker") if isinstance(odd.get("bookmaker"), dict) else {}
        bookmaker_id = str(odd.get("bookmaker_id") or bookmaker_obj.get("id") or "")
        if not bookmaker_id:
            continue
        bookmaker_name = str(bookmaker_obj.get("name") or odd.get("bookmaker_name") or f"SportMonks bookmaker {bookmaker_id}")
        odd_fixture_id = str(odd.get("fixture_id") or fixture_id)
        if odd_fixture_id != fixture_id:
            continue
        market_obj = odd.get("market") if isinstance(odd.get("market"), dict) else {}
        market_id = str(odd.get("market_id") or market_obj.get("id") or "")
        if not market_id:
            continue
        market_key = f"{bookmaker_id}:{market_id}"
        quote = {
            "price": price,
            "provider": "sportmonks",
            "provider_fixture_id": fixture_id,
            "bookmaker_id": bookmaker_id,
            "bookmaker": bookmaker_name,
            "market_id": market_id,
            "market": "Match Winner (1X2)",
            "selection": selection,
            "line": None,
            "observed_at": observed.isoformat(),
            "stopped": False,
        }
        current = by_bookmaker.setdefault(market_key, {}).get(selection)
        if current is None or quote["observed_at"] > current["observed_at"]:
            by_bookmaker[market_key][selection] = quote

    configured_bookmaker = _norm(os.getenv("SPORTMONKS_BOOKMAKER_NAME", ""))
    complete = [
        quotes for quotes in by_bookmaker.values()
        if all(k in quotes for k in ("home", "draw", "away"))
    ]
    if configured_bookmaker:
        complete = [q for q in complete if _norm(q["home"]["bookmaker"]) == configured_bookmaker]
    if not complete:
        return {}
    # One bookmaker and one market must supply the full 1X2 set.
    complete.sort(key=lambda q: min(q[k]["observed_at"] for k in ("home", "draw", "away")), reverse=True)
    chosen = complete[0]
    return chosen


async def _fetch_schedule(start_date: str, end_date: str, token: str) -> Tuple[List[Dict[str, Any]], str]:
    cache_key = f"{start_date}:{end_date}"
    now_mono = time.monotonic()
    async with _cache_lock:
        cached = _schedule_cache.get(cache_key)
        if cached and now_mono - cached[0] < ODDS_CACHE_TTL_SECONDS:
            return cached[1], cached[2]

    fixtures: List[Dict[str, Any]] = []
    try:
        timeout = aiohttp.ClientTimeout(total=REQUEST_TIMEOUT_SECONDS)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            for page in range(1, MAX_PAGES + 1):
                url = f"{API_BASE}/fixtures/between/date/{start_date}/{end_date}"
                params = {
                    "include": "participants;league;odds;odds.market;odds.bookmaker",
                    "per_page": "50",
                    "page": str(page),
                }
                async with session.get(url, params=params, headers={"Authorization": token}) as response:
                    if response.status in (401, 403):
                        status = "access_denied" if response.status == 403 else "invalid_credentials"
                        return [], status
                    if response.status == 429:
                        return [], "rate_limited"
                    if response.status >= 500:
                        return [], "provider_unavailable"
                    if response.status != 200:
                        return [], "provider_error"
                    payload = await response.json()
                data = payload.get("data") if isinstance(payload, dict) else None
                if not isinstance(data, list):
                    return [], "malformed_response"
                fixtures.extend(x for x in data if isinstance(x, dict))
                pagination = payload.get("pagination") or {}
                if not pagination.get("has_more"):
                    break
            else:
                return [], "pagination_limit"
    except asyncio.TimeoutError:
        return [], "timeout"
    except (aiohttp.ClientError, ValueError):
        return [], "provider_unavailable"

    async with _cache_lock:
        _schedule_cache[cache_key] = (time.monotonic(), fixtures, "ok")
        expired = [key for key, value in _schedule_cache.items() if time.monotonic() - value[0] >= ODDS_CACHE_TTL_SECONDS]
        for key in expired:
            _schedule_cache.pop(key, None)
    return fixtures, "ok"


async def enrich_primary_fixtures_with_sportmonks_odds(fixtures: List[Any]) -> Dict[str, Any]:
    """Attach full, fresh SportMonks 1X2 quotes to unambiguously matched fixtures."""
    token = os.getenv("SPORTMONKS_API_TOKEN", "").strip()
    if not token:
        return {"status": "not_configured", "matched": 0, "priced": 0}
    now = datetime.now(timezone.utc)
    valid = [
        f for f in fixtures
        if _parse_utc(getattr(f, "match_date", None))
        and _parse_utc(getattr(f, "match_date", None)) > now
        and str(getattr(f, "status", "")).casefold() in {"scheduled", "not_started", "ns", "timed"}
    ]
    if not valid:
        return {"status": "ok", "matched": 0, "priced": 0}
    kickoffs = [_parse_utc(f.match_date) for f in valid]
    start = (min(kickoffs).date() - timedelta(days=1)).isoformat()
    end = (max(kickoffs).date() + timedelta(days=1)).isoformat()
    schedule, status = await _fetch_schedule(start, end, token)
    if status != "ok":
        return {"status": status, "matched": 0, "priced": 0}
    identities = [
        identity for raw in schedule
        if (identity := _sportmonks_fixture_identity(raw)) is not None
    ]
    matched = priced = 0
    for primary in valid:
        fixture = _match_fixture(primary, identities)
        if not fixture:
            continue
        matched += 1
        quotes = _extract_fresh_1x2(fixture.get("odds"), fixture["fixture_id"])
        if not quotes:
            continue
        primary_fixture_id = str(getattr(primary, "external_id", "") or "")
        if not primary_fixture_id:
            continue
        for quote in quotes.values():
            quote["sportmonks_fixture_id"] = quote["provider_fixture_id"]
            quote["fixture_id"] = primary_fixture_id
            quote["provider_fixture_id"] = primary_fixture_id
        primary.home_odds = quotes["home"]["price"]
        primary.draw_odds = quotes["draw"]["price"]
        primary.away_odds = quotes["away"]["price"]
        primary.odds_source = "sportmonks_verified"
        primary.odds_provider = "sportmonks"
        primary.odds_bookmaker = quotes["home"]["bookmaker"]
        primary.odds_market_id = quotes["home"]["market_id"]
        primary.odds_provider_fixture_id = fixture["fixture_id"]
        primary.endpoint_quotes = {"1x2": quotes}
        priced += 1
    return {"status": "ok", "matched": matched, "priced": priced}

