"""Read-only post-lock receipts: no backfill or modification of archives."""
import argparse,json,os
from collections import Counter
from pathlib import Path
from .shadow import FIELD

def audit_rows(rows):
    statuses=Counter();detail=[]
    for row in rows:
        p=row.get('payload') or {}
        x=p.get(FIELD) or {}
        status=x.get('status','NOT_CAPTURED')
        statuses[status]+=1
        detail.append({'race_date':row.get('race_date'),'track':row.get('track'),
                       'race_number':row.get('race_number'),'batch_id':row.get('batch_id'),
                       'archived_at':row.get('created_at'),'status':status,
                       'reason':x.get('reason'),'field_size':x.get('field_size'),
                       'top1':x.get('top1'),'missing_runners':x.get('missing_runners',[]),
                       'unresolved_missing_runners':x.get('unresolved_missing_runners',[]),
                       'trial_assisted_runners':x.get('trial_assisted_runners',[]),
                       'badge_assisted_runners':x.get('badge_assisted_runners',[]),
                       'badge_evidence_by_horse':x.get('badge_evidence_by_horse',{})})
    return {'version':'P6.12','mode':'READ_ONLY_ARCHIVE_AUDIT','snapshots':len(rows),
            'statuses':dict(statuses),'races':detail}

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--date',required=True)
    p.add_argument('--output',required=True)
    args=p.parse_args()
    path=Path(args.output)
    if path.exists():p.error('output exists: refusing overwrite')
    from supabase import create_client
    url=os.getenv('SUPABASE_URL'); key=os.getenv('SUPABASE_SERVICE_ROLE_KEY') or os.getenv('SUPABASE_KEY')
    if not url or not key:p.error('SUPABASE_URL and SUPABASE_KEY are required')
    db=create_client(url,key)
    rows=[];off=0
    while True:
        batch=(db.table('v061_prospective_snapshots')
               .select('batch_id,race_date,track,race_number,created_at,scheduled_start_utc,payload')
               .eq('race_date',args.date).range(off,off+499).execute().data or [])
        rows.extend(batch)
        if len(batch)<500:break
        off+=len(batch)
    out=audit_rows(rows)
    with path.open('x',encoding='utf-8') as f:json.dump(out,f,indent=2)
    print('P612_AUDIT',len(rows),out['statuses'],'output='+str(path))

if __name__=='__main__':main()
