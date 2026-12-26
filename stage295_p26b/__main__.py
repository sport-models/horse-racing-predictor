"""CLI: Python -m stage295_p26b --from-date 2026-12-18 --to-date 2026-12-24 --out stage295_p26b_outputs"""
import argparse,json,os
from datetime import date
from .engine import analyse,save_reports

def fetch_all(client,table,fields,start,end,step=350):
    rows=[];page=0
    while True:
        q=(client.table(table).select(fields).gte('race_date',start).lte('race_date',end)
           .order('race_date').order('track').order('race_number').range(page*step,(page+1)*step-1))
        chunk=q.execute().data or []
        rows.extend(chunk)
        if len(chunk)<step:break
        page+=1
        if page>250:raise RuntimeError('Pagination safety limit exceeded')
    return rows

def main():
    p=argparse.ArgumentParser(description='P2.6B read-only archived Challenger coverage/recovery')
    p.add_argument('--from-date',default='2026-12-18');p.add_argument('--to-date',default='2026-12-24')
    p.add_argument('--out',default='stage295_p26b_outputs')
    a=p.parse_args()
    if date.fromisoformat(a.to_date)<date.fromisoformat(a.from_date):p.error('Invalid date order')
    from datetime import timedelta
    if (date.fromisoformat(a.to_date)-date.fromisoformat(a.from_date)).days>35:p.error('Max 35 days')
    url=os.environ.get('SUPABASE_URL');key=os.environ.get('SUPABASE_SERVICE_ROLE_KEY') or os.environ.get('SUPABASE_KEY')
    if not url or not key:raise RuntimeError('Configure Codespaces SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY')
    try:
        from stage2_9_1_challenger_shadow.shadow import build_shadow
    except ImportError as e:
        raise RuntimeError('Requires original stage2_9_1_challenger_shadow source from racing repository; do not substitute a reconstructed scorer') from e
    from supabase import create_client
    client=create_client(url,key)
    snaps=fetch_all(client,'v061_prospective_snapshots','race_date,track,race_number,created_at,scheduled_start_utc,payload',a.from_date,a.to_date)
    results=fetch_all(client,'runner_results','race_date,track,race_number,horse,horse_key,finishing_position,scratched,result_status',a.from_date,a.to_date)
    if not snaps:raise RuntimeError('No snapshots in requested period')
    output=analyse(snaps,results,build_shadow)
    save_reports(output,a.out)
    print(json.dumps({'output':a.out,**output['audit']},indent=2))

if __name__=='__main__':main()
