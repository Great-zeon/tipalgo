# SportyMill Daily Fixture Feed Fix Report

**Date:** 2026-12-24
**Scope:** Initial daily-slate loading, same-date fixture consistency, and lifecycle-safe fixture delivery.

## Findings and Fixes

### Initial load versus manual refresh

The frontend's existing `loadCalendarSlate` flow in `static/app.js:6889` keeps the loading skeleton visible through evaluation/recovery and uses a request ID to discard late responses. It can retry an empty or failed same-day initial response with `refresh=1`; manual refresh also bypasses cache. This frontend behavior was preserved and exercised in a runtime test rather than removed.

The backend single-date route is `get_calendar_daily_slate` in `main.py:9870`. On a cold normal request it retrieves and formats the requested date and adjacent-date boundary data before publishing a response. Previously, an incomplete boundary lookup could be handled inconsistently with a complete refresh, allowing a partial retrieval to appear complete. `_fetch_fixtures_for_lagos_date` (`main.py:9678`) now fails closed if required retrieval is incomplete. A cold normal-request offline regression verifies an eligible slate can be returned without a manual refresh.

The code-level paths and regression tests establish that this incomplete-evaluation failure mode is addressed locally. No production request/response trace was available, so the exact response that triggered the reported production incident remains unverified.

### Same-date evaluation and publication

Several cache/publication hazards could make repeated evaluations differ:

- `_fetch_date_with_raw_cache` (`main.py:9648`) previously discarded the last successful raw provider response on refresh failure. It now preserves that data on failure while allowing a successful empty source result to invalidate it.
- The daily route previously removed the last complete response before a forced refresh had completed. It now preserves the prior completed result if refresh fails.
- Concurrent evaluations could complete out of order. `_publish_daily_slate_if_current` (`main.py:9599`) uses per-cache-key generations so only the newest-started evaluation can publish or delete the response cache entry.
- Single-date boundary and multi-day date-wave retrieval now fail closed on incomplete provider retrieval rather than publishing a partial population.
- `_daily_slate_version` (`main.py:9815`) fingerprints deduplicated provider fixture IDs, provider team IDs, UTC kickoff, lifecycle status, scores, and eligibility/readiness fields for the returned page. A genuine source or eligibility change therefore yields a distinguishable version.
- `_cached_card_is_actionable` (`main.py:9854`) revalidates cached current/future cards against kickoff and lifecycle before serving them.

The same-date offline regression checks fixture IDs, team IDs, eligibility, and slate version over normal, cached, and forced-refresh requests with unchanged source data. Separate tests cover changed fixture identity/eligibility, concurrent publication order, and preservation of complete results after incomplete refreshes.

This endpoint path did not expose provider pagination metadata. Existing UI response pagination tests cover the application response path; no claim is made that undocumented provider-side pagination is implemented.

### Fixture lifecycle

`_actionable_daily_fixture` (`main.py:9797`) and the daily route filter prevent unstarted-slate publication of live, terminal, postponed, cancelled, unconfirmed, missing-kickoff, or past-kickoff fixtures. `get_upcoming_fixtures` (`main.py:11055`) now revalidates cached fixtures and uses a five-minute cache lifetime rather than serving scheduled fixtures for up to 24 hours without checking whether kickoff has passed.

Same-date verified finished results remain available as non-bettable retrospective/backtest cards. This preserves supported historical display without treating those cards as actionable upcoming predictions. No prediction formula or probability calculation was changed.

## Changed Files

Implementation commit `4f1980c` contains only:

- `main.py` — cache-generation publication guards, preservation of the last complete slate, fail-closed partial retrieval, versioning, and lifecycle validation.
- `tests/unit/test_daily_slate_consistency.py` — offline API/cache/concurrency/lifecycle regressions.
- `tests/frontend_daily_slate_loading_check.js` — runtime test of the actual frontend loader, including cold initial recovery and stale-response protection.

The original worktree was already dirty. The fix was developed and committed in `/private/tmp/tipalgo-daily-feed-fix` on branch `codex/daily-fixture-feed-fix`; the relevant source and regression-test baselines matched the remote feature branch. No unrelated uncommitted files were copied, staged, or overwritten.

## Tests and Validation

Focused offline suite:

```text
PYTHONPATH=/Users/macos/sportymilltipalgo/tipalgo PYTHONDONTWRITEBYTECODE=1 \
  /Users/macos/sportymilltipalgo/tipalgo/.venv/bin/pytest -q \
  tests/unit/test_daily_slate_consistency.py \
  tests/unit/test_pagination_integrity.py \
  tests/unit/test_fixture_lifecycle.py \
  tests/test_audit_pipeline_regressions.py::test_africa_lagos_calendar_midnight_uk_argentina_mexico_nigeria_and_yesterday \
  tests/test_audit_pipeline_regressions.py::test_pre_match_prediction_locked_after_live_and_full_time \
  tests/test_audit_pipeline_regressions.py::test_finished_eligible_fixture_shows_as_of_backtest_not_bettable \
  tests/test_audit_pipeline_regressions.py::test_postponed_fixture_stays_blocked_after_form_hydration
```

**Result: 41 passed**, with 2 existing Pydantic deprecation warnings.

Broader API/audit regressions:

```text
PYTHONPATH=/Users/macos/sportymilltipalgo/tipalgo PYTHONDONTWRITEBYTECODE=1 \
  /Users/macos/sportymilltipalgo/tipalgo/.venv/bin/pytest -q \
  tests/test_api_only_fixtures_integrity.py tests/test_audit_pipeline_regressions.py
```

**Result: 31 passed**, with 2 existing Pydantic deprecation warnings. The historical-form test that had failed earlier in the original dirty worktree passed on the isolated worktree; no historical-form code was changed.

Frontend and integrity checks:

```text
node tests/frontend_daily_slate_loading_check.js
node tests/frontend_data_integrity_contract_check.js
node --check static/app.js
```

All passed. Python AST syntax validation and `git diff --check` also passed.

An earlier run of `TestRegressions.test_regression_010_no_finished_matches_in_upcoming` found a scheduled fixture past its kickoff in the 24-hour `/api/upcoming-fixtures` cache. The cache lifetime and cached-record lifecycle validation were corrected, and the new mocked endpoint test passes. The existing system test was not rerun after the fix because invalidating its cache can make it issue an unmocked provider request.

All new provider-facing regression tests use mocks. No live provider calls or production database were used.

## Commit, Push, and Deployment

- Implementation commit: **`4f1980c`** — `Fix daily fixture slate consistency`
- Commit contents were reviewed; only `main.py` and the two focused test files are included.
- Push: **not performed**.
- Render deployment and production health/UI verification: **not performed**.

The implementation branch is based on local commit `6af79ef`; its ancestry also contains two local label-only commits that are not on `origin/codex/sportybet-provider-integration`. Pushing the branch as-is would publish those commits too, so it was not pushed.

No Render CLI, deployment credentials, configured Render workflow, or deployment connector is available in this environment. GitHub CLI authentication alone cannot deploy this service. Consequently, production behavior and health remain unverified; an authorized Render deployment path and an approved branch ancestry are required before push/deployment and live verification.
