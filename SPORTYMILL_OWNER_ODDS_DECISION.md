# SportyMill Owner Decision: Odds Coverage

**Date:** 9 December 2026  
**Purpose:** Decide whether to buy broader odds coverage or evaluate another provider.

## Current approach

The user reports that the SportMonks free plan covers only five leagues and a limited set of data. The calendar will therefore stop requesting SportMonks odds for now. Predictions can use `main.py`'s general estimated reference prices after the script's fixture, competition, form, model-input, and lifecycle checks pass. These estimates are not bookmaker prices, will be labeled as estimates, and cannot be used to add a selection to the Bet Slip or calculate profit returns.

The exact fixture and last-five histories remain grounded in Live Football API records. Missing or incomplete history must remain visible as incomplete; the app must not fabricate results to make a prediction eligible. Finished, unconfirmed, youth, women's, cup, friendly, or otherwise script-ineligible fixtures remain subject to the existing `main.py` eligibility rules.

## Decision requested

1. Are you willing to pay for a SportMonks plan that confirms odds access for the leagues SportyMill needs, with pre-match markets and bookmaker coverage?
2. If not, may the team compare other providers for league coverage, historical results, odds markets, price freshness, and total cost before choosing one?
3. Until that choice is made, do you approve estimated reference prices for model display while keeping bookmaker-priced betting slips and profit/ROI figures disabled?

## Evidence and limits

- The five-league limitation is based on the user's account observation; no live SportMonks request was made in this work.
- One provider's 1X2 feed would not automatically supply the exact prices required by all 33 prediction endpoints (for example totals, BTTS, cards, and corners).
- This report does not recommend a replacement vendor. Coverage, market availability, permitted use, latency, and cost need to be checked against the leagues and endpoints SportyMill actually supports.
