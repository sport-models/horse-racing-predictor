"""Install additive P6.12B hook + UI into a clean checkout of current main.

P6.12A source replacement ships in same ZIP; no patch to Production scoring.
Run --check to inspect, --install to make exact idempotent code insertions.
"""
from __future__ import annotations
import argparse
from pathlib import Path

HOOK='''    # P6.12B: additive, non-promoted partial-field research receipt.\n    from stage295_p612b.partial import attach_nonblocking as attach_p612b_partial\n    payload = attach_p612b_partial(payload, db_client)\n'''
ANCHOR='''    from stage295_p612.shadow import attach_nonblocking as attach_p612_shadow\n    payload = attach_p612_shadow(payload)\n'''
REPORT='''    if selected=='Partial-field research (P6.12B)':\n        from stage295_p612b.ui import render as render_p612b\n        return render_p612b(secret)\n'''
REPORT_ANCHOR="    record=next(r for r in REPORTS if r[0]==selected)\n"
CHOICE_ANCHOR="    names=['Overview (fast)']+[r[0] for r in REPORTS]\n"
CHOICE="    names=['Overview (fast)','Partial-field research (P6.12B)']+[r[0] for r in REPORTS]\n"


def edit(source,anchor,replace):
    if replace in source:return source,'INSTALLED'
    if source.count(anchor)!=1:raise ValueError('EXPECTED_ANCHOR_NOT_FOUND_OR_AMBIGUOUS')
    return source.replace(anchor,replace,1),'PENDING'


def patches(root):
    prospect=root/'v061_prospective.py'
    nav=root/'v063_fast_navigation.py'
    if not prospect.exists() or not nav.exists():raise ValueError('Must run from root of current main checkout')
    a=prospect.read_text(encoding='utf-8')
    b=nav.read_text(encoding='utf-8')
    # Do not accept a stale base missing P6.11/12, which led to previous conflicts.
    if 'attach_p611_shadow' not in a:raise ValueError('Base checkout is missing P6.11')
    a,a_state=edit(a,ANCHOR,ANCHOR+HOOK)
    b,b_state=edit(b,CHOICE_ANCHOR,CHOICE)
    b,b_state2=edit(b,REPORT_ANCHOR,REPORT+REPORT_ANCHOR)
    return [(prospect,a,a_state),(nav,b,b_state+' / '+b_state2)]


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--check',action='store_true')
    p.add_argument('--install',action='store_true')
    args=p.parse_args()
    if args.check==args.install:p.error('Choose --check or --install')
    root=Path.cwd()
    for path,source,state in patches(root):
        print(path.name, state)
        if args.install:
            path.write_text(source,encoding='utf-8')
    print('P612AB', 'INSTALLED' if args.install else 'CHECK_COMPLETE')

if __name__=='__main__':main()
