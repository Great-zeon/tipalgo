# SportMonks Odds Integration

**Status:** Implemented locally; mocked tests pass. A live provider response and production deployment have not yet been verified in this report.

## Authority and data flow

- `main.py` remains authoritative for fixture identity, league eligibility, model probabilities, endpoint qualification, readiness, and whether a prediction can be shown.
- Live Football API continues to supply calendar fixtures and fixture IDs. SportMonks is used only as a price source.
- `sportmonks_odds.py` requests the SportMonks v3 fixture date range and its participants, league, and odds, using `SPORTMONKS_API_TOKEN` from the server environment.
- The adapter matches provider fixtures on normalized home team, away team, competition name, and kickoff within ten minutes. It rejects missing or ambiguous matches.
- A usable price requires a complete Home/Draw/Away set from one bookmaker and one market, with fresh, active prices. The quote stores both the primary fixture ID and the separate SportMonks fixture ID.
- Calendar predictions are exposed only when their selected outcome maps to the corresponding verified 1X2 quote and all existing `main.py` form, competition, model-input, and lifecycle gates pass. Other market endpoints remain blocked until their own exact provider market is integrated.
- The calendar JSON reports provider status in `odds_provider`; missing quotes never fall back to calculated prices.

## Configuration

Set `SPORTMONKS_API_TOKEN` in the Render web service environment and redeploy. Optional settings are `SPORTMONKS_BOOKMAKER_NAME` to restrict to one bookmaker and `SPORTMONKS_MAX_ODDS_AGE_SECONDS` (default six hours). Never print the token in logs or diagnostics.

## Verification performed

- Five offline unit tests cover fixture identity and ambiguity, fresh complete 1X2 prices, stale/missing/mismatched prices, provider denial, separate provider fixture IDs, and exact prediction-to-outcome selection.
- Calendar fixture integrity subset: 6 passed (the pre-existing dashboard stats test was excluded because the local SQLite database lacks `bet_slips.slip_code`).
- Combined relevant run: 11 passed, one excluded local-schema test. The wider attempted run also had a pre-existing form test failure: mocked histories yield four home-only matches while the assertion expects five.
- Python compilation, `node --check static/app.js`, and `git diff --check` passed.
- No live SportMonks request was made, so token validity, odds entitlement, league coverage, and live response schema remain unverified. HTTP 401/403/429 and provider failures fail closed with explicit status.

## Limitations

This initial integration supports pre-match full-time 1X2 only. It does not supply odds for totals, both-teams-to-score, double chance, half-time, cards, corners, or other markets. Those remain ineligible unless their own market, line, bookmaker, fixture identity, and freshness are verified. Live access depends on the SportMonks account plan and the Render token setting being correct.
