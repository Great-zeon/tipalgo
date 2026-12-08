# SportyMill Historical Form Accuracy Report

**Audit date:** 2026-12-08 (Africa/Lagos)  
**Workspace revision:** `60a06e3` plus uncommitted local changes  
**Verdict:** Historical form and target fixture data are not release-ready. Provider IDs and the original provider timestamp encoding remain unverified because the saved raw payload omits them.

## Evidence limits

Read-only inspection used the disposable audit snapshot at `/private/tmp/sportymill-audit-workspace/tipalgo.db`. The original workspace database was not changed. Its rows contain `provider_fixture_id`, provider team IDs, league IDs, timestamps, scores, normalized status and a truncated `raw_payload` such as `{"league":{"id":"BSA","name":"BSA"},"status":"FT"}`. They do **not** preserve the provider's original timestamp string/timezone, competition name, country, season, venue, or neutral flag. Therefore those missing provider fields are **UNKNOWN**. Official CBF/AFA sources independently verify match details below, but cannot prove that the stored provider IDs/team IDs map to those official fixtures.

The service computes team-perspective W/D/L from saved scores. It requires five records in all four collections and excludes records with unknown/neutral venue evidence from home-only/away-only lists. The service's saved overall sequences are Atlético `D-L-D-D-L` and Vasco `L-W-W-W-W`; the proof drawer reflects stored rows, not a live provider reconciliation. Venue-scoped lists are empty/incomplete because `is_neutral` is unknown on every snapshot row. Predictions must remain blocked.

## Target fixture reconciliation

| Field | Stored snapshot | Independent official evidence |
|---|---|---|
| Provider fixture ID | `879552` | **UNKNOWN** as an official crosswalk; CBF match ID `832256` |
| Teams / IDs | Atl. Mineiro `1209` – Vasco `17990` | Atlético Mineiro – Vasco da Gama; official team IDs **UNKNOWN** |
| Competition / season | `BSA`; season **UNKNOWN** | Campeonato Brasileiro Série A, 2026 ([CBF match record](https://www.cbf.com.br/futebol-brasileiro/jogos/campeonato-brasileiro/serie-a/2026/atletico-mineiro-x-vasco-da-gama-saf/832256)) |
| Stored kickoff | 2026-11-30 22:30 UTC (timezone encoded in normalized row: **UNKNOWN**) | 2026-11-29 22:30 UTC; 2026-11-29 23:30 Africa/Lagos. CBF: Nov 29 19:30 BRT (UTC−3). |
| Score / lifecycle | 0–2; normalized `finished`, provider status `FT` | CBF confirms Atlético 0–2 Vasco, final |
| Venue / neutral | Venue and neutral flag **UNKNOWN** | Arena MRV per CBF; explicit neutral flag **UNKNOWN** |
| Discrepancy | Stored normalized timestamp is 24 hours later than the official kickoff | Do not repair until the raw provider timestamp and normalization/persistence path are available. |

## Selected underlying overall histories

Official kickoff is converted from the published Brazil local kickoff (BRT, UTC−3) to UTC and then Africa/Lagos (WAT, UTC+1). For each row, the score and official match source support result calculation. Stored row season/country/neutral metadata are **UNKNOWN**. Official 2026 competition/country are listed only where supported by the official competition source. The official source's venue name is included; whether it was flagged neutral by the provider remains **UNKNOWN**.

| Team collection / position | Provider fixture ID* | Stored team IDs (home–away) | Fixture / competition | Stored UTC → official UTC (Lagos) | Score; W/D/L | Venue evidence / service disposition |
|---|---:|---|---|---|---|---|
| Atlético overall 1 | 879546 | 1209–69157 | Atlético–Corinthians; BSA / Brazil, 2026 | Nov 26 23:00 → Nov 25 23:00 (Nov 25 20:00) | 1–1, D | Arena MRV ([CBF](https://www.cbf.com.br/futebol-brasileiro/jogos/campeonato-brasileiro/serie-a/2026/atletico-mineiro-x-corinthians/832246?view=documentos)); neutral flag **UNKNOWN**; overall yes, venue-only excluded |
| Atlético overall 2 | 1388261 | 1209–17958 | Atlético–Boca Juniors; SOU_CONM / Brazil, 2026 Sudamericana | Nov 22 22:30 → Nov 21 22:30 (Nov 21 19:30) | 0–2, L | Estadio Metropolitano, Barranquilla; AFA confirms Sudamericana final ([AFA](https://www.afa.com.ar/es/posts/boca-juniors-le-gano-2-0-a-atletico-mineiro-y-se-quedo-con-la-copa-sudamericana-en-barranquilla)); neutral; overall yes, home-only no |
| Atlético overall 3 | 879527 | 69158–1209 | Mirassol–Atlético; BSA / Brazil, 2026 | Nov 15 21:30 → Nov 14 21:30 (Nov 14 22:30) | 0–0, D | José Maria stadium ([CBF](https://www.cbf.com.br/futebol-brasileiro/jogos/campeonato-brasileiro/serie-a/2026/mirassol-x-atletico-mineiro/832235?view=escalacao)); neutral flag **UNKNOWN**; overall yes, away-only excluded |
| Atlético overall 4 | 887644 | 1209–1208 | Atlético–Grêmio; BRA_COPA / Brazil, 2026 Copa do Brasil | Nov 8 21:00 → Nov 7 21:00 (Nov 7 22:00) | 1–1, D | Arena MRV ([CBF](https://www.cbf.com.br/futebol-brasileiro/jogos/copa-do-brasil/masculino/2026/atletico-mineiro-x-gremio/835310?view=documentos)); neutral flag **UNKNOWN**; overall yes, home-only excluded |
| Atlético overall 5 | 879522 | 135017–1209 | Botafogo–Atlético; BSA / Brazil, 2026 | Nov 5 00:30 → Nov 5 00:30 (Nov 5 01:30) | 1–0, L | Estádio Nilton Santos ([CBF](https://www.cbf.com.br/futebol-brasileiro/jogos/campeonato-brasileiro/serie-a/2026/botafogo-x-atletico-mineiro/832222?view=documentos)); neutral flag **UNKNOWN**; overall yes, away-only excluded |
| Vasco overall 1 | 879542 | 1167–17990 | RB Bragantino–Vasco; BSA / Brazil, 2026 | Nov 23 22:30 → Nov 22 22:30 (Nov 22 23:30) | 1–0, L | Cícero de Souza Marques ([CBF](https://www.cbf.com.br/futebol-brasileiro/jogos/campeonato-brasileiro/serie-a/2026/red-bull-bragantino-x-vasco-da-gama-saf/832245?view=documentos)); neutral flag **UNKNOWN**; overall yes, away-only excluded |
| Vasco overall 2 | 879534 | 17990–135010 | Vasco–Internacional; BSA / Brazil, 2026 | Nov 20 22:30 → Nov 19 22:30 (Nov 19 23:30) | 2–1, W | São Januário ([CBF](https://www.cbf.com.br/futebol-brasileiro/jogos/campeonato-brasileiro/serie-a/2026/vasco-da-gama-saf-x-internacional/832232?view=documentos)); neutral flag **UNKNOWN**; overall yes, home-only excluded |
| Vasco overall 3 | 879519 | 135007–17990 | Chapecoense–Vasco; BSA / Brazil, 2026 | Nov 15 23:30 → Nov 14 23:30 (Nov 15 00:30) | 0–2, W | Arena Condá ([CBF](https://www.cbf.com.br/futebol-brasileiro/jogos/campeonato-brasileiro/serie-a/2026/chapecoense-x-vasco-da-gama-saf/832099?view=alteracoes)); neutral flag **UNKNOWN**; overall yes, away-only excluded |
| Vasco overall 4 | 887645 | 17990–17989 | Vasco–Palmeiras; BRA_COPA / Brazil, 2026 Copa do Brasil | Nov 8 20:00 → Nov 8 20:00 (Nov 8 21:00) | 2–1, W | São Januário ([CBF](https://www.cbf.com.br/futebol-brasileiro/jogos/copa-do-brasil/profissional/2026/vasco-da-gama-saf-x-palmeiras/835311?view=documentos)); neutral flag **UNKNOWN**; overall yes, home-only excluded |
| Vasco overall 5 | 879521 | 123233–17990 | Athletico Paranaense–Vasco; BSA / Brazil, 2026 | Nov 5 22:30 → Nov 4 22:30 (Nov 4 23:30) | 1–3, W | Arena da Baixada ([CBF](https://www.cbf.com.br/futebol-brasileiro/jogos/campeonato-brasileiro/serie-a/2026/athletico-paranaense-x-vasco-da-gama-saf/832228?view=escala-de-arbitros)); neutral flag **UNKNOWN**; overall yes, away-only excluded |

\* Provider fixture/team IDs are as stored; no raw provider response is available to independently corroborate the IDs. All ten snapshot rows have season and country blank, `venue=NULL`, and no neutral-ground field. The listed season/country are verified from official competition references, not from the provider data.

The source-verified score calculation yields Atlético `D-L-D-D-L` and Vasco `L-W-W-W-W`, matching the local **overall** output. This does not validate provider identity or timestamp normalization. Eight of the ten selected rows have stored kickoff exactly one day after the official kickoff; `879522` and `887645` match. The target `879552` is also one day late.

## Home-only and away-only evidence

The service currently returns no verified Atlético home-only or Vasco away-only rows because every snapshot record lacks `is_neutral=false`. This is correct fail-closed behavior. CBF identifies home grounds for the nominal home matches, but the provider history itself does not carry the venue assertion required by the service.

Candidate nominal home rows within the selected date window include Atlético fixtures `879546` (Corinthians), `1388261` (Boca, independently confirmed neutral and therefore excluded), `887644` (Grêmio), `123229` (Cruzeiro), and `164255` (Coritiba). The snapshot's five newest overall rows are not five home games. Candidate nominal away records for Vasco are `879542` (Bragantino), `879519` (Chapecoense), `879521` (Athletico), `17988` (Palmeiras), and `164257` (São Paulo). Their service venue eligibility is also **UNKNOWN** and excluded. These candidates are not represented as the service's verified venue-form output.

| Requested collection | Saved service output | Additional candidate rows not in overall table | Why no venue-form string can be certified |
|---|---|---|---|
| Atlético Mineiro home-only | Empty / incomplete | `123229`: IDs 1209–123230, Atlético–Cruzeiro, BSA, stored 2026-10-30 22:30 UTC, 0–1 (L); `164255`: IDs 1209–9125, Atlético–Coritiba, BSA, stored 2026-10-18 21:30 UTC, 1–0 (W). Official kickoff/venue for these two **UNKNOWN** in this audit. `879546`, `1388261`, and `887644` are in the overall table above. | Provider neutral flag is absent on all five; Boca–Atlético is independently neutral. The service correctly selects none. |
| Vasco away-only | Empty / incomplete | `17988`: IDs 17989–17990, Palmeiras–Vasco, BRA_COPA, stored 2026-11-01 19:00 UTC, 1–0 (L); `164257`: IDs 135014–17990, São Paulo–Vasco, BSA, stored 2026-10-18 00:00 UTC, 1–0 (L). Official kickoff/venue for these two **UNKNOWN** in this audit. `879542`, `879519`, and `879521` are in the overall table above. | Provider neutral flag is absent on all five. The service correctly selects none. |

The target `879552` is a completed fixture as of the audit and is historical evidence only; it must not appear as an upcoming betting opportunity. Current screenshot slates were not audited by this Atlético–Vasco sample.

## Initial discrepancy records and broader scope

The originally flagged rows are `1388261`, `879534`, and `879519`; all are confirmed one-day-late in the stored normalized timestamp against official local kickoff. The expanded target audit identifies additional discrepancies in `879546`, `879527`, `887644`, `879542`, and `879521`. That makes 8/10 selected historical rows plus target `879552` discrepant. Do **not** apply a blanket 24-hour shift: two selected records are correct, and original provider timestamps are unavailable. Trace ingestion and normalization with a future sanitized raw response before any data correction.

| Row | Verified official UTC | Stored UTC | Score/status | Season / country / venue evidence | Form treatment |
|---|---|---|---|---|---|
| 1388261 | 2026-11-21 22:30 | 2026-11-22 22:30 | 0–2, `FT` | 2026 Sudamericana; neutral final in Barranquilla; provider season/venue **UNKNOWN** | Overall L; exclude venue |
| 879534 | 2026-11-19 22:30 | 2026-11-20 22:30 | 2–1, `FT` | 2026 Série A; São Januário; provider neutral **UNKNOWN** | Overall W; venue excluded |
| 879519 | 2026-11-14 23:30 | 2026-11-15 23:30 | 0–2, `FT` | 2026 Série A; Arena Condá; provider neutral **UNKNOWN** | Overall W; venue excluded |

## Verification and release status

| Check | Result |
|---|---|
| Scores and overall W/D/L independently checked against official sources | 10/10 selected rows, plus target |
| Stored provider fixture IDs/team IDs independently reconciled | **No; raw API payload/crosswalk unavailable** |
| Stored vs official kickoff | **9 discrepancies: eight history rows and target are +24h; two history rows match** |
| Season/country present in saved provider evidence | **No; official competitions identify 2026/Brazil where applicable** |
| Neutral/venue metadata present in saved provider evidence | **No; all unknown except Boca–Atlético official neutral final** |
| Four collections verified and complete | **No; venue collections incomplete and prediction blocked** |
| Screenshot slates audited | **No; this report audits the Atlético–Vasco snapshot only** |

No historical rows were modified. A controlled, local raw-response capture is still required before diagnosing the exact timezone conversion defect. Staging instructions are in [SPORTYMILL_STAGING_PROVIDER_VERIFICATION.md](SPORTYMILL_STAGING_PROVIDER_VERIFICATION.md); no staging credentials were available and no provider requests were made.
