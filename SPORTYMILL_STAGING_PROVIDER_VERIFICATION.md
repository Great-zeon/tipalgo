# Controlled Staging Provider Verification

**Status:** Procedure prepared; not executed. Local preflight safeguards do not authorize or make provider requests.

## Isolation requirements

1. This procedure's implemented safeguards cover Live Football API only. Sportmonks verification is not implemented or authorized here; do not configure or use a Sportmonks token for this stage.
2. Use a disposable local database copy under `/private/tmp` with the test schema/migrations. Set `DATABASE_PATH` to that copy and confirm the resolved database path before running any command that writes.
3. For Live Football API, allow only `https://live-football-api.com/api/v1` as the configured host. Abort if the resolved host differs. Live-provider tests require both `SPORTYMILL_RUN_LIVE_PROVIDER_TESTS=1` and `SPORTYMILL_STAGING_LIVE_REQUESTS=1`; do not set either until a separate live-request authorization is given.
4. Never set a production app URL, production database URL, Render credential, or production provider key. Do not run migrations or calendar refreshes against any shared or hosted database.

## Live Football API form evidence

1. Select one real, upcoming fixture whose home and away teams and kickoff can be checked against their league's official schedule. Save its exact provider fixture ID, both provider team IDs, competition ID, season, raw kickoff timestamp/timezone and lifecycle status.
2. Fetch `/team_matches` for each exact team ID with the selected season where supported. Record the request path, page count, provider credit/count response, and response timestamp. Keep requests within the staging account's published quota; stop on 401, 403, 429, malformed pages, or a changing team/competition identity.
3. Save the raw JSON responses to a local audit artifact after removing API keys, authorization headers, and unrelated personal data. Do not log query strings containing credentials.
4. For each of the five selected matches per team, reconcile provider fixture ID, both team IDs, competition ID/name, season, kickoff UTC, lifecycle status, final score, venue/neutral status, and team-perspective W/D/L with an official competition/club result source. Independently compute the five symbols from the score and compare them to the UI drawer.
5. Verify all four collections (home overall, home-only, away overall, away-only) contain five distinct completed fixtures strictly before the target kickoff. Confirm delayed, postponed, abandoned, live, duplicate, neutral and post-kickoff matches are excluded from the appropriate collection. If the provider gives no reliable venue/neutral field, label venue-scoped form unverified and keep prediction eligibility blocked.

## Sportmonks odds evidence

1. Confirm a dedicated staging base URL and token with the account owner; do not infer a staging host from the production token or product UI. Abort if only production credentials/host are available.
2. Request odds for the same exact fixture only. Record provider fixture ID mapping, bookmaker, market ID/name, selection, line/handicap, decimal price, observed-at timestamp, and suspended/active state. Compare the event identity and kickoff to the official fixture record.
3. Redact secrets before saving sanitized response evidence. Do not make bets or invoke any write endpoint. No live price should be shown as current if stale or suspended.

## Exit criteria

- Reproducible raw provider payloads and official-source links prove fixture identity and all ten five-match histories.
- The displayed results equal independently calculated score-perspective results; venue and neutral classification is supported by provider evidence.
- An upcoming fixture cannot remain eligible after its start time or after the provider marks it live/finished/postponed.
- Provider errors and quota exhaustion return transparent unavailable states without synthetic history or odds.
- Focused and full regression suites pass against a disposable sanitized database. Every failure in the previous full run is either fixed or explicitly demonstrated to be an obsolete, data-specific test fixture, without weakening integrity requirements.

## Evidence limitations

The provider's [published documentation](https://www.live-football-api.com/docs) says `/team_matches` returns fixtures/results by team and optional season, returns `available_seasons`, and costs one credit per call. Its documented response does not include venue or neutral-ground status. This procedure still requires an actual controlled staging response before any provider coverage, neutral-ground, season-traversal, or latency claim is made. Sportmonks staging access and a confirmed staging odds endpoint are also prerequisites. This procedure is not production authorization.
