# SportyMill fixture and history loading follow-up

**Date:** 2026-12-09 (Africa/Lagos)  
**Scope:** Investigate the repeated `VERIFY / Fixture Status Unconfirmed` card, visible history latency, and whether the displayed last-five form can be certified from the evidence in this checkout.

## What caused this fixture's false status

The sanitized Live Football API payload for Antofagasta–San Luis (`10199151`) contains exact team IDs `144864` and `152113`, Chile Primera B (`7826`), a date-less kickoff clock of `23:00`, and provider status `scheduled`. The old calendar normalizer treated every date-less 23:xx kickoff as the prior UTC date. That moved this event from 2026-12-09 23:00 UTC (2026-12-10 00:00 Lagos) to the wrong calendar day. The lifecycle check then treated it as stale/unconfirmed and blocked the prediction.

The normalizer now interprets the clock on the queried UTC date. For duplicated date-less 23:xx events, it deduplicates by provider fixture ID and resolves the duplicate to the earlier queried UTC date. If a 23:xx fixture appears only in the previous-date response, it checks one older date to distinguish an adjacent-date duplicate from a genuine previous-date kickoff; this conditional lookup does not run on ordinary slates and can use the existing date cache. The primary-date-only Antofagasta record therefore remains scheduled on Dec 10 in Lagos. This corrects the fixture identity/date/status input; it does not force a prediction if a separate `main.py` eligibility requirement fails.

The failing test startup log exposed two more concrete history-backfill defects. `FootballDataService.is_configured` is a boolean property, but `main.py` called it as a function, raising `'bool' object is not callable` and skipping the recent-results backfill. After correcting that, the backfill payload still omitted `status="finished"`, which the persistence helper requires, so it fetched but wrote zero results. Both are now corrected and covered by a test that verifies saved rows.

## History accuracy and latency

The existing December 9 audit covers 25 fixture pairs and 50 exact provider team IDs. It independently recalculates overall W/D/L from provider fixture IDs, timestamps, scores and team identity: 50/50 overall lists and 50/50 nominal-side candidate lists had five records. But the saved UI payload was unavailable, so that audit cannot prove every sequence displayed by the deployed cards equals those records. It also found that the provider history response contains no venue or neutral-ground flag; nominal home/away records cannot honestly be certified as actual home/away venue matches. See [the record-level history audit](SPORTYMILL_DECEMBER_09_HISTORICAL_FORM_AUDIT.md) and [the fixture discrepancy register](SPORTYMILL_DECEMBER_09_DISCREPANCY_REGISTER.md).

I verified the saved provider responses' record order: they are oldest-to-newest. I removed an attempted early-stop optimization because stopping after the first five records could silently return old matches instead of the latest five. All pages and required seasons must still be considered before choosing the latest records. The performance change retained here is browser-side request deduplication: rerenders no longer enqueue the same fixture-history request while it is already in flight. It does not fabricate or truncate history.

The deeper source of long cold loads remains provider request fan-out and pacing: up to 32 unique team-history requests can be needed for a 16-fixture hydration batch, and sparse seasons can require more requests. Existing endpoint caching/DB persistence helps after the first successful fetch, but does not eliminate cold-cache latency. A durable improvement should be a provider-backed team-history cache keyed by provider/team/season, populated asynchronously and reused across fixture pages, plus explicit per-team progress. Do not make the API return “complete” before enough *latest* evidence is known.

## FootyStats comparison

FootyStats' public pages describe a maintained stats database and cached/computed league/team statistics, rather than asking a browser to build every team's form through serial provider calls. Its help page also distinguishes overall last-five form from separate home/away form; its “Last 5” definition can include matches from other competitions. These are public product descriptions, not a claim about its unpublished internal code. [FootyStats API FAQ](https://footystats.org/api/documentations/faq), [form definitions](https://footystats.org/help), [about its data updates](https://footystats.org/about).

The useful architecture lesson is to store validated provider records once and derive each card from that cache. It is not safe to copy its form rules unless the owner's `main.py` script calls for them. Current main.py gates remain authoritative.

## Verification and limits

- Python compilation, JavaScript syntax validation, and `git diff --check` passed.
- The focused calendar, history integrity, prediction readiness, hydration, fixture lifecycle and pagination regression set passed **63 tests** (2 existing Pydantic deprecation warnings).
- Full repository regression: **385 passed, 44 failed, 1 skipped** in 8m 47s. The failures include stale/missing SQLite schema columns (`bet_slips.slip_code`, `authorized_devices.device_id`), assertions requiring seeded/production backup data or external provider/database access, legacy API/fixture expectations, and a main.py hash assertion that necessarily changes when main.py is fixed. This is a failure report, not a claim that all 44 were individually fixed. No integrity checks were weakened.
- This checkout could not make a fresh provider request because local DNS resolution failed in the prior live attempt. The previous sanitized provider response and prior production health check remain evidence, but this report does not claim a fresh live verification or that a deployment has happened.
- The change corrects the known lifecycle misclassification. A prediction will show only if the fixture remains eligible under the script's form, competition, standings/model-input and qualifying-endpoint gates. The UI should report those actual reasons when blocked.

## Local code changes

- `main.py`: correctly resolves date-less 23:xx UTC fixtures and handles duplicated IDs across adjacent queried dates.
- `main.py`: fixes both recent-history backfill defects: calling a boolean `is_configured` property, and omitting the required finished status before persistence.
- `static/app.js`: deduplicates concurrent visible-card history hydration requests across rerenders.
- `tests/test_audit_pipeline_regressions.py`: locks the Antofagasta–San Luis date/status regression, duplicated boundary-ID behavior, and recent finished-history persistence.

## Release status

Commit `6b2aba0` was pushed to `origin/main` on 2026-12-10. Render's build/health was not verifiable from this machine because DNS resolution for the Render host failed; the push is confirmed, a healthy production deployment is not.

The official Chilean competition schedule set Antofagasta–San Luis for Dec 9 at 20:00 Chile time, which is Dec 10 at 00:00 Lagos. At the final local check time of 00:15 Lagos, scheduled kickoff had passed. The app must therefore withhold a *pre-match* prediction for that fixture now; if the provider still labels it scheduled, the lifecycle should remain unconfirmed until a live/final update is received. This explains why the fixed date may not produce a visible pre-match pick after kickoff. [Official Chilean schedule](https://www.campeonatochileno.cl/noticias/confirmados-los-duelos-de-ida-y-vuelta-de-la-final-de-la-liguilla-de-ascenso-caixun-2026/).

The full suite is not green. The previous hosted provider smoke report predates this patch, and this machine could not resolve the provider hostname for a fresh direct request. A server-side build/revision check and sanitized calendar response are still needed to verify the deployed behavior. Do not interpret a `READY` card as a bookmaker price: the card's general price is a model reference estimate, while the bet slip still requires real odds provenance.
