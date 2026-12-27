"""Usage: python -m stage295_p5 --snapshot SNAP.json --evidence EVIDENCE.json --out RECEIPT.json"""
import argparse
import json
from pathlib import Path
from .engine import audit

def main():
    p=argparse.ArgumentParser(description='Read-only offline P5 speed-map research audit')
    p.add_argument('--snapshot',required=True)
    p.add_argument('--evidence',required=True)
    p.add_argument('--out',required=True)
    p.add_argument('--now',help='UTC timestamp (defaults to current UTC; test/replay only)')
    a=p.parse_args()
    result=audit(json.loads(Path(a.snapshot).read_text()),json.loads(Path(a.evidence).read_text()),now=a.now)
    out=Path(a.out)
    if out.resolve() in (Path(a.snapshot).resolve(),Path(a.evidence).resolve()):
        p.error('Output must not overwrite inputs')
    if out.exists():
        p.error('Output already exists (never overwrite frozen receipts)')
    out.write_text(json.dumps(result,indent=2,sort_keys=True)+'\n')
    print(json.dumps({'status':result['status'],'reason':result['reason'],'receipt_file':str(out)}))

if __name__=='__main__':
    main()
