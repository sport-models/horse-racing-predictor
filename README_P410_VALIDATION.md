# Stage 2.9.5 P4.10 — Offline Prospective Validation (sandbox only)

This is an **additive** package. It does **not** modify `engine.py`, `shadow.py`, the production engine, existing locked captures or Supabase. It requires the already-installed P4.10 capture repair (`d5099b3`).

## Installation

From the repository root, unpack `p410_validation_build.zip` and run:

```bash
python -m pytest -q stage295_p410_tests --import-mode=importlib
python -m pytest -q --import-mode=importlib
```

## Evaluation

Create **existing**, genuine P4.10 post-lock/pre-start capture receipts in JSON array or JSONL form. Do not retroactively construct them and call them prospective. Records are accepted only if their internal SHA-256 digest validates and their timestamps show `lock <= capture < scheduled start`. Local digest integrity **does not independently authenticate** the source or original lock.

Create a separate `outcomes.json` JSON array of verified, final runner results (`race_date`, `track`, `race_number`, `horse` or `horse_key`, `result_status: final`, `scratched` boolean, `finishing_position` integer for starters / null for scratches). Every frozen runner must have exactly one final outcome. No guessed results, no mixing races.

Optionally create `prices.json` JSON array, with one row per runner containing `race_date`, `track`, `race_number`, `horse` or `horse_key`, `captured_at_utc` (UTC-aware ISO timestamp **on or before the research capture time**), `verified: true`, `win_decimal_odds`, `place_decimal_odds`, `paid_places` (the actual recorded number of paid finishing positions), `win_eligible: true`, `place_eligible: true`. Prices and terms must be verified **at the captured quote time**, not retrieved after the race. Do not populate missing place prices/terms with guesses. For dead-heats, deductions, each-way fractions, amended official results, or other nonstandard settlement, add suitable audited settlement handling before interpreting ROI; these cases are **not supported** by this baseline evaluator.

```bash
python -m stage295_p410.validate_cli \
  --captures p410_captures.json \
  --outcomes p410_outcomes.json \
  --prices p410_prices.json \
  --out p410_validation_report.json
```

Omit `--prices` when no verified price archive exists. The CLI never connects to any external service; output goes only to the named local report. Run only against **existing** P4.10 receipts, not synthetic demonstration fixtures, when evaluating predictive effectiveness.

## Interpretation

For each scenario (baseline, Challenger, trainer, jockey, combined), the report gives top-ranked runner outcomes, descriptive top-three finishes, and separately verified win/place unit ROI. Combined ROI uses one win unit **and** one place unit per verified quote, not each-way rules. It does not equate top-three results with paid-place eligibility: ROI uses the recorded `paid_places` field only. No prices are consulted during the scenario/rank calculation.

All unmatched, nonfinal, duplicate, tampered, or late-capture races explicitly abstain. Missing/unverified/late prices yield no ROI instead of fake odds. A valid receipt does not imply certified historical provenance: the P4.10 capture format itself declares `results_vintage_independently_certified: false` and `source_hash_independently_verified: false`. These are unresolved gates for any promotion. The `P49_FACTOR=2.0` research adjustment also remains **unvalidated**, and there is no automatic production promotion.

**Caution:** use these reports as research diagnostics only. This baseline evaluator requires complete non-dead-heat finishing orders and ordinary decimal win/place settlement; do not assume it correctly settles all Australian racing market exceptions.

## Files

- `stage295_p410/validation.py`: deterministic pure read-only evaluation.
- `stage295_p410/validate_cli.py`: file-based reporting CLI.
- `stage295_p410_tests/test_validation.py`: safety + comparison + pricing checks.

Commit only these four new files. No database migration or environment variables are required.
