# SportyMill Release Readiness Report

**As of:** 2026-12-08 (Africa/Lagos)  
**Local base revision:** `60a06e3`  
**Release decision:** **NOT READY — no deployment approval**

## Implemented locally

- Removed the embedded fallback football API credential; no configured key leaves the provider unconfigured.
- Live connectivity tests require explicit `SPORTYMILL_RUN_LIVE_PROVIDER_TESTS=1` opt-in.
- Preserved season/competition/country provenance through the history cache and evidence drawer.
- Added form audit states: `READY`, `PARTIAL`, `PROVIDER_ERROR`, `EMPTY`, `STALE`.
- Form proof includes provider fixture/team IDs, competition, season, kickoff, score, result and venue details when present.
- Prediction eligibility requires five verified matches in all four form collections.
- Venue form requires explicit `is_neutral=false`; neutral and unknown rows are excluded. The documented Live Football API history example omits venue status, so venue readiness correctly stays blocked where that evidence is missing.
- Prepared isolated staging instructions in [SPORTYMILL_STAGING_PROVIDER_VERIFICATION.md](SPORTYMILL_STAGING_PROVIDER_VERIFICATION.md).

## Verification completed

- Focused command against a disposable snapshot DB: **34 passed, 2 warnings**.
- Full suite against the same disposable snapshot after an isolated index repair: **361 passed, 47 failed, 1 skipped, 10 warnings**. It is not clean. The detailed per-test register is in [SPORTYMILL_FULL_REGRESSION_STABILIZATION_REPORT.md](SPORTYMILL_FULL_REGRESSION_STABILIZATION_REPORT.md).
- The disposable DB's full integrity check found missing entries in two prediction-log indexes; `REINDEX` was run only on the disposable copy and the subsequent full integrity check passed. The source workspace database was not touched.
- The Atlético–Vasco stored snapshot calculates overall form as Atlético `D-L-D-D-L` and Vasco `L-W-W-W-W`. Official sources confirm the scores, but this does not establish provider ID mapping or timestamp normalization.
- Independent official-source audit found **nine kickoff discrepancies**: eight of the ten selected historical rows plus target fixture `879552` are stored 24 hours after official kickoff. Two selected history rows match. The provider snapshot omitted the original timestamp string/timezone, so the cause cannot yet be isolated and no rows were modified. The selected neutral final (`1388261`) also cannot be counted as a home-venue result.
- No staging API requests were made. No staging credentials were supplied.

## Release blockers

1. Trace the historical timestamp discrepancy from original provider response through normalization and persistence. Do not apply blanket date shifts.
2. Independently reconcile provider fixture/team IDs and all underlying history records. Current saved payloads do not include raw identity/timestamp/venue evidence.
3. Obtain reliable venue/neutral evidence for venue-specific form. Keep prediction eligibility blocked without it.
4. Resolve all **47 full-suite failures** with sourced, isolated fixture datasets, accurate offline provider mocks, corrected contracts where justified, and fixes for confirmed application defects. Preserve every integrity assertion.
5. Reconcile the observed calendar date/lifecycle issues and prove completed, live and postponed fixtures cannot appear as eligible upcoming opportunities.
6. After local regression closure, perform the prepared staging procedure with dedicated staging credentials and record real provider responses, quotas, latency, error handling and odds provenance. This remains a separate authorized milestone.

Live odds are not the only remaining issue. Historical correctness, timestamp integrity, venue evidence, lifecycle behavior, provider staging and broad regression are unresolved.

## Scope boundary

Changes remain local and uncommitted. No production database, production endpoint, Render setting, migration, commit, push or deployment was accessed or changed. Tests used only the disposable copy under `/private/tmp`. The index repair changed that disposable test copy only.
