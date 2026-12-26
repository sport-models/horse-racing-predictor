"""Read-only live historical evaluation. Never writes to Supabase."""
import argparse,json,os,csv
from datetime import date
from pathlib import Path
from stage295_p256.__main__ import fetch_data
from stage2_9_1_challenger_shadow.shadow import build_shadow
from .engine import evaluate,VERSION

def csv_save(p,rows):
    fields=sorted({k for r in rows for k in r}) or ['status']
    with p.open('w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader()
        for r in rows:w.writerow(r)

def main():
    parser=argparse.ArgumentParser(description='P2.6C: read-only expanded opposition-adjusted research and value outcomes')
    parser.add_argument('--from-date',default='2026-12-18')
    parser.add_argument('--to-date',default='2026-12-24')
    parser.add_argument('--out',default='stage295_p26c_outputs')
    parser.add_argument('--bookmaker',default='sportsbet',choices=['sportsbet','betright','bet365','ladbrokes_au','tabtouch'])
    parser.add_argument('--assume-top3',action='store_true',help='OPTIONAL: hypothetical top-3 place settlement when bookmaker terms absent; never actual ROI')
    args=parser.parse_args()
    a=date.fromisoformat(args.from_date);b=date.fromisoformat(args.to_date)
    if b<a or (b-a).days>35:parser.error('Window must be 0–35 days in ascending order')
    url=os.getenv('SUPABASE_URL');key=os.getenv('SUPABASE_SERVICE_ROLE_KEY') or os.getenv('SUPABASE_KEY')
    if not url or not key:raise RuntimeError('Missing Codespaces SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY')
    from supabase import create_client
    snaps,history,results,classes,issues=fetch_data(create_client(url,key),args.from_date,args.to_date)
    if issues:raise RuntimeError('Incomplete class data fetch: '+str(issues))
    if not snaps:raise RuntimeError('No archived snapshots in selected date range')
    result=evaluate(snaps,history,results,classes,build_shadow,bookmaker=args.bookmaker,assumed_top3=args.assume_top3)
    out=Path(args.out);out.mkdir(parents=True,exist_ok=True)
    for name,rows in result.items():
        if name=='audit':(out/'audit.json').write_text(json.dumps(rows,indent=2)+'\n',encoding='utf-8')
        else:csv_save(out/(name+'.csv'),rows)
    print(json.dumps({k:v for k,v in result['audit'].items() if k in
        ('stage','snapshots','original_at_lock_races','retrospective_graded_races','matched_three_races','matched_four_races','v2_top1_changes','bookmaker','place_settlement')},indent=2))
    print('Outputs:',out)
if __name__=='__main__':main()
