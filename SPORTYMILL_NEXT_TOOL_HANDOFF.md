# SportyMill Handoff for Next Tool

**Updated:** 2026-12-08 (Africa/Lagos)  
**Purpose:** Resume the controlled preview deployment without repeating the audit.

## Current Git state

- Base revision before this handoff: `60a06e3780e5382ac9cf19f07d88fdc0d415a7ed` (`main`).
- The user asked for the changes to be pushed to `main` so they could see them.
- Commit `eb6ada0` (`Prepare isolated SportyMill preview`) is on `origin/main` and local branch `codex/sportymill-preview-handoff`.
- `origin/main` was verified at base `60a06e3` before the push. The push succeeded at the user's direct request.
- A read-only `GET /health` to `https://sporty-cn2q.onrender.com/health` returned HTTP 200 and `commit=eb6ada0`, confirming the existing Render service is running that revision.
- Health reports `environment=production`, `preview_mode=false`, `payments_enabled=true`. This updated the existing production app; it did not create the separate preview service below. Do not call this a staging deployment.

## Latest production error fix and live verification

- The production screen showed `Live Football API Credits Exhausted`, but the provider's generic 403 body says only: “Possible reasons: Invalid key, insufficient credits, daily limit exceeded, or inactive account.” That is ambiguous, so it must not be classified as exhausted credits.
- Added `provider_errors.py` to classify only explicit zero-credit responses as `INSUFFICIENT_CREDITS`; generic 403s are now `PROVIDER_ACCESS_DENIED`, explicit 401s are auth failures, and 429s are rate limits.
- Fixed key resolution: when the configured host is Live Football API, `LIVE_FOOTBALL_API_KEY` is selected first, with `FOOTBALL_API_KEY` retained as backwards-compatible fallback. API-Sports continues to use only `FOOTBALL_API_KEY`.
- Targeted verification after this change: **6 passed** (`tests/unit/test_provider_config_safety.py`, ambiguous 403 fixture test, history provider error test). No real provider request was made and no credits were consumed.
- A broader API-only test invocation had five unrelated failures because the ad hoc SQLite DB did not have the full schema. Do not classify those as code regressions; rerun using the project's proper isolated test DB setup if broad integration verification is needed.
- Fix commit `f66f65d` corrected error classification. Follow-up regression fix `86019ce` restores the established `FOOTBALL_API_KEY` priority and is now pushed to `origin/main`; production `/health` confirms `commit=86019ce`.
- One live refresh of `/api/calendar/daily-slate?date=2026-12-08&refresh=true` returned `PROVIDER_ACCESS_DENIED` with the message “Credits are not confirmed exhausted.” The calendar therefore correctly reports an access denial, but fixtures remain unavailable.
- A hard browser refresh switched the UI from the stale “Credits Exhausted” state to “Live Football Provider Access Denied.” The screenshot was stale frontend state; deployed JS contained the corrected label.
- Read-only Live Football API dashboard inspection showed **43,407 credits remaining**. This confirms the old exhaustion message was wrong. Provider calls logged on the account while making one live refresh; no additional live calls should be made casually.
- Render dashboard login succeeded, but the accessible workspace listed only an unrelated `sureplugs` Node service and no SportyMill service. Do not change it. The correct Render account/workspace/service still needs to be located to inspect its environment variables.
- Regression root cause identified and fixed: the key-precedence change could shadow the established `FOOTBALL_API_KEY` with `LIVE_FOOTBALL_API_KEY` in both fixture and history clients. Restored the original key as primary and retained the alias only as fallback. Targeted tests: 7 passed. Commit `86019ce` is deployed and health-verified. No provider call was made during this correction. Do not make another live provider request until necessary; preserve credits.

## Implemented in this worktree

- Removed embedded fallback football provider credentials. Empty provider keys now short-circuit locally instead of issuing requests with an implicit key.
- Added preview/staging configuration handling, disabled payment endpoints in preview, disabled weak development bypasses, and required an explicit preview password.
- Added a visible preview banner, no-index metadata, preview health fields, and client-side payment control disablement.
- Added standalone `render.preview.yaml` for a manually deployed free Render service with disposable SQLite at `/tmp/sportymill-preview.db`, no provider/payment credentials, no production database URL, and no automatic deploy.
- Added preview/provider safety tests and updated audit tests/reports.

## Verification evidence

- Latest focused run: `DATABASE_PATH=/private/tmp/sportymill-preview-tests/preview-tests.db python -m pytest -q tests/unit/test_preview_safety.py tests/unit/test_provider_config_safety.py` — **6 passed** (2 Pydantic deprecation warnings).
- Preview/staging config check passed; YAML parsed and expected isolation fields checked.
- `node --check static/app.js` passed; `git diff --check` passed before commit.
- Most recent full regression run predates these preview-specific edits: **361 passed, 47 failed, 1 skipped**. Do not claim full regression passes.
- No live provider requests were made. No staging credentials were available.

## Still open / do not misrepresent

- No isolated preview deployment or URL has been created or verified. The production app URL above serves the pushed revision.
- The existing `tipalgo_staging` database is documented only in an older report; it is not evidence of an available preview web service and is not connected by this preview config.
- The new preview database is empty. It can show the app and safe unavailable/blocked states, but cannot prove real fixtures or five-match histories.
- Historical report records nine kickoff discrepancies in the Atlético–Vasco sample, missing raw timestamp/provider identity and missing venue/neutral evidence. Incomplete histories must continue to block predictions.
- Full regression has 47 outstanding failures from the last recorded run.

## Hosting access blocker and next actions

- `render`, `railway`, and `flyctl` CLIs are absent. No Render deployment connector is available. Browser automation reached the Render sign-in page, but no account session was established; do not bypass login or ask for credential values in chat.
- GitHub CLI is installed but reports an invalid saved token. A direct `git ls-remote` failed because this machine could not resolve `github.com`.
- GitHub CLI reports an invalid saved token, but the escalated push succeeded. Render dashboard login is not established; the public health endpoint was used for verification.
- Next tool: a separate preview still requires a **new standalone Render service** using `render.preview.yaml`. Keep `autoDeployTrigger: off`; confirm it is isolated from `sporty-cn2q`, production env groups, production DB, and production secrets.
- After deployment, verify health (`environment=staging`, `preview_mode=true`, `database_engine=sqlite`), preview banner, login, and safe unavailable/blocked states; record URL and exact deployed commit in `SPORTYMILL_PREVIEW_DEPLOYMENT_READINESS.md`.
- Payment behavior is not the user's priority; its preview disablement is just a staging safety guard, not a deployment blocker.

## 2026-12-08 provider credential recovery

- Root cause confirmed: the previous code had removed its historical Live Football API fallback credential, which had been the credential accepted by the provider. The current configured environment key was denied.
- At the user's explicit direction, the historical fallback was restored in `provider_credentials.py`; the credential is intentionally source-embedded and should be rotated/moved to hosting secrets later. Do not print or copy the value into reports, logs, or chat.
- Fixture and history clients now share the same resolver. For the configured Live Football API host, the verified fallback is selected even when rejected environment keys are present; API-Sports continues to use only `FOOTBALL_API_KEY`.
- One controlled `/matches` request using the restored fallback returned HTTP 200, `success=true`, and 190 fixtures. Provider reported 43,406 credits remaining after this one request. This live response confirms the fallback credential works.
- Focused offline checks: **7 passed** across provider configuration, ambiguous 403 classification, and history provider failure handling. Python compilation and `git diff --check` passed.
- Follow-up commit `c41ca16` makes the verified fallback primary for Live Football API even when rejected environment keys are present. Production `/health` now reports `commit=c41ca16`, `environment=production`, and provider `live-football-api`.
- No production calendar refresh was made after deployment. The controlled direct `/matches` check already validated the exact provider endpoint used by the calendar client (HTTP 200, 190 fixtures); provider credit balance after that single request was 43,406.

## 2026-12-08 home/away history display

- The user reported that each club showed overall recent results but its second, home-only or away-only row stayed at `Loading history…`.
- Root cause: Live Football API `/team_matches` documents home/away team ordering but no neutral-ground field. Strict venue calculations require an explicit non-neutral flag, so those arrays remain empty and calendar hydration could keep fetching older seasons.
- The new display-only `home_venue_listed_form` / `away_venue_listed_form` and detail arrays use provider-confirmed fixture/team/score/results, filtered by the provider's nominal home/away side. Match details retain `venue_verified=false` and `venue=unknown` when the API omits neutral status. The UI labels this `venue unverified` and proof drawers show `?` for venue.
- Prediction readiness still consumes only strict `home_venue_form` / `away_venue_form`; listing a side does not satisfy venue evidence or unlock predictions.
- Hydration/pagination now checks the listed-side arrays, so it stops repeatedly waiting for venue metadata the provider does not supply. It can still fetch earlier seasons when fewer than five listed-side results exist.
- Focused tests: **5 passed** for unknown neutral handling, explicit neutral exclusion, display-vs-prediction separation, season fallback, and batch venue-history hydration. JS syntax, Python compilation, and whitespace checks passed.
- Provider documentation for `/team_matches`: [Live Football API docs](https://www.live-football-api.com/docs#team-matches) (response example lists fixture date/status/league/home/away/scores and does not document neutral status).
- Code and test changes are local and not yet committed/pushed. Commit, push to `main`, then confirm the deployed health commit. Do not spend provider credits on a test refresh; fixture-history provider payloads are the basis for this change.
