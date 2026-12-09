# SportyMill December 9 Discrepancy Register

**Status:** Live read-only provider responses captured and sanitized. No database changes, commit, push, or deployment.

| ID | Fixture / scope | Finding | Classification | Priority / handling |
|---|---|---|---|---|
| D09-01 | Blooming – Real Potosí; Independiente – The Strongest; Nacional Potosí – San Antonio | Provider timestamps are Dec 7 23:00 UTC = Dec 8 00:00 Lagos. `/matches?date=Dec 7` and `date=Dec 8` both returned the same fixture IDs. | Date grouping / duplicate fixture ingestion | High. Deduplicate on provider fixture ID; display based on timestamp in Africa/Lagos. |
| D09-02 | Managua U19 – San Marcos U19 | Provider timestamp is Dec 7 23:00 UTC = Dec 8 00:00 Lagos; score 0–5. | Stale date if displayed under Dec 9 Lagos | High. Treat as Dec 8 Lagos result; youth competition remains prediction-gated. |
| D09-03 | Atlético Nacional – Once Caldas; Santa Fe – Medellín | Official DIMAYOR schedule is Dec 9 19:30 Colombia; provider timestamp is Dec 10 00:30 UTC = Dec 10 01:30 Lagos. | Calendar date discrepancy if assigned to Dec 9 Lagos | High. Group under Dec 10 in Lagos. `VERIFY` can remain a lifecycle label. |
| D09-04 | América – Bucaramanga; Millonarios – Cali | Provider timestamps are Dec 9 01:15 UTC = Dec 9 02:15 Lagos; scores 1–2 and 2–2. | Correct Dec 9 Lagos result | Resolved by provider identity/timestamp; official score links still needed for release-grade confirmation. |
| D09-05 | Real España – Olimpia | Provider timestamp is Dec 10 01:30 UTC = Dec 10 02:30 Lagos. | Calendar date discrepancy if assigned to Dec 9 Lagos | High. Group under Dec 10 Lagos. |
| D09-06 | Alajuelense – Saprissa | Provider fixture is Dec 10 02:00 UTC = Dec 10 03:00 Lagos; target appears only in Saprissa history. | History coverage asymmetry and calendar date | High. Fixture identity comes from `/matches`; record missing from Alajuelense history is a provider coverage gap. |
| D09-07 | Guadalajara – Monterrey women | Provider timestamp is Dec 10 02:07 UTC = Dec 10 03:07 Lagos; Chivas announced Dec 9 20:00 local. | Calendar date is Dec 10 Lagos; 7-minute kickoff mismatch | Medium. Preserve provider timestamp and compare exact official schedule revision. |
| D09-08 | Persekabpas – Persipal | LFA fixture `8762327` says Persekabpas–Persipal 1–1. Official iLeague lists Persekabpas–Donggala United. | Serious opponent/team mapping conflict | Critical. Keep provider response and record unchanged pending source reconciliation; never substitute a name based on fuzzy matching. |
| D09-09 | Kairat U19 – Hradec Králové U19 | Provider match score 1–0, penalties 3–4. | Match result versus tie progression | Medium. Store/display score and shootout outcome separately. |
| D09-10 | All 25 home/away history pairs | `/team_matches` responses give five overall records and five provider-listed nominal-side candidates after targeted season requests, but no venue or neutral field. | Venue classification unsupported | Critical for predictions. Keep strict home-only/away-only collections empty and prediction ineligible. |
| D09-11 | Exact SportyMill card payload | Fixture identities are mapped from the 25 transcribed team pairs, but the exact first-page UI payload was not exported. | UI-to-provider identity comparison incomplete | High. Capture sanitized card JSON to prove the UI used these IDs and displayed these sequences. |
| D09-12 | Displayed W/D/L arrays | Provider sequences have been computed from scores; exact sequences shown in the target UI were not locally captured. | Rendered form comparison incomplete | High. Compare the sanitized card export against `reports/december_09_history_record_audit_sanitized.json`. |
| D09-13 | Season metadata | API response supplies a season at response level; individual match records omit season in this sample. | Match-level season provenance incomplete | Medium. Preserve response season separately; do not claim a match-specific season from it. |
| D09-14 | All 25 odds/predictions | This verification did not retrieve bookmaker odds. Venue evidence remains insufficient regardless of odds. | Odds unavailable; independent prediction gates remain | Odds feed is still needed for priced picks; strict form/fixture gates remain separate prerequisites. |

## Implemented locally during this follow-up

- Increased calendar history fetch concurrency from 3 to 10 while retaining the shared 0.65-second provider pacing limit (~1.43 requests/second).
- Calendar history retrieval now fetches only the nominal side required by each card and aggregates both sides if a team has multiple roles in the batch. It stops after at most two earlier seasons for that calendar job. Missing evidence remains incomplete and prediction-ineligible.
- Completed team histories are committed as each team finishes, so browser polls can render completed fixture forms without waiting for the slowest team in the page batch.
- Reduced visible client polling from up to 18 × 10 seconds (three minutes) to a progressive schedule capped near one minute; timed-out histories stop showing an endless spinner and do not receive synthetic replacements.
- Preserved season metadata from the provider response on normalized history records.

Focused local regression checks are recorded in the handoff update. No changes were deployed.
