# SportyMill December 9 Fixture Audit

**Audit date:** 2026-12-09 (Africa/Lagos)  
**Scope:** All 25 fixture pairs transcribed in the supplied audit note.  
**Provider check:** Live Football API read-only GET requests; sanitized responses saved under `reports/`.  
**Database handling:** No production endpoint/database was accessed. The local database was not changed.

## Provider identity and kickoff reconciliation

The table below maps the 25 transcribed pairs to provider fixture and team IDs. Kickoff is from the team history record's Unix timestamp when available. For Alajuelense–Saprissa, neither history response contained the target fixture, so kickoff is derived from the provider `/matches` UTC response date and kickoff time. Scores/statuses below match the provider fixture response; for 24 fixtures, the target record also appears in both teams' history responses. Costa Rica's target appears only in Saprissa's response.

| # | Provider fixture / team IDs | Competition / ID | Kickoff UTC / Lagos | Provider status / score | Target in home / away history |
|---:|---|---|---|---|---|
| 1 | `10177220` / `1388–69743` | Bolivia, Primera División / `1379` | Dec 7 23:00 / Dec 8 00:00 | FT 0–2 | Yes / Yes |
| 2 | `10177221` / `69744–9168` | Bolivia, Primera División / `1379` | Dec 7 23:00 / Dec 8 00:00 | FT 3–5 | Yes / Yes |
| 3 | `10177222` / `9114–18600` | Bolivia, Primera División / `1379` | Dec 7 23:00 / Dec 8 00:00 | FT 3–0 | Yes / Yes |
| 4 | `10192648` / `165493–135276` | Nicaragua, Liga Primera Juvenil / `8303` | Dec 7 23:00 / Dec 8 00:00 | FT 0–5 | Yes / Yes |
| 5 | `10193304` / `18574–135076` | Peru, Primera Division / `1358` | Dec 8 23:00 / Dec 9 00:00 | FT 0–1 | Yes / Yes |
| 6 | `10190748` / `1330–1334` | Colombia, Primera A / `1318` | Dec 10 00:30 / Dec 10 01:30 | Scheduled | Yes / Yes |
| 7 | `10190749` / `1333–1323` | Colombia, Primera A / `1318` | Dec 10 00:30 / Dec 10 01:30 | Scheduled | Yes / Yes |
| 8 | `10190711` / `144537–1329` | Colombia, Primera A / `1318` | Dec 9 01:15 / Dec 9 02:15 | FT 1–2 | Yes / Yes |
| 9 | `10190712` / `161145–1320` | Colombia, Primera A / `1318` | Dec 9 01:15 / Dec 9 02:15 | FT 2–2 | Yes / Yes |
| 10 | `10197756` / `19664–9160` | Honduras, Liga Nacional / `1608` | Dec 10 01:30 / Dec 10 02:30 | Scheduled | Yes / Yes |
| 11 | `10187988` / `1587–1586` | Costa Rica, Primera División / `1584` | Dec 10 02:00 / Dec 10 03:00 | Scheduled | No / Yes |
| 12 | `10175966` / `9108–8743` | Mexico, Liga MX Femenil / `1796` | Dec 10 02:07 / Dec 10 03:07 | Scheduled | Yes / Yes |
| 13 | `9735500` / `18195–19957` | Japan, WE League Women / `8182` | Dec 9 03:00 / Dec 9 04:00 | FT 1–0 | Yes / Yes |
| 14 | `1205511` / `70259–123497` | Indonesia, League 1 / `8119` | Dec 9 08:30 / Dec 9 09:30 | FT 0–3 | Yes / Yes |
| 15 | `1205514` / `19232–19236` | Indonesia, League 1 / `8119` | Dec 9 08:30 / Dec 9 09:30 | FT 2–1 | Yes / Yes |
| 16 | `9402583` / `174499–135303` | Thailand, Youth League / `1982` | Dec 9 08:30 / Dec 9 09:30 | FT 0–0 | Yes / Yes |
| 17 | `8762327` / `336301–274704` | Indonesia, Liga Nusantara / `8122` | Dec 9 08:30 / Dec 9 09:30 | FT 1–1 | Yes / Yes |
| 18 | `9317842` / `17973–138092` | Turkey, Super League Women / `1198` | Dec 9 09:00 / Dec 9 10:00 | Postponed | Yes / Yes |
| 19 | `9317841` / `17976–8731` | Turkey, Super League Women / `1198` | Dec 9 10:00 / Dec 9 11:00 | FT 1–2 | Yes / Yes |
| 20 | `1224627` / `17819–69113` | Japan, Emperor Cup / `8165` | Dec 9 09:00 / Dec 9 10:00 | FT 2–1 | Yes / Yes |
| 21 | `1224628` / `17818–17816` | Japan, Emperor Cup / `8165` | Dec 9 09:30 / Dec 9 10:30 | FT 3–2 | Yes / Yes |
| 22 | `1224630` / `69106–69107` | Japan, Emperor Cup / `8165` | Dec 9 10:00 / Dec 9 11:00 | FT 2–0 | Yes / Yes |
| 23 | `8434879` / `138058–71483` | Europe, UEFA Youth League / `7976` | Dec 9 09:00 / Dec 9 10:00 | FT 1–0; shootout 3–4 | Yes / Yes |
| 24 | `1238372` / `70572–70582` | Japan, J3 League / `8171` | Dec 9 09:00 / Dec 9 10:00 | FT 3–1 | Yes / Yes |
| 25 | `1201122` / `19371–70498` | India, I-League / `8115` | Dec 9 10:00 / Dec 9 11:00 | FT 1–0 | Yes / Yes |

## Findings

1. **Calendar grouping must use the kickoff timestamp, not the queried API date.** The three Bolivia fixtures and Managua U19–San Marcos were played Dec 7 23:00 UTC, which is Dec 8 00:00 Lagos. They are not Dec 9 Lagos fixtures. The provider returned these same four fixture IDs for both `/matches?date=2026-12-07` and `/matches?date=2026-12-08`; deduplicate by fixture ID and group using the timestamp.
2. **Two Colombian scheduled matches belong on Dec 10 in Lagos.** DIMAYOR lists Atlético Nacional–Once Caldas and Santa Fe–Medellín for Dec 9 at 19:30 Colombia time; the provider timestamps convert to Dec 10 01:30 Lagos. The `VERIFY` lifecycle label itself is not evidence of a wrong fixture. [Official DIMAYOR schedule](https://dimayor.com.co/wp-content/uploads/2026/12/PROG-CUAD-LIGA-BETPLAY-DIMAYOR-II-2026-V59_compressed-1.pdf#page=3)
3. **América–Bucaramanga and Millonarios–Cali are Dec 9 Lagos results.** Their timestamps are Dec 9 01:15 UTC / 02:15 Lagos; provider scores are 1–2 and 2–2.
4. **Alajuelense–Saprissa and Guadalajara–Monterrey are Dec 10 Lagos fixtures.** Provider timestamps are 03:00 and 03:07 Lagos, respectively. Chivas' announcement schedules its semifinal for Dec 9 at 20:00 Guadalajara time, which crosses into Dec 10 in Lagos. [Chivas announcement](https://www.chivasfemenil.mx/es/noticias/41858/Listas-las-citas-de-Chivas-Femenil-para-las-Semifinales-ante-Rayadas)
5. **Persekabpas opponent conflict remains critical.** The Live Football API reports fixture `8762327`, Persekabpas (`336301`)–Persipal (`274704`), 1–1. Official iLeague lists Persekabpas–Donggala United on Dec 9. The provider's fixture/team IDs therefore conflict with the published schedule; do not rewrite historical rows without the provider's original mapping explanation. [Official iLeague schedule](https://ileague.id/fixtures/index/LIGA%20NUSANTARA%202026-27/7)
6. **Kairat's match result and tie progression differ.** The provider reports a 1–0 match score and penalties 3–4 to Hradec Králové. Preserve match score and shootout/tie outcome as separate data.

Provider match and history responses agree on fixture ID, team IDs, competition ID, kickoff, status and score wherever the target appears in both histories. Costa Rica's target appears only in the away team's history; use the fixture response for the event and keep the missing home-history copy visible as a coverage gap.

## Evidence still missing

- The exact first-page card JSON from the running UI was not present locally. The provider IDs above are exact matches for the 25 transcribed team pairs, but this does not prove the UI rendered these same IDs.
- Match-level season is not in the history record shape. The API supplies a season at the response level; the record-level report preserves that separately.
- Fixture score corroboration from Live Football API is not the same as independent official confirmation of every result. Bolivia, Colombia schedule, Indonesia opponent identity, and Chivas schedule have independent links above; the other supplied claims need source-by-source corroboration if release certification requires it.

See [sanitized fixture manifest](reports/december_09_fixture_manifest_sanitized.json), [sanitized history record audit](reports/december_09_history_record_audit_sanitized.json), and [provider connectivity report](SPORTYMILL_DECEMBER_09_PROVIDER_CONNECTIVITY_REPORT.md). No database row was changed.
