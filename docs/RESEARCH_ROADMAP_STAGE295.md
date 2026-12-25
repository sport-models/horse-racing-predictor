# Horse Racing Prediction Research Roadmap — pinned source of truth

**Version:** 2026-12-24 | **Repository:** `sport-models/horse-racing-predictor`

Never modify Production v0.2 scoring or archived locks, Challenger 2.9.1, Hybrid 2.9.3, existing results, or immutable timestamps for research. Predictive rankings never use odds. Live promotions remain closed until prospective evaluation evidence is sufficient.

## P1 — Ranking Error Attribution — BUILT, sandbox only

- Read immutable pre-race Production, Challenger and Hybrid rankings against final outcomes.
- Produce: winner rank, selected Top-1 finishing position and 1st/2nd/3rd classification, Top-3 **winner containment** (not confused with actual place finishes), engine agreements, coverage/abstention, missing-score count, annotated error categories and common-race summaries.
- Files: `stage295_p1/engine.py`, `stage295_p1/__main__.py`, `stage295_tests/test_p1.py`.
- Run read-only: `python -m stage295_p1 --date 2026-12-24 --out stage295_outputs`.
- This P1 diagnostics release does **not** make causal claims or change rankings. Next P1 tasks: validate full historical walk-forward cohort, explain difficult disagreements with pre-lock feature audit, add uncertainty intervals, acceptance checks.

## P2 — Opposition Strength — PLANNED

- Inspect at-lock individual dated prior runs and opposition identity/field quality. Do not use finishing position or race class as substitutes for opponent strength.
- Implement a controlled weak-field versus strong-field experiment, opposition quality rating with timestamps and uncertainty, assess rank/probability effect across equal race cohorts.
- Walk-forward validation; isolated change then combined challenge.

## P3 — Pace and Suitability — PLANNED

- Audit pre-lock availability and provenance of pace maps, distance, going, track, barrier, weight and field composition.
- Build race-relative pace projection and suitability only with supported historical evidence; compare independent lift and interactions against frozen models.

## P4 — Limited Form / Debutants — PLANNED

- Distinguish debutant, no individual dated runs, missing aggregated statistics, unscored horse and official scratching.
- Trials/opposition research, shrinkage and explicit uncertainty, safe abstention, no fabricated ratings, verified out-of-sample evidence.

## Permanent evaluation and release rules

- Same-race comparisons for Production, Challenger, Hybrid and all experiments; separate full-field eligibility and returns conditional on bet availability.
- Primary: Top-1 wins, Top-1 selected horse finishing 1/2/3, winner-ranked-in-top3, winner rank position, abstention, missing form, confident strike rate and calibration where probabilities exist.
- Secondary: betting simulation with **archived at-lock odds**, by bookmaker; user baseline $10 WIN if place odds < $2 else $10 WIN + $10 PLACE; scenarios $5 each way for each of the Top-3, $5 WIN + $10 PLACE, and $10 WIN-only / $5 WIN + $10 PLACE. Explicit simulated Top-3 payout assumption is **not** verified bookmaker settlement. Scratched/abandoned/void/dead-heats/unavailable odds are never treated silently as ordinary losses.
- No retrospective tuning of parameters on 24 Dec outcome. Chronological walk-forward, holdout, bootstrap uncertainty, multiple-hypothesis control, no post-lock feature leakage; release through SANDBOX → gated promotion only.
- Keep a clear table of *implemented / tested / rejected / production-ready* for every feature; this roadmap is the persistent record.
