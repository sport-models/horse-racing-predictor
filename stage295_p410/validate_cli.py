"""python -m stage295_p410.validate_cli --captures ... --outcomes ... [--prices ...] --out ..."""
import argparse
import json
from pathlib import Path
from .validation import evaluate_receipts


def load(path):
    text = Path(path).read_text(encoding='utf-8')
    if path.endswith('.jsonl'):
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    data = json.loads(text)
    if not isinstance(data,list):
        raise ValueError(path+' must contain a JSON array or JSONL records')
    return data


def main():
    p=argparse.ArgumentParser(description='Offline P4.10 prospective receipt evaluation (no DB writes)')
    p.add_argument('--captures',required=True)
    p.add_argument('--outcomes',required=True)
    p.add_argument('--prices')
    p.add_argument('--out',required=True)
    a=p.parse_args()
    result=evaluate_receipts(load(a.captures),load(a.outcomes),load(a.prices) if a.prices else [])
    Path(a.out).write_text(json.dumps(result,indent=2,sort_keys=True)+'\n',encoding='utf-8')
    print(f"Graded: {result['graded_races']}; abstained: {result['abstained_races']}; report: {a.out}")

if __name__=='__main__':
    main()
