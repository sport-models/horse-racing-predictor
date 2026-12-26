# Stage 2.9.5 — P2.2 + P2.3 + P2.4 research build

**Sandbox, read-only, no existing files replaced.** This package is not Challenger V2 and is not authorised for production selection or staking.

## Install and run

1. Upload `stage295_p224_build.zip` to your `horse-racing-predictor` Codespace.
2. From repository root, run:

```bash
unzip -o stage295_p224_build.zip
python -m unittest discover -s stage295_p224_tests -v
python -m stage295_p224 --date 2026-12-24 --out stage295_p224_outputs
ls -lh stage295_p224_outputs/
```

Supabase connection uses the **existing** `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY` (or `SUPABASE_KEY`) Codespaces environment variables. Do **not** paste keys or commit them. Uses the installed `supabase` Python package (`pip install supabase` only if your Codespace lacks it).

## Inputs / evidence

- `public.runner_results`: finishing positions, horse keys, race, `imported_at`, `result_updated_at`.
- `public.v061_prospective_snapshots`: immutable target runners/ranks, lock timestamps and race-class label from the original form response.
- `public.v061b_hist_races`: historic form's `raceClass` when present.
- Existing historical race-class records are only considered when their **database capture timestamp** is no later than the current prediction's lock.
- Only prior dates whose entire result record was imported and last updated **before** the current target's lock are accepted. Other records are excluded, not re-created from today's results. Horse identity matches on normalized name only and is **provisional**.

## Logic

- P2.2: normalizes available class family labels (e.g. BM58, G1, MDN) conservatively; calculates empirical means of **pre-event** observed participant ability, shrunk toward the global sample. Small class cohorts explicitly flagged. These are *not* absolute class conversion points or certified ratings.
- P2.3: sequential pairwise Elo research index (`BASE=1500`, `K=20`); ratings for the entire same date are frozen before any updates, stopping same-day look-ahead. Each prior horse race stores opponent rating strength **before** that race. More credit is allocated for beating better-rated opposition by the pairwise expected-result formula. The value 1500 is merely a neutral initial index, not calibrated probability.
- P2.4: calculates each today's horse ability index, compares to the median of the actual archived target contenders and ranks horses by the research index. Reports historical sample size and opponent evidence coverage. No mutation of Production/Challenger/Hybrid ranks, and no odds used.

## Output

- `audit.json` — quantitative run audit, class extraction failures and governance restrictions.
- `field_relative_ratings.csv` — research indices / field-relative values beside original frozen model ranks.
- `empirical_class_baselines.csv` — evidence/sample sizes per race-class group.
- `historic_opposition_context.csv` — prior race opposition evidence for target contenders.
- `race_coverage.csv` — coverage, abstentions, source availability.
- `issues.csv` — quarantined or malformed observations.

## Known constraints / promotion gate

Historical data currently goes back to November 2026 and is sparse for many horses. This is a *demonstration candidate*, not a trained, calibrated, independently validated opposition-strength model. Class-strength means and rating improvements are not proven predictive. Actual-off and FormFav input-vintage verification are still pending. Do not assume horse names uniquely identify horses across countries. Never use results imported after a target prediction lock. No stakeholder should infer future betting performance or probabilities from these research index values.

P2.5 integrates a properly validated scorer only after evidence checks and a separate frozen-shadow build; P2.6 is a chronological, comparable-cohort holdout evaluation with Top1, selected-horse Top3, winner-in-Top3 and your full Win/Place simulation. **Do not optimise on 24 Dec results.**

## Commit source and roadmap (not generated outputs)

```bash
git add stage295_p224 stage295_p224_tests docs/RESEARCH_ROADMAP_STAGE295.md INSTALL_P224.md
git commit -m "Stage 2.9.5 P2.2-P2.4 walk-forward opposition research"
git push
```
