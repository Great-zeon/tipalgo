# SportyMill historical form verification report

**Audit date:** 2026-12-11 (Africa/Lagos)
**Fixture examined:** Motagua vs Marathón, provider fixture ID `10197122`, saved audit `reports/live_december_10_page1_history_audit.json`.
**Scope:** saved JSON and local read-only database inspection; no new provider calls.

## Fixture identity and cutoff

The saved provider audit identifies Motagua (team ID `1610`) vs Marathón (team ID `1611`) in Honduras Liga Nacional, season `2026/2027`. It marks the provider identity match true. However, `kickoff_utc` is `null`, provider `status` is the string `01:30` (a time-like value, not an explicit lifecycle), and the target score is `[null, null]`. The saved evidence therefore cannot prove the target UTC kickoff, WAT conversion, lifecycle, or historical cutoff boundary.

## Four history collections in the saved provider audit

The audit stores five entries for each collection, each with provider fixture ID, date, opponent, result, score, competition, and season. The sequences are newest first within the saved arrays:

| Collection | IDs | Sequence | What is established / missing |
|---|---|---|---|
| Motagua overall | `10180429`, `10180379`, `924806`, `924800`, `924790` | L-W-L-W-L | Audit records dates, opponent, score, competition and season. Does not store per-match home/away team IDs or raw fixture payload. |
| Motagua home role | `10180429`, `924800`, `1609`, `9085`, `176154` | L-W-W-W-W | Same missing per-match identity fields; role assignment is asserted by the provider-history query but venue is not independently evidenced in saved rows. |
| Marathón overall | `924801`, `924797`, `924794`, `924788`, `1609` | W-W-W-W-L | Same missing per-match team IDs/raw provider rows. |
| Marathón away role | `924797`, `1609`, `144888`, `176155`, `192856` | W-L-D-D-L | Same missing per-match team IDs/raw provider rows. |

The stored score strings are in each team's perspective in this audit. Each result symbol is consistent with its displayed score. All listed dates precede the displayed target day of Dec 11, but exact comparison against the target instant cannot be certified because the target kickoff is absent. The audit reports successful provider history responses (HTTP 200) for home and away, but this is saved audit metadata, not a request made now.

## Consistency check against the supplied screen

The latest user capture presents W/D/L markers but the pasted text does not preserve the visual column boundaries, so the four displayed sequences cannot be reconstructed reliably from the attachment text alone. Earlier saved UI arrays in the audit (`screen_home_overall`, `screen_home_side`, `screen_away_overall`, `screen_away_side`) disagree with the corresponding provider arrays and are incomplete: the saved screen home overall was only four symbols and home-side only two; away overall five and away-side three. That saved audit explicitly shows each displayed list did not match the provider result (`*_match: false`). This is affirmative evidence of a prior stale/mismatched UI form problem.

## Local database cross-check

The local SQLite database was opened with query-only mode. It contains some historical results for these clubs, including Motagua–Olimpia (`924800`, Nov 23, 2–0), Olancho–Motagua (`924806`, Nov 29, 2–1), Marathón–Genesis PN (`924801`, Nov 29, 3–1), and Real España–Marathón (`924797`, Nov 22, 1–2). It does not contain the target fixture `10197122`. Multiple history IDs from the saved provider audit are absent locally, including `10180429`, `10180379`, `1609`, `9085`, `176154`, `176155`, and `192856`. The gzipped provider snapshot does not fill those missing December history records.

## Verdict

- **Saved-provider-data match records:** The four five-row arrays are internally coherent as result/score/date/competition/season summaries.
- **Factually verified exact team/venue identity for all 20 rows:** **Not established.** The audit omits per-history team IDs, full home/away names, neutral flag and raw source rows.
- **Kickoff cutoff and strict venue proof:** **Not established.** The target UTC kickoff is null and venue metadata is not retained in the rows; the cards consistently label venue as unverified.
- **Display fidelity:** **A stale/mismatched display was confirmed in the saved prior audit.** The arrays visible at that time did not equal the provider arrays.
- **Current screenshot's exact history provenance:** **Unknown.** It does not expose fixture IDs or underlying match details.

Minimum correction/evidence needed before declaring these histories verified: retain provider fixture IDs, both teams' IDs/names, kickoff UTC, final lifecycle/scores, competition and season, venue/neutral status, and provider provenance for each history row; compare those records to the exact as-of target kickoff before displaying `venue verified` or prediction-eligible status.
