"""Idempotent, bounded main-branch installer: modifies only prospective capture and report router.

Usage: python install_p615.py --check | --install
"""
import argparse
from pathlib import Path

ROOT=Path(__file__).resolve().parent
ARCHIVE=ROOT/'v061_prospective.py'
NAV=ROOT/'v063_fast_navigation.py'
HOOK="    # P6.15: research-only measured historical sectionals, from frozen FormFav response.\n    from stage295_p615.sectionals import attach_nonblocking as attach_p615_shadow\n    payload = attach_p615_shadow(payload)\n"
ANCHOR="    # Preserve scheduled-start guard after P3 as well as after P2.7.\n"
OPTION="'Measured sectionals (P6.15)'"
NAV_ANCHOR="'Partial-field research (P6.12B)'"
NAV_HOOK="    if selected=='Measured sectionals (P6.15)':\n        from stage295_p615.ui import render as render_p615\n        return render_p615(secret)\n"
NAV_HOOK_ANCHOR="    if selected=='Partial-field research (P6.12B)':\n"

def update(content):
    source,navigation=content
    if 'attach_p615_shadow' not in source:
        if source.count(ANCHOR)!=1:raise ValueError('PROSPECTIVE_ANCHOR_NOT_FOUND_OR_AMBIGUOUS')
        source=source.replace(ANCHOR,HOOK+ANCHOR,1)
    if OPTION not in navigation:
        if navigation.count(NAV_ANCHOR)<1:raise ValueError('NAVIGATION_ANCHOR_NOT_FOUND')
        navigation=navigation.replace(NAV_ANCHOR,NAV_ANCHOR+','+OPTION,1)
    if 'render_p615(secret)' not in navigation:
        if navigation.count(NAV_HOOK_ANCHOR)!=1:raise ValueError('NAVIGATION_DISPATCH_ANCHOR_NOT_FOUND')
        navigation=navigation.replace(NAV_HOOK_ANCHOR,NAV_HOOK+NAV_HOOK_ANCHOR,1)
    return source,navigation

def main():
    ap=argparse.ArgumentParser()
    mode=ap.add_mutually_exclusive_group(required=True)
    mode.add_argument('--check',action='store_true')
    mode.add_argument('--install',action='store_true')
    args=ap.parse_args()
    current=(ARCHIVE.read_text(encoding='utf-8'),NAV.read_text(encoding='utf-8'))
    desired=update(current)
    if args.check:
        print('P6.15 INSTALLED' if desired==current else 'P6.15 NOT INSTALLED')
        return
    if desired!=current:
        ARCHIVE.write_text(desired[0],encoding='utf-8')
        NAV.write_text(desired[1],encoding='utf-8')
    print('P6.15 INSTALLED')
if __name__=='__main__':main()
