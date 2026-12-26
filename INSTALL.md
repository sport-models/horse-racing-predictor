# Stage 2.9.5 P1 - install from existing Codespaces repo root

Extract ZIP into repo root on sandbox research branch. No tracked files should be overwritten.

```
python -m unittest discover -s stage295_tests -v
python -m stage295_p1 --date 2026-12-24 --out stage295_outputs
```

Requires existing supabase Python dependency and `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY` or `SUPABASE_KEY` (environment variables or Streamlit secrets). All data access is read-only; does not modify Supabase or locked records. Outputs stay local in `stage295_outputs/` and must not be committed if sensitive. Add `stage295_outputs/` to `.git/info/exclude` if needed. Commit source, tests and roadmap. To make the roadmap visible on GitHub pin the roadmap issue or link the roadmap markdown from README.

Safety: Initial research diagnostic only. Actual race-off and input-vintage independently unverified. Do not promote rankings/weights from this module.
