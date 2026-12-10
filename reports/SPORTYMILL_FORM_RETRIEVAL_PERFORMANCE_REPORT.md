# SportyMill form retrieval and performance report

**Audit date:** 2026-12-10 (Africa/Lagos)  
**Evidence:** code path inspection, saved `reports/live_december_10_page1_history_audit.json`, and local read-only calculation benchmark. No live provider requests were made during this pass.

## Confirmed retrieval design

- Calendar hydration groups work by unique team keys and reuses team history across fixtures (`TeamFormIntegrityEngine.hydrate_fixtures_batch`, `team_form_integrity_service.py` around line 2247).
- Concurrent provider work is bounded with `asyncio.Semaphore(10)`; in-flight requests are keyed and shared to avoid duplicate simultaneous history syncs (around lines 2442–2476).
- API pacing is global and approximately 0.65 seconds between Live Football API calls, around 1.5 requests/second (around lines 837–855). That pacing is below the configured two-requests-per-second ceiling but creates a cold-cache latency floor.
- Team history follows provider pagination and may search fallback seasons until the required overall and venue-role samples can be established. Therefore a cold miss can take much longer than the calendar request. Bounded concurrency does not remove provider pagination or global pacing delays.
- The browser renders calendar cards before all history hydration necessarily completes. This explains visible per-card loading states and uneven completion. The prior live audit observed initial partial/loading states; this pass did not measure a fresh live request.

## Saved Dec 10 evidence

The previous saved provider audit reports 25 visible fixture/team pairs matched uniquely to the provider's Dec 10 slate, and histories were fetched for the 50 displayed teams. Each had five provider results in overall form and five in the provider's home/away-role collection. This proves that the saved provider response contained records; it does not prove the live page displayed the same cache version or that nominal role means neutral-ground-verified home/away status.

Comparing saved screenshot form against the provider audit: among displayed rows with five overall results, 21/36 matched and 15/36 differed. Among rows with five venue-role results, 21/26 matched and 5/26 differed. Rows still displaying “loading” were excluded from these mismatch counts. This is evidence of stale/wrong displayed form, not merely slow animation. Example: Atlético Nacional's screenshot overall form was `D-W-D-D-D`; the saved provider history was `L-D-D-W-D`. Once Caldas' screenshot was `L-L-D-D-D`; provider history was `L-W-L-L-D`.

For the provider-side collection, neutral-ground/venue verification is separate and not guaranteed by the saved evidence. The UI and confidence/readiness logic must continue distinguishing `home_venue_listed` / `away_venue_listed` from a verified venue scope.

## Local compute-only benchmark

A prior local read-only benchmark used saved records for 50 teams and 252 provider-verified match rows, calculating 600 form bundles in memory:

| Metric | Result |
|---|---:|
| p50 | 0.737 ms |
| p95 | 1.470 ms |
| max | 5.051 ms |
| Provider calls / DB writes | 0 / 0 |

This isolates in-memory form calculation only. It excludes database reads, HTTP latency, provider pagination/rate pacing, application cold start and browser rendering. It cannot support a claim that live retrieval is fast.

## Changes / next performance actions

This pass did not make a speculative timeout increase or relax readiness. The existing batch deduplication, bounded concurrency and single-flight behavior were verified in code and exercised by the focused hydration suite. To resolve the observed inconsistency, the next required evidence is a sanitized end-to-end trace with per-team cache hit/miss, provider request/page counts, DB read time, fetch time, and completion time, then compare each returned history against current provider fixture IDs. That instrumentation is not yet implemented in this pass.

Do not solve the latency by substituting incomplete or unverified histories. A first-load progressive UI can show cached verified rows while clearly marking uncached teams as loading/provider-error, but the prediction gate must wait for readiness.

## Verification

Focused hydration, history, lifecycle, migration, and route-contract tests passed (85 tests), plus targeted device/session and ledger tests. The last complete isolated repository run before the latest fixes finished **421 passed, 33 failed, 1 skipped** (511 seconds); see the prediction diagnostic for failure groups. Local deterministic performance tests seed the route cache and do not call the provider. No live latency measurement or provider credit consumption occurred in this pass.
