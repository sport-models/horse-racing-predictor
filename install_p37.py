"""Idempotent, narrow P3.7 prospective capture integration into v061_prospective.

Requires the P2.7 hook already installed. Fails closed on unknown source layout;
backups are local and not to be committed. Never edits existing database rows.
"""
from pathlib import Path
import sys
p=Path('v061_prospective.py')
if not p.is_file():raise SystemExit('ERROR: run from repo root with v061_prospective.py')
if not Path('stage295_p37/shadow.py').is_file():raise SystemExit('ERROR: P3.7 module missing')
s=p.read_text(encoding='utf-8')
if 'payload = attach_suitability_nonblocking(payload)' in s:
    print('P3.7 hook already present; no changes');sys.exit(0)
anchor=('    if p27_datetime.now(p27_timezone.utc) >= p27_iso(payload["scheduled_start_utc"]):\n'
        '        raise ValueError("Prospective archive cut off: scheduled start elapsed during shadow calculation")\n')
if s.count(anchor)!=1 or 'payload = attach_challenger_v2_nonblocking(payload, db_client)' not in s:
    raise SystemExit('ERROR: expected validated P2.7 hook and cutoff guard missing or duplicated; no changes')
hook=('    # P3.7: no additional provider/DB calls, odds-free suitability research.\n'
      '    from stage295_p37.shadow import attach_suitability_nonblocking\n'
      '    payload = attach_suitability_nonblocking(payload)\n'
      '    # Preserve scheduled-start guard after P3 as well as after P2.7.\n'
      '    if p27_datetime.now(p27_timezone.utc) >= p27_iso(payload["scheduled_start_utc"]):\n'
      '        raise ValueError("Prospective archive cut off: scheduled start elapsed during suitability research")\n')
backup=Path('v061_prospective.py.pre_p37.bak')
if backup.exists():raise SystemExit('ERROR: backup already exists; inspect first')
backup.write_text(s,encoding='utf-8')
p.write_text(s.replace(anchor,anchor+hook),encoding='utf-8')
print('P3.7 hook installed. Backup:',backup)
print('Inspect git diff -- v061_prospective.py before locking races')
