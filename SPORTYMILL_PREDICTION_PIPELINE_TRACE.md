# SportyMill prediction pipeline trace

**Audit date:** 2026-12-11 (Africa/Lagos)
**Source revision:** `062ec6ac4e70d78b7d5bc6e2d2c3012dbc8c821c` (`codex/sportymill-preview-handoff`)
**Scope:** local source and saved artifacts only; no live provider/API call in this pass.

## Trace from fixture feed to card

1. `/api/calendar/daily-slate` fetches the requested day's fixtures via `FootballDataService`, normalizes/validates fixture records, and formats a paginated result. In the normal calendar path, `format_fixture_cards_helper(..., allow_live_form_fetch=False)` uses the local verified form store rather than holding up the response for synchronous history calls. Source: `main.py` around `get_calendar_daily_slate` (~9671) and `format_fixture_cards_helper` (~8416).
2. The formatter calls `TeamFormIntegrityEngine.hydrate_fixtures_batch` for the fixture list, with the fixture kickoff as the cutoff and the target fixture excluded. It looks up a prior PredictionLog lock by exact provider fixture ID, normalizes lifecycle and identity, and excludes disallowed competitions before prediction logic.
3. A usable model input requires an accepted fixture, exact team IDs/identity where available, an allowed competition, a normalized kickoff/lifecycle, and sufficient completed provider-verified form. The predictor receives the four form bundles, the fixture IDs, kickoff cutoff, and no live history fetch. Finished fixtures disable current standings to avoid post-match leakage.
4. Missing provider bookmaker prices do not inherently stop the model: the code uses generalized internal reference prices for calculation, labels these as estimated/model references, and does not label them bookmaker quotes or permit a bet-slip action without verified odds. This is confirmed by source code, not a proof that any particular fixture passed prediction.
5. A finished fixture can be marked `BACKTEST` only if final score is verified, model fallback is false, and form readiness is complete/eligible. Otherwise it is marked blocked. The displayed reason selection prioritizes lifecycle reasons, so `FIXTURE_ALREADY_FINISHED` can mask the other missing readiness inputs. Source: `main.py` around 9205–9451.
6. The browser renders `READY` and `BACKTEST` predictions. `BACKTEST` is marked retrospective and non-bettable; bookmaker prices remain separately gated. Source: `static/app.js` around 4236–4240 and 4520–4524.

## Asynchronous form hydration

The browser finds incomplete/stale visible cards and calls `/api/calendar/hydrate-forms` in batches of 25. The endpoint immediately reads local form data and returns `pending_fixtures`; a background job repairs gaps from a bundled verified snapshot, then may refresh history through the configured provider. The browser polls pending jobs and renders the returned prediction updates. Source: `static/app.js` around 3830–3995 and `main.py` around 10020–10250.

The code documents the intended fast cached-first design. It does not by itself prove that the production worker completed, that a background refresh succeeded, that the app and API are the same deployed revision, or that history records are accurate. Repeated retries are constrained by process-local cooldown maps, so restarts can change retry behavior.

## Observed failure path and exact limits

The latest supplied screenshot text shows a finished eligible league fixture with `Prediction blocked: FIXTURE_ALREADY_FINISHED`. Saved provider evidence for Motagua–Marathón (fixture ID `10197122`) has fixture identity/team IDs and saved form records, but `kickoff_utc` is null and target score is null because the audit captured pre-kickoff state. It cannot be replayed end-to-end from saved artifacts alone. The local `tipalgo.db` has no target fixture or PredictionLog row for ID `10197122`, and several of the audit's history fixture IDs are absent from the database. The API had no saved raw target fixture payload from which to recover kickoff.

The minimum evidence needed to identify the next concrete gate for that exact target is a sanitized provider fixture payload containing ID, team IDs, competition ID, UTC kickoff, lifecycle/status, and final score, plus the deployed response's `prediction_status`, `readiness_reason`, `form_readiness`, and `history_diagnostics`. The current screenshot does not include those response fields. Without them it is not possible to claim the blocker is odds, nor to select a safe code correction.

## Prediction gates (as implemented)

| Gate | Source evidence | Meaning |
|---|---|---|
| Fixture identity/verification | `validate_and_normalize_fixture` and formatter | Unverified fixture rows are omitted/blocked. |
| Competition policy | `is_excluded_competition` and competition classifier | Excluded competitions are informational and have no picks. Cup/women/youth policies are deliberate in current script. |
| Lifecycle | normalized status, kickoff boundary, prediction lock | Finished fixtures should not receive a new pre-match bet; eligible completed fixtures can receive retrospective `BACKTEST`. |
| Historical form readiness | `evaluate_form_readiness` and integrity engine | The required overall and home/away role histories must be complete and verified enough under the current policy. |
| Model output | `PredictorService.get_probabilities` | Exceptions or known fallback signatures zero out probabilities and make the card ineligible. |
| Odds | `has_provider_odds`, estimated model references, UI bet-slip checks | Missing bookmaker odds are distinct from model probability; odds should not be asserted as the current blocker without response evidence. |

## Evidence labels

- **Confirmed by source code:** The call sequence and gates above.
- **Confirmed by automated tests:** Focused synthetic/mock checks listed in `SPORTYMILL_CORE_RECOVERY_TEST_REPORT.md`.
- **Confirmed using saved provider data:** The saved Motagua–Marathón fixture identity and four provider history arrays in `reports/live_december_10_page1_history_audit.json`.
- **Confirmed using a live provider:** No new live provider check was made in this pass.
- **Confirmed in deployed application:** Prior-session deployment/API observations are in the baseline report. Current screenshot is user-supplied and conflicts with those prior observations.
- **Unknown:** The exact runtime gate and model output for the fixture shown in the current screenshot.

## Follow-up display correction (local, not deployed)

After reviewing the refreshed capture, `static/app.js` was adjusted in both list and grid card renderers: when `main.py` marks a competition `exhibition_no_tips`, the UI preserves the informational/excluded state instead of replacing it with “Model reference price unavailable.” `node --check static/app.js` and `git diff --check` pass. This is a local presentation correction only; the main.py competition policy was not changed, no provider call was made, and the change has not been committed or deployed.
