# SportyMill fixture time and identity report

Date: 2026-12-11 (Africa/Lagos)

## Changes made

- A provider date without a valid kickoff clock is no longer normalized to midnight UTC. The fixture timestamp remains absent rather than shifting the apparent date/time in Africa/Lagos.
- Calendar cards now carry `provider_competition_id` alongside the model league code.
- Calendar competition grouping/filtering uses country and provider competition ID, falling back to country plus internal league ID/name only when the provider ID is absent.
- `map_league_to_code` separates Mexico's Liga MX and Liga MX Femenil internal codes.
- Finished fixtures still use provider lifecycle status. Odds availability is not used as a lifecycle input; completed fixtures with eligible, strictly pre-kickoff data may be retrospective backtests.
- Provider rows rejected by fixture validation are shown only as `VERIFY` diagnostics with exact rejection reasons and cannot be predicted or settled.
- Script-excluded competition cards carry a blocked reason and no probability/price; the frontend no longer treats them as price failures or locked predictions.

## Verification

- `test_missing_provider_kickoff_is_not_normalized_to_midnight`: passed.
- `test_missing_kickoff_fixture_is_visible_only_as_verification_diagnostic`: passed.
- `test_mexico_womens_and_mens_competitions_have_distinct_codes`: passed.
- Africa/Lagos date-boundary and lifecycle tests in `tests/test_audit_pipeline_regressions.py`: passed as part of the 59-test relevant run.
- `git diff --check`, Python compile, JavaScript syntax check: passed.

## Remaining identity/time gaps

- `validate_and_normalize_fixture` rejects records missing authentic fixture/team/competition/kickoff data. Those records now appear only as `VERIFY` diagnostics with validator rejection reasons; the display does not make them verified.
- The provider's original timezone and timestamp, season, team identifiers, and lifecycle for the screenshot's specific fixtures were not re-fetched or checked in this pass. No external request was made.
- Provider competition ID prevents frontend grouping collisions only when that ID is populated and faithfully belongs to the fixture. The screenshot's Cruz Azul/Guadalajara competition assignment cannot be independently confirmed without the underlying provider fixture record.

No production or deployment changes were made.
