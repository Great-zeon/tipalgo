# SportyMill dashboard and alerts audit

**Audit date:** 2026-12-11 (Africa/Lagos)
**Scope:** local code path tracing only; no production/API call in this pass.

## Dashboard statistics

`static/app.js::loadDashboardStats()` calls `GET /api/dashboard/stats` when the dashboard overview pane opens and consumes the response when `status === "success"`. It maps response fields into the dashboard counters. This confirms the endpoint is wired in source; it does not establish the current deployed response.

The backend route has material data-quality issues in source:

| Displayed field | Source / issue in `main.py` near 10494–10685 |
|---|---|
| Playable matches and scheduled/live/finished split | Calls the live fixture fetch helper for today's Lagos date and categorizes returned status strings. This field depends on a provider request and its status normalization. |
| Total predictions | Counts PredictionLog rows whose source classification is accepted; not the count of all model-ready cards today. |
| Model precision | Computes wins / settled rows when any exist; when there are none, hardcodes `78.4%`. This is not measured accuracy. |
| Brier score | Computes over settled rows; when none exist, hardcodes `0.215`. This is not measured calibration. |
| Average edge | Response hardcodes `+8.2%`; it is not derived in this route. |
| Sample fixtures on exception | Fallback builds `{home} Win` picks and `55%` probabilities from raw fixtures. That fallback is synthetic presentation data, not a model response. |
| Sample fixture defaults in normal path | Missing recommendation fields can fall back to home-win labels, home odds, and `60` probability. These defaults can make a missing model value look like a prediction. |
| Leagues tracked | Uses fixture league count when available, otherwise static `LEAGUE_METADATA` length. |
| User bankroll/tier when no user | Defaults to `1,000,000` bankroll and `pro`. |

Therefore the dashboard route is not a clean factual health/accuracy source. A visible count or precision figure may be a fallback rather than measured provider/model performance. The dashboard has a source-code issue even if the API request succeeds.

## Notification alerts

`static/app.js::updateLiveModelNotifications(matches)` derives notification cards from the browser's match objects. This is a local transformation, not a dedicated alert API:

- It can synthesize “SURE BANKER” and “HIGH VALUE” labels from `prob_pct`/`edge` thresholds.
- It substitutes odds `1.20`, `1.75`, `1.85`, or `1.50` when odds are absent.
- It substitutes probability 88 or 65, edge 5%, generic league names, and claims such as “verified schedule matchup” / “live form records” when fields are missing.
- Its fallback loop can create alerts for matches without an actual model tip, using labels like `Match Pick` and default 65% probability.
- Saved slip activity is sourced from browser localStorage, which is user-local rather than server-confirmed.
- The function returns without clearing old state when there are no matches/alerts; a previous alert list can persist in state.

These behaviors are confirmed by source code and can produce confident but unsupported alert copy. They should not be used as evidence that an actual prediction or odds quote exists.

## Error handling and frontend behavior

Dashboard stats sets `dashStatsLoaded` only after a successful response. The excerpted catch/failure behavior was not fully audited end-to-end in this pass. Form hydration catches errors and logs a console warning, then schedules retries; cards may remain in loading state while background hydration is pending. This code path is documented in `static/app.js` around 3830–3995.

## Conclusion

- **Endpoint invocation and frontend consumption:** Confirmed by local source.
- **Live/deployed endpoint response:** Not verified in this pass.
- **Displayed dashboard precision/edge:** Not trustworthy when the hardcoded empty-data fallbacks are active.
- **Notification authenticity:** Not guaranteed; source contains hardcoded odds/probability fallbacks and synthetic alert copy.
- **User-visible discrepancy:** The current pasted fixture report does not include dashboard or notification contents, so exact live figures are unknown.

No implementation changes were made under the audit-only instruction. Minimum correction is to suppress metric/alert claims whenever the underlying field is absent, return explicit unavailable/insufficient-sample states from the API, and ensure alerts are built only from actual main.py model output with separately labeled odds provenance.
