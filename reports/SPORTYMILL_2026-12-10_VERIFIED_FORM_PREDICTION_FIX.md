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

## Release status

The preceding deployment was `f2175a8`; this form-only model change is local and must be committed/pushed to `main` before Render can deploy it. After deployment, verify the server health/commit and exercise a small current slate via the calendar and normal form hydration. Measure `prediction_status` and `readiness_reason` after hydration; do not count the initial `PENDING` response as a failure or success. Expected behavior is a prediction for eligible cards with complete verified history, an explicit ineligible state for unsupported competitions, and a block for incomplete history or non-upcoming fixture status.

This fix does not establish that every displayed historical score has been independently audited against a second source, and it does not provide bookmaker odds. Those remain separate verification/commercial decisions.
