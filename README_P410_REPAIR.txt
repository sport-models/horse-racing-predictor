P4.10 Capture API repair - sandbox only

Install from the repository root (prefer reviewing with unzip -l before extraction):
  unzip -o p410_capture_repair.zip

Verification:
  python -m pytest -q stage295_p410_tests --import-mode=importlib
  python -m pytest -q --import-mode=importlib
  python -m stage295_p410 --help

Changes:
  stage295_p410/engine.py: additive parse_time, counts, digest, capture,
  SCENARIOS, and frozen P49_FACTOR for existing tests/CLI integration.
  Retains all original evaluate() and its strict result_updated_at policy.
  stage295_p410/shadow.py, __main__.py, tests are included unchanged.

Important limitations:
  - This is a post-lock/pre-start research-only receipt, NOT an at-lock capture.
  - Historical capture evidence with missing result_updated_at relies on
    import-time provenance only. It is marked unverified; DO NOT promote.
  - The source payload_sha256 is carried through but not independently checked.
  - P49_FACTOR=2.0 is a test/CLI research scenario constant, not calibrated.
  - No Supabase writes, production changes, or confirmed live integration.
  - Full repo regression suite cannot run without the full repository.
