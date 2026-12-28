"""
SportyMill Team Form Integrity Engine

Authoritative, provenance-verified football form and H2H calculation engine
backed strictly by Live Football API (live-football-api.com).

Guarantees:
1. Strict Live Football API provenance (rejects seeds, ESPN, manual/unverified rows, PredictionLog).
2. Strict match validation (completed statuses only, valid integer scores, valid kickoff timestamp).
3. Strict historical kickoff boundary (match_kickoff_utc < target_kickoff_utc) & target exclusion.
4. Independent calculation of Overall (Last 5), Home-only (Last 5 Home), Away-only (Last 5 Away), and H2H.
5. Team-perspective W/D/L calculation (never swapped or duplicated).
6. Transparent partial (<5), unavailable (0), and provider error states (no silent padding/fabrication).
7. Full per-match provenance (fixture_id, opponent, score, competition, venue, kickoff UTC/WAT).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import re
import time
import unicodedata
from datetime import datetime, timezone, timedelta
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple
from zoneinfo import ZoneInfo

import aiohttp
from provider_errors import classify_live_football_error
from provider_credentials import (
    redact_provider_secrets,
    resolve_provider_key,
    staging_live_requests_enabled,
    staging_preflight_enabled,
    validate_staging_provider_credential,
)
from staging_preflight import get_staging_request_budget
from sqlalchemy import and_, desc, func, or_, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger("tipalgo.team_form_integrity")

LAGOS_TZ = ZoneInfo("Africa/Lagos")

AUTHORITATIVE_PROVIDER = "live-football-api"
ALLOWED_SOURCE_CLASSIFICATIONS = frozenset({"provider_verified"})
REJECTED_PROVIDERS = frozenset({
    "standings_seed", "seed", "manual", "unverified", "espn-public", "prediction_log"
})
REJECTED_EXTERNAL_PREFIXES = ("syn-", "auto_", "hm-gen", "ext_", "seed-", "mock-")

COMPLETED_STATUSES = frozenset({
    "ft", "finished", "aet", "pen", "after penalties", "after extra time",
    "ended", "postgame", "completed", "full time", "full-time",
})
NON_COMPLETED_STATUSES = frozenset({
    "ns", "scheduled", "not started", "pregame", "live", "1h", "2h", "ht",
    "halftime", "in_play", "in-play", "pst", "postponed", "canc", "cancelled",
    "canceled", "abd", "abandoned", "susp", "suspended", "int", "interrupted",
    "awarded", "wo", "walkover", "stale", "unknown", "delayed", "tbd", "",
})

GENERIC_PLACEHOLDER_TEAMS = frozenset({
    "", "home", "away", "home team", "away team", "tbd", "tba", "unknown", "team a", "team b"
})

_NON_SENIOR_RE = re.compile(
    r"\b(u14|u15|u16|u17|u18|u19|u20|u21|u22|u23|under[\s-]?(17|18|19|20|21|23)|youth|academy|reserves?)\b",
    re.IGNORECASE,
)

DEFAULT_LFA_BASE = "https://live-football-api.com/api/v1"

# Canonical club alias equivalences shared cleanly with tipalgo normalization
_FORM_TEAM_ALIAS_MAP: Dict[str, str] = {
    "ath bilbao": "athletic club",
    "ath. bilbao": "athletic club",
    "athletic bilbao": "athletic club",
    "athletic club de bilbao": "athletic club",
    "atletico": "atletico madrid",
    "atl madrid": "atletico madrid",
    "atletico de madrid": "atletico madrid",
    "atl mineiro": "atletico mineiro",
    "atletico mg": "atletico mineiro",
    "atl. mineiro": "atletico mineiro",
    "atl nacional": "atletico nacional",
    "atl. nacional": "atletico nacional",
    "man city": "manchester city",
    "man united": "manchester united",
    "man utd": "manchester united",
    "spurs": "tottenham",
    "tottenham hotspur": "tottenham",
    "wolves": "wolverhampton wanderers",
    "wolverhampton": "wolverhampton wanderers",
    "nottm forest": "nottingham forest",
    "not forest": "nottingham forest",
    "brighton and hove albion": "brighton",
    "west ham united": "west ham",
    "newcastle united": "newcastle",
    "ind. medellin": "independiente medellin",
    "medellin": "independiente medellin",
    "ind. del valle": "independiente del valle",
    "ca osasuna": "osasuna",
    "def y justicia": "defensa y justicia",
    "newells ob": "newells old boys",
    "newell s old boys": "newells old boys",
    "newells": "newells old boys",
    "barca": "barcelona",
}

_CLUB_STOP_PREFIXES = (
    "fc ", "cf ", "sc ", "ec ", "ac ", "ca ", "cd ", "ud ", "sd ", "rc ",
    "ss ", "as ", "us ", "afc ", "fk ", "sk ", "nk ", "if ", "bk ", "ik ",
    "deportivo ", "atletico ", "club ", "real ", "sporting ", "racing ",
    "olympique ", "olympiacos ",
)
_CLUB_STOP_TOKENS = frozenset({
    "fc", "cf", "sc", "ec", "ac", "ca", "cd", "ud", "sd", "rc", "ss", "as",
    "afc", "fk", "sk", "nk", "if", "bk", "ik", "club", "de", "la", "del",
    "do", "da", "dos", "das",
})


def resolve_lfa_api_key(explicit_key: Optional[str] = None) -> str:
    """Resolve the Live Football key from dedicated or active app configuration.

    History uses the same explicitly configured LFA credential as the fixture service,
    but must not send an API-Sports key to the LFA host. LFA uses the verified
    historical credential until an environment key is explicitly selected later.
    """
    raw_base = str(os.getenv("FOOTBALL_API_BASE") or DEFAULT_LFA_BASE).lower()
    resolved = resolve_provider_key(raw_base)
    if resolved and len(resolved) >= 16:
        return resolved

    try:
        # Imported lazily to avoid coupling module initialization to main.py's config.
        from main import config
        from football_ingestion import FootballDataService

        active = FootballDataService(
            api_key=config.FOOTBALL_API_KEY,
            base_url=config.FOOTBALL_API_BASE,
        )
        if active.provider == AUTHORITATIVE_PROVIDER:
            val = str(active.api_key or "").strip()
            if val and len(val) >= 16:
                return val
    except Exception as exc:
        logger.debug("Could not resolve shared football provider credentials: %s", exc)

    # Standalone client use (for example an offline maintenance command).
    return ""


def canon_team_keys(name: Optional[str]) -> Tuple[str, str]:
    """
    Return `(full_canon, short_canon)` for safe cross-source club identity matching.
    Accents and punctuation are normalized without dangerous substring matching.
    """
    raw = str(name or "").strip().lower()
    if not raw:
        return ("", "")
    raw = unicodedata.normalize("NFKD", raw)
    raw = "".join(ch for ch in raw if not unicodedata.combining(ch))
    raw = re.sub(r"[^a-z0-9\s]", " ", raw)
    raw = re.sub(r"\s+", " ", raw).strip()
    if not raw:
        return ("", "")
    mapped = _FORM_TEAM_ALIAS_MAP.get(raw, raw)
    tokens = [t for t in mapped.split() if t and t not in _CLUB_STOP_TOKENS]
    full_canon = " ".join(tokens) if tokens else mapped
    if full_canon in _FORM_TEAM_ALIAS_MAP:
        full_canon = _FORM_TEAM_ALIAS_MAP[full_canon]
    # Short key for minor abbreviation matching only alongside league/team_id safeguards
    short_tokens = list(tokens)
    for pref in _CLUB_STOP_PREFIXES:
        p = pref.strip()
        if short_tokens and short_tokens[0] == p and len(short_tokens) > 1:
            short_tokens = short_tokens[1:]
            break
    short_canon = " ".join(short_tokens[:2]) if short_tokens else full_canon
    return (full_canon, short_canon)


def parse_to_utc_aware(
    value: Any,
    unix_ts: Optional[Any] = None,
) -> Optional[datetime]:
    """Parse datetime / ISO string / UNIX timestamp strictly into timezone-aware UTC."""
    if unix_ts is not None:
        try:
            ts_num = float(unix_ts)
            if ts_num > 1_000_000_000:
                if ts_num > 10_000_000_000:  # milliseconds
                    ts_num /= 1000.0
                return datetime.fromtimestamp(ts_num, tz=timezone.utc)
        except (TypeError, ValueError, OSError):
            pass

    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    raw = str(value).strip()
    if not raw:
        return None
    try:
        iso_str = raw.replace("Z", "+00:00")
        if len(iso_str) == 10 and iso_str[4] == "-" and iso_str[7] == "-":
            iso_str = f"{iso_str}T00:00:00+00:00"
        elif " " in iso_str and "T" not in iso_str:
            iso_str = iso_str.replace(" ", "T", 1)
        dt = datetime.fromisoformat(iso_str)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
            try:
                return datetime.strptime(raw[:len(fmt)], fmt).replace(tzinfo=timezone.utc)
            except Exception:
                continue
    return None


def compute_team_result(team_goals: int, opp_goals: int) -> str:
    """Compute W/D/L strictly from the target team's goal perspective."""
    if team_goals > opp_goals:
        return "W"
    if team_goals < opp_goals:
        return "L"
    return "D"


def extract_status_strings(raw_status: Any, display_hint: Optional[str] = None) -> Tuple[str, str, bool]:
    """Return `(lower_status, display_label, is_live_flag)` from string or Live Football API status dict."""
    is_live = False
    disp = str(display_hint or "").strip()
    if isinstance(raw_status, dict):
        is_live = bool(raw_status.get("is_live", False))
        st_val = str(raw_status.get("status") or "").strip()
        disp_val = str(raw_status.get("display") or disp or st_val).strip()
        state_val = str(raw_status.get("state") or "").strip().lower()
        combined = (disp_val or st_val or state_val).strip().lower()
        if combined in COMPLETED_STATUSES:
            return (combined, disp_val or "FT", is_live)
        if st_val.lower() in COMPLETED_STATUSES:
            return (st_val.lower(), disp_val or "FT", is_live)
        if state_val == "postgame" and st_val.lower() not in NON_COMPLETED_STATUSES:
            return ("finished", disp_val or "FT", is_live)
        return ((st_val or disp_val or state_val).lower(), disp_val or st_val or "UNKNOWN", is_live)

    st_str = str(raw_status or "").strip()
    disp_str = disp or st_str or "FT"
    return (st_str.lower(), disp_str, is_live)


def parse_score_pair(home_score_raw: Any, away_score_raw: Any = None, score_str: Optional[str] = None) -> Optional[Tuple[int, int]]:
    """
    Extract verified non-negative integer scores `(home_goals, away_goals)`.
    Returns None if scores are missing, None, booleans, negative, or unparseable.
    """
    if (home_score_raw is None or away_score_raw is None) and score_str:
        s_clean = str(score_str).strip()
        m = re.match(r"^\s*(\d+)\s*[-:]\s*(\d+)\s*(?:\(.*\))?\s*$", s_clean)
        if m:
            home_score_raw = int(m.group(1))
            away_score_raw = int(m.group(2))

    if isinstance(home_score_raw, bool) or isinstance(away_score_raw, bool):
        return None
    if home_score_raw is None or away_score_raw is None:
        return None
    try:
        hs = int(str(home_score_raw).strip())
        as_ = int(str(away_score_raw).strip())
    except (TypeError, ValueError):
        return None
    if hs < 0 or as_ < 0 or hs > 50 or as_ > 50:
        return None
    return (hs, as_)


def validate_provider_historical_fixture(
    raw: Dict[str, Any],
    *,
    allow_youth: bool = True,
) -> Optional[Dict[str, Any]]:
    """
    Validate and normalize a historical fixture into canonical Live Football API schema.
    Returns None if any provenance, status, score, team, or timestamp check fails.
    """
    if not isinstance(raw, dict):
        return None

    provider = str(raw.get("provider") or "").strip().lower()
    if provider != AUTHORITATIVE_PROVIDER or provider in REJECTED_PROVIDERS:
        return None

    src_cls = str(raw.get("source_classification") or "").strip().lower()
    if src_cls not in ALLOWED_SOURCE_CLASSIFICATIONS:
        return None

    ext_id = str(
        raw.get("external_id")
        or raw.get("provider_fixture_id")
        or raw.get("fixture_id")
        or raw.get("id")
        or ""
    ).strip()
    if not ext_id or ext_id.lower().startswith(REJECTED_EXTERNAL_PREFIXES):
        return None

    home_obj = raw.get("home") if isinstance(raw.get("home"), dict) else {}
    away_obj = raw.get("away") if isinstance(raw.get("away"), dict) else {}

    home_team = str(raw.get("home_team") or home_obj.get("name") or "").strip()
    away_team = str(raw.get("away_team") or away_obj.get("name") or "").strip()
    if (
        not home_team
        or not away_team
        or home_team.lower() in GENERIC_PLACEHOLDER_TEAMS
        or away_team.lower() in GENERIC_PLACEHOLDER_TEAMS
        or home_team.lower() == away_team.lower()
    ):
        return None

    home_team_id = str(raw.get("home_team_id") or home_obj.get("id") or "").strip() or None
    away_team_id = str(raw.get("away_team_id") or away_obj.get("id") or "").strip() or None
    if not home_team_id or not away_team_id or home_team_id == away_team_id:
        return None

    # Validate completion status strictly
    raw_provider_status = raw.get("provider_status")
    if raw_provider_status is not None and str(raw_provider_status).strip():
        provider_st, _, provider_is_live = extract_status_strings(raw_provider_status)
        if (
            provider_is_live
            or provider_st in NON_COMPLETED_STATUSES
            or provider_st not in COMPLETED_STATUSES
        ):
            return None
    st_low, st_disp, is_live = extract_status_strings(
        raw.get("status") if raw.get("status") is not None else raw.get("provider_status"),
        display_hint=raw.get("provider_status"),
    )
    if is_live or st_low in NON_COMPLETED_STATUSES or st_low not in COMPLETED_STATUSES:
        return None

    # Validate exact scores
    scores = parse_score_pair(
        raw.get("home_score") if raw.get("home_score") is not None else home_obj.get("score"),
        raw.get("away_score") if raw.get("away_score") is not None else away_obj.get("score"),
        score_str=raw.get("score") if isinstance(raw.get("score"), str) else None,
    )
    if scores is None:
        return None
    hs, as_ = scores

    # Validate timestamp -> timezone-aware UTC
    kickoff_utc = parse_to_utc_aware(
        raw.get("kickoff_utc") or raw.get("match_date") or raw.get("date"),
        unix_ts=raw.get("timestamp"),
    )
    if kickoff_utc is None:
        return None

    league_obj = raw.get("league") if isinstance(raw.get("league"), dict) else {}
    season = raw.get("season") or league_obj.get("season")
    comp_name = str(
        raw.get("competition")
        or raw.get("league_name")
        or league_obj.get("name")
        or raw.get("league_id")
        or ""
    ).strip()
    country_name = str(raw.get("country") or league_obj.get("country") or "").strip()
    league_id = str(raw.get("league_id") or league_obj.get("id") or "").strip()
    # Some feeds expose a neutral-ground flag; preserve it rather than treating the
    # nominal home/away ordering as evidence of venue. Missing flags remain unknown.
    neutral_value = raw.get("is_neutral")
    if neutral_value is None:
        neutral_value = raw.get("neutral")
    if neutral_value is None:
        neutral_value = raw.get("venue_neutral")
    if isinstance(neutral_value, bool):
        is_neutral: Optional[bool] = neutral_value
    elif neutral_value is None or str(neutral_value).strip() == "":
        is_neutral = None
    else:
        is_neutral = str(neutral_value).strip().lower() in {"1", "true", "yes", "y"}

    if not allow_youth:
        if _NON_SENIOR_RE.search(home_team) or _NON_SENIOR_RE.search(away_team) or _NON_SENIOR_RE.search(comp_name):
            return None

    kickoff_wat = kickoff_utc.astimezone(LAGOS_TZ)
    h_full, h_short = canon_team_keys(home_team)
    a_full, a_short = canon_team_keys(away_team)

    return {
        "fixture_id": ext_id,
        "provider": AUTHORITATIVE_PROVIDER,
        "source_classification": "provider_verified",
        "home_team": home_team,
        "away_team": away_team,
        "home_team_id": home_team_id,
        "away_team_id": away_team_id,
        "home_full_canon": h_full,
        "home_short_canon": h_short,
        "away_full_canon": a_full,
        "away_short_canon": a_short,
        "home_logo": raw.get("home_logo") or home_obj.get("logo"),
        "away_logo": raw.get("away_logo") or away_obj.get("logo"),
        "home_score": hs,
        "away_score": as_,
        "status": "finished",
        "status_display": st_disp or "FT",
        "kickoff_utc": kickoff_utc,
        "kickoff_utc_iso": kickoff_utc.isoformat(),
        "kickoff_wat_iso": kickoff_wat.isoformat(),
        "date_display": kickoff_wat.strftime("%b %d"),
        "competition": comp_name or league_id or "Official Competition",
        "country": country_name,
        "season": season,
        "is_neutral": is_neutral,
        "league_id": league_id or comp_name or "INTL",
        "provider_competition_id": str(league_obj.get("id") or raw.get("provider_competition_id") or "").strip() or None,
    }


def _match_touches_team(
    rec: Dict[str, Any],
    *,
    team_id: Optional[str],
) -> Optional[bool]:
    """Match only by exact provider team ID and return True (home), False (away), or None."""
    tid = str(team_id or "").strip()
    h_id = str(rec.get("home_team_id") or "").strip()
    a_id = str(rec.get("away_team_id") or "").strip()
    if not tid:
        return None
    if h_id == tid:
        return True
    if a_id == tid:
        return False
    return None


def compute_independent_team_form(
    verified_matches: Iterable[Dict[str, Any]],
    *,
    team_name: str,
    team_id: Optional[str] = None,
    league_id: Optional[str] = None,
    venue: Optional[str] = None,  # None ("overall") | "home" | "away"
    target_kickoff_utc: Optional[datetime] = None,
    exclude_fixture_id: Optional[str] = None,
    limit: int = 5,
    provider_error: Optional[Dict[str, Optional[str]]] = None,
    freshness_unconfirmed: bool = False,
    include_unverified_venue: bool = False,
) -> Dict[str, Any]:
    """
    Pure, deterministic calculator computing a team's form from validated Live
    Football API records. Strict home/away venue form requires an explicit
    non-neutral flag; team membership requires an exact provider team-ID match.
    include_unverified_venue is display-only and accepts the provider's nominal
    home/away ordering when the venue flag is absent.

    Sorted strictly newest-to-oldest (`kickoff_utc DESC`) using only matches strictly
    before `target_kickoff_utc` and excluding `exclude_fixture_id`.
    """
    cutoff_utc = parse_to_utc_aware(target_kickoff_utc) or datetime.now(timezone.utc)
    excl_id = str(exclude_fixture_id or "").strip()
    req_venue = str(venue or "").strip().lower() or None

    candidates: List[Dict[str, Any]] = []
    seen_fixture_ids: Set[str] = set()
    # Map sorted team-pair -> list of accepted kickoff datetimes (handles ±36h legacy hex vs fresh numeric duplicates)
    seen_pair_times: Dict[Tuple[str, str], List[datetime]] = {}

    # Sort source records so authentic numeric Live Football API IDs and newest timestamps win deduplication
    sorted_pool: List[Dict[str, Any]] = []
    for raw_rec in verified_matches:
        rec = raw_rec if "home_full_canon" in raw_rec else validate_provider_historical_fixture(raw_rec)
        if rec:
            sorted_pool.append(rec)
    sorted_pool.sort(
        key=lambda r: (1 if str(r["fixture_id"]).strip().isdigit() else 0, r["kickoff_utc"], str(r["fixture_id"])),
        reverse=True,
    )

    for rec in sorted_pool:
        fid = str(rec["fixture_id"]).strip()
        if excl_id and fid == excl_id:
            continue
        if fid in seen_fixture_ids:
            continue

        ko_utc = rec["kickoff_utc"]
        if ko_utc >= cutoff_utc:
            continue

        side = _match_touches_team(
            rec,
            team_id=team_id,
        )
        if side is None:
            continue
        # Provider IDs are authoritative only while their age-grade identity agrees
        # with the requested team. This prevents a stale/mis-mapped senior ID from
        # importing U19/U20 results, while still allowing youth teams to display
        # their own verified historical fixtures.
        matched_team_name = rec.get("home_team") if side else rec.get("away_team")
        if bool(_NON_SENIOR_RE.search(str(team_name or ""))) != bool(_NON_SENIOR_RE.search(str(matched_team_name or ""))):
            continue
        # Home/away side ordering is not proof of the actual venue (neutral-ground
        # finals exist). Only explicitly non-neutral records support venue form.
        if req_venue in {"home", "away"}:
            if rec.get("is_neutral") is True:
                continue
            if rec.get("is_neutral") is None and not include_unverified_venue:
                continue
        if req_venue == "home" and not side:
            continue
        if req_venue == "away" and side:
            continue

        # Dedup identical real-world game across legacy hex IDs vs live numeric IDs (±48h window)
        pair = tuple(sorted([rec["home_full_canon"], rec["away_full_canon"]]))
        prev_times = seen_pair_times.get(pair, [])
        if any(abs((ko_utc - prev_dt).total_seconds()) <= 48 * 3600 for prev_dt in prev_times):
            continue

        seen_fixture_ids.add(fid)
        seen_pair_times.setdefault(pair, []).append(ko_utc)

        hs = int(rec["home_score"])
        as_ = int(rec["away_score"])
        team_goals = hs if side else as_
        opp_goals = as_ if side else hs
        opp_name = rec["away_team"] if side else rec["home_team"]
        opp_id = rec["away_team_id"] if side else rec["home_team_id"]
        result_char = compute_team_result(team_goals, opp_goals)

        candidates.append({
            "fixture_id": fid,
            "opponent": opp_name,
            "opponent_id": opp_id,
            "venue": (
                "neutral" if rec.get("is_neutral") is True
                else (("home" if side else "away") if rec.get("is_neutral") is False else "unknown")
            ),
            "team_goals": team_goals,
            "opp_goals": opp_goals,
            "home_team": rec["home_team"],
            "away_team": rec["away_team"],
            "home_team_id": rec.get("home_team_id"),
            "away_team_id": rec.get("away_team_id"),
            "home_score": hs,
            "away_score": as_,
            "score": f"{hs} - {as_}",
            "team_score_display": f"{team_goals} - {opp_goals}",
            "result": result_char,
            "res": result_char,
            "opp": opp_name,
            "kickoff_utc": rec["kickoff_utc_iso"],
            "kickoff_wat": rec["kickoff_wat_iso"],
            "date": rec["kickoff_utc_iso"],
            "date_display": rec["date_display"],
            "competition": rec["competition"],
            "country": rec.get("country", ""),
            "season": rec.get("season"),
            "league_id": rec.get("league_id", ""),
            "provider_competition_id": rec.get("provider_competition_id"),
            "is_neutral": rec.get("is_neutral"),
            "venue_verified": rec.get("is_neutral") is False,
            "venue_scope_source": (
                "verified_venue" if rec.get("is_neutral") is False
                else ("provider_home_away_order_unverified" if req_venue in {"home", "away"} else "not_applicable")
            ),
            "status": rec["status_display"],
            "provider": AUTHORITATIVE_PROVIDER,
            "_local_synced_at_ts": rec.get("_local_synced_at_ts"),
            "_sort_dt": ko_utc,
        })

    # Newest first strictly by actual UTC kickoff timestamp, tie-broken deterministically by fixture_id
    candidates.sort(key=lambda item: (item["_sort_dt"], item["fixture_id"]), reverse=True)
    selected = candidates[: max(0, int(limit))]
    for item in selected:
        item.pop("_sort_dt", None)
        local_sync_ts = item.pop("_local_synced_at_ts", None)
        if local_sync_ts is not None:
            item["history_synced_at"] = local_sync_ts

    symbols = [item["result"] for item in selected]
    verified_count = len(symbols)
    has_err = bool(provider_error and provider_error.get("error_code"))
    err_code = provider_error.get("error_code") if has_err else None
    err_msg = provider_error.get("error_message") if has_err else None

    if verified_count >= limit:
        if freshness_unconfirmed and has_err:
            status = "stale"
            audit_state = "STALE"
            retrieval_status = "stale_provider_error"
            label = f"{verified_count}/{limit} verified (stale: {err_code})"
            out_err_code = err_code
            out_err_msg = err_msg
        else:
            status = "complete"
            audit_state = "READY"
            retrieval_status = "complete"
            label = f"{verified_count}/{limit} verified"
            # Dataset achieved full requested sample; do not mark complete result as errored
            out_err_code = None
            out_err_msg = None
    elif verified_count > 0:
        status = "partial"
        audit_state = "PARTIAL"
        if has_err:
            retrieval_status = "partial_provider_error"
            label = f"{verified_count}/{limit} verified (incomplete: {err_code})"
            out_err_code = err_code
            out_err_msg = err_msg
        else:
            retrieval_status = "partial_genuine"
            label = f"{verified_count}/{limit} verified matches"
            out_err_code = None
            out_err_msg = None
    elif has_err:
        status = "provider_error"
        audit_state = "PROVIDER_ERROR"
        retrieval_status = "provider_error"
        label = err_msg or "Form provider unavailable"
        out_err_code = err_code
        out_err_msg = err_msg
    else:
        status = "unavailable"
        audit_state = "EMPTY"
        retrieval_status = "genuinely_unavailable"
        label = "Recent form unavailable"
        out_err_code = None
        out_err_msg = None

    return {
        "team": team_name,
        "team_id": str(team_id or "").strip() or None,
        "scope": req_venue or "overall",
        "symbols": symbols,
        "string": "".join(symbols),
        "verified_count": verified_count,
        "requested_count": limit,
        "status": status,
        "audit_state": audit_state,
        "retrieval_status": retrieval_status,
        "label": label,
        "error_code": out_err_code,
        "error_message": out_err_msg,
        "provider": AUTHORITATIVE_PROVIDER,
        "matches": selected,
        "venue_scope_verified": bool(
            req_venue in {"home", "away"}
            and selected
            and all(item.get("venue_verified") for item in selected)
        ),
    }


def compute_independent_h2h(
    verified_matches: Iterable[Dict[str, Any]],
    *,
    home_team: str,
    away_team: str,
    home_team_id: Optional[str] = None,
    away_team_id: Optional[str] = None,
    target_kickoff_utc: Optional[datetime] = None,
    exclude_fixture_id: Optional[str] = None,
    limit: int = 5,
    extra_h2h_rows: Optional[Sequence[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Compute verified head-to-head clashes strictly prior to `target_kickoff_utc`
    using only Live Football API completed match records.
    """
    cutoff_utc = parse_to_utc_aware(target_kickoff_utc) or datetime.now(timezone.utc)
    excl_id = str(exclude_fixture_id or "").strip()
    combined: List[Dict[str, Any]] = []
    for rec in verified_matches:
        norm = rec if "home_full_canon" in rec else validate_provider_historical_fixture(rec)
        if norm:
            combined.append(norm)
    if extra_h2h_rows:
        for idx, row in enumerate(extra_h2h_rows):
            if not isinstance(row, dict):
                continue
            synth_input = dict(row)
            if not synth_input.get("id") and not synth_input.get("fixture_id") and not synth_input.get("external_id"):
                # Live Football API `/h2h?match_id=...` omits fixture `id` on H2H array items; construct deterministic key from match_id+date
                dt_raw = str(row.get("date") or "").strip()
                r_home = ((row.get("home") or {}).get("id") or "")
                r_away = ((row.get("away") or {}).get("id") or "")
                if dt_raw and r_home and r_away:
                    synth_input["external_id"] = f"lfa_h2h_{dt_raw}_{r_home}_{r_away}"
            synth_input.setdefault("status", "FT")
            synth_input.setdefault("provider", AUTHORITATIVE_PROVIDER)
            synth_input.setdefault("source_classification", "provider_verified")
            norm = validate_provider_historical_fixture(synth_input)
            if norm:
                combined.append(norm)

    clashes: List[Dict[str, Any]] = []
    seen_ids: Set[str] = set()
    seen_sigs: Set[Tuple[str, str, str]] = set()

    for rec in combined:
        fid = str(rec["fixture_id"]).strip()
        if excl_id and fid == excl_id:
            continue
        if fid in seen_ids:
            continue
        if rec["kickoff_utc"] >= cutoff_utc:
            continue

        side_home = _match_touches_team(rec, team_id=home_team_id)
        side_away = _match_touches_team(rec, team_id=away_team_id)
        if side_home is None or side_away is None or side_home == side_away:
            continue

        pair = tuple(sorted([rec["home_full_canon"], rec["away_full_canon"]]))
        sig = (rec["kickoff_utc"].strftime("%Y-%m-%d"), pair[0], pair[1])
        if sig in seen_sigs:
            continue
        seen_ids.add(fid)
        seen_sigs.add(sig)

        hs = int(rec["home_score"])
        as_ = int(rec["away_score"])
        # Target perspective: home_team vs away_team in the analyzed upcoming fixture
        target_home_goals = hs if side_home else as_
        target_away_goals = as_ if side_home else hs
        outcome = compute_team_result(target_home_goals, target_away_goals)

        clashes.append({
            "fixture_id": fid,
            "home_team": rec["home_team"],
            "away_team": rec["away_team"],
            "home_score": hs,
            "away_score": as_,
            "score": f"{hs} - {as_}",
            "target_home_goals": target_home_goals,
            "target_away_goals": target_away_goals,
            "home_scored": target_home_goals > 0,
            "away_scored": target_away_goals > 0,
            "target_scored": target_home_goals > 0,
            "result_for_home_team": outcome,
            "result": f"{rec['home_team']} {hs}-{as_} {rec['away_team']}",
            "kickoff_utc": rec["kickoff_utc_iso"],
            "kickoff_wat": rec["kickoff_wat_iso"],
            "date": rec["kickoff_utc_iso"],
            "date_display": rec["date_display"],
            "competition": rec["competition"],
            "status": rec["status_display"],
            "provider": AUTHORITATIVE_PROVIDER,
            "_sort_dt": rec["kickoff_utc"],
        })

    clashes.sort(key=lambda c: (c["_sort_dt"], c["fixture_id"]), reverse=True)
    selected = clashes[: max(0, int(limit))]
    total_goals = sum(int(c["home_score"]) + int(c["away_score"]) for c in selected)
    h_wins = sum(1 for c in selected if c["result_for_home_team"] == "W")
    draws = sum(1 for c in selected if c["result_for_home_team"] == "D")
    a_wins = sum(1 for c in selected if c["result_for_home_team"] == "L")
    for c in selected:
        c.pop("_sort_dt", None)

    return {
        "total_matches": len(selected),
        "home_wins": h_wins,
        "draws": draws,
        "away_wins": a_wins,
        "avg_goals": f"{(total_goals / len(selected)):.1f}" if selected else "N/A",
        "avg_goals_num": round(total_goals / len(selected), 2) if selected else None,
        "matches": selected,
        "provider": AUTHORITATIVE_PROVIDER,
    }


class LiveFootballHistoryClient:
    """
    Async client for Live Football API team historical matches (`/api/v1/team_matches`),
    fixture H2H (`/api/v1/h2h`), and team search (`/api/v1/team_search`).
    """
    _global_rate_locks: Dict[int, asyncio.Lock] = {}
    _global_last_request_ts: float = 0.0

    @classmethod
    async def pace_lfa_request(cls, min_interval: float = 0.65, *, staging_budget=None) -> None:
        """Process-wide rate limiter keeping Live Football API traffic <= ~1.5 req/s (Starter tier limit: 2 req/s)."""
        loop = asyncio.get_running_loop()
        lid = id(loop)
        lock = cls._global_rate_locks.get(lid)
        if lock is None:
            lock = asyncio.Lock()
            cls._global_rate_locks[lid] = lock
        async with lock:
            if staging_budget is not None and staging_budget.rate_limited:
                return
            now = time.monotonic()
            wait = min_interval - (now - cls._global_last_request_ts)
            if wait > 0:
                await asyncio.sleep(wait)
            cls._global_last_request_ts = time.monotonic()

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        http_get: Optional[Callable[[str], Any]] = None,
        request_limit: Optional[int] = None,
    ):
        self.base_url = (base_url or DEFAULT_LFA_BASE).rstrip("/")
        if api_key is not None:
            explicit = str(api_key).strip()
            self.api_key = (
                explicit
                if (explicit and len(explicit) >= 16)
                else ""
            )
        else:
            self.api_key = resolve_lfa_api_key(None)
        validate_staging_provider_credential(self.api_key, self.base_url)
        if staging_preflight_enabled():
            self.request_budget = get_staging_request_budget()
            if request_limit is not None and request_limit != self.request_budget.limit:
                raise RuntimeError("Client request limit must match the process-wide staging ceiling.")
            self.max_requests = None
        else:
            self.request_budget = None
            if request_limit is not None and request_limit < 0:
                raise ValueError("request_limit cannot be negative.")
            self.max_requests = request_limit
        self.request_count = 0
        self._http_get = http_get  # Optional test injection hook returning (status_code, json_dict_or_text)
        self.last_credits_remaining: Optional[int] = None
        self._min_request_interval: float = 0.65
        self._session: Optional[aiohttp.ClientSession] = None
        self._session_loop: Optional[asyncio.AbstractEventLoop] = None

    async def _pace_live_request(self) -> None:
        await self.pace_lfa_request(self._min_request_interval)

    def _log_staging_rate_limit_headers(self, headers) -> None:
        names = ("Retry-After", "RateLimit", "RateLimit-Policy", "RateLimit-Limit",
                 "RateLimit-Remaining", "RateLimit-Reset", "X-RateLimit-Limit",
                 "X-RateLimit-Remaining", "X-RateLimit-Reset")
        evidence = {name: redact_provider_secrets(headers[name], self.api_key)
                    for name in names if name in headers}
        logger.warning("Live Football API staging HTTP 429 headers: %r", evidence)

    def is_configured(self) -> bool:
        return bool(self.api_key)

    async def _request_json(self, path_and_query: str, max_retries: int = 2, max_429_retries: int = 5) -> Dict[str, Any]:
        if not self.is_configured():
            return {
                "success": False,
                "status_code": 401,
                "error_code": "AUTH_FAILURE",
                "error_message": "Live Football API key is not configured or invalid.",
                "data": None,
            }

        if (
            self.request_budget is not None
            and self._http_get is None
            and not staging_live_requests_enabled()
        ):
            return {
                "success": False,
                "status_code": 0,
                "error_code": "LIVE_PROVIDER_REQUESTS_DISABLED",
                "error_message": "Live provider requests are disabled during local staging preflight.",
                "data": None,
            }

        if staging_preflight_enabled():
            max_retries = 0
            max_429_retries = 0

        sep = "&" if "?" in path_and_query else "?"
        url = f"{self.base_url}{path_and_query}{sep}api_key={self.api_key}"

        total_loop = max(max_retries, max_429_retries) + 1
        for attempt in range(total_loop):
            if self.request_budget is not None and self._http_get is None:
                await self.pace_lfa_request(self._min_request_interval, staging_budget=self.request_budget)
            if self.request_budget is not None and not self.request_budget.reserve():
                rate_limited = self.request_budget.rate_limited
                return {
                    "success": False,
                    "status_code": 429 if rate_limited else 0,
                    "error_code": "RATE_LIMITED" if rate_limited else "REQUEST_BUDGET_EXCEEDED",
                    "error_message": ("The provider rate-limited this staging run." if rate_limited
                                      else "The configured provider request ceiling was reached."),
                    "data": None,
                }
            if self.request_budget is None and self.max_requests is not None and self.request_count >= self.max_requests:
                return {
                    "success": False,
                    "status_code": 0,
                    "error_code": "REQUEST_BUDGET_EXCEEDED",
                    "error_message": "The configured provider request ceiling was reached.",
                    "data": None,
                }
            self.request_count += 1
            retry_after_hdr: Optional[str] = None
            try:
                if self._http_get is not None:
                    res = self._http_get(url)
                    if asyncio.iscoroutine(res):
                        res = await res
                    status_code, payload = res
                    body_text = json.dumps(payload) if isinstance(payload, dict) else str(payload or "")
                else:
                    if self.request_budget is None:
                        await self._pace_live_request()
                    async with aiohttp.ClientSession(
                        headers={
                            "User-Agent": "SportyMill/21.0 (+https://sporty-cn2q.onrender.com)",
                            "Accept": "application/json",
                        }
                    ) as session:
                        async with session.get(
                            url,
                            timeout=18,
                            allow_redirects=not staging_preflight_enabled(),
                        ) as resp:
                            status_code = resp.status
                            retry_after_hdr = resp.headers.get("Retry-After")
                            if status_code == 429 and self.request_budget is not None:
                                self.request_budget.stop_on_rate_limit()
                                self._log_staging_rate_limit_headers(resp.headers)
                            body_text = await resp.text()

                try:
                    parsed = json.loads(body_text) if body_text else {}
                except Exception:
                    parsed = None

                if status_code == 200:
                    if not isinstance(parsed, dict):
                        return {
                            "success": False,
                            "status_code": 502,
                            "error_code": "MALFORMED_PAYLOAD",
                            "error_message": "Provider returned non-JSON payload.",
                            "data": None,
                        }
                    if "credits_remaining" in parsed:
                        try:
                            self.last_credits_remaining = int(parsed["credits_remaining"])
                        except Exception:
                            pass
                    if parsed.get("success"):
                        return {
                            "success": True,
                            "status_code": 200,
                            "error_code": None,
                            "error_message": None,
                            "data": parsed.get("data"),
                            "credits_remaining": parsed.get("credits_remaining"),
                        }
                    msg = str(parsed.get("message") or "Provider returned unsuccessful status")
                    error_code, error_message = classify_live_football_error(403, parsed)
                    if error_code != "PROVIDER_ERROR":
                        return {
                            "success": False,
                            "status_code": 403,
                            "error_code": error_code,
                            "error_message": redact_provider_secrets(error_message, self.api_key),
                            "data": None,
                        }
                    return {
                        "success": False,
                        "status_code": 400,
                        "error_code": "PROVIDER_ERROR",
                        "error_message": redact_provider_secrets(msg, self.api_key),
                        "data": None,
                    }

                if status_code in (401, 403):
                    error_code, error_message = classify_live_football_error(status_code, parsed if isinstance(parsed, dict) else body_text)
                    return {
                        "success": False,
                        "status_code": status_code,
                        "error_code": error_code,
                        "error_message": redact_provider_secrets(error_message, self.api_key),
                        "data": None,
                    }
                if status_code == 429:
                    if self.request_budget is not None:
                        self.request_budget.stop_on_rate_limit()
                    if attempt < max_429_retries:
                        if self._http_get is not None:
                            delay = 0.02
                        else:
                            jitter = random.uniform(0.15, 0.55)
                            delay = min(12.0, (1.2 * (2 ** attempt)) + jitter)
                            if retry_after_hdr:
                                try:
                                    delay = max(1.0, min(12.0, float(retry_after_hdr)))
                                except Exception:
                                    pass
                        logger.warning(
                            f"Live Football API HTTP 429 on {redact_provider_secrets(path_and_query, self.api_key)} "
                            f"(attempt {attempt + 1}/{max_429_retries + 1}, "
                            f"Retry-After={redact_provider_secrets(retry_after_hdr, self.api_key)!r}, "
                            f"sleeping {delay:.2f}s)"
                        )
                        await asyncio.sleep(delay)
                        continue
                    logger.error(
                        f"Live Football API HTTP 429 retries exhausted on "
                        f"{redact_provider_secrets(path_and_query, self.api_key)} "
                        f"(attempts={max_429_retries + 1}, credits_remaining={self.last_credits_remaining})"
                    )
                    return {
                        "success": False,
                        "status_code": 429,
                        "error_code": "RATE_LIMITED",
                        "error_message": "Live Football API rate limit exceeded.",
                        "data": None,
                    }
                if status_code >= 500:
                    if attempt < max_retries:
                        await asyncio.sleep(0.45 * (attempt + 1))
                        continue
                    return {
                        "success": False,
                        "status_code": status_code,
                        "error_code": "PROVIDER_TIMEOUT" if status_code in (502, 504) else "PROVIDER_ERROR",
                        "error_message": f"Live Football API upstream error (HTTP {status_code}).",
                        "data": None,
                    }
                return {
                    "success": False,
                    "status_code": status_code,
                    "error_code": "PROVIDER_ERROR",
                    "error_message": f"Live Football API error (HTTP {status_code}).",
                    "data": None,
                }

            except (asyncio.TimeoutError, TimeoutError):
                if attempt < max_retries:
                    await asyncio.sleep(0.45 * (attempt + 1))
                    continue
                return {
                    "success": False,
                    "status_code": 504,
                    "error_code": "PROVIDER_TIMEOUT",
                    "error_message": "Live Football API request timed out.",
                    "data": None,
                }
            except Exception as exc:
                if attempt < max_retries:
                    await asyncio.sleep(0.45 * (attempt + 1))
                    continue
                safe_error = redact_provider_secrets(exc, self.api_key)
                return {
                    "success": False,
                    "status_code": 502,
                    "error_code": "PROVIDER_ERROR",
                    "error_message": f"Live Football API connection failed: {safe_error}",
                    "data": None,
                }

        return {
            "success": False,
            "status_code": 502,
            "error_code": "PROVIDER_ERROR",
            "error_message": "Live Football API request exhausted retries.",
            "data": None,
        }

    async def fetch_team_matches_season(self, team_id: str, season: Optional[str] = None) -> Dict[str, Any]:
        """Fetch raw team_matches across ALL available pages for a specific team ID and optional season."""
        tid = str(team_id or "").strip()
        if not tid:
            return {
                "success": False,
                "status_code": 400,
                "error_code": "MISSING_TEAM_ID",
                "error_message": "Missing Live Football API team_id.",
                "matches": [],
                "available_seasons": [],
                "season": None,
            }
        base_q = f"/team_matches?team_id={tid}"
        if season:
            base_q += f"&season={season}"

        validated: List[Dict[str, Any]] = []
        seen_ids: Set[str] = set()
        available_seasons: List[str] = []
        resolved_season: str = str(season or "")
        total_raw = 0
        pages_fetched = 0
        page: Optional[int] = None
        last_credits = None
        partial_err_code: Optional[str] = None
        partial_err_msg: Optional[str] = None

        while True:
            q = f"{base_q}&page={page}" if page is not None else base_q
            res = await self._request_json(q)
            if not res["success"]:
                if pages_fetched == 0 or res.get("error_code") == "REQUEST_BUDGET_EXCEEDED":
                    return {
                        "success": False,
                        "status_code": res["status_code"],
                        "error_code": res["error_code"],
                        "error_message": res["error_message"],
                        "matches": validated,
                        "available_seasons": available_seasons,
                        "season": resolved_season or None,
                        "pages_fetched": pages_fetched,
                        "raw_matches_count": total_raw,
                    }
                partial_err_code = res.get("error_code")
                partial_err_msg = res.get("error_message")
                break

            pages_fetched += 1
            last_credits = res.get("credits_remaining")
            data = res.get("data")
            if not isinstance(data, dict) or not isinstance(data.get("matches", []), list):
                if pages_fetched == 1:
                    return {
                        "success": False,
                        "status_code": 502,
                        "error_code": "MALFORMED_PAYLOAD",
                        "error_message": "Provider returned malformed team_matches payload.",
                        "matches": [],
                        "available_seasons": [],
                        "season": None,
                    }
                partial_err_code = "MALFORMED_PAYLOAD"
                partial_err_msg = "Provider returned malformed paginated team_matches payload."
                break

            if not available_seasons and data.get("available_seasons"):
                available_seasons = [str(s) for s in (data.get("available_seasons") or [])]
            if not resolved_season and data.get("season"):
                resolved_season = str(data.get("season") or "")

            raw_matches = data.get("matches", [])
            total_raw += len(raw_matches)
            for item in raw_matches:
                if not isinstance(item, dict):
                    continue
                item_copy = dict(item)
                league_meta = item_copy.get("league") if isinstance(item_copy.get("league"), dict) else {}
                item_copy.setdefault("season", data.get("season") or league_meta.get("season"))
                item_copy["provider"] = AUTHORITATIVE_PROVIDER
                item_copy["source_classification"] = "provider_verified"
                norm = validate_provider_historical_fixture(item_copy)
                if norm and norm["fixture_id"] not in seen_ids:
                    seen_ids.add(norm["fixture_id"])
                    validated.append(norm)

            pagination = data.get("pagination") if isinstance(data.get("pagination"), dict) else {}
            cur_page = int(data.get("page") or pagination.get("page") or pagination.get("current_page") or (page or 1))
            next_p = data.get("next_page") or pagination.get("next_page")
            total_pages = data.get("total_pages") or pagination.get("total_pages")
            has_more = data.get("has_more") if "has_more" in data else pagination.get("has_more")

            if not raw_matches:
                break
            if next_p and int(next_p) > cur_page:
                page = int(next_p)
            elif total_pages and cur_page < int(total_pages):
                page = cur_page + 1
            elif has_more is True:
                page = cur_page + 1
            else:
                break

        return {
            "success": True,
            "status_code": 200,
            "error_code": partial_err_code,
            "error_message": partial_err_msg,
            "matches": validated,
            "raw_matches_count": total_raw,
            "pages_fetched": pages_fetched,
            "available_seasons": available_seasons,
            "season": resolved_season,
            "credits_remaining": last_credits,
        }

    async def fetch_team_history_with_fallback(
        self,
        team_id: str,
        *,
        team_name: str = "",
        target_kickoff_utc: Optional[datetime] = None,
        min_venue_count: int = 5,
        require_venue_coverage: bool = True,
        required_venues: Optional[Set[str]] = None,
        max_extra_seasons: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Fetch authentic completed matches for `team_id` from `/api/v1/team_matches`,
        automatically stepping back into earlier seasons from `available_seasons` (newest-first)
        until the requested overall history and, when requested, provider-listed home/away
        samples are complete. The provider response does not establish neutral-ground status,
        so listed-side samples do not count as strict venue evidence.
        """
        first = await self.fetch_team_matches_season(team_id)
        if not first["success"]:
            return first

        all_verified: List[Dict[str, Any]] = list(first["matches"])
        checked_seasons: Set[str] = {first["season"]} if first.get("season") else set()
        avail = list(first.get("available_seasons") or [])
        total_pages_fetched = int(first.get("pages_fetched") or 1)
        total_raw_matches = int(first.get("raw_matches_count") or len(first["matches"]))

        venue_scopes = (
            {str(v).strip().lower() for v in required_venues if str(v).strip().lower() in {"home", "away"}}
            if required_venues is not None
            else ({"home", "away"} if require_venue_coverage else set())
        )

        def _has_full_coverage(items: List[Dict[str, Any]]) -> bool:
            if not team_name and not team_id:
                return len(items) >= 15
            gen = compute_independent_team_form(
                items, team_name=team_name, team_id=team_id, venue=None,
                target_kickoff_utc=target_kickoff_utc, limit=min_venue_count
            )
            if gen["verified_count"] < min_venue_count or not require_venue_coverage:
                return gen["verified_count"] >= min_venue_count
            for venue_scope in venue_scopes:
                listed = compute_independent_team_form(
                    items, team_name=team_name, team_id=team_id, venue=venue_scope,
                    target_kickoff_utc=target_kickoff_utc, limit=min_venue_count,
                    include_unverified_venue=True,
                )
                if listed["verified_count"] < min_venue_count:
                    return False
            return True

        def _has_strict_venue_coverage(items: List[Dict[str, Any]]) -> bool:
            if not team_name and not team_id:
                return False
            hm = compute_independent_team_form(
                items, team_name=team_name, team_id=team_id, venue="home",
                target_kickoff_utc=target_kickoff_utc, limit=min_venue_count,
            )
            aw = compute_independent_team_form(
                items, team_name=team_name, team_id=team_id, venue="away",
                target_kickoff_utc=target_kickoff_utc, limit=min_venue_count,
            )
            return hm["verified_count"] >= min_venue_count and aw["verified_count"] >= min_venue_count

        def _has_overall_coverage(items: List[Dict[str, Any]]) -> bool:
            if not team_name and not team_id:
                return len(items) >= min_venue_count
            gen = compute_independent_team_form(
                items, team_name=team_name, team_id=team_id, venue=None,
                target_kickoff_utc=target_kickoff_utc, limit=min_venue_count
            )
            return gen["verified_count"] >= min_venue_count

        partial_err_code: Optional[str] = first.get("error_code")
        partial_err_msg: Optional[str] = first.get("error_message")

        if not _has_full_coverage(all_verified) and avail and (max_extra_seasons is None or max_extra_seasons > 0):
            target_year = (target_kickoff_utc or datetime.now(timezone.utc)).year
            # Sort candidate seasons newest-first so we only step as far back as needed
            def _season_sort_key(s: str) -> Tuple[int, int]:
                yrs = [int(y) for y in re.findall(r"\b(\d{4})\b", str(s))]
                return (max(yrs) if yrs else 0, min(yrs) if yrs else 0)

            ordered_avail = sorted(avail, key=_season_sort_key, reverse=True)
            extras_checked = 0
            for cand_season in ordered_avail:
                if cand_season in checked_seasons:
                    continue
                year_nums = [int(y) for y in re.findall(r"\b(\d{4})\b", cand_season)]
                if year_nums and min(year_nums) > target_year + 1:
                    continue
                checked_seasons.add(cand_season)
                more = await self.fetch_team_matches_season(team_id, season=cand_season)
                extras_checked += 1
                total_pages_fetched += int(more.get("pages_fetched") or 0)
                total_raw_matches += int(more.get("raw_matches_count") or len(more.get("matches") or []))
                if more["success"]:
                    all_verified.extend(more["matches"])
                    if more.get("error_code"):
                        partial_err_code = more.get("error_code")
                        partial_err_msg = more.get("error_message")
                    if _has_full_coverage(all_verified):
                        break
                else:
                    partial_err_code = more.get("error_code")
                    partial_err_msg = more.get("error_message")
                    logger.warning(
                        f"Season fallback failed for team_id={team_id} season={cand_season}: "
                        f"{partial_err_code} ({partial_err_msg})"
                    )
                    if more.get("error_code") in (
                        "AUTH_FAILURE",
                        "INSUFFICIENT_CREDITS",
                        "RATE_LIMITED",
                        "REQUEST_BUDGET_EXCEEDED",
                    ):
                        if not all_verified:
                            return more
                        if more.get("error_code") == "REQUEST_BUDGET_EXCEEDED":
                            return {
                                "success": False,
                                "status_code": more.get("status_code", 0),
                                "error_code": more["error_code"],
                                "error_message": more.get("error_message"),
                                "matches": all_verified,
                                "seasons_checked": list(checked_seasons),
                                "available_seasons": avail,
                                "pages_fetched": total_pages_fetched,
                                "raw_matches_count": total_raw_matches,
                                "credits_remaining": self.last_credits_remaining,
                            }
                        break
                if max_extra_seasons is not None and extras_checked >= max_extra_seasons:
                    break

        return {
            "success": True,
            "status_code": 200,
            "error_code": partial_err_code,
            "error_message": partial_err_msg,
            "matches": all_verified,
            "seasons_checked": list(checked_seasons),
            "available_seasons": avail,
            "coverage_complete": _has_overall_coverage(all_verified) and _has_strict_venue_coverage(all_verified),
            "display_coverage_complete": _has_full_coverage(all_verified),
            "requested_venue_coverage_complete": _has_full_coverage(all_verified),
            "strict_venue_coverage_complete": _has_strict_venue_coverage(all_verified),
            "raw_matches_count": total_raw_matches,
            "pages_fetched": total_pages_fetched,
            "credits_remaining": self.last_credits_remaining,
        }

    async def fetch_match_h2h(self, match_id: str) -> Dict[str, Any]:
        """Fetch `/api/v1/h2h?match_id={match_id}` for official Live Football API H2H + cross-check."""
        mid = str(match_id or "").strip()
        if not mid or not mid.isdigit():
            return {
                "success": False,
                "status_code": 400,
                "error_code": "INVALID_MATCH_ID",
                "error_message": "Numeric Live Football API match_id required for h2h.",
                "data": None,
            }
        return await self._request_json(f"/h2h?match_id={mid}")

    async def search_team_id(self, team_name: str, country: Optional[str] = None) -> Optional[str]:
        """Resolve a Live Football API numeric team ID cleanly via `/api/v1/team_search`."""
        q_name = str(team_name or "").strip()
        if not q_name:
            return None
        res = await self._request_json(f"/team_search?q={q_name}")
        if not res["success"] or not isinstance(res.get("data"), dict):
            return None
        teams = res["data"].get("teams") or []
        req_fc, _ = canon_team_keys(q_name)
        c_low = str(country or "").strip().lower()
        exact_country_match = None
        exact_name_match = None
        for t in teams:
            if not isinstance(t, dict) or not t.get("id"):
                continue
            t_fc, _ = canon_team_keys(t.get("name"))
            t_country = str(t.get("country") or "").strip().lower()
            if t_fc == req_fc:
                if c_low and t_country == c_low:
                    exact_country_match = str(t["id"])
                    break
                if exact_name_match is None:
                    exact_name_match = str(t["id"])
        return exact_country_match or exact_name_match


class TeamFormIntegrityEngine:
    """
    Central coordinator combining:
    - Strict Live Football API PostgreSQL/SQLite verified match history cache
    - Live `/api/v1/team_matches` & `/api/v1/h2h` on-demand sync with TTL caching
    - Independent pre-kickoff calculation of Overall, strict venue form, provider-listed
      home/away display form, and H2H datasets
    """

    def __init__(
        self,
        client: Optional[LiveFootballHistoryClient] = None,
        team_sync_ttl_seconds: int = 1800,
        recency_stale_hours: int = 36,
    ):
        self.client = client or LiveFootballHistoryClient()
        self.team_sync_ttl = max(60, int(team_sync_ttl_seconds))
        self.recency_stale_hours = max(1, int(recency_stale_hours))
        self._team_sync_ts: Dict[str, float] = {}
        self._team_sync_requires_venue: Dict[str, Set[str]] = {}
        self._team_history_diagnostics: Dict[str, Dict[str, Any]] = {}
        self._team_errors: Dict[str, Tuple[float, Dict[str, Optional[str]]]] = {}
        self._team_memory_records: Dict[str, List[Dict[str, Any]]] = {}
        self._resolved_team_ids: Dict[str, str] = {}
        self._h2h_cache: Dict[str, Tuple[float, Dict[str, Any]]] = {}
        self._sync_locks: Dict[str, asyncio.Lock] = {}
        self._inflight_syncs: Dict[Tuple[str, bool], asyncio.Task] = {}
        self._circuit_broken_until: float = 0.0
        self._circuit_error: Optional[Dict[str, Optional[str]]] = None

    def _is_team_synced_recently(
        self,
        team_id: Optional[str],
        team_name: str,
        *,
        require_venue_coverage: bool = False,
        required_venues: Optional[Set[str]] = None,
    ) -> bool:
        tid = str(team_id or "").strip()
        if not tid and team_name:
            tid = self._resolved_team_ids.get(canon_team_keys(team_name)[0], "")
        if not tid:
            return False
        last_ts = self._team_sync_ts.get(tid, 0.0)
        requested = required_venues if required_venues is not None else {"home", "away"}
        if require_venue_coverage and not requested.issubset(self._team_sync_requires_venue.get(tid, set())):
            return False
        return last_ts > 0.0 and (time.time() - last_ts) < self.team_sync_ttl

    def _needs_team_sync(
        self,
        gen_res: Dict[str, Any],
        venue_res: Dict[str, Any],
        *,
        cutoff: datetime,
        team_id: Optional[str],
        team_name: str,
        limit: int,
        require_venue_coverage: bool = True,
        required_venues: Optional[Set[str]] = None,
        force_refresh: bool = False,
    ) -> Tuple[bool, bool]:
        """
        Return (needs_sync, has_full_overall_sample).
        A complete local sample is reused. Incomplete samples are refreshed at most once
        per cache window, except when a caller explicitly needs venue coverage that was
        not part of the cached display-form lookup.
        """
        has_five = gen_res["verified_count"] >= limit
        def _fresh_local_sample(dataset: Dict[str, Any]) -> bool:
            rows = dataset.get("matches") or []
            if len(rows) < limit:
                return False
            now_ts = time.time()
            return all(
                row.get("history_synced_at") is not None
                and (now_ts - float(row["history_synced_at"])) < self.team_sync_ttl
                for row in rows[:limit]
            )

        if not force_refresh and has_five and _fresh_local_sample(gen_res) and (
            not require_venue_coverage or _fresh_local_sample(venue_res)
        ):
            return False, True
        requested_venues = required_venues if required_venues is not None else {"home", "away"}
        if not force_refresh and self._is_team_synced_recently(
            team_id, team_name, require_venue_coverage=require_venue_coverage,
            required_venues=requested_venues,
        ):
            return False, has_five
        return True, has_five

    def _get_lock(self, key: str) -> asyncio.Lock:
        if key not in self._sync_locks:
            self._sync_locks[key] = asyncio.Lock()
        return self._sync_locks[key]

    def _is_circuit_open(self) -> Optional[Dict[str, Optional[str]]]:
        if time.time() < self._circuit_broken_until and self._circuit_error:
            return self._circuit_error
        return None

    def _trip_circuit_if_fatal(
        self,
        error_code: Optional[str],
        error_message: Optional[str],
        status_code: Optional[int] = None,
    ):
        if error_code == "INSUFFICIENT_CREDITS" and self.client.last_credits_remaining in (None, 0):
            self._circuit_broken_until = time.time() + 120.0
            self._circuit_error = {"error_code": error_code, "error_message": error_message}
        # A 403 can be scoped to one endpoint or competition tier. It is not
        # enough evidence to disable every other provider request for this
        # process. Only an explicit auth failure (401) or missing local key is
        # global; ambiguous access denials stay attached to the affected team.
        elif error_code == "AUTH_FAILURE" and (
            status_code == 401 or not self.client.is_configured()
        ):
            self._circuit_broken_until = time.time() + 120.0
            self._circuit_error = {"error_code": error_code, "error_message": error_message}

    async def _load_verified_db_matches(
        self,
        db: Optional[AsyncSession],
        *,
        team_ids: Optional[Set[str]] = None,
        team_names: Optional[Set[str]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Query `historical_matches` STRICTLY restricted to `provider == 'live-football-api'`
        and `source_classification == 'provider_verified'`. Never reads seeded/ESPN/manual rows.
        """
        if db is None:
            return []
        from main import HistoricalMatch  # Local import avoids circular module init

        clauses = [
            HistoricalMatch.provider == AUTHORITATIVE_PROVIDER,
            HistoricalMatch.source_classification.in_(list(ALLOWED_SOURCE_CLASSIFICATIONS)),
            HistoricalMatch.home_score.isnot(None),
            HistoricalMatch.away_score.isnot(None),
        ]

        clean_ids = [str(tid).strip() for tid in (team_ids or set()) if str(tid or "").strip()]
        clean_names = [str(tn).strip() for tn in (team_names or set()) if str(tn or "").strip()]

        rows_by_pk: Dict[Any, Any] = {}
        if clean_ids or clean_names:
            # Query in bounded flat IN chunks (<=25 teams) so SQLite expression depth stays shallow (<=3)
            # AND ALL verified historical dates/ranks are retrieved without arbitrary 12,000-row truncation.
            max_chunks = max(1, (len(clean_ids) + 24) // 25, (len(clean_names) + 24) // 25)
            for ci in range(max_chunks):
                id_chunk = clean_ids[ci * 25 : (ci + 1) * 25]
                name_chunk = clean_names[ci * 25 : (ci + 1) * 25]
                if not id_chunk and not name_chunk:
                    continue
                team_filters = []
                if id_chunk:
                    team_filters.append(HistoricalMatch.home_team_id.in_(id_chunk))
                    team_filters.append(HistoricalMatch.away_team_id.in_(id_chunk))
                lower_tokens: Set[str] = set()
                prefix_clauses = []
                for tn in name_chunk:
                    lower_tokens.add(tn.lower())
                    fc, _ = canon_team_keys(tn)
                    if fc:
                        lower_tokens.add(fc)
                    if max_chunks == 1:
                        first_tok = fc.split()[0] if fc else ""
                        if first_tok and len(first_tok) >= 4 and len(prefix_clauses) < 20:
                            prefix_clauses.append(HistoricalMatch.home_team.ilike(f"%{first_tok}%"))
                            prefix_clauses.append(HistoricalMatch.away_team.ilike(f"%{first_tok}%"))
                if lower_tokens:
                    tok_list = list(lower_tokens)
                    team_filters.append(func.lower(HistoricalMatch.home_team).in_(tok_list))
                    team_filters.append(func.lower(HistoricalMatch.away_team).in_(tok_list))
                team_filters.extend(prefix_clauses)
                if not team_filters:
                    continue
                stmt = (
                    select(HistoricalMatch)
                    .where(and_(*clauses, or_(*team_filters)))
                    .order_by(desc(HistoricalMatch.match_date))
                    .limit(4000)
                )
                res = await db.execute(stmt)
                for row in res.scalars().all():
                    rows_by_pk[row.external_id or id(row)] = row
            rows = list(rows_by_pk.values())
        else:
            stmt = select(HistoricalMatch).where(and_(*clauses)).order_by(desc(HistoricalMatch.match_date)).limit(12000)
            res = await db.execute(stmt)
            rows = res.scalars().all()

        verified: List[Dict[str, Any]] = []
        for r in rows:
            comp_name = r.league_id
            country_name = ""
            season = None
            is_neutral = None
            st_disp = r.provider_status or r.status
            if getattr(r, "raw_payload", None):
                try:
                    rp = json.loads(r.raw_payload) if isinstance(r.raw_payload, str) else r.raw_payload
                    if isinstance(rp, dict):
                        lg_obj = rp.get("league") if isinstance(rp.get("league"), dict) else {}
                        comp_name = lg_obj.get("name") or rp.get("competition") or comp_name
                        country_name = lg_obj.get("country") or rp.get("country") or ""
                        season = rp.get("season") or lg_obj.get("season")
                        is_neutral = rp.get("is_neutral", rp.get("neutral", rp.get("venue_neutral")))
                        if not st_disp and rp.get("status"):
                            st_disp = rp.get("status")
                except Exception:
                    pass
            norm = validate_provider_historical_fixture({
                "external_id": r.external_id,
                "provider": r.provider,
                "source_classification": r.source_classification,
                "home_team": r.home_team,
                "away_team": r.away_team,
                "home_team_id": r.home_team_id,
                "away_team_id": r.away_team_id,
                "provider_competition_id": r.provider_competition_id,
                "home_logo": r.home_logo,
                "away_logo": r.away_logo,
                "home_score": r.home_score,
                "away_score": r.away_score,
                "league_id": r.league_id,
                "competition": comp_name,
                "country": country_name,
                "season": season,
                "is_neutral": is_neutral,
                "match_date": r.match_date,
                "status": r.status,
                "provider_status": st_disp,
            })
            if norm:
                synced_at = getattr(r, "synced_at", None)
                if isinstance(synced_at, datetime):
                    if synced_at.tzinfo is None:
                        synced_at = synced_at.replace(tzinfo=timezone.utc)
                    norm["_local_synced_at_ts"] = synced_at.timestamp()
                verified.append(norm)
        return verified

    async def _persist_verified_matches_to_db(
        self,
        db: Optional[AsyncSession],
        matches: List[Dict[str, Any]],
    ) -> int:
        """Persist validated Live Football API historical matches cleanly to HistoricalMatch."""
        if db is None or not matches:
            return 0
        from main import HistoricalMatch

        ext_ids = list({str(m["fixture_id"]).strip() for m in matches if m.get("fixture_id")})
        if not ext_ids:
            return 0

        existing_map: Dict[str, HistoricalMatch] = {}
        for i in range(0, len(ext_ids), 400):
            chunk = ext_ids[i:i + 400]
            res = await db.execute(select(HistoricalMatch).where(HistoricalMatch.external_id.in_(chunk)))
            for row in res.scalars().all():
                existing_map[str(row.external_id)] = row

        now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
        written = 0
        seen_batch: Set[str] = set()
        for m in matches:
            fid = str(m["fixture_id"]).strip()
            if fid in seen_batch:
                continue
            seen_batch.add(fid)
            ko_naive = m["kickoff_utc"].astimezone(timezone.utc).replace(tzinfo=None)
            raw_meta = json.dumps({
                "league": {
                    "id": m.get("provider_competition_id"),
                    "name": m.get("competition"),
                    "country": m.get("country"),
                    "season": m.get("season"),
                },
                "is_neutral": m.get("is_neutral"),
                "status": m.get("status_display", "FT"),
            })
            row = existing_map.get(fid)
            if row is not None:
                if (
                    str(row.provider or "").strip().lower() != AUTHORITATIVE_PROVIDER
                    or str(row.source_classification or "").strip().lower() != "provider_verified"
                ):
                    logger.warning("Skipping provider history ID collision for fixture %s", fid)
                    continue
                row.home_score = int(m["home_score"])
                row.away_score = int(m["away_score"])
                row.home_team = m["home_team"]
                row.away_team = m["away_team"]
                row.match_date = ko_naive
                row.status = "finished"
                row.provider = AUTHORITATIVE_PROVIDER
                row.source_classification = "provider_verified"
                row.provider_fixture_id = fid
                row.provider_status = m.get("status_display", "FT")
                row.home_team_id = str(m["home_team_id"])
                row.away_team_id = str(m["away_team_id"])
                if m.get("provider_competition_id"):
                    row.provider_competition_id = str(m["provider_competition_id"])
                if m.get("league_id"):
                    row.league_id = str(m["league_id"])
                if m.get("home_logo"):
                    row.home_logo = m["home_logo"]
                if m.get("away_logo"):
                    row.away_logo = m["away_logo"]
                row.raw_payload = raw_meta
                row.provider_updated_at = now_naive
                row.synced_at = now_naive
            else:
                db.add(HistoricalMatch(
                    external_id=fid,
                    home_team=m["home_team"],
                    away_team=m["away_team"],
                    home_logo=m.get("home_logo"),
                    away_logo=m.get("away_logo"),
                    home_score=int(m["home_score"]),
                    away_score=int(m["away_score"]),
                    league_id=str(m.get("league_id") or m.get("competition") or "INTL"),
                    match_date=ko_naive,
                    status="finished",
                    source_classification="provider_verified",
                    provider=AUTHORITATIVE_PROVIDER,
                    provider_fixture_id=fid,
                    provider_competition_id=m.get("provider_competition_id"),
                    home_team_id=m.get("home_team_id"),
                    away_team_id=m.get("away_team_id"),
                    provider_status=m.get("status_display", "FT"),
                    provider_updated_at=now_naive,
                    synced_at=now_naive,
                    raw_payload=raw_meta,
                ))
            written += 1

        if written:
            try:
                await db.commit()
            except Exception as exc:
                logger.warning(f"HistoricalMatch batch commit notice: {exc}")
                await db.rollback()
                return 0
        return written

    async def sync_team_history_if_needed(
        self,
        db: Optional[AsyncSession],
        *,
        team_name: str,
        team_id: Optional[str] = None,
        country: Optional[str] = None,
        target_kickoff_utc: Optional[datetime] = None,
        force_refresh: bool = False,
        persist_to_db: bool = True,
        team_id_provider: Optional[str] = None,
        require_venue_coverage: bool = True,
        required_venues: Optional[Set[str]] = None,
        max_extra_seasons: Optional[int] = None,
    ) -> Tuple[List[Dict[str, Any]], Optional[Dict[str, Optional[str]]]]:
        """
        Sync a team's historical matches from Live Football API `/team_matches`
        if not recently synced in memory cache, persisting validated rows to DB.
        """
        circuit = self._is_circuit_open()
        if circuit:
            return (list(self._team_memory_records.get(str(team_id or ""), [])), circuit)

        tid = str(team_id or "").strip()
        canon_key = canon_team_keys(team_name)[0]
        if not tid and canon_key in self._resolved_team_ids:
            tid = self._resolved_team_ids[canon_key]

        if (
            team_id_provider
            and str(team_id_provider).lower() != AUTHORITATIVE_PROVIDER
            and team_name
            and self.client.is_configured()
        ):
            if not force_refresh:
                resolution_error = self._team_errors.get(canon_key)
                if resolution_error and (time.time() - resolution_error[0]) < min(300, self.team_sync_ttl):
                    return (list(self._team_memory_records.get(tid, [])), resolution_error[1])
            lfa_tid = self._resolved_team_ids.get(canon_key) or await self.client.search_team_id(team_name, country=country)
            if not lfa_tid:
                err_obj = {
                    "error_code": "TEAM_ID_RESOLUTION_FAILED",
                    "error_message": f"Could not resolve {team_name} to a Live Football API team ID.",
                }
                self._team_errors[canon_key] = (time.time(), err_obj)
                self._team_history_diagnostics[canon_key] = {
                    "provider": AUTHORITATIVE_PROVIDER,
                    "requested_team_id": tid,
                    "resolved_team_id": None,
                    "seasons_checked": [],
                    "available_seasons": [],
                    "coverage_complete": False,
                    "pages_fetched": 0,
                    "raw_matches": 0,
                    "validated_matches": 0,
                    "error_code": err_obj["error_code"],
                    "error_message": err_obj["error_message"],
                }
                return ([], err_obj)
            tid = lfa_tid
            self._resolved_team_ids[canon_key] = lfa_tid

        if not tid and not force_refresh and canon_key:
            err_entry = self._team_errors.get(canon_key)
            if err_entry and (time.time() - err_entry[0]) < self.team_sync_ttl:
                return ([], err_entry[1])

        if not tid and team_name and self.client.is_configured():
            resolved = await self.client.search_team_id(team_name, country=country)
            if resolved:
                tid = resolved
                self._resolved_team_ids[canon_key] = resolved

        if not tid:
            err_obj = {
                "error_code": "TEAM_NOT_FOUND" if self.client.is_configured() else "AUTH_FAILURE",
                "error_message": "No provider team ID was found for this club." if self.client.is_configured() else "Live Football history key is not configured.",
            }
            if canon_key:
                self._team_errors[canon_key] = (time.time(), err_obj)
                self._team_sync_ts[canon_key] = time.time()
            return ([], err_obj)

        requested_venue_scopes = (
            {str(v).strip().lower() for v in required_venues if str(v).strip().lower() in {"home", "away"}}
            if required_venues is not None
            else ({"home", "away"} if require_venue_coverage else set())
        )

        now = time.time()
        last_ts = self._team_sync_ts.get(tid, 0.0)
        if not force_refresh:
            err_entry = self._team_errors.get(tid)
            if err_entry and (now - err_entry[0]) < min(300, self.team_sync_ttl):
                return (list(self._team_memory_records.get(tid, [])), err_entry[1])
            scope_is_cached = not require_venue_coverage or requested_venue_scopes.issubset(
                self._team_sync_requires_venue.get(tid, set())
            )
            if scope_is_cached and last_ts > 0.0 and (now - last_ts) < self.team_sync_ttl:
                return (list(self._team_memory_records.get(tid, [])), None)

        lock = self._get_lock(tid)
        async with lock:
            now = time.time()
            last_ts = self._team_sync_ts.get(tid, 0.0)
            if not force_refresh:
                err_entry = self._team_errors.get(tid)
                if err_entry and (now - err_entry[0]) < min(300, self.team_sync_ttl):
                    return (list(self._team_memory_records.get(tid, [])), err_entry[1])
                scope_is_cached = not require_venue_coverage or requested_venue_scopes.issubset(
                    self._team_sync_requires_venue.get(tid, set())
                )
                if scope_is_cached and last_ts > 0.0 and (now - last_ts) < self.team_sync_ttl:
                    return (list(self._team_memory_records.get(tid, [])), None)

            res = await self.client.fetch_team_history_with_fallback(
                tid,
                team_name=team_name,
                target_kickoff_utc=target_kickoff_utc,
                require_venue_coverage=require_venue_coverage,
                required_venues=required_venues,
                max_extra_seasons=max_extra_seasons,
            )
            if not res["success"] and res.get("status_code") == 404 and team_name and self.client.is_configured():
                fallback_tid = await self.client.search_team_id(team_name, country=country)
                if fallback_tid and fallback_tid != tid:
                    tid = fallback_tid
                    self._resolved_team_ids[canon_key] = fallback_tid
                    res = await self.client.fetch_team_history_with_fallback(
                        tid,
                        team_name=team_name,
                        target_kickoff_utc=target_kickoff_utc,
                        require_venue_coverage=require_venue_coverage,
                        required_venues=required_venues,
                        max_extra_seasons=max_extra_seasons,
                    )

            # Fixture providers can use a different numeric team ID namespace from LFA.
            # A 200 response for a colliding ID is especially dangerous: it looks healthy,
            # but contains no records for the named club. On incomplete coverage, resolve
            # the club through LFA and prefer that history only when it improves evidence.
            if (
                res["success"]
                and not res.get("coverage_complete")
                and team_name
                and team_id_provider
                and str(team_id_provider).lower() != AUTHORITATIVE_PROVIDER
                and self.client.is_configured()
            ):
                lfa_tid = await self.client.search_team_id(team_name, country=country)
                if lfa_tid and lfa_tid != tid:
                    lfa_res = await self.client.fetch_team_history_with_fallback(
                        lfa_tid,
                        team_name=team_name,
                        target_kickoff_utc=target_kickoff_utc,
                        require_venue_coverage=require_venue_coverage,
                        required_venues=required_venues,
                        max_extra_seasons=max_extra_seasons,
                    )

                    def _coverage_score(history: Dict[str, Any], history_tid: str) -> int:
                        records = history.get("matches") or []
                        return sum(
                            compute_independent_team_form(
                                records,
                                team_name=team_name,
                                team_id=history_tid,
                                venue=venue,
                                target_kickoff_utc=target_kickoff_utc,
                                limit=5,
                            )["verified_count"]
                            for venue in (None, "home", "away")
                        )

                    if lfa_res.get("success") and _coverage_score(lfa_res, lfa_tid) > _coverage_score(res, tid):
                        tid = lfa_tid
                        self._resolved_team_ids[canon_key] = lfa_tid
                        res = lfa_res

            if res["success"]:
                matches = res["matches"]
                synced_ts = time.time()
                for match in matches:
                    match["_local_synced_at_ts"] = synced_ts
                self._team_memory_records[tid] = matches
                self._team_history_diagnostics[tid] = {
                    "provider": AUTHORITATIVE_PROVIDER,
                    "requested_team_id": str(team_id or ""),
                    "resolved_team_id": tid,
                    "seasons_checked": list(res.get("seasons_checked") or ([res.get("season")] if res.get("season") else [])),
                    "available_seasons": list(res.get("available_seasons") or []),
                    "coverage_complete": bool(res.get("coverage_complete")),
                    "display_coverage_complete": bool(res.get("display_coverage_complete")),
                    "venue_scope_verified": bool(res.get("strict_venue_coverage_complete")),
                    "pages_fetched": int(res.get("pages_fetched") or 0),
                    "raw_matches": int(res.get("raw_matches_count") or len(matches)),
                    "validated_matches": len(matches),
                    "error_code": res.get("error_code"),
                    "error_message": res.get("error_message"),
                }
                if persist_to_db and db is not None and matches:
                    await self._persist_verified_matches_to_db(db, matches)
                partial_err = None
                if res.get("error_code"):
                    partial_err = {
                        "error_code": res.get("error_code"),
                        "error_message": res.get("error_message"),
                    }
                    self._team_errors[tid] = (time.time(), partial_err)
                    # Do not record a successful sync timestamp after a partial failure
                    self._team_sync_ts.pop(tid, None)
                else:
                    self._team_sync_ts[tid] = time.time()
                    self._team_errors.pop(tid, None)
                    if require_venue_coverage:
                        self._team_sync_requires_venue.setdefault(tid, set()).update(requested_venue_scopes)
                return (matches, partial_err)

            if res.get("status_code") == 404:
                # Unknown team_id / no provider history for this club: treat as unavailable, not a provider outage
                self._team_sync_ts[tid] = time.time()
                self._team_errors.pop(tid, None)
                self._team_history_diagnostics[tid] = {
                    "provider": AUTHORITATIVE_PROVIDER,
                    "requested_team_id": str(team_id or ""),
                    "resolved_team_id": tid,
                    "seasons_checked": [],
                    "available_seasons": [],
                    "coverage_complete": False,
                    "pages_fetched": 1,
                    "raw_matches": 0,
                    "validated_matches": 0,
                    "error_code": "TEAM_HISTORY_NOT_FOUND",
                    "error_message": "Provider returned no history for this team ID.",
                }
                if require_venue_coverage:
                    self._team_sync_requires_venue.setdefault(tid, set()).update(requested_venue_scopes)
                return (list(self._team_memory_records.get(tid, [])), None)

            err_obj = {
                "error_code": res.get("error_code"),
                "error_message": res.get("error_message"),
            }
            self._team_history_diagnostics[tid] = {
                "provider": AUTHORITATIVE_PROVIDER,
                "requested_team_id": str(team_id or ""),
                "resolved_team_id": tid,
                "seasons_checked": list(res.get("seasons_checked") or []),
                "available_seasons": list(res.get("available_seasons") or []),
                "coverage_complete": False,
                "pages_fetched": int(res.get("pages_fetched") or 0),
                "raw_matches": int(res.get("raw_matches_count") or 0),
                "validated_matches": len(res.get("matches") or []),
                "error_code": err_obj["error_code"],
                "error_message": err_obj["error_message"],
            }
            self._trip_circuit_if_fatal(
                res.get("error_code"),
                res.get("error_message"),
                status_code=res.get("status_code"),
            )
            self._team_errors[tid] = (time.time(), err_obj)
            # Never create a false successful sync timestamp after a failed request
            self._team_sync_ts.pop(tid, None)
            return (list(self._team_memory_records.get(tid, [])), err_obj)

    def _combine_pool(self, *pools: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
        merged: List[Dict[str, Any]] = []
        seen_ids: Set[str] = set()
        for pool in pools:
            for item in pool:
                fid = str(item.get("fixture_id") or "").strip()
                if fid and fid in seen_ids:
                    continue
                if fid:
                    seen_ids.add(fid)
                merged.append(item)
        return merged

    async def get_team_form(
        self,
        db: Optional[AsyncSession],
        *,
        team_name: str,
        team_id: Optional[str] = None,
        venue: Optional[str] = None,
        league_id: str = "",
        country: Optional[str] = None,
        before_utc: Optional[datetime] = None,
        exclude_fixture_id: Optional[str] = None,
        allow_live_fetch: bool = True,
        limit: int = 5,
    ) -> Dict[str, Any]:
        """Compute verified General, Home, or Away form for one team with on-demand API sync if incomplete."""
        cutoff = parse_to_utc_aware(before_utc) or datetime.now(timezone.utc)
        db_records = await self._load_verified_db_matches(
            db,
            team_ids={str(team_id)} if team_id else None,
            team_names={team_name},
        )
        mem_records = self._team_memory_records.get(str(team_id or "").strip(), [])
        pool = self._combine_pool(mem_records, db_records)
        prov_err = None

        dataset = compute_independent_team_form(
            pool,
            team_name=team_name,
            team_id=team_id,
            league_id=league_id,
            venue=venue,
            target_kickoff_utc=cutoff,
            exclude_fixture_id=exclude_fixture_id,
            limit=limit,
        )

        if dataset["verified_count"] < limit and allow_live_fetch:
            synced_records, prov_err = await self.sync_team_history_if_needed(
                db,
                team_name=team_name,
                team_id=team_id,
                country=country,
                target_kickoff_utc=cutoff,
            )
            if synced_records:
                pool = self._combine_pool(synced_records, pool)
            dataset = compute_independent_team_form(
                pool,
                team_name=team_name,
                team_id=team_id,
                league_id=league_id,
                venue=venue,
                target_kickoff_utc=cutoff,
                exclude_fixture_id=exclude_fixture_id,
                limit=limit,
                provider_error=prov_err,
            )

        return dataset

    async def get_fixture_forms(
        self,
        db: Optional[AsyncSession],
        *,
        home_team: str,
        away_team: str,
        home_team_id: Optional[str] = None,
        away_team_id: Optional[str] = None,
        team_id_provider: Optional[str] = None,
        league_id: str = "",
        country: Optional[str] = None,
        target_kickoff_utc: Optional[datetime] = None,
        target_external_id: Optional[str] = None,
        allow_live_fetch: bool = True,
        limit: int = 5,
    ) -> Dict[str, Any]:
        """Compute all 4 independent form datasets for a single fixture cleanly."""
        cutoff = parse_to_utc_aware(target_kickoff_utc) or datetime.now(timezone.utc)
        t_ids = {str(x).strip() for x in (home_team_id, away_team_id) if str(x or "").strip()}
        t_names = {x for x in (home_team, away_team) if x}

        db_records = await self._load_verified_db_matches(db, team_ids=t_ids, team_names=t_names)
        # Standalone /predict requests predate fixture IDs. Resolve only an
        # unambiguous exact league/name pair from verified provider evidence.
        # Calendar fixtures must always use their supplied provider IDs.
        if not t_ids and not target_external_id and not target_kickoff_utc and league_id:
            def unique_id(name):
                ids = {
                    record.get(f"{side}_team_id")
                    for record in db_records
                    if record.get("league_id") == league_id and record["kickoff_utc"] < cutoff
                    for side in ("home", "away")
                    if record.get(f"{side}_team") == name
                }
                return next(iter(ids)) if len(ids) == 1 else None

            home_id, away_id = unique_id(home_team), unique_id(away_team)
            if home_id and away_id and home_id != away_id:
                home_team_id, away_team_id = home_id, away_id

        pool = self._combine_pool(
            self._team_memory_records.get(str(home_team_id or "").strip(), []),
            self._team_memory_records.get(str(away_team_id or "").strip(), []),
            db_records,
        )

        h_gen = compute_independent_team_form(
            pool, team_name=home_team, team_id=home_team_id, league_id=league_id,
            venue=None, target_kickoff_utc=cutoff, exclude_fixture_id=target_external_id, limit=limit,
        )
        h_hm = compute_independent_team_form(
            pool, team_name=home_team, team_id=home_team_id, league_id=league_id,
            venue="home", target_kickoff_utc=cutoff, exclude_fixture_id=target_external_id, limit=limit,
        )
        h_hm_listed = compute_independent_team_form(
            pool, team_name=home_team, team_id=home_team_id, league_id=league_id,
            venue="home", target_kickoff_utc=cutoff, exclude_fixture_id=target_external_id,
            limit=limit, include_unverified_venue=True,
        )
        a_gen = compute_independent_team_form(
            pool, team_name=away_team, team_id=away_team_id, league_id=league_id,
            venue=None, target_kickoff_utc=cutoff, exclude_fixture_id=target_external_id, limit=limit,
        )
        a_aw = compute_independent_team_form(
            pool, team_name=away_team, team_id=away_team_id, league_id=league_id,
            venue="away", target_kickoff_utc=cutoff, exclude_fixture_id=target_external_id, limit=limit,
        )
        a_aw_listed = compute_independent_team_form(
            pool, team_name=away_team, team_id=away_team_id, league_id=league_id,
            venue="away", target_kickoff_utc=cutoff, exclude_fixture_id=target_external_id,
            limit=limit, include_unverified_venue=True,
        )

        h_err = None
        a_err = None
        h_stale_triggered = False
        a_stale_triggered = False
        if allow_live_fetch and self.client.is_configured():
            tasks = []
            need_home, h_stale_triggered = self._needs_team_sync(
                h_gen, h_hm_listed, cutoff=cutoff, team_id=home_team_id, team_name=home_team, limit=limit,
                required_venues={"home"}, force_refresh=True,
            )
            need_away, a_stale_triggered = self._needs_team_sync(
                a_gen, a_aw_listed, cutoff=cutoff, team_id=away_team_id, team_name=away_team, limit=limit,
                required_venues={"away"}, force_refresh=True,
            )
            if need_home:
                tasks.append(("home", home_team, home_team_id))
            if need_away:
                tasks.append(("away", away_team, away_team_id))
            if tasks:
                results = await asyncio.gather(
                    *(
                        self.sync_team_history_if_needed(
                            None,
                            team_name=spec_name,
                            team_id=spec_id,
                            team_id_provider=team_id_provider,
                            country=country,
                            target_kickoff_utc=cutoff,
                            force_refresh=True,
                            persist_to_db=False,
                            require_venue_coverage=True,
                            max_extra_seasons=None,
                        )
                        for _, spec_name, spec_id in tasks
                    ),
                    return_exceptions=True,
                )
                to_persist: List[Dict[str, Any]] = []
                for (side, _, _), res in zip(tasks, results):
                    if isinstance(res, Exception):
                        err_val = {"error_code": "PROVIDER_ERROR", "error_message": str(res)}
                        if side == "home":
                            h_err = err_val
                        else:
                            a_err = err_val
                    else:
                        recs, err_val = res
                        if recs:
                            pool = self._combine_pool(recs, pool)
                            to_persist.extend(recs)
                        if side == "home":
                            h_err = err_val
                        else:
                            a_err = err_val
                if db is not None and to_persist:
                    await self._persist_verified_matches_to_db(db, to_persist)

                home_form_id = self._resolved_team_ids.get(canon_team_keys(home_team)[0], home_team_id)
                away_form_id = self._resolved_team_ids.get(canon_team_keys(away_team)[0], away_team_id)
                h_gen = compute_independent_team_form(
                    pool, team_name=home_team, team_id=home_form_id, league_id=league_id,
                    venue=None, target_kickoff_utc=cutoff, exclude_fixture_id=target_external_id,
                    limit=limit, provider_error=h_err, freshness_unconfirmed=bool(h_stale_triggered and h_err),
                )
                h_hm = compute_independent_team_form(
                    pool, team_name=home_team, team_id=home_form_id, league_id=league_id,
                    venue="home", target_kickoff_utc=cutoff, exclude_fixture_id=target_external_id,
                    limit=limit, provider_error=h_err, freshness_unconfirmed=bool(h_stale_triggered and h_err),
                )
                h_hm_listed = compute_independent_team_form(
                    pool, team_name=home_team, team_id=home_form_id, league_id=league_id,
                    venue="home", target_kickoff_utc=cutoff, exclude_fixture_id=target_external_id,
                    limit=limit, provider_error=h_err, freshness_unconfirmed=bool(h_stale_triggered and h_err),
                    include_unverified_venue=True,
                )
                a_gen = compute_independent_team_form(
                    pool, team_name=away_team, team_id=away_form_id, league_id=league_id,
                    venue=None, target_kickoff_utc=cutoff, exclude_fixture_id=target_external_id,
                    limit=limit, provider_error=a_err, freshness_unconfirmed=bool(a_stale_triggered and a_err),
                )
                a_aw = compute_independent_team_form(
                    pool, team_name=away_team, team_id=away_form_id, league_id=league_id,
                    venue="away", target_kickoff_utc=cutoff, exclude_fixture_id=target_external_id,
                    limit=limit, provider_error=a_err, freshness_unconfirmed=bool(a_stale_triggered and a_err),
                )
                a_aw_listed = compute_independent_team_form(
                    pool, team_name=away_team, team_id=away_form_id, league_id=league_id,
                    venue="away", target_kickoff_utc=cutoff, exclude_fixture_id=target_external_id,
                    limit=limit, provider_error=a_err, freshness_unconfirmed=bool(a_stale_triggered and a_err),
                    include_unverified_venue=True,
                )

        return self._format_fixture_form_bundle(h_gen, h_hm, a_gen, a_aw, h_hm_listed, a_aw_listed)

    @staticmethod
    def _format_fixture_form_bundle(
        h_gen: Dict[str, Any],
        h_hm: Dict[str, Any],
        a_gen: Dict[str, Any],
        a_aw: Dict[str, Any],
        h_hm_listed: Optional[Dict[str, Any]] = None,
        a_aw_listed: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        h_hm_listed = h_hm_listed or h_hm
        a_aw_listed = a_aw_listed or a_aw
        err_code = h_gen.get("error_code") or h_hm.get("error_code") or a_gen.get("error_code") or a_aw.get("error_code")
        err_msg = h_gen.get("error_message") or h_hm.get("error_message") or a_gen.get("error_message") or a_aw.get("error_message")
        return {
            "home_form": h_gen["symbols"],
            "home_venue_form": h_hm["symbols"],
            "away_form": a_gen["symbols"],
            "away_venue_form": a_aw["symbols"],
            "home_form_details": h_gen["matches"],
            "home_venue_form_details": h_hm["matches"],
            "home_venue_listed_form": h_hm_listed["symbols"],
            "home_venue_listed_form_details": h_hm_listed["matches"],
            "away_form_details": a_gen["matches"],
            "away_venue_form_details": a_aw["matches"],
            "away_venue_listed_form": a_aw_listed["symbols"],
            "away_venue_listed_form_details": a_aw_listed["matches"],
            "home_venue_scope_verified": h_hm_listed.get("venue_scope_verified", False),
            "away_venue_scope_verified": a_aw_listed.get("venue_scope_verified", False),
            "home_overall": h_gen,
            "home_home": h_hm,
            "away_overall": a_gen,
            "away_away": a_aw,
            "form_completeness": {
                "home_overall": {
                    "verified": h_gen["verified_count"],
                    "requested": h_gen["requested_count"],
                    "status": h_gen["status"],
                    "audit_state": h_gen.get("audit_state"),
                    "retrieval_status": h_gen.get("retrieval_status"),
                    "label": h_gen["label"],
                    "error_code": h_gen.get("error_code"),
                    "error_message": h_gen.get("error_message"),
                },
                "home_home": {
                    "verified": h_hm["verified_count"],
                    "requested": h_hm["requested_count"],
                    "status": h_hm["status"],
                    "audit_state": h_hm.get("audit_state"),
                    "retrieval_status": h_hm.get("retrieval_status"),
                    "label": h_hm["label"],
                    "error_code": h_hm.get("error_code"),
                    "error_message": h_hm.get("error_message"),
                },
                "away_overall": {
                    "verified": a_gen["verified_count"],
                    "requested": a_gen["requested_count"],
                    "status": a_gen["status"],
                    "audit_state": a_gen.get("audit_state"),
                    "retrieval_status": a_gen.get("retrieval_status"),
                    "label": a_gen["label"],
                    "error_code": a_gen.get("error_code"),
                    "error_message": a_gen.get("error_message"),
                },
                "away_away": {
                    "verified": a_aw["verified_count"],
                    "requested": a_aw["requested_count"],
                    "status": a_aw["status"],
                    "audit_state": a_aw.get("audit_state"),
                    "retrieval_status": a_aw.get("retrieval_status"),
                    "label": a_aw["label"],
                    "error_code": a_aw.get("error_code"),
                    "error_message": a_aw.get("error_message"),
                },
            },
            "form_provider": AUTHORITATIVE_PROVIDER,
            "form_error_code": err_code,
            "form_error_message": err_msg,
        }

    async def hydrate_fixtures_batch(
        self,
        db: Optional[AsyncSession],
        fixtures: Sequence[Any],
        *,
        sync_candidate_slice: Optional[Sequence[Any]] = None,
        allow_live_fetch: bool = True,
        limit: int = 5,
        force_refresh_fixture_ids: Optional[Set[str]] = None,
    ) -> Dict[str, Dict[str, Any]]:
        """
        Batch-compute independent pre-kickoff forms for a list of fixtures.
        Fetches Live Football API `/team_matches` concurrently ONLY for teams in `sync_candidate_slice`
        (defaults to all fixtures up to 24 fixtures = 48 teams) that do not already have full 5/5+5/5 coverage.
        Returns mapping keyed by normalized fixture key `(external_id or index)`.
        """
        if not fixtures:
            return {}

        t_ids: Set[str] = set()
        t_names: Set[str] = set()
        for fx in fixtures:
            for attr in ("home_team_id", "away_team_id"):
                val = getattr(fx, attr, None) if not isinstance(fx, dict) else fx.get(attr)
                if val:
                    t_ids.add(str(val).strip())
            for attr in ("home_team", "away_team"):
                val = getattr(fx, attr, None) if not isinstance(fx, dict) else fx.get(attr)
                if val:
                    t_names.add(str(val).strip())

        db_records = await self._load_verified_db_matches(db, team_ids=t_ids, team_names=t_names)
        extra_mem: List[Dict[str, Any]] = []
        for tid in t_ids:
            if tid in self._team_memory_records:
                extra_mem.extend(self._team_memory_records[tid])
        pool = self._combine_pool(extra_mem, db_records)

        def _build_team_index(records: Sequence[Dict[str, Any]]) -> Tuple[Dict[str, List[Dict[str, Any]]], Dict[str, List[Dict[str, Any]]], Dict[str, List[Dict[str, Any]]]]:
            by_id: Dict[str, List[Dict[str, Any]]] = {}
            by_full: Dict[str, List[Dict[str, Any]]] = {}
            by_short: Dict[str, List[Dict[str, Any]]] = {}
            for rec in records:
                for side_key in ("home_team_id", "away_team_id"):
                    v = str(rec.get(side_key) or "").strip()
                    if v:
                        by_id.setdefault(v, []).append(rec)
                for side_key, raw_key in (("home_full_canon", "home_team"), ("away_full_canon", "away_team")):
                    fc = rec.get(side_key) or canon_team_keys(rec.get(raw_key))[0]
                    if fc:
                        by_full.setdefault(fc, []).append(rec)
                for side_key, raw_key in (("home_short_canon", "home_team"), ("away_short_canon", "away_team")):
                    sc = rec.get(side_key) or canon_team_keys(rec.get(raw_key))[1]
                    if sc:
                        by_short.setdefault(sc, []).append(rec)
            return by_id, by_full, by_short

        def _team_slice(
            idx_tuple: Tuple[Dict[str, List[Dict[str, Any]]], Dict[str, List[Dict[str, Any]]], Dict[str, List[Dict[str, Any]]]],
            t_name: str,
            t_id: Optional[str],
        ) -> List[Dict[str, Any]]:
            by_id, by_full, by_short = idx_tuple
            fc, sc = canon_team_keys(t_name)
            tid_clean = str(t_id or "").strip()
            seen_obj: Set[int] = set()
            out_recs: List[Dict[str, Any]] = []
            # A provider team ID is the strongest identity available. Name and
            # short-name indexes are intentionally fallback-only: unioning them
            # with ID records can mix another club that shares the same name
            # (or a translated/abbreviated alias) into the form sequence.
            exact_id_records = by_id.get(tid_clean, []) if tid_clean else []
            if exact_id_records:
                return list(exact_id_records)
            for bucket in (
                by_full.get(fc, []) if fc else (),
                by_short.get(sc, []) if (sc and len(sc) >= 5) else (),
            ):
                for r in bucket:
                    oid = id(r)
                    if oid not in seen_obj:
                        seen_obj.add(oid)
                        out_recs.append(r)
            return out_recs

        pool_index = _build_team_index(pool)

        # First pass purely from verified Live Football API DB/memory pool
        def _extract_fields(fx: Any, idx: int) -> Dict[str, Any]:
            is_d = isinstance(fx, dict)
            fid = str((fx.get("external_id") if is_d else getattr(fx, "external_id", None)) or f"idx_{idx}").strip()
            ht = str((fx.get("home_team") if is_d else getattr(fx, "home_team", "")) or "").strip()
            at = str((fx.get("away_team") if is_d else getattr(fx, "away_team", "")) or "").strip()
            hid = str((fx.get("home_team_id") if is_d else getattr(fx, "home_team_id", None)) or "").strip() or None
            aid = str((fx.get("away_team_id") if is_d else getattr(fx, "away_team_id", None)) or "").strip() or None
            lg = str((fx.get("league_id") if is_d else getattr(fx, "league_id", "")) or "").strip()
            country = str((fx.get("country") if is_d else getattr(fx, "country", "")) or "").strip()
            ko = parse_to_utc_aware(fx.get("match_date") if is_d else getattr(fx, "match_date", None))
            provider = str((fx.get("provider") if is_d else getattr(fx, "provider", "")) or "").strip()
            return {"key": fid, "ht": ht, "at": at, "hid": hid, "aid": aid, "lg": lg, "country": country, "ko": ko, "provider": provider}

        meta_list = [_extract_fields(fx, i) for i, fx in enumerate(fixtures)]
        sync_keys = {
            _extract_fields(fx, i)["key"]
            for i, fx in enumerate(sync_candidate_slice if sync_candidate_slice is not None else fixtures)
        }

        missing_teams: Dict[str, Dict[str, Any]] = {}
        stale_team_keys: Set[str] = set()
        for info in meta_list:
            if info["key"] not in sync_keys:
                continue
            cutoff = info["ko"] or datetime.now(timezone.utc)
            h_slice = _team_slice(pool_index, info["ht"], info["hid"])
            a_slice = _team_slice(pool_index, info["at"], info["aid"])
            h_gen = compute_independent_team_form(
                h_slice, team_name=info["ht"], team_id=info["hid"], league_id=info["lg"],
                venue=None, target_kickoff_utc=cutoff, exclude_fixture_id=info["key"], limit=limit,
            )
            h_hm = compute_independent_team_form(
                h_slice, team_name=info["ht"], team_id=info["hid"], league_id=info["lg"],
                venue="home", target_kickoff_utc=cutoff, exclude_fixture_id=info["key"], limit=limit,
            )
            h_hm_listed = compute_independent_team_form(
                h_slice, team_name=info["ht"], team_id=info["hid"], league_id=info["lg"],
                venue="home", target_kickoff_utc=cutoff, exclude_fixture_id=info["key"], limit=limit,
                include_unverified_venue=True,
            )
            a_gen = compute_independent_team_form(
                a_slice, team_name=info["at"], team_id=info["aid"], league_id=info["lg"],
                venue=None, target_kickoff_utc=cutoff, exclude_fixture_id=info["key"], limit=limit,
            )
            a_aw = compute_independent_team_form(
                a_slice, team_name=info["at"], team_id=info["aid"], league_id=info["lg"],
                venue="away", target_kickoff_utc=cutoff, exclude_fixture_id=info["key"], limit=limit,
            )
            a_aw_listed = compute_independent_team_form(
                a_slice, team_name=info["at"], team_id=info["aid"], league_id=info["lg"],
                venue="away", target_kickoff_utc=cutoff, exclude_fixture_id=info["key"], limit=limit,
                include_unverified_venue=True,
            )
            h_need, h_stale = self._needs_team_sync(
                h_gen, h_hm_listed, cutoff=cutoff, team_id=info["hid"], team_name=info["ht"], limit=limit,
                require_venue_coverage=True, required_venues={"home"},
                force_refresh=info["key"] in (force_refresh_fixture_ids or set()),
            )
            if h_need and (info["hid"] or info["ht"]):
                mk = info["hid"] or canon_team_keys(info["ht"])[0]
                if h_stale:
                    stale_team_keys.add(mk)
                if mk not in missing_teams:
                    missing_teams[mk] = {
                        "team_name": info["ht"],
                        "team_id": info["hid"],
                        "team_id_provider": info["provider"],
                        "country": info["country"],
                        "target_kickoff_utc": cutoff,
                        "required_venues": set(),
                        "force_refresh": info["key"] in (force_refresh_fixture_ids or set()),
                    }
                missing_teams[mk]["required_venues"].add("home")
                missing_teams[mk]["force_refresh"] = missing_teams[mk]["force_refresh"] or info["key"] in (force_refresh_fixture_ids or set())
            a_need, a_stale = self._needs_team_sync(
                a_gen, a_aw_listed, cutoff=cutoff, team_id=info["aid"], team_name=info["at"], limit=limit,
                require_venue_coverage=True, required_venues={"away"},
                force_refresh=info["key"] in (force_refresh_fixture_ids or set()),
            )
            if a_need and (info["aid"] or info["at"]):
                mk = info["aid"] or canon_team_keys(info["at"])[0]
                if a_stale:
                    stale_team_keys.add(mk)
                if mk not in missing_teams:
                    missing_teams[mk] = {
                        "team_name": info["at"],
                        "team_id": info["aid"],
                        "team_id_provider": info["provider"],
                        "country": info["country"],
                        "target_kickoff_utc": cutoff,
                        "required_venues": set(),
                        "force_refresh": info["key"] in (force_refresh_fixture_ids or set()),
                    }
                missing_teams[mk]["required_venues"].add("away")
                missing_teams[mk]["force_refresh"] = missing_teams[mk]["force_refresh"] or info["key"] in (force_refresh_fixture_ids or set())

        team_err_by_key: Dict[str, Optional[Dict[str, Optional[str]]]] = {}
        if allow_live_fetch and missing_teams and not self.client.is_configured():
            missing_key = {
                "error_code": "AUTH_FAILURE",
                "error_message": "Live Football history key is not configured for this service.",
            }
            team_err_by_key.update({mk: missing_key for mk in missing_teams})
        if allow_live_fetch and missing_teams and self.client.is_configured():
            # Provider traffic remains capped by pace_lfa_request at ~1.43 req/s.
            # Higher in-flight capacity prevents slow responses from serializing
            # an entire 16-fixture page's history hydration.
            sem = asyncio.Semaphore(10)

            async def _run_sync(mk: str, spec: Dict[str, Any]):
                async with sem:
                    if self._is_circuit_open():
                        return mk, [], self._is_circuit_open()
                    recs, err = await self.sync_team_history_if_needed(
                        None,
                        team_name=spec["team_name"],
                        team_id=spec["team_id"],
                        team_id_provider=spec.get("team_id_provider"),
                        country=spec.get("country"),
                        target_kickoff_utc=spec.get("target_kickoff_utc"),
                        force_refresh=bool(spec.get("force_refresh")),
                        persist_to_db=False,
                        require_venue_coverage=True,
                        required_venues=set(spec.get("required_venues") or {"home", "away"}),
                        # Stop as soon as the overall and provider-listed role
                        # samples reach five. Continue through older seasons
                        # only when the provider's current seasons are sparse.
                        max_extra_seasons=None,
                    )
                    return mk, recs, err

            async def _fetch_one(mk: str, spec: Dict[str, Any]):
                sf_key = (mk, True)
                task = self._inflight_syncs.get(sf_key)
                if task is None or task.done():
                    task = asyncio.create_task(_run_sync(mk, spec))
                    self._inflight_syncs[sf_key] = task
                try:
                    return await asyncio.shield(task)
                finally:
                    if task.done() and self._inflight_syncs.get(sf_key) is task:
                        self._inflight_syncs.pop(sf_key, None)

            fetch_tasks = [
                asyncio.create_task(_fetch_one(mk, spec))
                for mk, spec in missing_teams.items()
            ]
            fetched_pools: List[List[Dict[str, Any]]] = []
            rate_limited_keys: List[str] = []
            for completed_task in asyncio.as_completed(fetch_tasks):
                mk, recs, err = await completed_task
                if err and (err.get("error_code") or err.get("error_message")):
                    team_err_by_key[mk] = err
                    if err.get("error_code") == "RATE_LIMITED":
                        rate_limited_keys.append(mk)
                if recs:
                    fetched_pools.append(recs)
                    # Commit each completed team response so subsequent browser
                    # polls can render that fixture's form without waiting for
                    # the slowest team in the page batch.
                    if db is not None:
                        await self._persist_verified_matches_to_db(db, recs)

            # Re-queue HTTP 429 rate-limited teams once after a bounded cooldown
            if rate_limited_keys and not self._is_circuit_open():
                await asyncio.sleep(0.05 if self.client._http_get is not None else 1.5)
                retry_res = await asyncio.gather(
                    *(_fetch_one(mk, missing_teams[mk]) for mk in rate_limited_keys)
                )
                for mk, recs, err in retry_res:
                    if err and (err.get("error_code") or err.get("error_message")):
                        team_err_by_key[mk] = err
                    else:
                        team_err_by_key.pop(mk, None)
                    if recs:
                        fetched_pools.append(recs)
                        if db is not None:
                            await self._persist_verified_matches_to_db(db, recs)
            if fetched_pools:
                pool = self._combine_pool(pool, *fetched_pools)
                pool_index = _build_team_index(pool)

        # Final deterministic assembly for every fixture
        out: Dict[str, Dict[str, Any]] = {}
        for info in meta_list:
            cutoff = info["ko"] or datetime.now(timezone.utc)
            h_mk = info["hid"] or canon_team_keys(info["ht"])[0]
            a_mk = info["aid"] or canon_team_keys(info["at"])[0]
            h_form_id = self._resolved_team_ids.get(canon_team_keys(info["ht"])[0], info["hid"])
            a_form_id = self._resolved_team_ids.get(canon_team_keys(info["at"])[0], info["aid"])
            h_err = team_err_by_key.get(h_mk)
            a_err = team_err_by_key.get(a_mk)
            h_slice = _team_slice(pool_index, info["ht"], h_form_id)
            a_slice = _team_slice(pool_index, info["at"], a_form_id)

            h_gen = compute_independent_team_form(
                h_slice, team_name=info["ht"], team_id=h_form_id, league_id=info["lg"],
                venue=None, target_kickoff_utc=cutoff, exclude_fixture_id=info["key"],
                limit=limit, provider_error=h_err,
                freshness_unconfirmed=bool(h_err and h_mk in stale_team_keys),
            )
            h_hm = compute_independent_team_form(
                h_slice, team_name=info["ht"], team_id=h_form_id, league_id=info["lg"],
                venue="home", target_kickoff_utc=cutoff, exclude_fixture_id=info["key"],
                limit=limit, provider_error=h_err,
                freshness_unconfirmed=bool(h_err and h_mk in stale_team_keys),
            )
            h_hm_listed = compute_independent_team_form(
                h_slice, team_name=info["ht"], team_id=h_form_id, league_id=info["lg"],
                venue="home", target_kickoff_utc=cutoff, exclude_fixture_id=info["key"],
                limit=limit, provider_error=h_err,
                freshness_unconfirmed=bool(h_err and h_mk in stale_team_keys),
                include_unverified_venue=True,
            )
            a_gen = compute_independent_team_form(
                a_slice, team_name=info["at"], team_id=a_form_id, league_id=info["lg"],
                venue=None, target_kickoff_utc=cutoff, exclude_fixture_id=info["key"],
                limit=limit, provider_error=a_err,
                freshness_unconfirmed=bool(a_err and a_mk in stale_team_keys),
            )
            a_aw = compute_independent_team_form(
                a_slice, team_name=info["at"], team_id=a_form_id, league_id=info["lg"],
                venue="away", target_kickoff_utc=cutoff, exclude_fixture_id=info["key"],
                limit=limit, provider_error=a_err,
                freshness_unconfirmed=bool(a_err and a_mk in stale_team_keys),
            )
            a_aw_listed = compute_independent_team_form(
                a_slice, team_name=info["at"], team_id=a_form_id, league_id=info["lg"],
                venue="away", target_kickoff_utc=cutoff, exclude_fixture_id=info["key"],
                limit=limit, provider_error=a_err,
                freshness_unconfirmed=bool(a_err and a_mk in stale_team_keys),
                include_unverified_venue=True,
            )
            bundle = self._format_fixture_form_bundle(h_gen, h_hm, a_gen, a_aw, h_hm_listed, a_aw_listed)

            def _form_history_diag(
                team_name: str,
                requested_id: Optional[str],
                resolved_id: Optional[str],
                records: List[Dict[str, Any]],
                overall: Dict[str, Any],
                venue_form: Dict[str, Any],
            ) -> Dict[str, Any]:
                key = str(resolved_id or requested_id or canon_team_keys(team_name)[0])
                cached = (
                    self._team_history_diagnostics.get(key)
                    or self._team_history_diagnostics.get(canon_team_keys(team_name)[0])
                )
                if cached:
                    return cached
                return {
                    "provider": AUTHORITATIVE_PROVIDER,
                    "source": "persistent history cache",
                    "requested_team_id": str(requested_id or ""),
                    "resolved_team_id": str(resolved_id or requested_id or ""),
                    "seasons_checked": [],
                    "available_seasons": [],
                    "coverage_complete": overall["verified_count"] >= limit and venue_form["verified_count"] >= limit,
                    "pages_fetched": 0,
                    "raw_matches": len(records),
                    "validated_matches": len(records),
                    "error_code": None,
                    "error_message": None,
                }

            bundle["history_diagnostics"] = {
                "home": _form_history_diag(info["ht"], info["hid"], h_form_id, h_slice, h_gen, h_hm),
                "away": _form_history_diag(info["at"], info["aid"], a_form_id, a_slice, a_gen, a_aw),
            }
            out[info["key"]] = bundle

        return out

    async def get_head_to_head(
        self,
        db: Optional[AsyncSession],
        *,
        home_team: str,
        away_team: str,
        home_team_id: Optional[str] = None,
        away_team_id: Optional[str] = None,
        target_kickoff_utc: Optional[datetime] = None,
        target_external_id: Optional[str] = None,
        allow_live_fetch: bool = True,
        limit: int = 5,
    ) -> Dict[str, Any]:
        """Compute verified pre-kickoff H2H strictly from Live Football API history + optional `/h2h`."""
        cutoff = parse_to_utc_aware(target_kickoff_utc) or datetime.now(timezone.utc)
        t_ids = {str(x).strip() for x in (home_team_id, away_team_id) if str(x or "").strip()}
        db_records = await self._load_verified_db_matches(
            db, team_ids=t_ids or None, team_names={home_team, away_team}
        )
        pool = self._combine_pool(
            self._team_memory_records.get(str(home_team_id or "").strip(), []),
            self._team_memory_records.get(str(away_team_id or "").strip(), []),
            db_records,
        )

        extra_h2h_rows: List[Dict[str, Any]] = []
        mid = str(target_external_id or "").strip()
        if allow_live_fetch and mid.isdigit() and self.client.is_configured():
            cached = self._h2h_cache.get(mid)
            if cached and (time.time() - cached[0]) < 1800:
                h2h_payload = cached[1]
            else:
                res = await self.client.fetch_match_h2h(mid)
                h2h_payload = res.get("data") if res.get("success") and isinstance(res.get("data"), dict) else {}
                if h2h_payload:
                    self._h2h_cache[mid] = (time.time(), h2h_payload)
            if h2h_payload and isinstance(h2h_payload.get("h2h"), list):
                extra_h2h_rows = h2h_payload["h2h"]

        return compute_independent_h2h(
            pool,
            home_team=home_team,
            away_team=away_team,
            home_team_id=home_team_id,
            away_team_id=away_team_id,
            target_kickoff_utc=cutoff,
            exclude_fixture_id=target_external_id,
            limit=limit,
            extra_h2h_rows=extra_h2h_rows,
        )


# Shared application singleton initialized lazily
_shared_integrity_engine: Optional[TeamFormIntegrityEngine] = None


def evaluate_form_readiness(form_bundle: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Central form-readiness validation layer for the prediction engine.
    Classifies fixture form completeness into:
    - READY: both teams have 5/5 overall matches and 5/5 provider-listed matches
      in their applicable home/away role. Venue-neutral status remains separate.
    - PARTIAL: at least one dataset has fewer than 5 verified matches, including genuine short history.
    - UNAVAILABLE: a team's overall history is empty, or history is stale-unconfirmed.
    """
    bundle = form_bundle or {}
    h_gen = len(bundle.get("home_form") or [])
    h_hm_strict = len(bundle.get("home_venue_form") or [])
    h_hm_listed = len(bundle.get("home_venue_listed_form") or [])
    h_hm = h_hm_strict if h_hm_strict >= 5 else h_hm_listed
    a_gen = len(bundle.get("away_form") or [])
    a_aw_strict = len(bundle.get("away_venue_form") or [])
    a_aw_listed = len(bundle.get("away_venue_listed_form") or [])
    a_aw = a_aw_strict if a_aw_strict >= 5 else a_aw_listed
    comp = bundle.get("form_completeness") or {}

    missing_inputs: List[str] = []
    provider_errors: Dict[str, Optional[str]] = {}
    stale_unconfirmed = False

    for ds_key, cnt in (("home_overall", h_gen), ("home_home", h_hm), ("away_overall", a_gen), ("away_away", a_aw)):
        ds_comp = comp.get(ds_key) or {}
        ds_err = ds_comp.get("error_code")
        ds_ret = ds_comp.get("retrieval_status")
        if ds_err:
            provider_errors[ds_key] = ds_err
        if ds_ret == "stale_provider_error" or ds_comp.get("status") == "stale":
            stale_unconfirmed = True
            missing_inputs.append(f"{ds_key} (stale, error={ds_err})")
        elif cnt < 5:
            suffix = f", error={ds_err}" if ds_err else ""
            missing_inputs.append(f"{ds_key} ({cnt}/5{suffix})")

    verified_short_history = False

    if h_gen == 5 and h_hm == 5 and a_gen == 5 and a_aw == 5 and not stale_unconfirmed and not provider_errors:
        readiness = "READY"
        eligible = True
        readiness_reason = None
    elif stale_unconfirmed:
        readiness = "UNAVAILABLE"
        eligible = False
        readiness_reason = "STALE_FORM_UNCONFIRMED"
    elif h_gen >= 1 and a_gen >= 1:
        readiness = "PARTIAL"
        eligible = False
        readiness_reason = "FORM_PROVIDER_ERROR" if provider_errors else "PARTIAL_VERIFIED_FORM"
    else:
        readiness = "UNAVAILABLE"
        eligible = False
        readiness_reason = "FORM_PROVIDER_ERROR" if provider_errors else "MISSING_VERIFIED_FORM"

    return {
        "readiness": readiness,
        "eligible_for_prediction": eligible,
        "confidence_capped": False,
        "verified_short_history": verified_short_history,
        "readiness_reason": readiness_reason,
        "stale_unconfirmed": stale_unconfirmed,
        "partial_due_to_error": bool(provider_errors),
        "provider_errors": provider_errors,
        "missing_inputs": missing_inputs,
        "counts": {
            "home_overall": h_gen,
            "home_home": h_hm,
            "away_overall": a_gen,
            "away_away": a_aw,
        },
        "venue_scope_verified": {
            "home_home": bool(bundle.get("home_venue_scope_verified")),
            "away_away": bool(bundle.get("away_venue_scope_verified")),
        },
        "venue_role_form_basis": {
            "home_home": "verified_venue" if h_hm_strict >= 5 else ("provider_listed_home" if h_hm_listed >= 5 else "incomplete"),
            "away_away": "verified_venue" if a_aw_strict >= 5 else ("provider_listed_away" if a_aw_listed >= 5 else "incomplete"),
        },
        "provider_error_code": bundle.get("form_error_code") or (next(iter(provider_errors.values()), None)),
    }


def get_team_form_integrity_engine() -> TeamFormIntegrityEngine:
    global _shared_integrity_engine
    if _shared_integrity_engine is None:
        _shared_integrity_engine = TeamFormIntegrityEngine()
    return _shared_integrity_engine
