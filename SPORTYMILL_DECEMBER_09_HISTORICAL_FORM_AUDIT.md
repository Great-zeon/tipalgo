# SportyMill December 9 Historical Form Audit

**Scope:** Four collections per fixture for the 25 fixture pairs in the supplied note.  
**Source:** Sanitized Live Football API `/team_matches` responses for 50 exact provider team IDs, plus targeted season responses where the first response lacked five records for the needed side.  
**Result calculation:** Independently recomputed from each match score, from the target team's perspective, newest first.  
**Venue result:** No home-only/away-only collection can be certified because the provider responses contain no venue or neutral-ground field.

## Coverage summary

- 50/50 overall collections have five completed records before the target kickoff.
- 50/50 nominal-side candidate lists have five records after targeted earlier-season fetches.
- 0/50 venue-specific collections are independently verified. Their candidate records remain excluded because neutral status is unknown.
- Provider target fixture exists in both teams' histories for 24/25 fixtures, one team's history for 1/25, and neither for 0/25. The one-sided case is Alajuelense–Saprissa: its target fixture is present in Saprissa's response only.
- The exact sequences rendered by SportyMill were not included in the local card payload, so comparison against each UI sequence remains unproven. Provider sequences below are independently calculated from the saved match records.

## Computed sequences

Each sequence is newest first. `Home-side candidates` and `Away-side candidates` are the provider's nominal home/away ordering; they are **not** called verified home/away history because neutral-ground status is absent.

| # | Fixture | Home overall | Home-side candidates | Away overall | Away-side candidates |
|---:|---|---|---|---|---|
| 1 | Blooming – Real Potosí | `LWLLW` | `WLDDL` | `LWDWL` | `WLWDL` |
| 2 | Independiente – The Strongest | `DWDLD` | `WDLWW` | `DLWLL` | `LLLDL` |
| 3 | Nacional Potosí – San Antonio BB | `DWWLD` | `WLDWW` | `WLLLW` | `LLWLL` |
| 4 | Managua U19 – San Marcos U19 | `WLWWW` | `LWWLW` | `LWLLD` | `WLDLW` |
| 5 | Universitario – Alianza Lima | `WDLDD` | `WDDWD` | `WDWLW` | `DLWWD` |
| 6 | Atlético Nacional – Once Caldas | `LDDWD` | `DWDDW` | `LWLLD` | `LLDDW` |
| 7 | Santa Fe – Medellín | `WDDWL` | `DWWLW` | `WLWLW` | `LLWWL` |
| 8 | América – Bucaramanga | `DLDWD` | `LWDDW` | `WWDLD` | `DLWLL` |
| 9 | Millonarios – Cali | `LWDWD` | `DWWDD` | `DLDLD` | `LLDDW` |
| 10 | Real España – Olimpia | `WLLLD` | `WLWWW` | `WLWWW` | `LWWWL` |
| 11 | Alajuelense – Saprissa | `WDWDW` | `WWWWW` | `WWWWD` | `WWLDL` |
| 12 | Guadalajara – Monterrey | `DDLWW` | `DLWWL` | `WWWWD` | `WWDWW` |
| 13 | Leonessa – Albirex | `LWLLD` | `WDWLL` | `WWLWL` | `WLLLW` |
| 14 | Arema – Java United | `WWWLL` | `WLWDD` | `WLDDW` | `LDDDD` |
| 15 | PSIM – PSS Sleman | `LLWWD` | `LWLWL` | `WLLLD` | `LLLLD` |
| 16 | Chonburi U21 – Pattaya United | `LWLDW` | `LDWLD` | `LLLLD` | `LLLLL` |
| 17 | Persekabpas – Persipal | `LLDWW` | `DWWLW` | `WDDLD` | `DDLLL` |
| 18 | Fenerbahçe – Hakkarigücü | `WWLWW` | `WLWWW` | `WDWDW` | `DDWWW` |
| 19 | Haymana – Galatasaray | `DDLWL` | `DWLLL` | `WLWDW` | `LDWWD` |
| 20 | Gamba – Urawa | `DLWWL` | `DWLLD` | `DLDLD` | `LLDDL` |
| 21 | Machida – Tokyo Verdy | `DWWLD` | `DWWDD` | `WLLDW` | `LLWWD` |
| 22 | Kashima – Cerezo | `LDDWD` | `DWDWW` | `DLDLD` | `LDLWL` |
| 23 | Kairat U19 – Hradec Králové U19 | `LDWWW` | `DWWLL` | `WWWWW` | `WWWLW` |
| 24 | Renofa – Kumamoto | `WLWDW` | `LWDLW` | `LDWLL` | `DLLDW` |
| 25 | Bengaluru United – Shillong | `DDDLD` | `DDWWW` | `DLLWD` | `LWDWW` |

## Four-collection disposition

For each fixture, the JSON evidence contains:

1. Five completed home-team overall records.
2. Five nominal home-side candidates, excluded from a verified home-only set because venue/neutral evidence is missing.
3. Five completed away-team overall records.
4. Five nominal away-side candidates, excluded from a verified away-only set for the same reason.

The record-level artifact includes fixture/team IDs, competition ID/name/country, provider response season, UTC kickoff, Lagos timestamp/date, lifecycle, score, team-perspective result, nominal side, venue/neutral status, provenance, and inclusion/exclusion reason for each selected record/candidate. Match-specific season is marked unknown when the provider did not include it on the individual fixture.

**Prediction readiness remains fail-closed.** The provider-listed sequences are sufficient to compare basic result calculations, but they do not establish that a match was played at the nominal home ground or was not neutral. Do not promote these candidates to verified venue evidence. Youth fixtures also remain subject to the product's competition eligibility rules.

## Comparison limit

The exact SportyMill W/D/L arrays from the target page were not available in the local request payload or database copy. Therefore this audit proves the provider sequences and score-perspective calculations, but it cannot claim that every rendered card matches them. Provide a sanitized card export to complete that UI-to-provider comparison.

Full record-level evidence: [sanitized audit JSON](reports/december_09_history_record_audit_sanitized.json). Raw provider response caches are sanitized and stored as `reports/live_provider_team_matches_*_sanitized.json`.
