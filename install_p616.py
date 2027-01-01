"""P6.16 additive research-only installer. No Production scoring changes."""
import argparse
from pathlib import Path
ROOT=Path(__file__).resolve().parent
ARCHIVE=ROOT/'v061_prospective.py'
NAV=ROOT/'v063_fast_navigation.py'
ANCHOR='    # Preserve scheduled-start guard after P3 as well as after P2.7.\n'
HOOK=('    # P6.16 source-access readiness: inspect already frozen FormFav response only.\n'
      '    from stage295_p616.readiness import attach_nonblocking as attach_p616\n'
      '    payload = attach_p616(payload)\n')
LABEL="'Sectional source readiness (P6.16)'"
LABEL_ANCHOR="'Measured sectionals (P6.15)'"
NAV_ANCHOR="    if selected=='Measured sectionals (P6.15)':\n"
NAV_HOOK=("    if selected=='Sectional source readiness (P6.16)':\n"
          "        from stage295_p616.ui import render as render_p616\n"
          "        return render_p616(secret)\n")

def update(src,nav):
    if 'payload = attach_p616(payload)' not in src:
        if src.count(ANCHOR)!=1 or 'payload = attach_p615_shadow(payload)' not in src:
            raise ValueError('PROSPECTIVE_ANCHOR_OR_P615_NOT_INSTALLED')
        src=src.replace(ANCHOR,HOOK+ANCHOR,1)
    if LABEL not in nav:
        if nav.count(LABEL_ANCHOR)<1:raise ValueError('NAVIGATION_P615_LABEL_NOT_FOUND')
        nav=nav.replace(LABEL_ANCHOR,LABEL_ANCHOR+','+LABEL,1)
    if 'return render_p616(secret)' not in nav:
        if nav.count(NAV_ANCHOR)!=1:raise ValueError('NAVIGATION_ROUTER_ANCHOR_NOT_FOUND')
        nav=nav.replace(NAV_ANCHOR,NAV_HOOK+NAV_ANCHOR,1)
    return src,nav

def main():
    ap=argparse.ArgumentParser()
    group=ap.add_mutually_exclusive_group(required=True)
    group.add_argument('--check',action='store_true');group.add_argument('--install',action='store_true')
    args=ap.parse_args()
    src=ARCHIVE.read_text(encoding='utf-8');nav=NAV.read_text(encoding='utf-8')
    dest=update(src,nav)
    if args.check:
        print('P6.16 INSTALLED' if dest==(src,nav) else 'P6.16 NOT INSTALLED');return
    if dest!=(src,nav):
        ARCHIVE.write_text(dest[0],encoding='utf-8')
        NAV.write_text(dest[1],encoding='utf-8')
    print('P6.16 INSTALLED')
if __name__=='__main__':main()
