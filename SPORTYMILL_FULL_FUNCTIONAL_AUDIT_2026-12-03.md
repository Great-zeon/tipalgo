# SportyMill functional and data integrity audit

**Audit date:** 2026-12-03 (Africa/Lagos)
**Production URL:** https://sporty-cn2q.onrender.com
**Initial audit commit observed:** `7f5a140`; follow-up repair deployed at `5d4f8cd`
**Scope:** Football Live API connectivity, fixture provenance, Lagos date handling, month navigation, form history, prediction gating, endpoint odds, load performance, Bet Slip, production database, and focused regression tests.

## Executive assessment

The production Football Live API fixture feed is working at the time of this audit. Production health reported the provider as `live-football-api` and the database as connected. A direct provider fixtures request returned HTTP 200 with 152 records. The daily slate successfully merged Nigerian-day boundary fixtures and returned 153 fixtures for 2026-12-03.

The platform is **not ready to present its displayed prices as real bookmaker odds**. None of the 152 raw fixtures in the direct response contained an odds field. The ingestion layer generates replacement prices, while the card marks most as `live_provider`. Endpoint-specific goals, cards, and corners prices are also calculated from model probabilities and heuristic statistics. This is the largest data-integrity gap against the stated requirements.

The timezone and date-query path is substantially sound: it converts provider UTC kickoffs to `Africa/Lagos`, merges the previous UTC date to cover the Nigerian midnight boundary, and accepts dates beyond the 15-day date strip. Calendar requests are slow and large on some runs. The first page exposes at most 100 of the 153 fixtures and requires a second page for the rest.

The app now requires all four verified five-match histories before generating a new eligible prediction. On the first 100-card production page, only 2 cards were `READY`; 70 were `BLOCKED` and 28 were informational/ineligible. The Bet Slip code and routes exist, but the focused local test run could not verify them end to end because app startup failed against the local SQLite database during migration.

## Live production checks

| Check | Observed result | Assessment |
|---|---|---|
| `GET /health` | HTTP 200; version 21.0; commit `7f5a140`; provider `live-football-api`; SQLite connected; screener model loaded | Service and fixture provider are up. SQLite is active; a PostgreSQL deployment was not observed. |
| Direct provider fixtures for 2026-12-03 | HTTP 200; 152 records; unique non-empty fixture IDs; non-empty home/away teams and league ID/name/country in all 152; zero raw odds objects | Fixture feed works. This confirms provider response provenance, not independent verification against each league’s official schedule. |
| `/api/calendar/daily-slate?date=2026-12-03` | HTTP 200; 153 total after the Lagos-day merge; page 1 has 100 and page 2 has 53 | The slate is paginated. Users must navigate to page 2 to see every fixture. Provider message says 152 while merged total says 153 because the extra fixture comes from the preceding UTC date. |
| First page statuses | 78 finished, 12 live, 9 scheduled, 1 cancelled | A selected day includes that day’s completed and cancelled fixtures as well as live/upcoming matches. |
| First page prediction state | 2 `READY`, 70 `BLOCKED`, 28 informational/ineligible | The data gate is active; most cards are not prediction eligible. |
| Month end dates | 2026-12-31 returned 19 fixtures; 2027-01-01 returned 58 | Arbitrary date requests work beyond the date strip. The provider remains the source of whether any selected day has fixtures. |
| Response time and size | Daily page requests measured 2.57–10.09 seconds; a 100-card response was about 1.74 MB | Matches the reported slowness. The response includes substantial per-card prediction/form detail. |

The date requests sort/render by Nigerian date and time. For the selected Dec 3 slate, the first card included a provider fixture at `2026-12-02T23:00:00Z`, correctly shown as `2026-12-03 00:00` WAT.

The date picker can request the full month, but the backend’s `available_dates` and compact strip intentionally provide only today ±7 days (15 dates). This is a navigation/availability distinction: full-month requests work, while the whole month is not preloaded or represented as a complete availability list.

## Findings by subsystem

### 1. Fixtures and match authenticity — **Working with validation gaps**

- The calendar route fetches provider fixtures directly and documents that it does not fall back to the local database or seeded fixtures when the provider errors.
- Provider records observed in the live sample had IDs, team identities, and league identities. The integrity gate rejects missing IDs, missing team names, identical teams, and unparseable kickoffs.
- The gate does not actually require provider team IDs or league ID/name, despite the service documentation listing them as mandatory. It also does not independently cross-check a fixture ID or pairing against a second official source. The live sample had those fields, but the validation contract is weaker than the documentation suggests.
- The fixture adapter marks records `provider_verified` when constructing them from a provider response; that label means “came from this feed,” not “independently reconciled with the official competition schedule.”
- The selected-day feed includes finished/live/scheduled/cancelled matches for the day. This is expected for a complete daily slate, but it should not be described as “only matches currently live.”
- Existing audit reports in the workspace are dated November and refer to older commits. They should not be used as evidence for the current production build without rechecking their claims.

### 2. Nigeria time and calendar — **Core conversion works; availability UX is partial**

- The calendar computes Lagos-day UTC boundaries as the prior date at 23:00 UTC through the requested date at 22:59:59 UTC, and includes the previous UTC date to catch fixtures after midnight in Nigeria.
- Live Football API documents its match times as UTC. The code converts these to `Africa/Lagos` for display and sorts cards by WAT date/time.
- The full-month date input works through arbitrary date requests. The compact availability strip covers only ±7 days and does not prefetch the month.
- An uncached date may fetch both the requested provider date and its previous UTC date. The provider documentation prices each `/matches` call at one credit, so extensive month browsing can use multiple calls per date. [Provider API docs](https://www.live-football-api.com/docs)

### 3. Recent form — **Real-history validation exists; availability is low**

- The history service validates completed provider records using fixture IDs, team identity, scores, timestamps, and team/venue matching. It sorts newest first, excludes the fixture being predicted, and computes overall, home-only, and away-only history independently. This audit reviewed that code path and the production completeness counts; it did not make a separate live `/team_matches` call for a named team, so it does not certify every displayed history row independently.
- The current readiness rule requires 5/5 for home overall, home at home, away overall, and away away. Partial data is shown with counts and blocks new predictions. Historical prediction locks remain a separate path so an already-recorded pre-match prediction can still be settled.
- The live first page had many incomplete signatures; a common one was 5 overall / 3 venue-specific matches for both teams. This is a genuine availability constraint, not a reason to fill missing slots with placeholders.
- A successful fixture feed call does not prove that all `team_matches` calls, season fallbacks, and credits are available. The production health check does not show provider credit balance. The official API provides a separate `GET /team_matches` endpoint for this history data. [Provider team history docs](https://www.live-football-api.com/docs)

### 4. Odds and the 33 endpoints — **Critical integrity failure**

The fixture API call succeeded, but odds were absent in all 152 direct provider fixture records inspected. The code then:

1. Generates 1X2 prices from team/league hashes and Poisson calculations when the provider has no 1X2 lines ([football_ingestion.py](/Users/macos/Downloads/tipalgo/football_ingestion.py:223), [football_ingestion.py](/Users/macos/Downloads/tipalgo/football_ingestion.py:394)). If any of the three 1X2 outcomes is missing, it replaces the whole trio, including any real values that were present.
2. Does not fetch odds for the active Live Football API provider: the batch and per-fixture odds methods return empty for that provider ([football_ingestion.py](/Users/macos/Downloads/tipalgo/football_ingestion.py:823)).
3. Labels most generated prices as `live_provider`; its fallback detection only catches a narrow set of default values ([main.py](</Users/macos/Downloads/tipalgo/main.py:8907>)). In the production sample, 72 of the first 100 records were labelled `live_provider`, despite the direct fixture response having no odds data.
4. Calculates many endpoint prices from model probabilities or heuristic inputs, including goal totals, BTTS, corners, cards, correct score, and combos. Those are model/fair-price estimates, not observed bookmaker odds.

The Live Football API documentation lists fixtures, live details, team history, standings, and related endpoints, but no bookmaker odds endpoint. Its fixture example also has no odds field. [Provider API docs](https://www.live-football-api.com/docs)

The app currently exposes 33 model endpoints across 1X2, double chance, goals, BTTS, correct score, half-time, corners, cards, form/value, accumulator, and scanning markets. The existing calculations can remain the model’s probabilities and fair prices, but the UI must not call those bookmaker odds. To satisfy the requirement, the project needs a separate odds feed with match-ID mapping and market/line/bookmaker/timestamp provenance. If that feed cannot return a market, the price should be unavailable and the prediction should not be presented as a priced bookmaker selection.

### 5. Load performance and pagination — **Needs optimization**

- The API and frontend default to 100 results per page. The production sample had 153 total; 53 were on page 2.
- The app caches successful raw provider dates and rendered slates for five minutes in process memory, and the browser caches in memory/session storage. That helps repeat requests in the same process/session but does not warm a new instance.
- One page contains about 1.74 MB of match-card data and took up to 10.09 seconds in the audit. This is enough to explain a slow feel even while the provider is responding successfully.
- The calendar can correctly report a successful API status yet still take several seconds to format 100 cards. A performance fix should batch database/form lookups, reduce redundant per-card work and response fields, and preserve the algorithm’s eligibility/pick logic.

### 6. Bet Slip — **Code path present; full acceptance remains unverified**

- The page has a persistent desktop slip rail and mobile drawer/floating trigger. The recent placement fix ensures the sidebar is moved back into the desktop rail after resizing.
- The backend has validation, save, and history routes at `/api/slips/validate`, `/api/slips/save`, and `/api/slips/history`.
- No production end-to-end add → validate → save → reload acceptance was run in this audit. Local Bet Slip tests errored at app startup because the local SQLite migration failed, so the presence of routes is not sufficient to mark this flow verified.

### 7. API key and repository security — **Urgent action required**

The GitHub repository is publicly accessible, and the current source contains hard-coded fallback provider credentials in the backend configuration/ingestion path. The Live Football API documentation explicitly warns against exposing keys in public repositories and authenticates requests with a query parameter. I have not reproduced or included the credential in this report.

**Required:** revoke/rotate the exposed provider key in the provider dashboard, set the replacement as a Render secret/environment variable, confirm fixture and history calls with the replacement, then remove the hard-coded fallback from source and history as appropriate. Do not put the replacement key in Git or a browser bundle.

Production health reports SQLite as the active database engine. This audit did not verify whether its disk is persistent across Render deploys; it did not observe PostgreSQL.

## Focused test results

Command run:

```text
.venv/bin/pytest -q tests/test_fixture_integrity_service.py tests/test_api_only_fixtures_integrity.py tests/test_team_form_integrity_engine.py tests/test_prediction_readiness_and_recency.py tests/unit/test_betslip_future_validation.py tests/unit/test_cache.py tests/integration/test_performance_and_cache.py
```

Result: **37 passed, 5 failed, 4 errors**.

- One form-readiness assertion expects incomplete `partial_genuine` history to be prediction eligible; that expectation conflicts with the current requirement to have all four five-match sets.
- The other four failures were two API-only fixture/dashboard tests and two performance/cache/concurrency tests. Their root cause was not isolated during this run; rerun them with a disposable, migrated test database before treating them as production failures.
- All four Bet Slip test errors occurred before the tests reached the route: app startup retried a local SQLite migration and failed on duplicate `(provider_fixture_id, endpoint)` prediction rows. The local environment had no `DATABASE_URL` configured and uses `tipalgo.db` by default. Avoid using that database for test startup until it is backed up and the migration issue is repaired or the tests use a disposable database.

The run did not change `main.py`. It does mean local end-to-end Bet Slip verification is currently blocked by the test database state.

## Follow-up repair — 2026-12-03

Commits `9a0d8cf` and `5d4f8cd` were pushed to `main` and deployed to Render. The owner’s prediction algorithm was left intact; the changes are in fixture ingestion, integrity validation, calendar response formatting, and card presentation.

- Generated Poisson/default values are no longer returned or labelled as bookmaker prices. The active Live Football API fixture feed did not provide odds in the production sample, so the calendar now returns `odds_status: unavailable`, null prices, and `MISSING_VERIFIED_BOOKMAKER_ODDS`; the UI blocks priced predictions and Bet Slip additions until a real market price is available.
- Endpoint-market tip prices are withheld as well. The project still needs an odds provider that supplies the market/line/bookmaker/timestamp needed for each endpoint. Until then, genuine odds and actionable priced predictions are **not available**.
- Provider-verified fixtures must include team IDs, a provider competition ID and real competition name. Provider-confirmed finished fixtures without both scores are rejected. If an old/stale status is only inferred and the score is missing, the card shows “Score unavailable” instead of 0–0.
- Nigerian-day fixture requests now fetch the selected UTC date and preceding UTC date concurrently. Existing full-date selection and live history retrieval remain in place; this change does not warm an entire month or guarantee that every team has five venue-specific history records.
- Render health now reports commit `5d4f8cd`. A live 2026-12-03 calendar request returned real fixtures, null bookmaker prices and `BLOCKED / MISSING_VERIFIED_BOOKMAKER_ODDS` for a senior fixture.
- Syntax checks passed; focused fixture/cache checks passed (**13 passed**). A broader isolated run had **41 passed and 4 failures before interruption of the slow concurrency test**. Two assertions expect a prediction despite the absence of verified odds (now intentionally blocked); one form test expects partial history to be eligible (stale expectation); one dashboard test uses a SQLite schema without `bet_slips.slip_code`. The Bet Slip is therefore not fully verified by that run.

## Recommended order of work

1. Select and configure an odds provider that covers the 33 markets. Add fixture-ID reconciliation, market/line mapping, bookmaker/time provenance, and verify every endpoint before enabling priced picks.
2. Improve successful `/team_matches` history coverage to obtain five real overall and venue-specific results; leave predictions gated if the provider lacks enough completed matches.
3. Repair disposable test database migrations, then verify Bet Slip add, validate, save, history, and live/finished rejection end to end.
4. Profile card formatting and payload size, make full-month date navigation and global team search easy to use, then verify filters and pagination at desktop and mobile widths.
5. Reconcile fixture pairing, league identity and finished scores against a second authoritative source if independent verification is required.
6. Return to repository credential cleanup later, as requested; it is outside the current priority.

For the follow-up, `main.py` changed only in the calendar integrity/response boundary and Nigeria-day fetch path; the prediction algorithm itself was not changed.

## Follow-up repair — fixture board and endpoint audit

The supplied production screenshot reproduces a frontend filtering defect: the date response says 153 fixtures are available, but the board says “No Matches Scheduled.” `renderCalendarMatchesFeed` filtered out every card unless it had an actionable tip. Because missing verified odds correctly block tips, real fixtures disappeared with them. The board now defaults to displaying provider-verified fixtures and their data/readiness state; “No Eligible Predictions” is used when prediction filters return no eligible picks while fixtures still exist.

- The daily board now requests **20 fixtures per page** instead of 100, reducing each card payload and making “Next Page” the way to browse the rest. The 500-card “View All” request was removed. This should reduce page response size; a controlled before/after latency benchmark has not yet been run.
- Form hydration now batches up to 16 visible fixtures per browser request (server cap is 16), instead of issuing a request for every two cards. The provider calls remain throttled by the server. A 20-card page takes two hydration requests when all histories need refresh.
- The Bet Slip empty state explains that verified prices are unavailable, rather than telling users to click odds that are not present.
- The core 33 endpoints were inspected by category. The current data boundary does not provide endpoint-specific bookmaker lines, so all 33 remain unpriced and no endpoint can create a verified priced selection. Endpoint-specific market coverage needed:

| Markets | Endpoints | Data needed to operate as a priced market |
|---|---|---|
| Match outcomes | `home-win`, `draw`, `away-win`, `double-chance`, `ht-result`, `win-to-nil`, `correct-score`, `straight-home-win`, `strong-home-dc` | Verified team/competition/kickoff, complete verified form and model inputs; bookmaker price for the exact outcome/market (including half-time or correct-score market where applicable). |
| Goals | `over-1-5`, `over-2-5`, `over-3-5`, `btts-yes`, `btts-no`, `goal-both-halves`, `team-total-goals`, `btts-over-2-5`, `team-to-score`, `no-three-goals` | Real scoring history/model inputs plus bookmaker odds for the exact total, team line, both-teams, half, or combo line. The active fixture feed has no odds market payload. |
| Match props | `corners-total`, `corners-1x2`, `cards-total`, `cards-1x2` | Historical and current corner/card event counts and market lines. Current corner/card expectation values are formula-based estimates, not provider event totals or bookmaker prices. |
| Value and form | `away-underdog`, `fade-underdog`, `form-gap`, `underdog-trap`, `super-tips`, `sure-bet`, `value-screener` | Verified form/standings/model probabilities plus real prices for the selected market. These are blocked when required form or prices are missing. |
| Quant and combinations | `ml-predictor`, `batch-scan`, `accumulator` | Verified model inputs and independently sourced price for every selected leg/market; accumulator needs every leg price and fixture identity. |

The UI fix does not make missing inputs complete. Some teams still have fewer than five verified overall/home/away results in the provider response or have a provider error/rate limit. The readiness gate keeps those predictions blocked; it does not insert substitute results. The platform cannot truthfully meet the “all five for every fixture” requirement until the provider returns enough eligible completed matches for each team and venue.

The revised frontend passes `node --check`. Render deployed commit `d4ef224`; production HTML serves app asset `v158`. A live API check for 2026-12-03 returned 20 fixtures on page 1 and 20 distinct fixtures on page 2, with 151 total fixtures and 8 pages. All sampled records had provider fixture IDs. The production response had only `exhibition_no_tips` and `unavailable` odds states, as expected with the current provider.

The visual browser check could not be completed: the computer-use browser timed out while waiting for its Statsig initialization, so card rendering, endpoint-filter messaging, and client-side hydration were not observed in a live browser. Filters/search, full-month date traversal, and Bet Slip add/save/history are not certified by this repair; Bet Slip also depends on a real odds source before priced selections can be added.

## Follow-up — provider gaps and functional checks

### Changes made

- `evaluate_endpoint_readiness` now requires explicit `provider_verified` provenance for corner and card averages. Numeric values from legacy/seeded league rows no longer make `corners-total`, `corners-1x2`, `cards-total`, or `cards-1x2` prediction routes eligible. These four markets will remain unavailable until observed event data is ingested and tagged. The original prediction calculations were not changed.
- `/api/calendar/search-team` now caches the exact query/endpoint result for the existing five-minute in-process calendar cache lifetime. Repeat searches avoid reformatting the same provider result. This does not make a cold search fast or expand its coverage.
- The endpoint contract tests were updated to expect an unavailable response for those four markets when event provenance is absent.

### Verification performed

- Focused regression tests: **5 passed** covering all 33 endpoint readiness contracts, all 33 prediction routes under complete form inputs, provider-error blocking, and multi-page/multi-season history retrieval.
- `node --check static/app.js` and Python byte-compilation of `main.py`, `football_ingestion.py`, and `team_form_integrity_service.py` passed.
- Live read-only search check: HTTP 200; 13.16 seconds on a cold production request; 0 Manchester United matches in the endpoint's current result. The endpoint scans only yesterday through nine days ahead and does not use the calendar's selected date/month. A zero result only means no match was returned in that window.
- Previously verified production daily slate remains paginated at 20 items per page (151 total in the latest observed response; 20 unique items on each of pages 1 and 2).

### What the remaining provider work requires

1. **Five-match history:** do not fill missing slots. The current LFA history client paginates results and can traverse earlier available seasons; this is already covered by a pagination/multi-season regression. Keep predictions blocked if any required overall/home/away sample is short or the provider errors. LFA documents `/team_matches` at one credit per call and offers up to 500 initial credits, so complete history refreshes across the entire slate must be cached and paced. Its docs describe past results and seasons but do not promise five matches for every team/venue.
2. **Bookmaker odds:** LFA's documented endpoints do not include a bookmaker-odds feed. API-Football/API-Sports is the best next provider to evaluate because its official API documents pre-match odds, bookmaker discovery, fixture time-zone selection, and per-league coverage flags. Its pre-match odds are available 1–14 days before kickoff, retained for seven days, and explicitly vary by league, fixture, season, and bookmaker; `coverage.odds=true` is not a guarantee of a price for a particular fixture. Pilot against the actual target leagues and Nigerian-accessible bookmakers before choosing a paid plan. The local environment has no API-Sports or dedicated odds-provider key configured, so the integration cannot be authenticated or proven here. Current fixture IDs are LFA IDs; an odds adapter must reconcile exact teams, competition and UTC kickoff to a separate provider fixture ID before accepting any price.
3. **Corners/cards:** source completed fixture-level event statistics from a provider that documents corner kicks and yellow/red cards, then aggregate the correct last-five home/away samples with fixture IDs and source provenance. For API-Football, the official fixtures statistics endpoint includes Corner Kicks, Yellow Cards and Red Cards, but statistics coverage varies by competition and must be checked before use. The current LFA `live_match_details` endpoint is live-match detail, not a verified historical event archive. Until this pipeline is implemented, the four props stay blocked.
4. **Odds on the 33 endpoint markets:** require a provider quote for the exact market, line and selection. A 1X2 quote cannot be relabelled as correct score, half-time, goals, corners or cards odds. Store provider, bookmaker, provider fixture ID, market ID/name, line, decimal price, currency/format and observation timestamp. Stale or missing market prices must not enter the Bet Slip.
5. **Search/calendar:** the full date picker can request a selected day directly, and the daily board is paginated. Search currently makes a rolling 11-day scan; it cannot search an arbitrary selected month. A cold production search took 13.16 seconds. LFA's date-oriented fixture endpoint makes a month scan many paced requests, so the correct speed fix is a range-capable secondary fixture source or a persistent normalized fixture index, not silently reducing the search window. The new five-minute cache only accelerates repeated identical queries on the same running instance.
6. **Filters and Bet Slip:** API-level market filtering still cannot return priced endpoint tips when verified odds are absent; this is expected, but visual/browser acceptance of the filter drawer was not completed. Bet Slip add/validate/save/history also cannot be fully accepted with no verified prices. These remain open integration checks rather than confirmed working flows.

Primary provider references: [Live Football API documentation](https://www.live-football-api.com/docs), [API-Football v3 documentation](https://www.api-football.com/documentation-v3). The API-Football docs state that bookmaker odds coverage varies and expose coverage flags per league/season; account-level target-league and Nigeria-market availability still needs a real authenticated sample.
