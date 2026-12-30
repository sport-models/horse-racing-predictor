"""Fail-closed opt-in integration of P6.11 into existing single/bulk lock path.

Usage:
    python install_p611.py --check
    python install_p611.py --install
"""
from __future__ import annotations
import argparse
from pathlib import Path

TARGET = 'v061_prospective.py'
ANCHOR = '    payload = attach_suitability_nonblocking(payload)\n'
INSERT = ("    # P6.11: same-INSERT, pre-schedule, non-promoted consolidated shadow.\n"
          "    from stage295_p611.shadow import attach_nonblocking as attach_p611_shadow\n"
          "    payload = attach_p611_shadow(payload)\n")


def check(text):
    if INSERT in text:
        return 'INSTALLED'
    if text.count(ANCHOR) != 1:
        raise ValueError('Unknown lock-path revision: expected exactly one P3.7 anchor; no changes made')
    if 'def archive_locked_batch(' not in text or 'payload_sha256' not in text:
        raise ValueError('Expected immutable archive function/hash not found; no changes made')
    if text.index(ANCHOR) < text.index('def archive_locked_batch('):
        raise ValueError('P3 anchor not inside lock function')
    if 'from stage295_p37.shadow import attach_suitability_nonblocking' not in text:
        raise ValueError('P3 shadow hookup missing')
    return 'READY'


def install(root):
    path=root/TARGET
    content=path.read_text(encoding='utf-8')
    state=check(content)
    if state=='INSTALLED':
        return 'ALREADY_INSTALLED'
    backup=root/'v061_prospective.py.pre_p611.bak'
    if backup.exists():
        raise ValueError(f'Backup exists; inspect {backup} before proceeding')
    proposed=content.replace(ANCHOR, ANCHOR+INSERT, 1)
    assert check(proposed)=='INSTALLED'
    import ast
    ast.parse(proposed,filename=str(path))
    backup.write_text(content,encoding='utf-8')
    path.write_text(proposed,encoding='utf-8')
    return f'INSTALLED backup={backup.name}'


def main():
    p=argparse.ArgumentParser()
    g=p.add_mutually_exclusive_group(required=True)
    g.add_argument('--check',action='store_true')
    g.add_argument('--install',action='store_true')
    args=p.parse_args()
    root=Path(__file__).resolve().parent
    if args.check:
        print('P6.11',check((root/TARGET).read_text(encoding='utf-8')))
    else:
        print('P6.11',install(root))

if __name__=='__main__':main()
