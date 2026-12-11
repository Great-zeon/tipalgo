# SportyMill implementation fix report

Date: 2026-12-11 (Africa/Lagos)

## Scope and constraints

This pass implemented local fixes from the requested December 11 acceptance plan. It preserved the pre-existing worktree changes and reports. No provider/API requests, credit-consuming calls, production database access, commit, push, Render change, or deployment were made.

## Changes

- Model probabilities can render without bookmaker odds or model reference prices, but only when `main.py` marks the fixture READY/BACKTEST and returns a sourced positive probability. The UI no longer substitutes a missing-price message for a missing model result.
- Completed eligible fixtures carry explicit retrospective provenance and remain non-bettable. A finished fixture with incomplete form now reports the form-readiness reason ahead of the generic finished-lifecycle reason.
- Calendar payloads include provider competition identity. League grouping/filtering now keys by country plus provider competition ID, avoiding collisions where a shared internal model league code covers separate competitions.
- A date-only provider record no longer becomes an invented midnight UTC kickoff.
- Unverified provider rows remain visible as `VERIFY` diagnostics with the validator's exact rejection reasons; they have no prediction, price, score, or normalized kickoff and do not enter prediction/settlement paths.
- Script-excluded competitions now return an explicit BLOCKED/ineligible state and no synthetic zero probability. The UI prioritizes script-exclusion copy over finished-match or missing-price messaging.
- Dashboard samples, accuracy/ROI/Brier metrics, alerts, and displayed prices no longer receive the audited static prediction fallbacks. Empty/unavailable values are represented as such.
- Mexico Liga MX and Liga MX Femenil map to distinct internal competition codes.

The latest capture's Copa/women's "price unavailable" / "prediction locked" copy came from the missing exclusion-state contract: informational cards lacked an explicit prediction status, so the frontend treated them as ordinary finished fixtures with missing prices. This contract is now explicit locally.

## Verification

- Focused acceptance checks: **6 passed** (missing kickoff stays missing and shows its reason; separate Mexico competition mapping; retrospective prediction with verified form and provenance; finished fixture with missing form; valid form prediction without bookmaker odds).
- Relevant fixture lifecycle, form-integrity, and fixture-validation regression files: **59 passed**.
- `python3 -m py_compile main.py football_ingestion.py`: passed using a temporary bytecode cache path.
- `node --check static/app.js`: passed.
- `node tests/frontend_data_integrity_contract_check.js`: passed.
- `git diff --check`: passed after the final changes.

## Limits

Passing local tests does not prove the December 11 visible selections came from the deployed model, or that those fixtures and four historical form lists match provider records. No live provider response was inspected in this pass by design. The full repository suite was not run. A real provider fixture remains unverified.

No release readiness or deployment claim is made.

## December 12 continuation: analytics page defects

- Removed the analytics route's bookmaker-price 503 gate. It now resolves the provider fixture and uses `format_fixture_cards_helper` from `main.py`; if the verified fixture is absent, it returns `insufficient_data` without generating a prediction.
- Analytics detail returns provider team names/IDs/logos, only evidence-backed historical match rows, local H2H/standings when available, and the main model's returned probabilities/pick. Bookmaker odds remain null. Finished fixtures are shown as retrospective output only when their pre-kickoff model inputs are verified.
- Removed sample date, venue, team labels, 1.85/2.50 values and “Calculating” from the detail template. The page now immediately binds to the selected fixture, clears stale values, and leaves missing kickoff/probabilities unavailable instead of using today's date or 0%.
- Empty strategy output no longer claims “Standard Market Equilibrium”; it states that no verified strategy signal was returned.
- Updated legacy tests that required the removed 503 gate or synthetic zero odds/probability to assert the current API contract. The protected source hash assertion was not modified.

Verification on December 12:

- Combined fixture/form/analytics and corrected legacy regression set, run serially against the local SQLite test DB: **67 passed**.
- Frontend data-integrity contract, `node --check`, Python compile and `git diff --check`: passed.
- Full repository run before updating obsolete expectations: **456 passed, 2 skipped, 8 failed**. Seven failures were stale assertions for the retired 503 response, fake zero odds/probability, or the current backtest slip rule. Those seven tests were updated and their relevant cases passed in the 67-test rerun. The remaining `test_01_main_py_sha256_preservation` expects a fixed integrated `main.py` hash (`6f94…`) but current `main.py` has hash `aed1…`; it was left intact as a protected integrity check. The full repository suite was not rerun after those test-only expectation updates.

No live provider calls, production database access, commit, push, Render settings change, or deployment were made. Provider match accuracy and production behavior remain unverified.

## December 12 continuation: prediction-only calendar and odds independence

- Calendar cards are now filtered to fixtures for which `main.py` returned an eligible READY/BACKTEST pick, positive model probability, and probability provenance. A card cannot be toggled into view when the script has blocked it or classified it as informational.
- Removed odds checks from the frontend paths that decide whether a model result can render or settle. Missing bookmaker/reference prices now affect price display and bet-slip eligibility only.
- Kept provider fixtures from the current page in form hydration before the final display filter. If hydration returns verified inputs and `main.py` promotes the fixture, the calendar re-renders once to include the newly eligible prediction.
- Avoided history hydration for competitions explicitly excluded by `main.py`.
- Prediction cards are labeled `MAIN.PY MODEL PICK` and the confidence is labeled as model probability. The price badge handles absent reference prices without rendering `NaN`.
- The no-eligible-results message now says the provider fixtures failed the model eligibility/input checks and are hidden; it no longer invites users to inspect blocked fixtures in the prediction feed.

Verification on December 12:

- `node --check static/app.js`: passed.
- `node tests/frontend_data_integrity_contract_check.js`: passed, including assertions that eligibility is source-backed, odds-independent, and blocked fixtures cannot be toggled into the feed.
- `node tests/frontend_comprehensive_e2e_check.js`: **43 passed, 0 failed**; its live-backend check was skipped because `API_BASE_URL` was not set.
- Focused form-integrity, fixture-integrity, API-only fixture, and lifecycle tests: **65 passed**.
- `git diff --check`: passed.

No live provider calls or production verification were performed. The implementation was committed and pushed to `origin/main` as `47e88f5`; Render deployment status was not independently verified. A fixture that still lacks required verified inputs remains hidden until hydration produces evidence and `main.py` returns an eligible sourced pick; the UI does not manufacture a prediction for it.

## December 12 screenshot follow-up: ineligible rows on the homepage

The latest pasted slate contains two different cases that should not be presented as predictions:

- Paraguay Supercopa, Japan U21 J-League, Liga MX Femenil, and Japan Empress's Cup Women are explicitly excluded by the competition policy in `main.py` (the Paraguay match is also postponed).
- Guatemala Municipal–Mixco is marked `Script Inputs Incomplete`; it must remain out of the prediction feed until the verified input bundle is complete and `main.py` changes it to READY/BACKTEST.

The same pasted slate shows eligible selections for El Salvador, Trinidad and Tobago, Bolivia, New Zealand, and other competitions with estimated reference prices. That is evidence that bookmaker odds are not the reason those particular excluded/incomplete rows are blocked. The homepage predicate hides blocked/excluded rows, keeps sourced eligible picks with no odds, and allows incomplete candidates to be hydrated and reconsidered. Commit `47e88f5` has been pushed to `origin/main` for Render auto-deploy; the deployment itself was not independently verified, and no live provider request was made.
