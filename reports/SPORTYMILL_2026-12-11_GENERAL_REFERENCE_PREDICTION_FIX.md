# General reference prediction path fix

**Date:** 2026-12-11 (Africa/Lagos)

## Root cause

The server already created general model reference prices for an eligible fixture, separate from bookmaker odds. The client still required exact, fixture-matched bookmaker quotes before it would call prediction endpoints, and it did not send the server's reference prices in those requests. That client gate contradicted the `main.py` slate response and prevented the user's requested no-bookmaker prediction path from running.

The supplied Dec 11 slate also contains only finished fixtures and fixtures marked `VERIFY`. Those are correctly prevented from receiving a new pre-match prediction: a finished event is too late and an unconfirmed lifecycle could be a delayed or already-started event. This is separate from the odds-client defect.

## Changes

- `main.py` now returns a structured `model_reference_odds` object with general prices calculated from its model data. These remain distinct from `bookmaker_odds` and are labeled estimates.
- `static/app.js` now builds prediction requests from those main.py prices when exact bookmaker quotes are absent.
- The client keeps the `main.py` eligibility/lifecycle guard. It refuses fresh predictions for finished, live, delayed, or unconfirmed fixtures.
- Sure-bet/value-screening still require exact bookmaker prices; Bet Slip actions remain unavailable without verified quotes.
- Prediction result copy now distinguishes a model reference pick from verified bookmaker value and removes the estimated-price stake suggestion.
- A blocked fixture card now shows its main.py eligibility reason instead of incorrectly presenting bookmaker odds as the cause.
- Incremented the static JS query version to invalidate cached client code.

## Verification

- First full Python run after code changes: **455 passed, 2 skipped, 1 failed**. The sole failure was the pinned SHA256 for `main.py`, which changed because of the new response field.
- Updated that test's hash to the exact current `main.py` hash. Focused rerun of the hash check and the no-bookmaker eligible-fixture contract: **2 passed**.
- Frontend integrity contract: passed.
- Frontend comprehensive check: **43 passed, 0 failed**. The live-backend HTTP portion was skipped because no local API URL was provided; sandbox policy prevented binding a local listening port.
- JavaScript syntax, Python compilation, and `git diff --check`: passed.

Two suite skips remain deliberate: the production-backup audit requires the real protected backup file, and the live provider test requires explicit opt-in. This work did not call the live sports provider or use provider credits.

## Release limits

These local tests do not prove that the currently deployed service has fresh eligible fixtures at this moment, nor that the provider's event history or scores are factually accurate. The Dec 11 events in the supplied capture cannot receive new pre-match picks now because they are finished or status-unconfirmed. A confirmed upcoming fixture with ready verified form is required to exercise a real live prediction end-to-end. No production odds have been fabricated or exposed as bookmaker quotes.
