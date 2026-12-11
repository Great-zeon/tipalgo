# SportyMill core prediction recovery — baseline

**Baseline captured:** 2026-12-11 (Africa/Lagos)
**Purpose:** Freeze the state before recovery analysis or application-code edits.

## Repository state

- Branch: `codex/sportymill-preview-handoff`
- HEAD: `062ec6ac4e70d78b7d5bc6e2d2c3012dbc8c821c`
- HEAD subject: `Show retrospective predictions for eligible finished fixtures`
- Worktree: clean at baseline (`git status --short` returned no entries).
- No application files have been edited in this recovery pass.

## Deployment evidence already available

In the preceding session, the production `/health` response reported commit `062ec6a`, environment `production`, and connected database. The deployed root HTML referenced `/static/app.js?v=168`; that JavaScript asset contained the retrospective replay UI. A one-time calendar request for the December 11 slate returned 25 fixtures, including 13 `BACKTEST` predictions, eligible by main.py's form/lifecycle rules; ineligible cup/women/youth competitions had no prediction, and fixtures reported stale remained blocked. These are prior-session observations, not new checks performed for this baseline. No provider request is being made in this recovery pass.

The latest user-provided capture still shows `Prediction blocked: FIXTURE_ALREADY_FINISHED` on completed league fixtures, `Model reference price unavailable` on the Ecuador cup, and `VERIFY` / unconfirmed statuses for several fixtures. This conflicts with the prior-session production API response. The current browser state and whether its page loaded the deployed assets are unverified.

## Current acceptance failures from supplied evidence

- Completed eligible fixtures are not consistently displaying a pick and result for evaluation.
- The supplied Ecuador Copa fixture is excluded by main.py's existing cup policy; this is a policy outcome, not a finished-fixture lifecycle block.
- Several scheduled-looking fixtures have provider status `VERIFY` / stale and are correctly prevented from receiving a new pre-match pick until lifecycle is confirmed.
- Team cards show overall W/D/L sequences and role-form counts, but the capture alone does not establish all underlying fixture IDs, scores, competitions/seasons, kickoff times, or reliable venue evidence.
- User reports alerts and footer/dashboard statistics are not working; this has not yet been traced to their endpoints or UI consumers.

## Evidence classification

| Claim | Evidence available at baseline | Classification |
| --- | --- | --- |
| Code revision is `062ec6a` | Local Git HEAD | Confirmed by source control |
| Production previously served `062ec6a` | Prior session `/health` response | Confirmed in deployed application, prior-session check |
| Replay path can return predictions for some finished fixtures | Prior session live calendar response; automated tests | Confirmed by prior-session production response and automated tests; not independently rechecked now |
| The latest browser capture visibly shows blocked finished fixtures | User-supplied text attachment | Confirmed by supplied capture only |
| All four histories are factually correct for the supplied fixtures | No fixture-level source records inspected in this recovery pass | Unknown |
| Alerts/footer statistics work | No endpoint-to-render trace completed at baseline | Unknown |
| Current open browser is using the latest app bundle | Browser access unavailable in prior check | Unknown |

## Constraints for this recovery pass

- Work locally only. Do not edit application code, commit, push, deploy, or modify hosting settings.
- Do not call the football provider or any external API. Use local source, existing tests, databases, caches, logs, and saved payloads only.
- Do not expose credential values.
- Do not claim success from code changes or tests alone.

## Next analysis steps

1. Trace one fixture using existing local data only; identify where evidence is available or absent at every stage from ingestion through rendering.
2. Inventory all prediction gates and distinguish lifecycle, identity, form, model, and odds conditions.
3. Verify the four historical form collections from saved provider records, including IDs, dates, teams, scores, competition/season, venue, cutoff, ordering, and duplicate handling.
4. Trace alert and footer-stat API calls through response consumption and display.
5. Add the remaining requested reports with clear evidence labels and a controlled acceptance-test result. Make no implementation changes until the local evidence review identifies a minimal correction and the user authorizes leaving this audit-only pass.

## Recovery-pass findings (2026-12-11)

The latest user capture provides a finished Motagua–Marathón score of 3–2 while the saved page audit from the prior day has the same fixture ID and team IDs but null kickoff and score. Its four saved history arrays contain five IDs each, but display W/D/L arrays in that audit differ from the provider-summary arrays and are incomplete for some columns. Local `tipalgo.db` lacks target fixture `10197122` and multiple history IDs. Consequently, saved evidence does not permit a row-by-row factual verdict or reproducible real-fixture prediction.

Focused local tests were run: 4 passed, 2 warnings, 0 failed, 0 skipped. They verify source behavior using test fixtures, not the production fixture. The dashboard/alerts source audit found hardcoded fallback precision (78.4%), Brier score (0.215), average edge (+8.2%), fabricated sample recommendation defaults, and notification odds/probability defaults. Those are confirmed source-code defects in reporting quality; they do not explain the exact blocked card's runtime gate.

Full controlled acceptance remains blocked by missing exact target kickoff/provider lifecycle payload, incomplete underlying history provenance, and absence of the exact deployed card response. No source application changes, live calls, commit, push, or deployment were made. See the four companion reports for detailed evidence and limits.
