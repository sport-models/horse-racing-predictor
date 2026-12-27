"""Read-only prospective receipt audit. Usage: python -m stage295_p27 --date YYYY-MM-DD"""
import argparse, json, os
from collections import Counter
from datetime import date
from stage295_p27.shadow import FIELD


def main():
    p=argparse.ArgumentParser(description='Inspect immutable P2.7 prospective receipts (read only)')
    p.add_argument('--date',required=True)
    a=p.parse_args();date.fromisoformat(a.date)
    from supabase import create_client
    u=os.environ.get('SUPABASE_URL');k=os.environ.get('SUPABASE_SERVICE_ROLE_KEY') or os.environ.get('SUPABASE_KEY')
    if not u or not k:raise RuntimeError('Codespaces Supabase credentials are missing')
    db=create_client(u,k)
    rows=[];start=0
    while True:
        batch=(db.table('v061_prospective_snapshots').select('race_date,track,race_number,created_at,payload')
               .eq('race_date',a.date).range(start,start+499).execute().data or [])
        rows.extend(batch)
        if len(batch)<500:break
        start+=len(batch)
    states=Counter();detail=[]
    for x in rows:
        r=(x.get('payload') or {}).get(FIELD) or {}
        st=r.get('status','NOT_CAPTURED')
        states[st]+=1
        detail.append({'track':x.get('track'),'race':x.get('race_number'),
                       'status':st,'reason':r.get('reason'), 'top1':r.get('top1'),
                       'ranked':len(r.get('rankings') or []),
                       'created_at':x.get('created_at')})
    print(json.dumps({'date':a.date,'locks':len(rows),'p27_statuses':dict(states),'races':detail},indent=2))

if __name__=='__main__':main()
