"""Isolated release transformations for v0.4.6B: no migrations or production scoring edits."""
from __future__ import annotations
import re

CHOICE = "'Bulk results import (v0.4.4)', 'Bulk abandoned races (v0.4.5)',"
WITH = CHOICE + "\n        'Historical results triage (v0.4.6B)',"
HANDLER = "if chosen==choices[5]:return abandoned.render(db_rows,db)"
NEW_HANDLER = HANDLER + '\n    if chosen==choices[6]:return importlib.import_module("v046b_results_hub").render(db_rows,db,secret)'


def patch_navigation(src: str) -> str:
    if "'Historical results triage (v0.4.6B)'" in src:
        if NEW_HANDLER not in src:
            raise ValueError('Unexpected existing triage menu code; refusing replacement')
        return src
    if src.count(CHOICE) != 1 or src.count(HANDLER) != 1:
        raise ValueError('Navigation differs from audited v0.6.3 production layout')
    result=src.replace(CHOICE,WITH).replace(HANDLER,NEW_HANDLER)
    compile(result,'v063_fast_navigation.py','exec')
    return result


def normalize_review_for_save(rows: list[dict], note: str) -> tuple[list[dict], str]:
    """Preserve accurate LSCR semantics in evidence, write schema-compatible SCRATCHED.

    Caller still performs independent confirmation via the existing v0.4.2.3
    validator and save path. No handling changes to LR/F/DNF/PU.
    """
    normalized=[]; late=[]
    for r in rows:
        new=dict(r)
        if str(new.get('Status') or '').strip().upper() == 'LSCR':
            new['Status']='SCRATCHED'
            late.append(str(new.get('Horse') or '').strip())
        normalized.append(new)
    if late:
        label='; '.join('LSCR verified: '+name for name in late)
        note=(str(note or '').strip()+'; '+label).strip('; ')
    return normalized,note
