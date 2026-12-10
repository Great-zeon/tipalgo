# SportyMill December 10 fixture and form regression report

**Audit date:** 2026-12-10 (Africa/Lagos)  
**Inputs:** user-provided fixture/form report and saved `reports/live_december_10_page1_history_audit.json`. Provider snapshot was captured while most listed fixtures were live or before kickoff; its `score` entries are null, so it cannot be used as final-score proof. `kickoff_utc` is null in the saved page-fixture records. Provider identity matches are useful, but a separate source is needed to establish results and UTC kickoff.

## Fixture identity and result cross-check

Provider IDs below are from the saved 25-fixture page audit. Final scores are independently corroborated only where the table names a result source. “Not verified here” means this pass did not establish a final result from an authoritative source; it is not an assertion that the match did not occur.

| Requested fixture | Saved provider identity | Result cross-check |
|---|---|---|
| Antofagasta – San Luis | 10199151, Primera B | 1–2 corroborated by [Kickly](https://kicklyapp.com/es/partidos/2026-12-10) and the earlier independent result listing. |
| Internacional W – Grêmio W | 10193271, Gaúcho Women | 0–1 corroborated by [official Grêmio highlights](https://www.youtube.com/watch?v=NTipb036Gx8). |
| Peru – Panama | 10167820, International Friendlies | 4–0 corroborated by [Diario El Sol Cusco](https://diarioelsolcusco.pe/api/edicion-pdf?src=https%3A%2F%2Fcms.diarioelsolcusco.pe%2Fwp-content%2Fuploads%2F2026%2F12%2Fedicion-del-10-de-diciembre-2026.pdf#page=10), reporting the Dec 9 local match. |
| Atlético Nacional – Once Caldas | 10190748, Primera A | 2–2 corroborated by [ScoresLive](https://scoreslive.co/futbol/colombia/primera-division/resultados) and [Win Sports highlights](https://www.youtube.com/watch?v=O1wG7rP6jjc). |
| Santa Fe – Medellín | 10190749, Primera A | 2–0 corroborated by [ScoresLive](https://scoreslive.co/futbol/colombia/primera-division/resultados). |
| Real España – Olimpia | 10197756, Liga Nacional | 3–4 corroborated by [BadB finished scores](https://badb.info/football/finished/2026-12-10) and [LiveScores](https://www.livescores.com/football/2026-12-10/?tz=6). |
| Alajuelense – Saprissa | 10187988, Primera División | 1–0 corroborated by [BadB finished scores](https://badb.info/football/finished/2026-12-10) and [LiveScores](https://www.livescores.com/football/2026-12-10/?tz=6). |
| Guadalajara W – Monterrey W | 10175966, Liga MX Femenil | 1–1 corroborated by [BadB finished scores](https://badb.info/football/finished/2026-12-10). |
| Lion City Sailors – Persib | 9423609, ASEAN Club Championship | 3–0 corroborated by [ASEAN United FC](https://aseanutdfc.com/id/asean-club-championship/2026/news/shopee-cup-group-b-lion-city-sailors-fc-3-0-persib-bandung). |
| Johor Darul Ta’zim – Shan United | 9423610, ASEAN Club Championship | 5–0 corroborated by [official ASEAN United FC highlights](https://www.youtube.com/watch?v=1GY2NQTKXR4). |
| Borac 1926 – Dubočica | 929316, Prva Liga | 0–1 corroborated by [Max-Sport](https://www.max-sport.rs/graficar-dubocica-metalac-proleter-023-prva-liga-srbije-766361/). |
| Grafičar – Proleter 023 | 929315, Prva Liga | 1–0 corroborated by [Max-Sport](https://www.max-sport.rs/graficar-dubocica-metalac-proleter-023-prva-liga-srbije-766361/). |
| Metalac – Voždovac | Not present in saved 25-card page capture | 0–0 corroborated by [Max-Sport](https://www.max-sport.rs/graficar-dubocica-metalac-proleter-023-prva-liga-srbije-766361/); kickoff was moved to Dec 14 according to the report, so a Dec 10 listing should be lifecycle-checked. |
| Fortune Sacco – Soy United | 10197295, Super League | Result not independently verified in this pass; [RotaScore](https://www.rotascore.com/ms/match/fortune-sacco-soy-united/n54qllh4ed6dqvy) showed 0–1 in its Dec 10 match listing, but no second result source was found. |
| Gucha Stars – Talanta | Not present in saved 25-card page capture | Fixture scheduled at 12:00 UTC per [referee listing](https://football.referee.is/match/gucha-stars-vs-talanta-2026-12-10/); final result not verified here. |
| Persijap – Persita | Not present in saved 25-card page capture | Fixture scheduled for Dec 10 at 19:00 WIB per [Persita FC](https://persitafc.com/) and [FOOTY.iD](https://footy.id/laga/persijap-jepara-vs-persita-tangerang/10122026); final result not verified here. |

This is not a claim that every displayed card was correct. The provider snapshot confirmed unique fixture IDs for the 25 captured cards, but most were still live/unstarted in that capture and final scores were null. For the three fixtures missing from the saved page capture, this audit file does not establish provider identity at all.

## Historical form comparison

The saved audit has underlying match records (fixture ID, date, opponent, result, score, competition, season) for each of 50 displayed teams. It reports five complete overall and five provider home/away-role records for each. The visible screenshot does **not** consistently match those saved provider sequences: 15 of 36 complete overall rows and 5 of 26 complete venue-role rows differed. The first five W/D/L symbols for these examples were independently described as agreeing in the supplied report, but this pass did not independently source-check every one of the 500 match rows.

| Club | Saved provider overall sequence | Underlying examples |
|---|---|---|
| Atlético Nacional | L-D-D-W-D | IDs 10187331, 10164488, 10164485, 10164479, 10154271; dates/opponents/scores are in the JSON audit. |
| Once Caldas | L-W-L-L-D | IDs 10187332, 10164482, 10164481, 10164480, 10154271; dates/opponents/scores are in the JSON audit. |
| Internacional W | Saved provider history in JSON; independent sequence check previously cited as W-L-W-W-L | The saved JSON is the underlying provider evidence; independent proof for all five full match records was not completed in this pass. |

The page therefore had a confirmed stale or mismatched display problem. A team having history in the provider is not proof that a particular cached/UI sequence is correct. Readiness must stay blocked until the exact IDs and five records agree.

## Date and lifecycle findings

- The page's match day is Dec 10 in Africa/Lagos; local competition date and UTC date can differ. Convert from provider kickoff instant to WAT before grouping the calendar.
- The saved audit stores `kickoff_utc: null` for all rows. It cannot prove the underlying UTC timestamp or independently certify exact date conversion.
- In the captured snapshot, fixture statuses were mostly live minute labels or kickoff strings, and scores were null. This is why final-score checks above rely on separate published results.
- The user-visible FT/In Play mismatch was a separate frontend label bug. The local lifecycle fix and tests are described in `SPORTYMILL_FIXTURE_LIFECYCLE_AUDIT.md`.

## Local regression verification and release status

- Focused suites after the latest code changes: 85 passed for form/lifecycle/calendar/migration regression modules; 8 passed for legacy database device and slip migrations plus session routes; 7 passed for corrected unknown-data and frozen-ledger checks. Python compilation, JavaScript syntax, and `git diff --check` pass.
- Python compilation and JavaScript syntax checks passed.
- No live provider call, production DB change, commit, push or deployment was done.
- The last isolated full suite, before the latest migration and test-contract corrections, was **421 passed, 33 failed, 1 skipped** in 511 seconds. It exposed real legacy device-schema and stale-test-contract defects; the device migration and several contract tests have since been fixed and passed focused tests. Historical November fixture rows and the pre-migration backup/old 523-row ledger are still absent, and the entire suite has not yet been rerun after those fixes. Release readiness is therefore not established.
