# Stage 2.9.5 P5 — Speed Maps & Race Tempo (Sandbox Research v1)

This is an **offline, read-only prototype**, not a production installation or a live race-speed service. No data providers, database tables or live prediction locks are connected by this package. **Installing the ZIP does not record speed maps when a meeting is locked.** Lock today's production races using the existing production workflow; those locks are unaffected by P5.

## Functions delivered

- P5.1: Audits sourced speed coverage, duplicates, missing vintage, late evidence, invalid field observations.
- P5.2: Explicit, sourced early-speed estimates for each runner; does not guess when none is available.
- P5.3: Candidate lead-competition / tempo-scenario logic (LOW/MODERATE/HIGH).
- P5.4: Records provided settling-position and running-style evidence; **barrier, distance, track-bias and pace-shape interactions are not calibrated**.
- P5.5–P5.6: Bounded research overlay and complete-field scenario rankings, without altering the authoritative engine or bookmaker-odds inputs.
- P5.7–P5.8: Candidate receipts with deterministic SHA-256 verification. **Real race backtests, prospective source capture, and promotion decisions remain outstanding**. Do not claim improvement from the synthetic tests.

All observations need `horse`, `source`, `observed_at_utc`, `imported_at_utc`, `updated_at_utc`, plus at least one of `early_speed_index` (0–100), `running_style` (`leader`, `on_pace`, `midfield`, `backmarker`), `settling_position` (1–field size). Timestamps must be timezone-aware and no later than the frozen prediction lock.

Input `snapshot.json`: object with `race_date`, `track`, `race_number`, `created_at` (frozen-lock UTC timestamp), `scheduled_start_utc`, `rankings` (`horse`, `rank`), or rankings nested under `payload`. This is a separate research receipt; no changes to any original snapshot.

Usage (requires **genuine** existing pre-lock input files; not provided here):

```bash
python -m pytest -q stage295_p5_tests --import-mode=importlib
python -m pytest -q --import-mode=importlib
python -m stage295_p5 --snapshot snapshot.json --evidence speed_evidence.json --out p5_receipt.json
```

The `--now` flag is for deterministic tests/offline replay only; **offline replay is not prospective evidence**. The CLI refuses to overwrite an existing output or either input. All research outputs are never commercial betting recommendations; no probabilities, no ROI claims, no database writes. All field runners require verified speed evidence to compute ranks. If incomplete, the engine abstains.

Known limits: `early_speed_index` values from different vendors may not share a common scale. Do not mix or interpret them as directly comparable without calibration. The pace heuristic and ordinal rank overlay are unvalidated and should not be used for betting decisions. Real field runs need externally verified source authenticity, field/race identifiers, scratches, source-vintage evidence and race-specific pace calibration. Production integration remains explicitly out of scope until validated.
