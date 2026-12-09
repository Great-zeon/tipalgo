"""Build the Dec 9 audit from already-sanitized Live Football API responses.

This script is offline-only. It never reads provider credentials or makes requests.
"""
from __future__ import annotations

import glob
import json
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "reports"
LAGOS = ZoneInfo("Africa/Lagos")
COMPLETED = {
    "ft", "finished", "aet", "pen", "ended", "postgame", "completed",
    "full time", "full-time", "after penalties", "after extra time",
}
FIXTURE_IDS = [
    10177220, 10177221, 10177222, 10192648, 10193304, 10190748, 10190749,
    10190711, 10190712, 10197756, 10187988, 10175966, 9735500, 1205511,
    1205514, 9402583, 8762327, 9317842, 9317841, 1224627, 1224628,
    1224630, 8434879, 1238372, 1201122,
]


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def result_for(team_id: str, row: dict) -> str | None:
    home = row.get("home") or {}
    away = row.get("away") or {}
    try:
        home_score = int(home["score"])
        away_score = int(away["score"])
    except (KeyError, TypeError, ValueError):
        return None
    if str(home.get("id")) == team_id:
        team_score, opponent_score = home_score, away_score
    elif str(away.get("id")) == team_id:
        team_score, opponent_score = away_score, home_score
    else:
        return None
    return "W" if team_score > opponent_score else "L" if team_score < opponent_score else "D"


def record_evidence(row: dict, team_id: str, season: str, included: bool, reason: str) -> dict:
    home = row.get("home") or {}
    away = row.get("away") or {}
    timestamp = int(row["timestamp"])
    utc_dt = datetime.fromtimestamp(timestamp, timezone.utc)
    result = result_for(team_id, row)
    team_is_home = str(home.get("id")) == team_id
    own_score = home.get("score") if team_is_home else away.get("score")
    opp_score = away.get("score") if team_is_home else home.get("score")
    league = row.get("league") if isinstance(row.get("league"), dict) else {}
    return {
        "fixture_id": str(row.get("id") or ""),
        "home_team_id": str(home.get("id") or ""),
        "away_team_id": str(away.get("id") or ""),
        "home_team": home.get("name"),
        "away_team": away.get("name"),
        "competition_id": str(league.get("id") or ""),
        "competition": league.get("name"),
        "country": league.get("country"),
        "provider_response_season": season or None,
        "match_season": row.get("season") or league.get("season"),
        "kickoff_utc": utc_dt.isoformat(),
        "africa_lagos": utc_dt.astimezone(LAGOS).isoformat(),
        "africa_lagos_date": utc_dt.astimezone(LAGOS).date().isoformat(),
        "status": row.get("status"),
        "score": f"{home.get('score')}-{away.get('score')}",
        "team_perspective_score": f"{own_score}-{opp_score}",
        "team_result": result,
        "team_side_in_match": "home" if team_is_home else "away",
        "venue": None,
        "is_neutral": None,
        "venue_evidence": "Provider team_matches record contains no venue or neutral-ground field.",
        "source": "Live Football API /team_matches; sanitized local response cache",
        "included": included,
        "inclusion_exclusion_reason": reason,
    }


def load_team_history(team_id: str) -> tuple[dict[str, dict], dict[str, str]]:
    paths = [REPORTS / f"live_provider_team_matches_{team_id}_sanitized.json"]
    paths += [Path(p) for p in sorted(glob.glob(str(REPORTS / f"live_provider_team_matches_{team_id}_season_*_sanitized.json")))]
    by_id: dict[str, dict] = {}
    season_by_id: dict[str, str] = {}
    for path in paths:
        if not path.exists():
            continue
        payload = read_json(path)
        data = payload.get("data") or {}
        if str(data.get("team_id")) != team_id:
            raise ValueError(f"Team identity mismatch in {path.name}")
        season = str(data.get("season") or "")
        for row in data.get("matches") or []:
            fixture_id = str(row.get("id") or "")
            if fixture_id and fixture_id not in by_id:
                by_id[fixture_id] = row
                season_by_id[fixture_id] = season
    return by_id, season_by_id


def main() -> None:
    manifest = read_json(REPORTS / "december_09_fixture_manifest_sanitized.json")
    by_fixture = {int(row["fixture_id"]): row for row in manifest}
    if set(FIXTURE_IDS) - set(by_fixture):
        raise ValueError("Fixture manifest does not contain all 25 expected provider IDs")

    histories: dict[str, tuple[dict[str, dict], dict[str, str]]] = {}
    for fixture in manifest:
        for team_id in (fixture["home_team_id"], fixture["away_team_id"]):
            if team_id not in histories:
                histories[team_id] = load_team_history(team_id)

    audit_fixtures = []
    for fixture_id in FIXTURE_IDS:
        fixture = by_fixture[fixture_id]
        fid = str(fixture_id)
        home_id, away_id = fixture["home_team_id"], fixture["away_team_id"]
        home_rows, home_seasons = histories[home_id]
        away_rows, away_seasons = histories[away_id]
        target_records = []
        if fid in home_rows:
            target_records.append((home_rows[fid], home_seasons.get(fid, ""), home_id))
        if fid in away_rows:
            target_records.append((away_rows[fid], away_seasons.get(fid, ""), away_id))

        target_timestamp = None
        target_timestamp_source = None
        if target_records:
            target_timestamp = int(target_records[0][0]["timestamp"])
            target_timestamp_source = "team_matches target fixture record timestamp"
        else:
            # /matches returns a UTC response date and HH:MM; record-level
            # history did not include this fixture for either side.
            date_part = fixture.get("root_response_date")
            hour, minute = map(int, fixture["provider_kickoff"].split(":"))
            dt = datetime.fromisoformat(date_part).replace(tzinfo=timezone.utc)
            target_timestamp = int(dt.timestamp()) + hour * 3600 + minute * 60
            target_timestamp_source = "matches response date + kickoff (UTC); target absent from both team histories"
        target_utc = datetime.fromtimestamp(target_timestamp, timezone.utc)

        target_identity_checks = []
        for record, season, requested_team_id in target_records:
            home = record.get("home") or {}
            away = record.get("away") or {}
            target_identity_checks.append({
                "requested_team_id": requested_team_id,
                "returned_fixture_id": str(record.get("id")),
                "returned_home_team_id": str(home.get("id") or ""),
                "returned_away_team_id": str(away.get("id") or ""),
                "returned_competition_id": str((record.get("league") or {}).get("id") or ""),
                "returned_status": record.get("status"),
                "returned_timestamp": record.get("timestamp"),
                "response_season": season,
                "identity_matches_fixture_feed": (
                    str(record.get("id")) == fid
                    and str(home.get("id")) == home_id
                    and str(away.get("id")) == away_id
                    and str((record.get("league") or {}).get("id")) == str(fixture["competition_id"])
                ),
            })

        def valid_before(rows_by_id: dict[str, dict], seasons_by_id: dict[str, str], team_id: str):
            valid = []
            for row_id, row in rows_by_id.items():
                status = str(row.get("status") or "").strip().lower()
                if status not in COMPLETED:
                    continue
                if row_id == fid:
                    continue
                if not row.get("timestamp") or int(row["timestamp"]) >= target_timestamp:
                    continue
                if result_for(team_id, row) is None:
                    continue
                valid.append((int(row["timestamp"]), row, seasons_by_id.get(row_id, "")))
            return sorted(valid, key=lambda item: item[0], reverse=True)

        def collection(rows_by_id: dict[str, dict], seasons_by_id: dict[str, str], team_id: str, venue: str | None):
            valid = valid_before(rows_by_id, seasons_by_id, team_id)
            if venue is not None:
                valid = [
                    item for item in valid
                    if str(((item[1].get(venue) or {}).get("id"))) == team_id
                ]
            selected = valid[:5]
            selected_records = [
                record_evidence(row, team_id, season, True,
                                "Newest qualifying completed record before target kickoff; exact team ID and score validated.")
                for _, row, season in selected
            ]
            sequence = "".join(row["team_result"] for row in selected_records)
            if venue is None:
                return {
                    "status": "complete" if len(selected_records) == 5 else "insufficient_provider_records",
                    "sequence_newest_first": sequence,
                    "records": selected_records,
                    "candidate_records": [],
                }
            candidates = [
                record_evidence(row, team_id, season, False,
                                "Nominal home/away ordering matches, but venue/neutral status is absent; excluded from verified venue collection.")
                for _, row, season in selected
            ]
            return {
                "status": "blocked_unknown_neutral_status",
                "sequence_newest_first": None,
                "records": [],
                "candidate_sequence_newest_first": sequence,
                "candidate_records": candidates,
                "provider_listed_count": len(candidates),
                "verified_count": 0,
            }

        home_overall = collection(home_rows, home_seasons, home_id, None)
        home_home = collection(home_rows, home_seasons, home_id, "home")
        away_overall = collection(away_rows, away_seasons, away_id, None)
        away_away = collection(away_rows, away_seasons, away_id, "away")

        audit_fixtures.append({
            "fixture_id": fid,
            "country": fixture["country"],
            "competition": fixture["competition"],
            "competition_id": str(fixture["competition_id"]),
            "week": fixture.get("week"),
            "home_team": fixture["home_team"],
            "home_team_id": home_id,
            "away_team": fixture["away_team"],
            "away_team_id": away_id,
            "target_kickoff_utc": target_utc.isoformat(),
            "target_kickoff_africa_lagos": target_utc.astimezone(LAGOS).isoformat(),
            "target_kickoff_africa_lagos_date": target_utc.astimezone(LAGOS).date().isoformat(),
            "target_timestamp_source": target_timestamp_source,
            "status": fixture["status"],
            "score": f"{fixture.get('home_score')}-{fixture.get('away_score')}",
            "target_fixture_present_in_home_team_history": fid in home_rows,
            "target_fixture_present_in_away_team_history": fid in away_rows,
            "target_history_identity_checks": target_identity_checks,
            "provider_neutral_ground_field_available": any(
                any(k in row for k in ("is_neutral", "neutral", "venue_neutral", "venue"))
                for row in list(home_rows.values())[:20] + list(away_rows.values())[:20]
            ),
            "collections": {
                "home_overall": home_overall,
                "home_home": home_home,
                "away_overall": away_overall,
                "away_away": away_away,
            },
            "sportymill_displayed_sequences": "Not present in the local source payload; cannot compare symbols.",
        })

    output = {
        "audit_date": "2026-12-09",
        "timezone": "Africa/Lagos",
        "provider": "Live Football API",
        "request_mode": "read-only; sanitized response files; no database writes",
        "fixture_count": len(audit_fixtures),
        "fixture_history_target_presence": {
            "both_team_histories": sum(x["target_fixture_present_in_home_team_history"] and x["target_fixture_present_in_away_team_history"] for x in audit_fixtures),
            "one_team_history_only": sum(x["target_fixture_present_in_home_team_history"] != x["target_fixture_present_in_away_team_history"] for x in audit_fixtures),
            "neither_team_history": sum(not x["target_fixture_present_in_home_team_history"] and not x["target_fixture_present_in_away_team_history"] for x in audit_fixtures),
        },
        "venue_evidence": "Provider /team_matches payloads in this sample omit venue and neutral-ground status; no venue-specific record is certified.",
        "fixtures": audit_fixtures,
    }
    path = REPORTS / "december_09_history_record_audit_sanitized.json"
    path.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"WROTE={path.relative_to(ROOT)} FIXTURES={len(audit_fixtures)} TARGET_BOTH={output['fixture_history_target_presence']['both_team_histories']} TARGET_ONE={output['fixture_history_target_presence']['one_team_history_only']} TARGET_NEITHER={output['fixture_history_target_presence']['neither_team_history']}")
    for fixture in audit_fixtures:
        c = fixture["collections"]
        print(
            fixture["fixture_id"], fixture["home_team"], "-", fixture["away_team"],
            "H", c["home_overall"]["sequence_newest_first"],
            "HH", c["home_home"].get("candidate_sequence_newest_first"),
            "A", c["away_overall"]["sequence_newest_first"],
            "AA", c["away_away"].get("candidate_sequence_newest_first"),
            "nominal_counts", c["home_home"]["provider_listed_count"], c["away_away"]["provider_listed_count"],
        )


if __name__ == "__main__":
    main()
