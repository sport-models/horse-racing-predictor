"""P6.15 read-only archive audit: no retrospective scoring or backfills."""
import argparse,json,os
from collections import Counter
from pathlib import Path

def audit_rows(rows):
    status=Counter();details=[]
    for row in rows:
        p=row.get('payload') or {}
        e=p.get('stage295_p615') or {}
        s=e.get('status','NOT_CAPTURED')
        status[s]+=1
        details.append({'race_date':row.get('race_date'),'track':row.get('track'),
            'race_number':row.get('race_number'),'status':s,
            'coverage':e.get('coverage') or {},'reason':e.get('reason')})
    return {'races':len(rows),'statuses':dict(status),'details':details,
       'mode':'FROZEN_ARCHIVE_READ_ONLY_NO_BACKFILL'}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--date',required=True)
    parser.add_argument('--output',required=True)
    args=parser.parse_args()
    from datetime import date
    date.fromisoformat(args.date)
    path=Path(args.output)
    if path.exists():parser.error('refusing to overwrite existing report')
    url=os.getenv('SUPABASE_URL');key=os.getenv('SUPABASE_SERVICE_ROLE_KEY') or os.getenv('SUPABASE_KEY')
    if not url or not key:parser.error('SUPABASE_URL and SUPABASE_KEY required')
    from supabase import create_client
    db=create_client(url,key);rows=[];offset=0
    while True:
        batch=(db.table('v061_prospective_snapshots').select('race_date,track,race_number,payload')
               .eq('race_date',args.date).range(offset,offset+499).execute().data or [])
        rows.extend(batch)
        if len(batch)<500:break
        offset+=len(batch)
    result=audit_rows(rows)
    with path.open('x',encoding='utf-8') as f:json.dump(result,f,indent=2,allow_nan=False)
    print('P615_AUDIT',result['races'],result['statuses'],'output='+str(path))

if __name__=='__main__':main()
