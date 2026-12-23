"""Minimal Stage 2.9.1 release hook, intended ONLY for a clean main-based release branch.

Safe install: compare AST source and insert the research-only hook immediately after
Stage 2.7.3. It never touches app.py or scoring. No Supabase writes on install.
"""
import argparse
import ast
from pathlib import Path

ADDITION = ('    from stage2_9_1_challenger_shadow.shadow import build_shadow_nonblocking\n'
            '    payload = build_shadow_nonblocking(payload)  # Independent research-only challenger; v0.2 unchanged\n')


def patched(source):
    tree = ast.parse(source)
    functions = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'archive_locked_batch']
    if len(functions) != 1:
        raise ValueError('Expected exactly one top-level archive_locked_batch')
    if 'from stage2_9_1_challenger_shadow.shadow import build_shadow' in source or 'payload = build_shadow_nonblocking(payload)' in source:
        if source.count('from stage2_9_1_challenger_shadow.shadow import build_shadow') == 1 and source.count('payload = build_shadow_nonblocking(payload)') == 1 and ADDITION in source:
            return source, False
        raise ValueError('Partial or different challenger hook already installed')
    fn = functions[0]
    hook = [stmt for stmt in fn.body if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1
            and isinstance(stmt.targets[0], ast.Name) and stmt.targets[0].id == 'payload'
            and isinstance(stmt.value, ast.Call) and isinstance(stmt.value.func, ast.Name)
            and stmt.value.func.id == 'attach_stage273'
            and len(stmt.value.args) == 1 and isinstance(stmt.value.args[0], ast.Name)
            and stmt.value.args[0].id == 'payload' and not stmt.value.keywords]
    if len(hook) != 1:
        raise ValueError('Exactly one Stage 2.7.3 production hook required; aborting')
    stmt = hook[0]
    lines = source.splitlines(keepends=True)
    if lines[stmt.lineno - 1][:len(lines[stmt.lineno-1])-len(lines[stmt.lineno-1].lstrip())] != '    ':
        raise ValueError('Unexpected indentation')
    if not lines[stmt.end_lineno-1].endswith('\n'):
        raise ValueError('Unexpected source format')
    out = ''.join(lines[:stmt.end_lineno]) + ADDITION + ''.join(lines[stmt.end_lineno:])
    ast.parse(out)
    return out, True


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--check',action='store_true')
    p.add_argument('--target',default='v061_prospective.py')
    a=p.parse_args()
    path=Path(a.target)
    old=path.read_text(encoding='utf-8')
    new,changed=patched(old)
    if a.check:
        print('PASS: main-based release can be patched' if changed else 'ALREADY_INSTALLED')
    elif changed:
        backup=path.with_suffix('.stage291.release.bak')
        if not backup.exists():backup.write_text(old,encoding='utf-8')
        path.write_text(new,encoding='utf-8')
        print('INSTALLED: single production research-only hook')
    else:print('ALREADY_INSTALLED')

if __name__=='__main__':main()
