# SportyMill current remediation status

**Updated:** 2026-12-08 (Africa/Lagos)  
**Workspace:** `Great-zeon/tipalgo`  
**Release state:** commit `d1d7676` deployed; Render health confirmed healthy

This file is the handoff note for any AI or developer continuing this work. Read it together with `SPORTYMILL_FULL_FUNCTIONAL_AUDIT_2026-12-03.md` and the owner supplied grievance list at `~/.codex/attachments/50893039-c319-4f03-ab9c-1d40d8e6bc06/Pasted text.txt` when available.

## User's objective

Resolve the 16 grievances in the supplied list before release. Priority requirements:

- Last-five General, Home-only, and Away-only history must come from independently filtered, verified completed fixtures. Never fill missing history with a made-up W/D/L sequence.
- Each prediction must use an actual bookmaker price for its exact fixture, market, selection, and line. A 1X2 quote cannot stand in for Double Chance, totals, cards, corners, or another market. Keep provider, bookmaker, fixture ID, market ID, line, price, and observed time with each quote.
- All 33 model endpoints must be independently checked against their intended contract and return either that endpoint's correctly typed result or a clear unavailable/error response. No cross-market substitution and no blank screen.
- Pre-kickoff prediction, probability, and price must remain immutable after kickoff/results.
- Calendar dates/statuses, page navigation, responsiveness, Bestslip, contact form, domain, and boot/loading time must be accepted against the supplied list.

## Changes made in this local remediation

- Removed the fabricated five-result streak shown when a history request returns no rows. The hero now says `No verified history`; invalid result symbols are ignored.
- Removed the static Home/Over/Double-Chance recommendation cards and their invented prices/probabilities. The panel now explains that exact bookmaker prices are unavailable.
- Removed generated fallback odds from the single-match frontend request builder. It now accepts a quote only when the quote includes provider, bookmaker, market ID, observation time, and the active provider fixture ID.
- Added a client-side guard that blocks prediction calls when those exact-market quotes are absent or incomplete. Missing history/odds is shown as an error state, not replaced with demo data.
- Bestslip adds from the banker/value screens now require a quote with provider/bookmaker/market/time provenance; they no longer substitute 1.45 or 1.85.
- Double Chance and Strong Home Double Chance request models now require their own market quote(s). Their model edge, stake, and returned odds use those DC quote(s), not an estimate derived from 1X2. Request fixtures in the 33-endpoint tests were updated accordingly.
- Removed `sure-bet`'s automatic derivation of 1X/X2 prices from Home/Draw/Away prices.
- Explicitly blocked `correct-score`, `corners-1x2`, `team-to-score`, `accumulator`, and `batch-scan` from the single-match endpoint panel because their selected bookmaker quote is not yet passed through to the backend result correctly.
- The legacy Match Analytics route now returns HTTP 503 with an explicit reason rather than rendering generated model prices as bookmaker prices.

## Verification so far

- `node --check` passed for `static/app.js`, `tests/frontend_comprehensive_e2e_check.js`, and `tests/frontend_data_integrity_contract_check.js`.
- `node tests/frontend_data_integrity_contract_check.js` passed. It checks that empty history is not fabricated, no hardcoded 1X2 odds remain in the request builder, DC has independent quote fields, all 33 UI endpoints are listed, and each is exact-market mapped or explicitly blocked.
- `python3 -m py_compile` targeting temporary bytecode files passed for `main.py`, `team_form_integrity_service.py`, and changed Python test files.
- `git diff --check` passed.
- Installed the pinned project requirements from `requirements.txt` into the ignored local `.venv`.
- Focused Python checks passed: 4 passed, 41 deselected, covering the 33-endpoint contract, independent endpoint calls, venue-isolated form, double-chance pricing, and prematch prediction locking. Two Pydantic deprecation warnings remain.
- The full suite has not been run against this remediation. Earlier baseline full-suite result from the prior audit was 348 passed / 57 failed; that is not a validation of this remediation.
- Do not use the workspace `tipalgo.db` for tests. Use a disposable, migrated database under `/private/tmp`.

## Confirmed external blocker: there is no bookmaker odds feed

The active Live Football API fixture provider does not supply bookmaker odds. Production calendar responses previously showed `odds_status: unavailable`, null 1X2 odds, and no endpoint-market quotes. The current code cannot provide genuine odds for the 33 endpoints until a licensed odds source is selected/configured and tested against target leagues/bookmakers. The fixture provider's team-history endpoint is separate from an odds feed.

Do not claim the system is ready or that all 33 actionable priced picks work until there is a real provider sample with exact market coverage and provenance. If a market is not available for a fixture, return an explicit unavailable state and omit its price/Bet Slip action.

## Work still needed

1. Choose and configure an odds provider that covers target leagues and exact endpoint markets; implement fixture ID reconciliation and quote storage/provenance. Do not place provider credentials in Git or browser JavaScript.
2. Finish wiring all 33 endpoint payloads to their exact market quote keys. Current frontend quote checks cover the principal paths; audit every path in `state.allEndpoints`, including batch scan and accumulator, for exact market mapping and schema output.
3. Review all model probability fallbacks and non-calendar recommendation routes. Any unavailable verified history/model input must return a typed unavailable response; no hardcoded probabilities or bookmaker-like prices.
4. Independently test each endpoint's required fields, response schema, endpoint identity, price provenance, and missing-input behavior using deterministic provider fixtures. Add regression cases for a Home Win quote of 1.43 and a distinct 1X quote of 1.12, proving each endpoint returns its own input quote.
5. Test the complete form retrieval/card/UI path against known provider history for a named team: exact last five overall, exact last five home-only/away-only, sorted by kickoff, completed-only, before target kickoff, and no cross-team/competition collisions.
6. Verify prediction locking around kickoff/result using saved before/after API and DB snapshots.
7. Exercise Bestslip add/remove/validate/save/reload on desktop and mobile; determine and fix the reported freeze.
8. Re-run contact form validation and calendar past/future/timezone tests.
9. Measure cold boot separately from warm response time. Render service plan/start behavior and custom domain/DNS/SSL need owner/service access; `sportymill.com` and `www.sportymill.com` returned 403 in the prior check.
10. Run the full suite on a fresh migrated disposable DB; triage every failure. Then use a real browser to test rendered user flows. Commit `d1d7676` is pushed and Render `/health` reports `status: ok`, commit `d1d7676`, database connected. Verify the live UI in a browser before treating user flows as accepted.

## Important implementation notes

- `team_form_integrity_service.py::compute_independent_team_form` already filters overall/home/away separately, excludes matches at or after kickoff, and uses completed verified records. `get_fixture_forms` builds four separate datasets. Existing unit test `test_home_away_venue_isolation_and_perspective` passed in the previous audit. Preserve these strict filters; do not relax readiness to fill five slots.
- The screenshot's history rows need comparison with their expandable match-level proof (opponent, score, date, competition, fixture ID) before deciding that they duplicate. The code should continue to show verified counts for partial history.
- Production deploy, custom-domain DNS, odds-provider account setup, and Render plan changes require access to those external systems. They have not been performed.
