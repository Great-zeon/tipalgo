# SportyMill Handoff for Next Tool

**Updated:** 2026-12-08 (Africa/Lagos)  
**Purpose:** Resume the controlled preview deployment without repeating the audit.

## Current Git state

- Base revision before this handoff: `60a06e3780e5382ac9cf19f07d88fdc0d415a7ed` (`main`).
- The user asked to commit the completed work so Render can use the latest Git revision.
- Changes were committed on `codex/sportymill-preview-handoff`; keep `main` and production untouched.
- Local commit: `f5ed845` (`Prepare isolated SportyMill preview`). The worktree was clean immediately after the commit.
- This handoff and the readiness report are included in that commit.
- A local commit alone does not make code available to Render. A dedicated preview branch must be pushed and linked to the separate `render.preview.yaml` Blueprint. Do not point the preview Blueprint at `main` or the production service.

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

- No preview deployment or URL has been created or verified.
- The existing `tipalgo_staging` database is documented only in an older report; it is not evidence of an available preview web service and is not connected by this preview config.
- The new preview database is empty. It can show the app and safe unavailable/blocked states, but cannot prove real fixtures or five-match histories.
- Historical report records nine kickoff discrepancies in the Atlético–Vasco sample, missing raw timestamp/provider identity and missing venue/neutral evidence. Incomplete histories must continue to block predictions.
- Full regression has 47 outstanding failures from the last recorded run.

## Hosting access blocker and next actions

- `render`, `railway`, and `flyctl` CLIs are absent. No Render deployment connector is available. Browser automation reached the Render sign-in page, but no account session was established; do not bypass login or ask for credential values in chat.
- GitHub CLI is installed but reports an invalid saved token. A direct `git ls-remote` failed because this machine could not resolve `github.com`.
- A push of `codex/sportymill-preview-handoff` to `origin` was attempted after the commit and rejected by automatic review: it determined that the user authorized local commit but did not clearly authorize publishing the full source/reports externally, and previous instructions withheld push approval. Do not retry by another mechanism. The user must explicitly approve pushing this exact branch to `origin` before another push attempt.
- Next tool: verify GitHub/Render access has been restored. Push only `codex/sportymill-preview-handoff` (never `main`), then create/link a **new standalone Render service** using `render.preview.yaml`. Keep `autoDeployTrigger: off`; manually deploy the branch after confirming the service is isolated from `sporty-cn2q`, production env groups, production DB, and production secrets.
- After deployment, verify health (`environment=staging`, `preview_mode=true`, `database_engine=sqlite`), preview banner, login, and safe unavailable/blocked states; record URL and exact deployed commit in `SPORTYMILL_PREVIEW_DEPLOYMENT_READINESS.md`.
- Payment behavior is not the user's priority; its preview disablement is just a staging safety guard, not a deployment blocker.
