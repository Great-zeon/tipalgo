# SportyMill December 10 live form and prediction audit

Date checked: December 10, 2026 (Africa/Lagos). Scope: the 25 fixtures in the user's pasted page 1 and Live Football API responses fetched during this investigation.

## What the live provider returned

- The configured Live Football API credential was accepted. The `/matches?date=2026-12-10` request returned HTTP 200 and 114 provider fixtures.
- All 25 visible fixture/team pairs were matched uniquely to that date's provider slate.
- The audit fetched team history for the 50 clubs visible on the page. All 50 requests completed without provider errors. Each club had five verified overall results and five provider home/away-ordered results available.
- Provider history evidence is saved in `reports/live_december_10_page1_history_audit.json`. It records the fixture IDs, team IDs, kickoff, competition, status/score where available, and selected historical fixture IDs, dates, opponents, scores, results, competitions, and seasons. It contains no API key.

## What was wrong on the displayed page

A comparison of the pasted W/D/L rows to the provider's latest completed matches found:

- Of 36 displayed overall-form rows that contained five results, 21 matched exactly and 15 did not.
- Of 26 displayed venue-side rows that contained five results, 21 matched exactly and 5 did not. The provider does not expose neutral-ground confirmation for these records, so these are correctly labeled venue-unverified; their nominal home/away ordering is still auditable.
- The pasted page also showed incomplete rows marked `loading` after other parts of the page had rendered.

This is a real cached-form freshness/identity problem, not an exhausted-credit response. The audit records are the evidence for each comparison; entries that were incomplete on screen are not scored as mismatches.

## Main.py prediction gates

The current local SQLite database was run through `format_fixture_cards_helper` with the same live fixtures and no additional history fetch. Of 24 cards accepted by the formatter in that separate check, one scheduled senior fixture qualified for a `main.py` prediction and received a general estimated reference price. The active Chile fixture was blocked because kickoff had passed. The women's, friendly, cup, and youth cards were ineligible by script classification. Other scheduled senior cards were blocked by partial form or missing team/competition model inputs. This local run identifies the gate and is not evidence of the live Render database's exact state.

The estimated reference price is produced by `main.py`; it is not a bookmaker quote and does not enable adding a selection to the bet slip. Missing bookmaker prices should not be presented as the reason a prediction is blocked.

## Changes made

- Team-history assembly now prefers exact provider team IDs over name/short-name aliases when an ID-backed history exists. This prevents ID-less same-name legacy rows from contaminating a real club's recent form.
- The calendar client now revalidates forms whose underlying match details are absent or older than 30 minutes, even if the visible W/D/L count is already 5/5.
- On-demand hydration supports an explicit refresh for stale visible cards; it bypasses the local completeness/TTL shortcut once, then records a sync timestamp on the returned provider history.
- One pending fixture no longer suppresses prediction re-evaluation for other completed fixtures in the same hydration batch.
- Partial histories are no longer marked as successfully hydrated. The browser retries after the server cooldown and does not leave a partial count labeled `loading` indefinitely.
- Prediction cards now report the actual `main.py` gate (form incomplete, missing model input, no qualifying script pick, or already in play) instead of calling every blocked prediction a bookmaker-odds problem.
- Calendar hydration accepts the visible 25-fixture page in one batch.

## Verification

- `tests/test_team_form_integrity_engine.py` and `tests/test_phase3_phase4_hydration_and_mobile.py`: 29 passed.
- `python -m compileall` for `main.py` and `team_form_integrity_service.py`: passed.
- `node --check static/app.js`: passed.
- The full repository test suite has not yet been rerun for this change. The previous full run on the preceding release had 385 passed, 44 failed, and 1 skipped; those failures were not resolved by this work and remain a release risk until reclassified and rerun.

## Remaining deployment verification

This report and audit establish live provider data and local code behavior. A production Render response was not available in the local environment, so production deployment health and the live Render database's current prediction readiness must be confirmed after the commit deploys.
