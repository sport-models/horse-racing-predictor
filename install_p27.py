"""Idempotent, narrow hook installer. Execute from repository root after backup.

Safety: checks exact anchors, never touches earlier already-locked snapshots.
"""
from pathlib import Path
import sys

p=Path('v061_prospective.py')
if not p.is_file():raise SystemExit('ERROR: run from horse-racing-predictor repo root')
s=p.read_text(encoding='utf-8')
anchor='    payload = attach_hybrid_nonblocking(payload)\n'
hook=('    # P2.7: additive nonblocking pre-race opposition research receipt.\n'
      '    from stage295_p27.shadow import attach_challenger_v2_nonblocking\n'
      '    payload = attach_challenger_v2_nonblocking(payload, db_client)\n'
      '    # If expensive research completed after the scheduled start, never archive it as pre-race.\n'
      '    from stage295_p224.engine import iso as p27_iso\n'
      '    from datetime import datetime as p27_datetime, timezone as p27_timezone\n'
      '    if p27_datetime.now(p27_timezone.utc) >= p27_iso(payload["scheduled_start_utc"]):\n'
      '        raise ValueError("Prospective archive cut off: scheduled start elapsed during shadow calculation")\n')
if 'payload = attach_challenger_v2_nonblocking(payload, db_client)' in s:
    print('P2.7 hook already present: unchanged')
    sys.exit(0)
if s.count(anchor)!=1:raise SystemExit('ERROR: expected legacy hybrid anchor not found exactly once; no changes made')
if not Path('stage295_p27/shadow.py').is_file():raise SystemExit('ERROR: P2.7 files missing')
new=s.replace(anchor,anchor+hook)
backup=Path('v061_prospective.py.pre_p27.bak')
if backup.exists():raise SystemExit('ERROR: backup already exists; refusing to overwrite')
backup.write_text(s,encoding='utf-8')
p.write_text(new,encoding='utf-8')
print('P2.7 hook installed. Backup:',backup)
print('Inspect git diff -- v061_prospective.py before enabling locks.')
