# SportyMill fixture lifecycle audit

**Audit date:** 2026-12-10 (Africa/Lagos)  
**Status:** local normalization and frontend changes made; no production/browser run.

## Confirmed defect

The prior UI branch for completed/in-play prediction locks used a fixed `settledOddsBadge: 'In Play'` for both lifecycle states. Thus a finished fixture could display a final score and “In Play” at the same time. The frontend also tested only exact `finished` and `live` strings in the match card, while provider aliases could include `full_time`, `completed`, `postgame`, or textual half/extra-time states.

## Local repair

- Server lifecycle normalization in `resolve_fixture_lifecycle_state` (`main.py`, around line 7698) canonicalizes whitespace/hyphens and recognizes final aliases (`full_time`, `completed`, `postgame`, after extra time/penalties) and in-progress aliases (first/second half, halftime, extra time, penalties, in-play).
- `LiveFixtureItem` (`football_ingestion.py`, around line 311) maps final/live aliases consistently for both structured and string statuses.
- Cards expose explicit `fixture_status` independent of `odds_status` and `prediction_status`.
- Frontend lifecycle display consumes `fixture_status` first. Finished matches display “Match Finished”, “Final result recorded”, and “Finished”; active fixtures display “Match In Play” / “In Play”.
- Prediction lifecycle gate remains pre-match only. No odds or prediction state is used to infer match lifecycle.

## Tests

Parameterized tests cover final aliases including `full_time`, hyphen/space variants, `STATUS_FULL_TIME`, `completed`, `postgame`, after-extra-time, and after-penalties, plus active aliases including first-half, second-half, halftime, extra-time and penalty shootout. The lifecycle/calendar checks passed within focused suites. The last full repository run before the latest fixes was **421 passed, 33 failed, 1 skipped**; it has not been rerun since the device schema migration fix.

## Remaining lifecycle risks

- Unit tests validate normalization and provider-item construction, not the rendered browser card in a live deployment.
- No conflicting two-provider status policy was added. The current app's fixture source is authoritative; if providers disagree, the system should represent a conflict explicitly rather than silently pick a market status.
- Existing timezone conversion remains stored/displayed as UTC and Africa/Lagos per the prior audit, but the saved Dec 10 provider audit's `kickoff_utc` field is `null` for these fixture rows. The provider's displayed kickoff strings alone do not establish an unambiguous UTC instant. This is an unresolved audit-data limitation.
- The last isolated full repository run before the latest fixes recorded 33 failures; it has not been rerun since the device schema migration fix.

## Release state

Local only. No commit, push, deployment, Render change, or production database update.
