# SportyMill — Phase 1 & Phase 2 Independent Verification Report

**Date:** 2026-12-03  
**Scope:** Local-only verification of Phase 1 (Database Migrations & Append-Only Provenance) and Phase 2 (Prediction Integrity, Fallback Removal & 33-Endpoint Readiness Contracts). No production database, Render environment, or deployment changes were made.

## Verdict: `CONDITIONALLY READY — EXPLICIT GAPS REMAIN`

Phase 1 and Phase 2 prediction-integrity, append-only versioning, and SQLite migration requirements are verified and passing locally (**21 passed, 0 failed** across the Phase 1/2, audit pipeline, and readiness suites). However, **live PostgreSQL engine execution is `NOT EXECUTED`** locally because no `psql`, `pg_ctl`, or `docker` binary is available on this machine and `DATABASE_URL` / `TEST_DATABASE_URL` are unset.

---

## 1. Regression Tests Resolved

Both legacy regression failures in `tests/test_audit_pipeline_regressions.py` were updated to reflect the new strict readiness contract without weakening integrity rules:

- **`test_independent_general_home_away_form_never_duplicated`**:
  - Still verifies that general (`5/5`), home (`3/5`), and away (`3/5`) forms are independently retrieved and never duplicated.
  - Updated to assert that `3/5` venue form is `PARTIAL` and therefore `BLOCKED` (`prediction_status == "BLOCKED"`, `odds is None`, `prob_pct is None`) while preserving `bookmaker_odds` (`1.43`) and all 33 `endpoint_tips` keys.
- **`test_pre_match_prediction_locked_after_live_and_full_time`**:
  - Verifies that an incomplete-data fixture (`3/5` venue form) is `BLOCKED` and **not** locked (`prediction_locked is False`).
  - Verifies that a genuinely `READY` fixture (`5/5` overall, home, and away) is `READY`, locks pre-match into `PredictionLog`, and retains its locked pick, odds, and probability after `LIVE` and `FT` settlement.

---

## 2. Append-Only `PredictionLog` & `PredictionEvaluationEvent` Integrity

Code-path inspection of `main.py` confirms:
- **`PredictionEvaluationEvent`**: Strictly append-only (`insert_versioned_prediction_log` only). Zero `UPDATE` or `DELETE` paths exist.
- **`PredictionLog`**:
  - `insert_versioned_prediction_log` refuses any `readiness_state != "READY"`, never mutates existing rows, links `parent_prediction_id` to the prior evaluation, and retries `IntegrityError` (up to 5 attempts) against partial unique index `uq_prediction_logs_eval_seq` on `(provider_fixture_id, endpoint, model_version, evaluation_seq) WHERE provider_fixture_id IS NOT NULL AND readiness_state = 'READY'`.
  - Settlement paths (`persist_and_settle_verified_cards` and background settlement) only update settlement fields (`outcome`, `actual_home_score`, `actual_away_score`, `unit_return`, `settled_at`, `processed`, `feedback_notes`) and never mutate `fixture_json`, `raw_probs_json`, `market_probs_json`, `confidence_percent`, `input_provenance_json`, `evaluation_seq`, or `parent_prediction_id`.

---

## 3. All 33 Endpoint Readiness Contracts (Positive & Negative)

Verified in `tests/test_phase1_phase2_integrity_and_migrations.py`:
- **Negative (`BLOCKED`):** All 33 endpoints in `ENDPOINT_READINESS_CONTRACTS` return `prediction_status == "BLOCKED"`, `probability is None`, `odds is None`, `model_fair_odds is None`, and a non-empty `readiness_reason` when required inputs are missing.
- **Positive (`READY`):** All 33 endpoints return `None` (authorized) from `evaluate_endpoint_readiness(...)` when their contract-required inputs are present.
- **Specialized & Short-History:** `corners_1x2` is authorized when `home_corners_avg` / `away_corners_avg` and standings are present even if `overall_form` is `UNAVAILABLE`; `evaluate_form_readiness` distinguishes `partial_genuine` (genuinely new team, `READY` with `verified_short_history=True`) from `partial_provider_error` (`PARTIAL` / `BLOCKED`).

---

## 4. PostgreSQL Verification Status

- **Executed:** SQLAlchemy PostgreSQL DDL compilation across all `Base.metadata` tables and `001`/`003` PostgreSQL DDL statements (`test_postgres_ddl_compilation_and_migration_statements` — PASSED).
- **`NOT EXECUTED`:** Fresh PostgreSQL database migration, populated PostgreSQL upgrade, rollback/re-upgrade, live partial unique index creation, foreign-key/constraint enforcement, and concurrent inserts against a running PostgreSQL server (no local `psql`/`pg_ctl`/`docker` binary available).

---

## 5. Test Execution Summary

- **Command:** `.venv/bin/pytest tests/test_phase1_phase2_integrity_and_migrations.py tests/test_audit_pipeline_regressions.py tests/test_prediction_readiness_and_recency.py -q`
- **Result:** **21 passed, 0 failed, 0 skipped** (in `9.74s`).
- **Not Executed:** Live PostgreSQL integration tests (see Section 4).

**Next Step:** Awaiting explicit user review and authorization before proceeding to Phase 3 / Phase 4 or live PostgreSQL staging verification.
