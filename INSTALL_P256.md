# Stage 2.9.5 — P2.5 Experimental Challenger V2 + P2.6 chronological evaluation

This package is research-only. It creates **no** SQL tables, modifies no immutable snapshots,
uses no odds in rankings, and does not attach Challenger V2 to the live prediction lock.

## Install
Upload `stage295_p256_build.zip` to the repository Codespace, then:

```bash
unzip -o stage295_p256_build.zip
python -m unittest discover -s stage295_p256_tests -v
python -m stage295_p256 --from-date 2026-12-18 --to-date 2026-12-24 --out stage295_p256_outputs
```

The installer includes the unchanged P2.2–P2.4 `stage295_p224.engine` dependency.
Requires `supabase` Python package and Codespaces environment variables
`SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY` (or `SUPABASE_KEY`). Never paste secrets
in chat or commit a `.env` file. Only Supabase SELECT requests are issued.

Runs a conservative first-lock-of-day chronological replay. It may consume significant
CPU/time for multiple dates because it replays historical results day by day. For a
smaller smoke test use `--from-date 2026-12-24 --to-date 2026-12-24`. No API
odds calls are made; archived quotes are read from immutable snapshots.

## Outputs
- `audit.json`: cohort sizes and date-level freezing times, excludes and limitations.
- `race_grades.csv`: final results for all four engines on each eligible lock.
- `challenger_v2_rankings.csv`: independent research-only experimental rankings,
  component score, evidence confidence, and frozen comparator ranks.
- `race_coverage.csv`: ranked field coverage and reasons for abstaining.
- `model_summary.csv`: model-wise ranked counts and hypothetical Sportsbet Top-3
  staking ROI across individually priced cohorts. **Not directly comparable if
  different quote coverage by model**.
- `matched_four_model_summary.csv`: the **same race cohort** for all four models,
  plus a still smaller identical-cohort Sportsbet ROI where all four picks have
  eligible archived Sportsbet quotes. Blank/null ROI means no data, NOT break even.

## Experimental logic
- Frozen Challenger original rank-percentile is the anchor.
- Frozen point-in-time P2.3 pairwise Elo relative field rating is a bounded,
  evidence-shrunk adjustment; no target results/odds enter this calculation.
- Missing prior runs, low opponent coverage and short rating history all shrink
  adjustment toward zero, preserving frozen Challenger order.
- Entire race date uses the earliest archived prediction lock as a conservative
  cutoff; historical results must have `race_date` earlier AND `imported_at` and
  `result_updated_at` no later than that cutoff.
- Existing empirical class benchmarking is observed but **not used** as a predictive
  offset because the current Nov–Dec rating sample is too small and flat.
- Exact deterministic Top-1, picked-horse Top-3 and winner-in-Top-3 measures are
  separately reported. Missing official results/ambiguous identities cause exclusion,
  not false losses.
- Sportsbet prices are explicitly optional and do not affect ranking; use archived
  and valid prices only. Original stakes: $10 Win when place price < 2, otherwise
  $10 Win + $10 Place. Other comparison modes: $5 EW on any selected horse,
  and $10 Win-only/$5 Win+$10 Place threshold mode. Places 1-3 assumed payable:
  this is a **hypothetical simulation**, not actual bookmaker settlement.

## Governance / next steps
This is an **offline Challenger V2 candidate, not the at-lock shadow deployment**.
It is a retrospective chronological evaluation and has **not independently certified
FormFav input vintage or actual off timestamps**. Do not promote without out-of-sample
and prospective evidence, a horse-identity audit, and class calibration verification.
No database writes, no production changes. Generated outputs may include individual
runner records; keep them local rather than committing them. Keep historical study
windows stable, and use later prospective locks as an untouched evaluation cohort.

To save the roadmap and P2.5/P2.6 code in Git after validation:

```bash
git add stage295_p224/__init__.py stage295_p224/engine.py stage295_p256 stage295_p256_tests docs/RESEARCH_ROADMAP_STAGE295.md INSTALL_P256.md
git commit -m "Stage 2.9.5: research Challenger V2 and chronological matched evaluation"
git push
```

`docs/RESEARCH_ROADMAP_STAGE295.md` is the canonical P1–P4 plan; it is not a pinned
GitHub issue. To pin an issue, create one in GitHub, then use `...` -> `Pin issue`.
