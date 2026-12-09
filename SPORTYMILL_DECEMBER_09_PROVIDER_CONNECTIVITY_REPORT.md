# December 9 Provider Connectivity and Credit Report

**Check date:** 2026-12-09 (Africa/Lagos)  
**Mode:** Read-only Live Football API GET requests; all response files sanitized locally.

## Connectivity result

- Provider base used: `https://live-football-api.com/api/v1`
- Authentication: Live Football API `api_key` query parameter.
- Fixture requests: HTTP 200 / `success=true`; returned 183 fixtures for Dec 9, 214 for Dec 8, and 127 for Dec 7.
- Team-history sample: HTTP 200 for Atlético Nacional (`1330`, 60 records) and Once Caldas (`1334`, 55 records).
- Expanded history retrieval: one response for each of 50 unique fixture team IDs, plus 11 targeted season responses where current-season data lacked the required five records for the card's nominal side. All returned HTTP 200, `success=true`, and matching requested team IDs.
- Request total: 64 successful read-only GET requests (3 fixture-date requests, 50 unique team responses, 11 season responses). No 401, 403, 429, malformed response, or retry occurred in this audit.
- Provider-reported remaining credits after the final request: **41,533**. The first response in this audit reported 41,596 after its request; the exact balance before that first request was not read. Credits are reported from actual provider responses, not inferred from the dashboard.

## Sanitized evidence files

- `reports/live_provider_december_09_matches_sanitized.json`
- `reports/live_provider_matches_2026-12-08_sanitized.json`
- `reports/live_provider_matches_2026-12-07_sanitized.json`
- `reports/live_provider_team_matches_*_sanitized.json`
- `reports/live_provider_team_matches_*_season_*_sanitized.json`
- `reports/december_09_fixture_manifest_sanitized.json`
- `reports/december_09_history_record_audit_sanitized.json`

No credentials, request URLs containing credentials, authorization headers, or secrets were written to these artifacts.

## Endpoint behavior and evidence limits

- `/matches?date=2026-12-09` returned 183 fixtures. The three Bolivia fixtures and Managua U19 fixture were recovered from the Dec 8 response; the same four IDs also appeared in the Dec 7 response. Calendar grouping must use match timestamps and deduplicate fixture IDs, not trust query-date membership alone.
- `/team_matches?team_id=...` returned 6–71 records in the first response depending on team. It included `available_seasons`, `season`, team/fixture IDs, competition IDs, timestamp, status and scores.
- Target fixture was present in both team-history responses for 24/25 pairs and only the away team's history for Alajuelense–Saprissa.
- Provider history records contain no venue or neutral-ground flag in this sample. Overall results can be calculated; venue-only results cannot be certified from this provider payload.
- Match-level season is not supplied on each record. The response-level season is preserved as such in the audit; it is not represented as an independently proven match season.
- No odds endpoint was queried. Live bookmaker odds remain a separate unavailable input.

## Provider request timing

The initial fixture request took about 16.6 seconds. Two sequential team-history sample requests took about 16.1 seconds total. The expanded retrieval completed in paced batches and confirmed that a page can require many team calls. The application has therefore been changed locally to fetch only each card's requested nominal side, allow higher in-flight concurrency under the existing 0.65-second pacing limit, persist each team as it completes, and bound older-season scans to two seasons for calendar hydration. Client history polling now uses progressive intervals and stops after about one minute instead of spinning for three minutes.

Regression testing also found that a team-history HTTP 403 was opening a process-wide circuit breaker. Since a 403 may apply only to that endpoint/tier, it could block unrelated team requests for two minutes. The breaker now opens globally only for explicit 401 authentication failure, missing local key, or confirmed zero-credit exhaustion; endpoint-specific ambiguous 403s remain scoped to their team request. The regression that reproduced this behavior now passes.

Verification after the correction: with a disposable SQLite database initialized from repository migrations, the focused set for team history, audit artifacts, provider configuration, and authentic fixture rendering reported **35 passed, 1 failed**. The sole focused failure is a dashboard-stat test whose migration-created test schema lacks `bet_slips.slip_code`; the changed history-engine tests all pass. The former prediction test expected a pick from a single fixture with no verified history; it now asserts the fixture renders while its prediction stays blocked. A full `pytest -q` run reported **368 passed, 54 failed, 1 skipped**. Those failures span stale fixture/database assumptions and unrelated endpoints; the full suite is not green. Python compilation, JS syntax, and `git diff --check` passed locally.

## Deployment smoke result and follow-up

Commit `74b725e` was pushed to `main`; Render health subsequently reported that exact revision with `provider=live-football-api` and a connected production database. A read-only request to `/api/calendar/daily-slate?date=2026-12-09&endpoint=all&page=1&limit=25` returned HTTP 200, `provider_status=ok`, and 183 authentic fixtures (25 on page one), proving the hosted key/provider path is functioning.

That smoke request also exposed a date-boundary defect: the time-only fixture `10177220` appeared at Dec 9 00:00 Lagos even though both provider team histories report Dec 7 23:00 UTC = Dec 8 00:00 Lagos. The `/matches?date=...` endpoint omits the date, duplicates some boundary fixtures on adjacent query dates, and supplies the UTC kickoff clock. A follow-up local change now adjusts 23:xx kickoffs to the prior UTC date before Lagos-day filtering, with a regression that proves this fixture is shown on Dec 8 and excluded from Dec 9. This follow-up has not yet been pushed or deployed.

## Isolation

These were direct read-only provider requests. No production app endpoint/database, external write endpoint, payment action, or bet action was used. Existing historical database rows were not modified. There was no deployment, commit, push, or merge.
