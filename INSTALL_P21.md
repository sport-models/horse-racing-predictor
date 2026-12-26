# Stage 2.9.5 P2.1 — Historical Runner Linkage Audit

The command reads the existing `public.runner_results` and `public.v061_prospective_snapshots` tables through their Supabase REST interface and writes local CSV reports only. It never inserts or updates anything. No dependency beyond Python standard library. Requires Codespaces secrets `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY` (or `SUPABASE_KEY`). Do not put keys in files, shell history, commits or chat. A privileged service key should only be used in trusted private Codespaces, ideally replaced with constrained read access.

```bash
unzip -o stage295_p21_build.zip
python -m unittest discover -s stage295_p21_tests -v
python -m stage295_p21 --date 2026-12-24 --out stage295_p21_outputs
ls -lh stage295_p21_outputs
```

Alternative offline:
```bash
python -m stage295_p21 --date 2026-12-24 \
  --snapshots-jsonl snapshots_with_24_Dec.jsonl --results-jsonl historical_runner_results.jsonl \
  --out stage295_p21_outputs
```

Outputs: `audit.json`, `races.csv`, `runner_links.csv`, `prior_opposition_links.csv`, `issues.csv`.

## Important limits

- A historical race result is *not* an independently certified as-of FormFav input. SQL imported timestamps establish database presence only.
- Normalized horse names are candidate identity links, not definitive identities; collisions can occur.
- Class values for prior races are not assumed to be available; P2.2 will separately establish this.
- No score weights, odds or bankroll calculations are changed.
- Never commit these output files: they could contain personal/source metadata, and they are derived research data.

Review the retained roadmap in `docs/RESEARCH_ROADMAP_STAGE295.md`. Commit code + roadmap on a feature branch only.
