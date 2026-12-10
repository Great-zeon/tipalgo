# SportyMill prediction pipeline diagnostic

**Audit date:** 2026-12-10 (Africa/Lagos)  
**Scope:** local `main.py` path and saved Dec 10 provider audit. No production calls, database writes, deployment, commit, or push were made for this pass.

## Finding

The model probability path does not mathematically require bookmaker odds. In `PredictorService.get_probabilities` (`main.py`, around line 2484), probabilities are built from league-table/model inputs and verified form. The advanced predictor can incorporate odds when supplied, and the online-learning path only blends market probabilities when `market_odds` exists. Thus odds absence should not be a universal block on model probabilities.

Price-based features still require real prices. The expected-value/value screener, underdog-trap and similar endpoint-specific picks use implied probability or price thresholds; they must not be represented as available without an actual matched quote. A model probability or fair price is not a bookmaker price and cannot authorize a priced bet slip.

## Exact card gate

For the calendar card formatter (`format_fixture_cards_helper`, around line 8280), a card is prediction-ready only when all these checks pass:

1. The fixture is not synthetic and is accepted by the script's competition eligibility rules.
2. Model inputs are available; a fallback probability calculation blocks the card.
3. Form readiness is `READY` and `eligible_for_prediction` is true. This gate remains strict; partial/unverified form is not promoted.
4. The normalized lifecycle is confirmed pre-match (`scheduled` or `not_started`).
5. A pre-kickoff locked prediction may be restored for that same fixture under the existing lock rules.

Before this local patch, a missing bookmaker price was not itself an explicit `is_card_blocked` condition in this formatter. However, hard-coded internal fallback prices were used in edge-derived endpoint qualification and the card's price provenance was misleading. Separately, `q_eps` being empty could leave the card without a usable model outcome. This pass removes fallback edges from price qualification, requires actual supplied prices for price-dependent endpoint qualifiers, and supplies a clearly marked model-only most-likely outcome when no endpoint qualifies. The readiness, fixture, and script eligibility checks remain intact.

The “general odds” path present in this formatter is not a live/general-market feed: absent provider prices, `main.py` sets fixed internal constants (2.10 / 3.25 / 3.40). Those constants are not grounded to a particular fixture or market. Treating them as real odds would invent prices, so this patch does not expose them. It calculates model fair odds from model probability instead.

## Local changes in this pass

- No-odds cards restore the previous general/default and formula-derived prices as `estimated_reference`, labeled “Generalized estimated reference; not a bookmaker quote.” These estimates are display-only and do not qualify value/EV endpoints or enable bet slips. A no-qualified-endpoint model lean uses a separate `model_fair` calculation; bookmaker odds remain unavailable.
- A model-only lean is emitted when the model is ready but no script endpoint qualifies; it is marked `qualified: false` and `prediction_kind: model_only`, so it is not misrepresented as a qualified endpoint pick.
- Price-dependent qualifications require provider prices; odds-independent model thresholds no longer require a fabricated edge.
- Price provenance is separated into `estimated_reference`, `model_fair`, and `provider_reference`; no estimate is labeled a verified bookmaker quote.
- Added explicit `fixture_status` to card payloads for frontend lifecycle rendering.

## Acceptance state

| Case | Expected | Local code/test evidence |
|---|---|---|
| Complete verified form, no bookmaker odds | Model probabilities/pick can be returned; fair price labeled model-only | Focused no-bookmaker card test passes |
| Partial or unverified form | Prediction stays blocked | Existing strict readiness gate preserved; focused regression module passes |
| No bookmaker price | EV/value and price-based recommendation endpoints unavailable | Regression asserts price-dependent endpoint IDs are not qualified |
| Finished match | Prediction locked; lifecycle rendered finished | Lifecycle alias tests pass; no live browser verification |
| Model standings/input missing | Prediction blocked with model-input reason | Existing gate preserved; live production state not checked |

## Limits / remaining work

- “Model prediction can run without odds” does not imply every fixture is eligible. Form readiness, competition rules, kickoff state, team identity and required standings/model inputs still apply.
- The previous December 10 production smoke in the older audit is historical evidence only, not validation of this local patch or current Render state.
- The local model-only lean requires a real `READY` model path. This patch does not manufacture missing history, standings, fixtures or league eligibility.
- No deployment or production verification was performed, so the live site cannot be claimed fixed.

## Verification

- Focused hydration/prediction/lifecycle/audit run before the final metadata wording adjustment: **43 passed**, 2 pre-existing Pydantic deprecation warnings. After that final adjustment, a narrower directly affected run passed **39 tests** with the same warnings.
- `.venv/bin/python -m compileall -q main.py football_ingestion.py`: passed.
- `node --check static/app.js`: passed.
- Isolated full repository suite before the latest fixes: **421 passed, 33 failed, 1 skipped** in 511 seconds. It exposed the legacy `authorized_devices.device_fingerprint NOT NULL` insert failure; migration 004 now rebuilds that table additively and its legacy/current insert test passes. Several regression expectations and ledger checks were also corrected against current response contracts and the preserved 437-row audit export. The suite has not been rerun after these changes. Missing historical fixture/backup expectations remain unresolved; no data-integrity gate was weakened.
