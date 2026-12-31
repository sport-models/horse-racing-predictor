"""Idempotent P6.14 hook and report installer for exact supported main lineage.

Run in a clean release worktree based on origin/main. This installer writes only
v061_prospective.py and v063_fast_navigation.py; no DB migrations/data changes.
"""
from __future__ import annotations
import argparse
from pathlib import Path

LOCK=Path('v061_prospective.py')
NAV=Path('v063_fast_navigation.py')
OLD_LOCK="    payload = attach_p612b_partial(payload, db_client)\n"
NEW_LOCK=(OLD_LOCK+
    "    # P6.14: nonblocking measured-sectional evidence audit and speed-map research.\n"
    "    from stage295_p614.shadow import attach_nonblocking as attach_p614_shadow\n"
    "    payload = attach_p614_shadow(payload)\n")
OLD_NAV="    names=['Overview (fast)','Partial-field research (P6.12B)']+[r[0] for r in REPORTS]\n"
NEW_NAV="    names=['Overview (fast)','Partial-field research (P6.12B)','Speed maps and sectionals (P6.14)']+[r[0] for r in REPORTS]\n"
OLD_DISPATCH="    record=next(r for r in REPORTS if r[0]==selected)\n"
NEW_DISPATCH=("    if selected=='Speed maps and sectionals (P6.14)':\n"
              "        from stage295_p614.ui import render as render_p614\n"
              "        return render_p614(secret)\n"+OLD_DISPATCH)

def _patched(content,anchor,updated):
    if content.count(updated)==1:return content,True
    if content.count(anchor)!=1:raise ValueError('ANCHOR_NOT_FOUND_OR_AMBIGUOUS')
    return content.replace(anchor,updated,1),False

def process(install=False,root=Path('.')):
    modifications=[]
    for file,transforms in [
        (LOCK,[(OLD_LOCK,NEW_LOCK)]),
        (NAV,[(OLD_NAV,NEW_NAV),(OLD_DISPATCH,NEW_DISPATCH)])]:
        path=root/file
        if not path.is_file():raise FileNotFoundError(str(path))
        before=path.read_text(encoding='utf-8')
        after=before
        for old,new in transforms:after,_=_patched(after,old,new)
        modifications.append((path,before,after))
    if install:
        for path,before,after in modifications:
            if before!=after:path.write_text(after,encoding='utf-8')
    return {str(p):'INSTALLED' if b==a else ('UPDATED' if install else 'NEEDS_INSTALL')
            for p,b,a in modifications}

def main():
    ap=argparse.ArgumentParser();x=ap.add_mutually_exclusive_group(required=True)
    x.add_argument('--check',action='store_true');x.add_argument('--install',action='store_true')
    args=ap.parse_args()
    for file,state in process(install=args.install).items():print('P614',file,state)
if __name__=='__main__':main()
