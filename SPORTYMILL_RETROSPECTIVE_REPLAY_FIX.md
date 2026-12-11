# SportyMill retrospective prediction replay fix

Date: 2026-12-11

## Root cause

The match-card formatter blocked every fixture whose lifecycle was no longer `scheduled` / `not_started`, unless a prediction log already existed. A completed match first encountered after kickoff therefore had no visible prediction even when its fixture was eligible and its pre-kickoff form evidence was complete. That gate was designed for preventing new bets after kickoff, but it also prevented evaluation of historical fixtures.

The supplied Ecuador example has a second, independent issue: `main.py`'s competition exclusion list included `cup` but not `copa`. Thus `Ecuador - Copa` was allowed into the prediction pipeline and later displayed the misleading `FIXTURE_ALREADY_FINISHED` reason. The script's competition policy already excludes cup competitions; matching `copa` restores that intended policy.

## Changes

- Finished eligible league fixtures can now show a clearly marked `BACKTEST` replay when they have a verified final score and complete verified overall and venue form.
- Replay form is cut off strictly before the fixture kickoff, excludes the fixture itself, and does not use present-day league standings. It uses the main.py verified-form-only model path.
- Replay cards show the pick and its result for evaluation; they are not written into the pre-match prediction log and cannot be added to the bet slip. A replay is explicitly not represented as a pick published before kickoff.
- Incomplete histories, non-final scores, unconfirmed lifecycle status, and competitions excluded by `main.py` remain blocked.
- Added `copa` to the main.py exclusion keywords so the supplied Ecuador Copa fixture is categorized as ineligible under the script's existing cup policy instead of being mislabeled as a finished-fixture block.
- Updated the browser asset version so the frontend change is not hidden by cache.

## Verification

- Full suite before the final additional focused tests: 456 passed, 2 skipped. Its only failure was the expected integrated `main.py` SHA-256 pin after the code edit; the pin is updated and the pin test passes in isolation.
- Focused prediction/form suites: 44 passed.
- New focused checks: retrospective status and no bettable/log side effects; current standings are not read during historical replay; `Copa` competition exclusion. All 3 pass.
- Frontend E2E contract: 43 passed, 0 failed. Frontend data-integrity contract and JavaScript syntax checks pass.
- Live backend contract was skipped because `API_BASE_URL` was not configured. No provider calls were made, so no API credits were consumed.

## Limits

A replay for an old fixture is a present-day reconstruction using verified evidence from before kickoff. It does not prove that the same pick was calculated or displayed before kickoff at the time. The Ecuador Copa fixture in the supplied capture remains without a prediction because the authoritative main.py policy excludes cup competitions. `VERIFY` fixtures remain blocked until their lifecycle is confirmed. Odds shown for eligible picks remain model/reference odds, not bookmaker quotes.
