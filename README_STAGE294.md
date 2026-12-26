# Stage 2.9.4 — Assumed Top-3 Sportsbet Win / Place ROI

**Research-only; read-only inputs; creates local reports. No Supabase writes, no API calls, no changes to Production v0.2, Challenger 2.9.1, Hybrid 50 or historical locks.**

## Behaviour

- Pre-race Sportsbet odds from the previously validated Stage 2.9.2 CSV, never SP or other bookmakers. Stale/missing/duplicate/invalid quotations remain excluded.
- If locked **Place odds < $2**, stake **$10 WIN**. Only position 1 wins; second and third lose $10 because there is no Place leg.
- If locked **Place odds >= $2**, stake **$10 WIN + $10 PLACE**. Position 1 returns both Win and Place; position 2 or 3 receives $10 times locked Place price; position 4+ loses both legs. Top three assumed paid even if `places_paid` is missing.
- Two-way winner dead heat halves WIN gross; PLACE is paid fully for top three under this hypothetical policy. Other ambiguous outcomes remain excluded.
- Preserve all exclusions (missing/unfinished official results, scratchings, no complete ranked field, prices missing or stale, or reconstruction parity problems).
- **Critical correction:** Stage 2.9.2 `top3_hit` measures whether *any of the candidate's top-three-ranked runners won*. It does not tell whether the *selected horse* placed. This enhancement looks up each top-ranked selection's **own finishing_position** from exported `runner_results` before calculating Place returns.
- Actual bets and true bookmaker settlement remain a separate ledger. Report label: **SIMULATED ROI — ASSUMED TOP-3 PLACES**.

## Install in Codespaces

Upload `stage294_assumed_top3_roi.zip` to repository root on your *sandbox/research branch*, not `main`:

```bash
unzip -o stage294_assumed_top3_roi.zip
python -m unittest discover -s stage294_tests -v
```

## Run existing historical comparison (using your latest post-parity Stage 2.9.2 audit)

```bash
python -m stage294 \
  --observations stage292_outputs/race_predictions_and_bets.csv \
  --results stage292_private_data/results.jsonl \
  --out stage294_outputs
python -m streamlit run stage294_dashboard.py --server.address 0.0.0.0 --server.port 8502
```

## Include new **at-lock** Stage 2.9.3 Hybrid evidence

After you export newly locked dates and rerun the Stage 2.9.2 audit, run with `--snapshots` to additionally grade frozen **prospective Hybrid 50** (`hybrid_locked_293`) from its original immutable archive, **not** a retrospective reconstruction:

```bash
python -m stage294 \
  --observations stage292_outputs/race_predictions_and_bets.csv \
  --results stage292_private_data/results.jsonl \
  --snapshots stage292_private_data/snapshots.jsonl \
  --out stage294_outputs
```

Do not use an old export that ends before the new locked races; export the expanded date range first. No result is graded until the official final result is present in your local results file.

## Generated reports

- `stage294_outputs/assumed_top3_settlements.csv`: one row per candidate/race, selected horse finishing position, Win and Place returns, stakes, exclusion reasons.
- `stage294_outputs/assumed_top3_model_summary.csv`: aggregate results by engine; candidate populations can vary.
- `stage294_outputs/assumed_top3_by_meeting.csv`: meeting/day by engine.
- `stage294_outputs/assumed_top3_common_races.csv`: matched, price-eligible races across original Production, original Challenger, and **at-lock Hybrid** where available.
- `stage294_outputs/assumed_top3_common_summary.csv`: prospective **at-lock Hybrid** head-to-head matched results.
- `stage294_outputs/assumed_top3_historical_matched_summary.csv`: historical reconstructed Hybrid (`hybrid_50`), Challenger proxy (`chal_frozen`), and original Production on common races.
- `stage294_outputs/assumed_top3_historical_matched_races.csv`: their detailed matched race records.
- `stage294_outputs/assumed_top3_audit.json`: evidence/exclusions and explicit assumption metadata.

**Warning:** A model could have a high win/top-three strike rate and negative ROI. The model with the highest observed historical ROI is not necessarily the one that will be profitable prospectively.
