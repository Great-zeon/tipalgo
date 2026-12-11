# SportyMill prediction display verification

Date: 2026-12-11 (Africa/Lagos)

## Three acceptance cases

| Case | Implementation path | Local evidence | Result |
|---|---|---|---|
| Finished fixture with valid historical inputs | `format_fixture_cards_helper` permits BACKTEST only with verified pre-kickoff form and complete final score; provenance marks retrospective and not pre-match-published. Frontend renders a sourced BACKTEST probability without requiring a price and does not make it bettable. | `test_finished_eligible_fixture_shows_as_of_backtest_not_bettable` | Pass |
| Upcoming fixture with valid inputs | Existing lifecycle regression verifies ready inputs are locked before kickoff; team-form integration test verifies a complete verified form bundle can predict without bookmaker odds. | `test_pre_match_prediction_locked_after_live_and_full_time`; `test_complete_verified_fixture_can_predict_without_bookmaker_odds` | Pass |
| Missing kickoff or invalid identity | Date-only records preserve `match_date=None`. Unverified rows render as `VERIFY` diagnostics with exact validator rejection reasons and no prediction data. | `test_missing_provider_kickoff_is_not_normalized_to_midnight`; `test_missing_kickoff_fixture_is_visible_only_as_verification_diagnostic`; fixture integrity tests | Pass locally |

## Source/provenance behavior

Calendar prediction display requires status READY/BACKTEST, a positive probability, and `prediction_provenance.probability_source`. The probability source is copied from the predictor's returned `source` field. Replay output includes model version label, generation time, historical cutoff, retrospective flag, and whether it had been published pre-match. It is not represented as an original pre-match pick.

Bookmaker quotes remain separate from model output. This pass removes the frontend requirement that a quote/reference price exist before a sourced probability can display. It does not create probabilities when the model is blocked, nor assert that optional fair/reference prices are bookmaker prices.

## Visible December 11 selections

The selections named in the screenshot (Cruz Azul, Motagua, Cartaginés, Adelaide–Macarthur, Bangladesh fixtures, PSGC, Kababir) cannot be certified from the screenshot or local fixtures alone. This pass did not call providers or inspect production data. Their actual inputs, persisted/cache state, and displayed probability lineage therefore remain unproven. A non-empty provenance string is a traceability signal, not independent proof of correctness.

## Test results

- Relevant form/lifecycle/fixture validation suites: **59 passed**.
- Frontend integrity contract and JS syntax: passed.
- Full repository test suite and live provider comparison: not run.

No deployment or browser refresh is requested as verification.

## December 12 analytics display continuation

The detail page had two code-level defects that made the prediction view misleading: `/api/match-analytics` stopped with HTTP 503 when exact bookmaker prices were unavailable, and the HTML left sample competition/date/venue/team labels and sample prices visible until a response arrived. The server endpoint now uses the authoritative `main.py` fixture-card/prediction path and returns model predictions without bookmaker quotes when eligible. The page starts from the selected fixture's true names/IDs/logos and displays unavailable states for missing date, stats, or probabilities. Missing probability values are not converted to 0%.

Local verification: the combined fixture/form/analytics and updated regression subset passed **67 tests**; JS syntax, frontend data-integrity contract, Python compilation, and diff whitespace checks passed. A full-suite run before test expectation updates had 456 passed, 2 skipped, and 8 failures. Seven were obsolete assertions for the removed 503/fake-zero behaviors and were updated; their focused rerun passed. One protected `main.py` hash assertion remains incompatible with the current modified source and was not edited. No live provider responses or production UI were tested, so this proves the local code path only; it does not verify a deployed fixture or guarantee a prediction where required verified inputs are missing.
