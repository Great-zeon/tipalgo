# SportyMill Verified Form Prediction Fix — 2026-12-10

## What the live investigation found

The deployed calendar returned authentic Live Football API fixtures and complete five-match form bundles for most of the tested 25-card slate after history hydration. Before this fix, many cards still showed `Prediction blocked: MISSING_STANDINGS_OR_MODEL_INPUTS`. The prediction path required a `LeagueTable` row even when the required provider-verified overall and home/away match records were already present. This was a server-side model-input gate, not an odds-provider or Render API-key failure.

The same live sample included one postponed fixture. Its status was preserved through form hydration and it remained blocked, which is correct. Finished and in-play fixtures also remain ineligible for new pre-match predictions.

## Change

`main.py` now has a constrained form-only calculation for competitions without a standings table. It runs only when:

- all four five-match sets are prediction-ready (home team overall, home team at home, away team overall, away team away);
- each of those sets has five score-bearing, completed match records;
- the existing competition and fixture lifecycle gates permit prediction.

The fallback calculates outcome probabilities from the verified W/D/L form and expected goals from those matches' scores. It does not infer league positions, use odds to invent team strength, or treat model estimates as bookmaker quotes. It marks confidence as capped. Incomplete data remains blocked. Generalized reference odds remain estimates and are never labeled as live bookmaker prices or used to unlock a bet slip.

## Verification

- New focused regression: complete verified form with no standings returns normalized model probabilities; four venue records instead of five still raises the missing-data error.
- Lifecycle regression coverage remains included; postponed/live/finished fixtures stay blocked.
- Focused run after the change: **4 passed** (new form fallback, `main.py` hash guard, lifecycle and hydration cases).
- Full isolated repository suite: **434 passed, 23 failed, 1 skipped** in about 472 seconds. It is not green. Failures were reviewed: most depend on November historical rows/backup snapshots missing from the local test DB, old prediction-ledger totals not seeded into the isolated DB, or provider calls blocked by the test environment. The remaining legacy direct-endpoint assertion also expects the prior 422 behavior. No integrity assertions were weakened.
- JavaScript syntax and `git diff --check` pass.

## Deployment and live verification

- Commit `f996c64` was pushed to `main` and Render's public status page changed from `f2175a8` to `f996c64`.
- Live slate request returned 25 cards and `provider_status: ok` (`Retrieved 191 authentic fixtures from provider`).
- Normal form hydration with `refresh_history: false` returned 25 form and prediction records. Result: **23 READY, 1 BLOCKED, 1 INELIGIBLE**. The blocked card was the postponed fixture (`Kudrivka vs Shakhtar`, reason `FIXTURE_POSTPONED`). The ineligible card was a youth fixture, consistent with the competition eligibility filter.
- All 23 READY cards had five completed score-bearing records in each of the four datasets (team overall, team at home, opponent overall, opponent away); each role-specific record's home/away team ID matched the relevant club. The two incomplete venue datasets were on the ineligible youth fixture, which received no prediction.
- The live cards marked the default price as `estimated_reference`, as intended. No bookmaker quote was returned or enabled.
- The selected date was `2026-12-11` in the Lagos-local calendar. The provider response supplied `2026-12-11T00:00:00Z` for the first fixture; the server exposes its converted `time_wat` field. For fixtures where a provider supplies only a placeholder/uncertain kickoff, the display remains subject to provider confirmation.

This verifies the deployed data-to-prediction path for the sampled page, not every competition/date. The historical records came from Live Football API and were checked for team identity, venue side, completion status, scores, and count; they were not independently cross-checked against a second source. The full regression suite remains non-green, as detailed above.
