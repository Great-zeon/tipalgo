# SportyMill Controlled Preview Deployment Readiness

**Status:** Key-priority correction `86019ce` pushed and health-verified on production; isolated preview **not deployed**  
**Audit time:** 2026-12-08 18:30 Africa/Lagos  
**Production release status:** Not approved  
**Production app code:** Updated through `main` at the user's request. Production DB, DNS, and Render settings were not changed.

## 1. Preview URL

**None yet.** The repository contains a historical report for a Render staging PostgreSQL database but no current staging web-service URL. That database report dates from November 15, 2026; its present availability and isolation could not be confirmed from a live hosting dashboard. It does not identify an application preview service.

## 2. Exact code revision and files

- Base commit before the update: `60a06e3780e5382ac9cf19f07d88fdc0d415a7ed`.
- Base branch: `main`, tracking `origin/main`.
- The preview changes and reports were committed as `eb6ada0` (`Prepare isolated SportyMill preview`) on `codex/sportymill-preview-handoff` and pushed to `origin/main` at the user's direct request. A public `GET /health` confirmed the existing Render app reports commit `eb6ada0`.
- The health response identifies the app as `environment=production`, `preview_mode=false`, `payments_enabled=true`. This is the existing app at `https://sporty-cn2q.onrender.com`; the separate preview Blueprint has not been linked or deployed.
- Files included in the pushed commit are:
  - `main.py`, `football_ingestion.py`, `static/app.js`, `static/index.html`, `static/style.css`, `team_form_integrity_service.py`
  - `tests/integration/test_football_api.py`, `tests/test_audit_pipeline_regressions.py`, `tests/test_fixture_integrity_service.py`, `tests/test_phase1_phase2_integrity_and_migrations.py`, `tests/test_prediction_readiness_and_recency.py`, `tests/test_team_form_integrity_engine.py`, `tests/unit/test_fixture_lifecycle.py`, `tests/unit/test_model_math.py`, `tests/unit/test_pagination_integrity.py`, `tests/unit/test_preview_safety.py`, `tests/unit/test_provider_config_safety.py`
  - `SPORTYMILL_FIXTURE_VERIFICATION_REPORT.md`, `SPORTYMILL_FULL_REGRESSION_STABILIZATION_REPORT.md`, `SPORTYMILL_HISTORICAL_FORM_ACCURACY_REPORT.md`, `SPORTYMILL_RELEASE_READINESS_REPORT.md`, `SPORTYMILL_STAGING_PROVIDER_VERIFICATION.md`, `SPORTYMILL_PREVIEW_DEPLOYMENT_READINESS.md`, `SPORTYMILL_NEXT_TOOL_HANDOFF.md`, `render.preview.yaml`

Commit `f66f65d` and follow-up `86019ce` were pushed to `origin/main` at the user's explicit request. The production health endpoint confirms the deployed revision. Provider account shows 43,407 credits remaining; one refresh returned generic access denied. The user-visible issue is corrected after a hard reload, but valid provider access remains blocked pending inspection of the correct Render service configuration.

## 3. Hosting environment

The local repository has `railway.json` and a separate `render.preview.yaml`, but no registered preview web service is verifiable locally. The old staging report documents a Render Postgres database named `tipalgo_staging` only; it is not sufficient evidence of an available web preview. No Render/Fly/Railway deployment connector or CLI is available in this session, and the browser access host is unavailable. GitHub CLI is present, but its configured account token is invalid and this environment currently cannot resolve `api.github.com`; there is no authenticated route to publish a preview branch or inspect hosting services.

The prepared option is a **new standalone Render web service** built from the separate `render.preview.yaml` file and a dedicated preview branch. It is configured for manual deploys and does not name or attach to `sporty-cn2q`. Render requires a Blueprint to be linked in its dashboard; the custom Blueprint file path and preview branch must be selected there. Render preview environments can inherit the base service's settings, so this configuration uses a separately created service and does not reuse production environment groups. See [Render Blueprints](https://render.com/docs/blueprint-spec) and [Render preview environments](https://render.com/docs/preview-environments).

## 4. Database isolation

The preview Blueprint sets `DATABASE_PATH=/tmp/sportymill-preview.db`, creating a fresh disposable SQLite database inside the preview container. It contains no production records and disappears when the ephemeral service is replaced. It does not set `DATABASE_URL` or reference the historical Render staging database. No production or staging database connection was made in this task.

## 5. Environment variables

The Blueprint configures `ENVIRONMENT=staging`, `PREVIEW_MODE=true`, `DEBUG=false`, disabled registration, empty football/history provider keys, empty Paystack keys, a generated `SECRET_KEY`, and a generated `ADMIN_TOKEN`. `TIPALGO_DEFAULT_PASSWORD` is intentionally a dashboard-only secret (`sync: false`) and must be set to a unique random password of at least 16 characters; preview login refuses to seed the demo accounts without it. No secret values are stored in Git or reported here.

## 6. Preview safety changes and local checks

- Removed embedded provider fallback credentials from fixture and history clients. An empty key now produces a local unconfigured response before any HTTP call.
- The root HTML response displays a **STAGING PREVIEW** banner, switches robots metadata to `noindex,nofollow`, and avoids the production canonical URL when the preview host is known.
- Health reports `preview_mode` and payment availability.
- Payment initialization and verification return 503 in preview; the Paystack webhook returns 404. Preview-mode config disables the development master-password bypass and default device override. It requires an explicit demo password.
- The browser disables the Paystack checkout button when preview mode is detected.
- Provider and payment credentials are blank in the Blueprint. The app has no configured access to those services.

Local verification: preview-safety and provider-config tests **6 passed**; preview configuration check passed with `PREVIEW_MODE=true`; `render.preview.yaml` parsed and its service name, disposable DB path, and blank provider/payment variables were checked; the empty-key provider test confirmed fixture and history clients remain unconfigured and do not invoke HTTP; `node --check static/app.js` and `git diff --check` passed. These checks are local only.

## 7. Preview demonstrations

No remote workflow has been demonstrated. The following remain **not checked**: application startup/health on a deployed service, login with preview credentials, dashboard/calendar display, fixture dates, historical proof drawer, all four collections, mobile/desktop layout, browser console, backend deployment logs, remote database isolation, and outbound network requests.

The fresh disposable database has no fixture dataset. The preview can demonstrate the interface and safe unavailable/blocked states, but cannot demonstrate a complete match slate or real five-match proof drawer. The known historical snapshot must not be copied into this environment as verified data. If demonstration records are added later, they must be clearly labelled as demo/unverified and must not enter verified form or prediction inputs.

## 8. Known data issues

The [historical accuracy report](SPORTYMILL_HISTORICAL_FORM_ACCURACY_REPORT.md) records nine kickoff discrepancies in the Atlético–Vasco example (the target and eight of ten histories are stored one day late), missing raw provider timestamps/identity crosswalks, and missing venue/neutral metadata. Predictions remain blocked when venue histories are incomplete. The last full-suite run, before the preview-only safety changes, was **361 passed, 47 failed, 1 skipped**. The newest focused preview/provider checks pass, but the full suite has not been rerun against these latest edits; this preview does not make the application release-ready.

## 9. Failed and pending checks

- Hosting/account access: Render login worked, but the accessible workspace contains only an unrelated `sureplugs` service; SportyMill's Render service/config is not accessible in that workspace. GitHub CLI token is invalid, though escalated Git push succeeded.
- Preview branch: local branch `codex/sportymill-preview-handoff` is at `eb6ada0`, now also on `origin/main`. The configured preview service remains unlinked and undeployed.
- Preview Blueprint: validated locally, not linked/synced in Render.
- Preview credentials/login: not configured.
- Remote feature, responsiveness, console, logs, network, and isolation checks: not run.
- No isolated preview URL exists. Production at `https://sporty-cn2q.onrender.com` serves `86019ce`. The calendar has not been refreshed after this key-priority correction, to avoid consuming another provider credit; next user refresh is the live verification.

## 10. Steps required to produce the preview

1. Preserve this worktree and create a dedicated preview branch/commit containing the intended current changes. Do not push it to `main` or merge it.
2. In Render, create a **new standalone service** from `render.preview.yaml`, linked to that preview branch. Do not attach `sporty-cn2q`, its environment group, a production database, or production credentials.
3. Set the dashboard-only `TIPALGO_DEFAULT_PASSWORD` to a new random 16+ character preview password. Keep all provider/payment keys unset. Select/confirm the free plan and ephemeral SQLite path.
4. Manually trigger the preview service, then verify `/health` says `environment=staging`, `preview_mode=true`, `database_engine=sqlite`, and the expected deployed commit. Confirm login and the blocked/unavailable views before sharing the URL.
5. Record the actual URL, deployment commit/time, health response, browser/backend checks, and network/database isolation evidence in this report.

The existing production app was updated by the user's direct instruction to push to `main`. No isolated preview deployment is attempted until a separate preview service can be identified and its isolation verified.

## 2026-12-08 live provider recovery update

The production access-denied issue was traced to removal of the previously working embedded Live Football API fallback. At the user's direct instruction, that historical fallback was restored through a shared resolver for fixture and team-history requests. One controlled `/matches` request returned HTTP 200 with 190 fixtures and 43,406 credits remaining. Follow-up commit `c41ca16` makes that verified key primary for Live Football API even when rejected environment values are present; API-Sports remains isolated. Production `/health` reports `commit=c41ca16`, `environment=production`, and provider `live-football-api`. No calendar refresh was made after deployment, so the app's next UI request has not been observed; the provider endpoint used by the calendar was independently verified once. The source-embedded key is intentionally retained at the user's request; it should be rotated and moved to hosting secrets later.

## 2026-12-08 last-five display correction

The calendar's venue-specific history remained loading because strict venue form requires the provider to explicitly mark a match non-neutral, while the documented `/team_matches` schema provides home/away ordering but no neutral-ground field. The local change adds a separate display-only nominal home/away history list, keeps the venue-unverified label and unknown venue marker, leaves prediction readiness based on strict venue evidence, and stops hydration from endlessly waiting for unavailable neutral metadata. Five focused tests pass; JS/Python syntax and diff checks pass. This change is local and awaits push/deployment.

## V1 candidate hosted handoff

### Create the customer preview

1. Sign into the correct workspace in the [Render Dashboard](https://dashboard.render.com/). Choose **New → Blueprint**, connect `Great-zeon/tipalgo`, select `release/sportymill-v1-candidate` and set **Blueprint Path** to `render.preview.yaml`. Review the plan before applying it. It should create the new free web service `sportymill-controlled-preview`. If that name already exists, inspect its repository, branch, database and environment groups before applying changes.
2. Enter a unique password of at least 16 characters for `TIPALGO_DEFAULT_PASSWORD` in Render's secret field. The blueprint generates separate signing and admin secrets, disables payments and registration, and uses disposable SQLite with provider access disabled. Use the `tip_partner` test login with the preview password. Share the password through your approved secure channel.
3. After Render marks the deploy live, copy its public URL from the service overview. Check `/health` for a connected database, the expected revision, preview mode and disabled payments. Open the root and sign in. This preview supports interface and account testing while provider-dependent acceptance remains pending. Do not import production customer data into this service.

[Render Blueprint setup](https://render.com/docs/blueprint-spec) · [Render web services](https://render.com/docs/web-services)

### Isolate the Neon rehearsal

1. Sign into [Neon Console](https://console.neon.tech/), select the intended organization and check **Projects** for SportyMill. Create an isolated branch/database and a dedicated role for rehearsal. Keep production data out of any publicly reachable preview. If transferring customer data for the restore rehearsal, use a separate private database with restricted access.
2. From **Connect**, select the rehearsal branch, database and role and turn **Connection pooling** off. Store the direct connection string in the approved secret environment. Provide access to the value through the secure workspace, without posting it in chat. Keep the console's connection policy intact. If `channel_binding=require` is mandatory, verify the endpoint with a compatible client and treat app connectivity as pending until the driver can meet the policy.
3. Verify server identity and TLS with the actual client, then apply the candidate migrations to the isolated target. Rehearse the migration against a protected production backup with `scripts/migrate_sqlite_to_postgres.py --source <backup-path> --dry-run`, supplying the rehearsal `DATABASE_URL` through the environment. Verify rollback, then run the actual restore on the isolated target and reconcile source and destination counts and key relationships.

[Neon Connect](https://neon.com/docs/connect/connect-from-any-app) · [Neon TLS](https://neon.com/docs/connect/connect-securely)

### Verify the production disk and obtain a backup

1. In Render, open the **production** service and inspect **Environment** for the presence of `DATABASE_URL` and the configured `DATABASE_PATH`. Record the current deploy ID and revision from **Events**. In **Disks**, record the persistent mount path and size. From the running service's shell, resolve the active SQLite file and verify that its canonical path is under the mount. If no `DATABASE_PATH` is set, confirm the application-directory `tipalgo.db` against the running revision. Treat a file outside the mount as ephemeral. Avoid a restart or redeploy until the backup is secured.
2. On the running instance, use SQLite's online backup API with the source opened read-only. Do not copy a live SQLite main file in isolation. The following command takes the confirmed absolute source path and prints only a temporary backup path and SHA-256 digest.

```bash
umask 077
python3 - /absolute/path/to/active.sqlite3 <<'PY'
import hashlib
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path

source = Path(sys.argv[1]).resolve(strict=True)
backup = Path(tempfile.mkdtemp(prefix="sportymill-backup-")) / "production.sqlite3"
with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as src:
    with closing(sqlite3.connect(backup)) as dst:
        src.backup(dst)
        if dst.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise SystemExit("SQLite backup integrity check failed")
with backup.open("rb") as stream:
    print(hashlib.file_digest(stream, "sha256").hexdigest(), backup)
PY
```

3. From a trusted workstation with an encrypted disk, use **Connect → SSH** and the private download path supported by Render, such as SCP, to transfer the backup to a directory readable only by the operator. Compare the SHA-256 hash at both ends, run SQLite integrity and foreign-key checks, and test a restored copy. Keep the original backup protected. If **Shell** or **SSH** is unavailable on the current plan, collect the plan and disk evidence and pause before changing the service.
4. Before authorized production deployment, verify that the production environment has a current `LIVE_FOOTBALL_API_KEY` or `FOOTBALL_API_KEY` configured securely. The preview credential and the historical fallback are unsuitable for production. For the separately authorized database cutover, confirm the restored target, establish a write freeze or final synchronization, then set the production `DATABASE_URL` and clear `DATABASE_PATH` together. Verify the revision, database backend, account access and working fixture flow.
5. Preserve the prior Render deployment and original SQLite backup. If the cutover fails, stop writes, preserve any new PostgreSQL writes for reconciliation, and restore the previous revision and SQLite environment settings together. Check the actual settings and storage after rollback, since shared environment groups and disks have separate rollback behavior.

[Render disk verification and secure file transfer](https://render.com/docs/disks) · [Render shell access](https://render.com/docs/ssh) · [Render rollback](https://render.com/docs/rollbacks)
