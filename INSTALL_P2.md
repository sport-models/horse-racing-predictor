# Stage 2.9.5 P2 — Opposition Strength: Evidence Audit + Gated Research Feature

**Purpose**: inspect *original at-lock FormFav payloads*, inventory actual independent dated individual run/opposition evidence, block unjustified strength calculations, and demonstrate a synthetic weak/strong field counterfactual. No use of bookmaker odds, no engine retraining, no changes to Production/Challenger/Hybrid or Supabase. No external provider/API calls except SELECT of existing archives.

## Install

Unzip in the existing Codespaces checkout. Keep your P1 scripts. In the SAME terminal where P1 already had `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY`/`SUPABASE_KEY` exported:

```bash
python -m unittest discover -s stage295_p2_tests -v
python -m stage295_p2 --date 2026-12-24 --out stage295_p2_outputs
ls -lh stage295_p2_outputs/
```

For the 2026-12-24 meeting, this queries all **23** pre-race locks and inspects the raw at-lock runner attributes. No new prediction lock and no provider requests. Offline mode `python -m stage295_p2 --date 2026-12-24 --snapshots-jsonl /path/to/snapshots.jsonl --out stage295_p2_outputs` requires row-shaped archive JSONL actually including that date.

Expected outputs: `audit.json`, `races.csv`, `runner_evidence.csv`, `prior_run_evidence.csv` (empty if no structured individual history), `issues.csv` (empty if no issues).

## Scientific interpretation

- `NO_STRUCTURED_PRIOR_RUNS`: **not** proof the horse has no runs; FormFav saved no parseable individual run records. `form`, `last20Starts`, `classProfile`, `raceClassFit` and aggregate `stats` are available in some form but cannot identify verified prior opponents.
- `DATED_PRIOR_RUNS_NO_OPPONENTS`: a parseable dated run, but no matched previous field/opponent abilities.
- `UNCERTIFIED_OPPONENT_FIELDS`: explicit opponent entries, but origin/ratings and vintage are *not independently certified*.
- `ranking_candidate_eligible=false`: intentional until independent certified opponent evidence is supplied. Never fabricate opponent qualities or score missing horses as zero.
- A synthetic math test demonstrates the same horse ranks lower and has a lower *relative synthetic softmax share* against stronger rivals; **not** an observed race probability or validated model improvement.
- `gated_opposition_feature` accepts only independently certified, timestamped pre-race strength of historical opponents and outputs a descriptive average, no predictive score or probability. Never set certifications to true just to make it pass.

Prior opposition-integrity research may exist in `opposition_strength_consolidated_v1.zip`; do **not** treat its retrospective archival sources as independently pre-lock evidence. Its opponent graph is research-only and requires independently attested fully dated historical fields.

## Gates before implementing P2 scoring

1. Source vintage evidence must be independently point-in-time verifiable, with complete opponent identities and date-appropriate abilities for past fields.
2. Match every prior performance's horse, race, active field, status and margin/conditions; all status and scratch exceptions handled.
3. Demonstrate strength-adjusted selection changes against controlled strong/weak fields, then holdout walk-forward with no post-lock leakage, same-race comparisons to frozen Production/Challenger/Hybrid, and uncertainty intervals.
4. Compare Top1, selected horse Top3, winner-in-Top3 separately, coverage and abstention; independently compare assumed Top-3 bookmaker-specific ROI using archived quoted prices. No production promotion without prospective lift.

### Git commit (do not commit secrets or generated outputs)

```bash
git add stage295_p2 stage295_p2_tests docs/RESEARCH_ROADMAP_STAGE295.md INSTALL_P2.md
git commit -m "Stage 2.9.5 P2 audit and gated opposition research"
git push
```
