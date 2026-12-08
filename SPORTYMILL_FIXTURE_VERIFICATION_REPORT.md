# SportyMill Fixture Verification Report

**Audit date:** 2026-12-08 (Africa/Lagos)  
**Dataset:** December 8, 2026 examples named in the supplied request and screenshot notes

## Independently checked examples

| Fixture | SportyMill/request value | Independent finding | Date/lifecycle assessment |
|---|---|---|---|
| Blooming vs Real Potosí | 0–2 | Score corroborated. | Scheduled locally in Bolivia for Dec 7, 19:00 BOT; that is Dec 8, 00:00 in Lagos. A Dec 8 Lagos label is correct. [SoccerTab](https://www.soccertab.com/league.php?id=19), [TheFootballTube](https://thefootballtube.com/es/competitions/primera-division-344) |
| Independiente Petrolero vs The Strongest | 3–5 | Score corroborated. | Dec 7, 19:00 BOT converts to Dec 8, 00:00 Lagos. [SoccerTab](https://www.soccertab.com/league.php?id=19), [Stadiumo](https://stadiumo.com/es/tournament/football/division-profesional/gfby7xwmwx9i0pro) |
| Nacional Potosí vs San Antonio Bulo Bulo | 3–0 | Score corroborated. | Dec 7, 19:00 BOT converts to Dec 8, 00:00 Lagos. [Stadiumo](https://stadiumo.com/es-mx/match/football/nacional-potosi-san-antonio-bulo-bulo/hapgq2rs9dizwhue) |
| Deportes Antofagasta vs San Marcos de Arica | 1–0 | Score corroborated by the Chilean competition and local reporting. | The match was played Dec 6 in Chile; the fixture source reports 23:30 UTC, which is Dec 7, 00:30 Lagos. A SportyMill Dec 8 label would be wrong by one Lagos calendar day. [Campeonato Chileno](https://www.campeonatochileno.cl/match/deportes-antofagasta-san-marcos-de-arica-2026-12-06/), [Cooperativa](https://www.cooperativa.cl/noticias/deportes/futbol/liga-de-ascenso/antofagasta-volvio-a-derrotar-a-san-marcos-y-luchara-por-el-ascenso-a/2026-12-06/223959.html), [Pitchside](https://pitchside.soccer/es/matches/193580) |
| Millonarios vs Deportivo Cali | Fixture listed for Dec 8, 20:15 Colombia time | Official programming confirms the fixture/date/time. | 20:15 Colombia time (UTC−5) converts to Dec 9, 02:15 Lagos. If the calendar claims Africa/Lagos dates, it must display Dec 9. [DIMAYOR notice](https://www.dimayor.com.co/2026/12/03/comunicado-oficial-dimayor-expresa-su-profunda-inconformidad-frente-a-las-decisiones-de-sencia-y-la-comision-local-de-futbol-de-bogota/), [Bogotá government](https://bogota.gov.co/mi-ciudad/gobierno/2026-12/millonarios-vs-deportivo-cali-en-bogota-martes-8-de-diciembre-de-2026) |
| América de Cali vs Atlético Bucaramanga | Listed in same Dec 8 Colombia schedule | Fixture is reported for the Dec 8 simultaneous schedule. | The reported 20:15 Colombia kickoff converts to Dec 9, 02:15 Lagos. The exact official fixture record/ID from SportyMill was not available for comparison. [Tropicana FM](https://www.tropicanafm.com/2026/que-debe-pasar-para-que-haya-una-final-entre-millonarios-vs-santa-fe-en-la-liga-colombiana-estas-son-las-cuentas-482822.html) |
| Vancouver Whitecaps vs San Jose Earthquakes | 4–2 | Score corroborated by match coverage. | It was played Dec 6, not an upcoming Dec 8 event. It belongs in results/history, not the upcoming fixture slate. [AS](https://as.com/us/futbol/thomas-muller-comanda-la-remontada-de-vancouver-con-doblete-y-lo-lleva-a-la-final-del-oeste-f202612-n/) |
| PSM Makassar vs Persik Kediri | 2–1 | Score corroborated by the Indonesian broadcaster Indosiar. | The broadcaster's match publication is dated Dec 8. SportyMill provider fixture ID and exact kickoff were not available for comparison. [Indosiar match result](https://www.youtube.com/watch?v=MpJdoYGRsWk) |

## Not verified in this pass

The supplied notes name Real España vs Estrella Roja, San Luis vs Recoleta, Independiente Medellín vs Atlético Nacional, and Olimpo vs Cipolletti as score checks. Their score claims were not re-established from a primary source during this audit. The pasted notes themselves report previous corroboration but do not preserve fixture IDs or source URLs. Their score/date/status in SportyMill therefore remain **UNVERIFIED** here.

The first screenshot's Brazil Paraense U20, Lebanon Premier League, UEFA Youth League, Tunisia Ligue 2, Angola Girabola, Saudi First Division, Egypt Premier League, and Coppa Italia Serie C examples were not all reconciled against authoritative competition schedules and exact provider fixture IDs. They also remain **UNVERIFIED**. Youth fixture eligibility should remain prediction-ineligible unless the model contract explicitly supports the competition.

## Fixture identity and IDs

No SportyMill provider fixture IDs or raw provider payloads for these screenshot examples were supplied with the request. Independent score confirmation does not prove the app paired the correct provider ID, competition, season, or kickoff. A complete fixture reconciliation needs the actual card payload and provider IDs from a sanitized local/staging response. No production database or calendar endpoint was accessed for this report.

## Date conclusions

Use the IANA timezone `Africa/Lagos` for the calendar label and UTC for storage. Two clear date boundary classes appear in the batch:

- Bolivia fixtures at 19:00 BOT on Dec 7 are Dec 8 in Lagos; the Dec 8 label is valid.
- Colombia fixtures at 20:15 COT on Dec 8 are Dec 9 in Lagos; a Lagos calendar should label them Dec 9.
- Antofagasta's match was completed Dec 6 local / Dec 7 Lagos; a Dec 8 upcoming label is stale/wrong.
- Vancouver's Dec 6 result cannot remain an upcoming fixture on Dec 8.
