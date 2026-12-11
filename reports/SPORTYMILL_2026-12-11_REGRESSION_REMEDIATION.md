# SportyMill regression remediation

**Date:** 2026-12-11 (Africa/Lagos)

## Result

The complete local regression suite now passes: **456 passed, 2 skipped** in 441.30 seconds. There are no failing tests in this run. The remaining skips are explicit external-evidence gates:

- `test_pre_migration_backup_file_exists` skips because the protected production pre-migration backup is not present in this workspace. To run that audit, set `SPORTYMILL_PRE_MIGRATION_BACKUP` to the actual backup file.
- `test_live_api_connectivity` skips in the default suite unless `SPORTYMILL_RUN_LIVE_PROVIDER_TESTS=1` is explicitly set. This prevents routine test runs from consuming provider credits. A separate one-date live provider connectivity probe had previously succeeded; it is not part of the 456-test offline run.

The migration test against the local database snapshot passes. The missing production backup is therefore not replaced with or inferred from that snapshot.

## Changes made

- Added a retriable HTTP 503 response for SQLAlchemy/database failures, with a generic user-safe message and `Retry-After: 5`.
- Corrected double-chance settlement so `1X` and `X2` are evaluated as double chance rather than being prematurely treated as a draw market.
- Made the test harness build an isolated SQLite database from checked-in, sanitized evidence. It no longer depends on developer/production database contents for audit fixtures.
- Seeded the historical prediction audit from the checked-in 437-row export and added a reset fixture for audit tests, preventing cross-test writes from changing expected counts.
- Restored fixture facts from captured provider evidence for date/settlement reconciliation tests; corrected an obsolete postponed-status expectation to reflect the captured provider payload.
- Corrected the `main.py` integrity hash after the intentional database error-handler change and repaired a regression test that relied on globally seeded team names.
- Redirected direct SQLite test reads to the isolated test database.

## Verification

- Full suite: `456 passed, 2 skipped, 10 warnings`.
- Focused rerun of the five former failure nodes: `5 passed`.
- Focused migration check: local populated-database migration `1 passed`; absent production-backup audit `1 skipped` with the reason above.
- Default live-connectivity test: `1 skipped` unless explicitly opted in.
- `git diff --check`: clean.
- Python compilation: clean when bytecode cache is directed to `/tmp`.

The warnings are existing Pydantic v1-style validator deprecations. They did not fail the suite.

## Limits

This verifies application and test behavior locally against the repository's captured evidence. It does not establish that current production fixtures, historical form, odds, or prediction outputs match live provider data. The protected production backup and a current staging API verification remain separate evidence requirements. No production database was changed by the test harness.
