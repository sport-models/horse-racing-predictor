"""Read-only P2.1 diagnostics. Offline JSONL and Supabase REST modes."""
import argparse
import csv
import json
import os
import sys
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from .linkage import audit


def fetch_rows(table, filters, page=500):
    url=os.environ.get('SUPABASE_URL','').rstrip('/')
    key=os.environ.get('SUPABASE_SERVICE_ROLE_KEY') or os.environ.get('SUPABASE_KEY')
    if not url or not key:
        raise RuntimeError('SUPABASE_URL + SUPABASE_SERVICE_ROLE_KEY (or SUPABASE_KEY) required; or pass --snapshots-jsonl and --results-jsonl')
    results=[]
    for offset in range(0,2000000,page):
        qs=urlencode({'select':'*',**filters})
        req=Request(f'{url}/rest/v1/{table}?{qs}',headers={
            'apikey':key,'Authorization':'Bearer '+key,
            'Accept':'application/json','Range-Unit':'items','Range':f'{offset}-{offset+page-1}'})
        with urlopen(req,timeout=90) as resp:
            data=json.load(resp)
        if not isinstance(data,list):
            raise ValueError('Unexpected Supabase response')
        results.extend(data)
        if len(data)<page:
            return results
    raise RuntimeError('Pagination guard reached')


def read_jsonl(path):
    with open(path,encoding='utf-8') as f:
        for line in f:
            if line.strip():
                yield json.loads(line)


def write_csv(path,rows):
    path.parent.mkdir(parents=True,exist_ok=True)
    if not rows:
        path.write_text('',encoding='utf-8')
        return
    keys=list(dict.fromkeys(k for row in rows for k in row))
    with path.open('w',newline='',encoding='utf-8') as f:
        writer=csv.DictWriter(f,fieldnames=keys)
        writer.writeheader();writer.writerows(rows)


def main():
    p=argparse.ArgumentParser(description='P2.1 read-only past-opposition historical linkage audit')
    p.add_argument('--date',required=True,help='Target locked race date YYYY-MM-DD')
    p.add_argument('--out',default='stage295_p21_outputs')
    p.add_argument('--snapshots-jsonl')
    p.add_argument('--results-jsonl')
    args=p.parse_args()
    if bool(args.snapshots_jsonl)!=bool(args.results_jsonl):
        p.error('Supply both --snapshots-jsonl and --results-jsonl, or neither')
    if args.snapshots_jsonl:
        snapshots=[r for r in read_jsonl(args.snapshots_jsonl) if str(r.get('race_date'))[:10]==args.date]
        results=list(read_jsonl(args.results_jsonl))
    else:
        snapshots=fetch_rows('v061_prospective_snapshots',{'race_date':'eq.'+args.date})
        results=fetch_rows('runner_results',{'race_date':'lte.'+args.date})
    totals,races,runners,previous,issues=audit(snapshots,results)
    target=Path(args.out)
    target.mkdir(parents=True,exist_ok=True)
    for name,rows in [('races.csv',races),('runner_links.csv',runners),('prior_opposition_links.csv',previous),('issues.csv',issues)]:
        write_csv(target/name,rows)
    (target/'audit.json').write_text(json.dumps(totals,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
    print(json.dumps(totals,indent=2))

if __name__=='__main__':
    main()
