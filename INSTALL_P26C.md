# Stage 2.9.5 — P2.6C (Expanded Challenger V2 Evaluation + Win/Place Value)

Read-only research. Installs `stage295_p224`, `stage295_p256`, and `stage295_p26b` alongside `stage295_p26c`. Requires the existing repository module `stage2_9_1_challenger_shadow` and a working Supabase Python dependency. Does not edit `app.py`, existing locked snapshots, Production, Hybrid50, or any Supabase records.

## Install and test (from repository root)

```bash
unzip -o stage295_p26c_build.zip
python -m unittest discover -s stage295_p26c_tests -v
```

## Analyse with archived Sportsbet prices, with confirmed place terms only

```bash
python -m stage295_p26c --from-date 2026-12-18 --to-date 2026-12-24 --bookmaker sportsbet --out stage295_p26c_outputs
```

If there are zero eligible Sportsbet prices in the original archived quotes, the ROI columns correctly remain blank. Do **not** assume Sportsbet paid a place when terms were not captured.

## Separate Betright research analysis when Sportsbet coverage is insufficient

```bash
python -m stage295_p26c --from-date 2026-12-18 --to-date 2026-12-24 --bookmaker betright --out stage295_p26c_betright_outputs
```

This is labelled **Betright**, not Sportsbet. Place bets are graded only where the *selected bookmaker's* `places_paid` and `places_paid_source=bookmaker_quote` were captured before the original lock. Bookmaker quotes are not proof that the same odds were executable, or that real bets were settled.

## Optional hypothetical all-Top-3 research

```bash
python -m stage295_p26c --from-date 2026-12-18 --to-date 2026-12-24 --bookmaker betright --assume-top3 --out stage295_p26c_assumed_top3_outputs
```

**Never mix** `--assume-top3` with terms-verified real-market simulations. `audit.json` labels this synthetic outcome explicitly. The option only assumes three places when actual place terms are absent; known bookmaker terms still govern their races.

## Reports

- `audit.json`: safety, cohorts, missing odds, date cutoffs, validation counts.
- `model_summary.csv`: Top-1 winners, Top-1 finish in Top-3, actual winner ranked in Top-3.
- `paired_comparison.csv`: same-race comparisons (P/C/V2; flag for complete Hybrid).
- `race_grades.csv`: individual scored selections, finish positions and evidence.
- `challenger_v2_rankings.csv`: per-horse opposition adjustments, rank and evidence confidence.
- `value_ticket_ledger.csv`: individual hypothetical win/place stakes and payoffs; no selection hindsight.
- `roi_summary.csv`: realized ROI per model, cohort and fixed staking strategy, **not** expected value.
- `matched_roi_summary.csv`: fair same-race, same-bookmaker, same-strategy ROI among eligible models.
- `diagnostics.csv`: missing fields, exclusions, scratch conflicts, replay type.

## What the value comparison tests

For a $10 stake, a successful place at decimal 5.00 returns $50 gross; a successful win at 3.00 returns $30 gross. A place market can therefore contribute more realized profit than a lower-priced winner. However **expected value** also requires a calibrated place probability and a win probability. This build does not infer those probabilities or claim that higher prices alone imply value.

Strategies are defined **before** results are observed: `win10` ($10 Win), `place10` ($10 Place), `five_each_way` ($5 Win + $5 Place), and `five_win_ten_place` ($5 Win + $10 Place). Winner payments and place payments are tracked separately in the ledger. Incomplete odds or settlement terms cause an abstention, not an imputed price.

## Experimental integrity

- `ORIGINAL_AT_LOCK` retains genuine pre-race saved Challenger rankings.
- `RETROSPECTIVE_ARCHIVED_INPUT` is newly replayed with the original scorer and prelock raw form; it must **never** be represented as a genuine recorded pre-race prediction.
- The opposition Elo research state freezes at the earliest snapshot lock for each date and uses only previous results passing imported/updated cutoffs.
- Full locked field grading; no retrospective scratch reranking or horse identity repair.
- Challenger V2's frozen weight is unchanged (0.15). No fitted weights or confidence tuning.
- The existing `stage293` Hybrid rankings are used only when present and full-field valid.
- There is no Production integration, no betting instruction, no certified source vintage, and no model promotion.

## Next

P2.7 prospective Challenger V2 shadow capture requires a separately reviewed live lock-path integration and regression test. This module does not claim to perform P2.7.
