# Stage 2.9.5 P2.6B — Archived Challenger coverage recovery (research only)

## VERIFIED ROOT CAUSE
Direct Supabase query on 26 Dec 2026: in the 18–22 Dec 2026 cohort, 269 of 269 archived race snapshots have `form_response_raw` but **no `stage291` key**. On 23 Dec: 55/55 have stage291, 43 full-field. On 24 Dec: 23/23 have stage291, 17 full-field. So the primary 287 'incomplete Challenger' count is **not** evidence of widespread bad career aggregates: 269 have no stored at-lock Challenger at all; remaining 18 are incomplete stored snapshots on 23/24 Dec. Do NOT claim archived-form replays were originally locked.

## Install (Codespaces, same repo)

Upload `stage295_p26b_build.zip` into repo root, then:

```bash
unzip -o stage295_p26b_build.zip
python -m unittest discover -s stage295_p26b_tests -v
python -m stage295_p26b --from-date 2026-12-18 --to-date 2026-12-24 --out stage295_p26b_outputs
```

Needs existing `stage2_9_1_challenger_shadow/shadow.py` and `points_engine.py` (original frozen scorer), `supabase` Python library, `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY`. Does **not** alter database or production code.

### Outputs
- `audit.json`: counts and explicit cohort separation.
- `source_diagnostics.csv`: recorded vs missing shadows, provenance, field integrity, recovery reason.
- `recovered_research_grades.csv`: official-result comparisons, with strict scratch exclusions.
- `cohort_summary.csv`: Production vs Challenger within **separate** ORIGINAL_AT_LOCK and RETROSPECTIVE_ARCHIVED_INPUT cohorts.

## Safety and interpretation
- Replays missing shadows by calling `build_shadow` from the repo with a *copy* of the archived raw payload. It is not a new trained scorer. No overwrite of the original snapshots.
- Uses source receipt timestamp <= lock creation < scheduled race start; cannot independently certify FormFav source-vintage or actual race-off time.
- Existing recorded **incomplete/failed** stage291 shadows are never replaced. Their failure is separately reported.
- Original Production ranking field must match the original archived form runner identities; otherwise abstain.
- No after-the-fact removal of scratched runners, no rewrite of ranking, no later data input in scoring. Excludes locked fields when final results show any scratched runner.
- `RETROSPECTIVE_ARCHIVED_INPUT` metrics are NOT prospective or original-lock outcomes. Never pool with `ORIGINAL_AT_LOCK` or use to promote V2.
- Hybrid50 unavailable on most earlier dates; P2.6B does not synthesize Hybrid rankings.
- Retrospective outcomes are graded for *research context*, not an independently valid holdout or evidence of prospective uplift.
- No bookmaker ROI is calculated; don't substitute missing Sportsbet prices or assume universal place terms.

## Next
Use expanded cohort to locate weak form-aggregate coverage and scratch-state problems. Build P2.7 proper pre-race automatic Challenger V2 shadow capture, and evaluate **future** genuinely locked predictions over multiple dates. Only consider research rating changes after prospectively frozen evidence.
