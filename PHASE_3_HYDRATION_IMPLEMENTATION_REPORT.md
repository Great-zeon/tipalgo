# SportyMill — Phase 3 Form Hydration & Prediction Re-Evaluation Report

**Date:** 2026-12-03  
**Scope:** Local-only implementation of Phase 3 (Single-Flight Request Coalescing, Bounded Concurrency, Post-Hydration Prediction Re-Evaluation). No production database, Render environment, or deployment changes were made.

## 1. Changes Implemented

1. **Single-Flight Request Coalescing & Bounded Concurrency (`team_form_integrity_service.py`):**
   - Added `self._inflight_syncs` keyed by `(team_key, force_refresh)` in `TeamFormIntegrityEngine.__init__` and `hydrate_fixtures_batch` so concurrent hydration requests for the same team share the same in-flight task rather than firing duplicate upstream API requests.
   - Increased batch hydration concurrency from `asyncio.Semaphore(1)` to `asyncio.Semaphore(3)` while preserving circuit-breaker and HTTP `429` `Retry-After` protections.
2. **Post-Hydration Prediction Re-Evaluation (`main.py` — `POST /api/calendar/hydrate-forms`):**
   - After `hydrate_fixtures_batch` completes, `hydrate_calendar_fixture_forms` now re-evaluates the hydrated fixtures via `format_fixture_cards_helper(..., allow_live_form_fetch=False)` and returns a `predictions` map alongside `forms` containing `top_tip`, `endpoint_tips`, `tips`, `prediction_status`, `readiness_reason`, `model_probability`, `model_fair_odds`, `top_prob`, `prediction_eligible`, `prediction_locked`, and `form_readiness`.
3. **Frontend Full Card Re-Render (`static/app.js`):**
   - Updated the `hydrate-forms` response handler in `static/app.js` to apply `res.predictions[eid]` onto each fixture object and re-render the full card (`renderEmployerMatchCard(m)`), ensuring the displayed prediction, probability, fair odds, and readiness state update immediately after hydration rather than leaving stale `BLOCKED` or obsolete picks.

## 2. Automated Test Results

- **`tests/test_phase3_phase4_hydration_and_mobile.py`:** **3 passed, 0 failed** (`2.25s`, mocked provider).
  - `test_single_flight_coalescing_prevents_duplicate_team_sync`: verified 2 concurrent `hydrate_fixtures_batch` calls for the same fixture trigger only 2 upstream team syncs (1 per unique team), not 4.
  - `test_hydrate_forms_returns_re_evaluated_predictions`: verified `POST /api/calendar/hydrate-forms` returns both `forms` and `predictions` with `form_readiness.readiness == "READY"`.

## 3. Remaining Risks & Unverified Behavior

- **Live Provider End-to-End Browser Flow:** Tested locally with mocked provider responses; live Render / live API end-to-end hydration latency was not re-tested in production (per local-only boundary).
- **PostgreSQL Runtime Gap:** Remains open from Phase 1/2 until a live PostgreSQL instance is available.
