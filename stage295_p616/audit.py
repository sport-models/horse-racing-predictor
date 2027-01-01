"""Read-only at-lock P6.16/15 availability and coverage audit."""
from __future__ import annotations
import argparse,json,os
from pathlib import Path
from collections import Counter

def summarize(rows):
    states=Counter();signals=Counter();out=[]
    for x in rows:
        p=x.get('payload') or {};v=p.get('stage295_p616') or {}
        state=v.get('status','NOT_CAPTURED');states[state]+=1
        coverage=v.get('coverage') or {}
        signals[coverage.get('provider_access_signal','UNKNOWN')]+=1
        old=p.get('stage295_p615') or {}
        out.append({'date':x.get('race_date'),'track':x.get('track'),'race':x.get('race_number'),
                    'status':state,'access_signal':coverage.get('provider_access_signal'),
                    'active_runners':coverage.get('active_runners'),
                    'with_recentStarts':coverage.get('runners_with_recentStarts_arrays'),
                    'with_valid_sectionals':coverage.get('runners_with_valid_prior_splits'),
                    'prior_starts':coverage.get('prior_starts_with_valid_splits'),
                    'p615_status':old.get('status')})
    return {'version':'P6.16','read_only':True,'races':len(out),
            'statuses':dict(states),'access_signals':dict(signals),'details':out}

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--date',required=True)
    ap.add_argument('--output',required=True)
    args=ap.parse_args()
    from datetime import date
    date.fromisoformat(args.date)
    path=Path(args.output)
    if path.exists():ap.error('output already exists: refusing overwrite')
    url=os.getenv('SUPABASE_URL');secret=os.getenv('SUPABASE_SERVICE_ROLE_KEY') or os.getenv('SUPABASE_KEY')
    if not url or not secret:ap.error('SUPABASE_URL and SUPABASE_KEY required')
    from supabase import create_client
    db=create_client(url,secret)
    rows=[];off=0
    while True:
        batch=(db.table('v061_prospective_snapshots').select('race_date,track,race_number,payload')
               .eq('race_date',args.date).range(off,off+499).execute().data or [])
        rows.extend(batch)
        if len(batch)<500:break
        off+=len(batch)
    report=summarize(rows)
    path.open('x',encoding='utf-8').write(json.dumps(report,indent=2))
    print('P616_AUDIT',report['races'],report['statuses'],report['access_signals'])

if __name__=='__main__':main()
