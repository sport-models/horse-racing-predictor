"""Opt-in same-INSERT P6.12 research shadow installer. No git or DB writes."""
from pathlib import Path
import argparse, ast
TARGET='v061_prospective.py'
ANCHOR='    payload = attach_p611_shadow(payload)\n'
INSERT=('    # P6.12: research-only trial evidence full-field candidate, no bet changes.\n'
        '    from stage295_p612.shadow import attach_nonblocking as attach_p612_shadow\n'
        '    payload = attach_p612_shadow(payload)\n')

def check(content):
    if INSERT in content:return 'INSTALLED'
    if content.count(ANCHOR)!=1 or content.count('def archive_locked_batch(')!=1:
        raise ValueError('UNKNOWN_P611_LOCK_PATH: refusing patch')
    fn=content.index('def archive_locked_batch(')
    if content.index(ANCHOR)<fn or 'payload_sha256' not in content[fn:]:
        raise ValueError('NOT_INSIDE_IMMUTABLE_LOCK')
    return 'READY'

def install(root):
    src=root/TARGET
    content=src.read_text(encoding='utf-8')
    state=check(content)
    if state=='INSTALLED':return 'ALREADY_INSTALLED'
    new=content.replace(ANCHOR,ANCHOR+INSERT,1)
    ast.parse(new)
    if check(new)!='INSTALLED':raise ValueError('P612_PATCH_NOT_INSTALLED')
    backup=root/'v061_prospective.py.pre_p612.bak'
    if backup.exists():raise ValueError('P612_BACKUP_EXISTS_REFUSING_OVERWRITE')
    backup.write_text(content,encoding='utf-8')
    src.write_text(new,encoding='utf-8')
    return 'INSTALLED'

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--check',action='store_true')
    group.add_argument('--install',action='store_true')
    args=parser.parse_args()
    root=Path(__file__).resolve().parent
    print('P6.12',check((root/TARGET).read_text()) if args.check else install(root))
