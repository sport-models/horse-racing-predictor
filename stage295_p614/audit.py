"""Read-only P6.14 archive audit. Never backfills historical predictions."""
from __future__ import annotations
import argparse,json,os
from collections import Counter
from pathlib import Path

def summarise(rows):
    counts=Counter();tracks=Counter();coverage=[]
    for r in rows:
        p=r.get('payload') or {}; x=p.get('stage295_p614') or {}
        status=x.get('status','NOT_CAPTURED')
        counts[status]+=1;tracks[r.get('track','UNKNOWN')]+=1
        coverage.append({'date':r.get('race_date'),'track':r.get('track'),
          'race_number':r.get('race_number'),'locked_at_utc':r.get('created_at'),
          'status':status,'field_size':x.get('full_field_size'),
          'speedmap_runner_count':x.get('speedmap_runner_count'),
          'race_shape':(x.get('race_shape') or {}).get('race_shape'),
          'ranked':len(x.get('rankings') or []),
          'sectional_status':x.get('sectional_status'),
          'measured_sectionals':x.get('sectional_records_accepted'),
          'distance_extension_ratings_generated':x.get('distance_extension_ratings_generated')})
    return {'races':len(rows),'statuses':dict(counts),'meetings':dict(tracks),
            'research_only':True,'historic_recomputation_performed':False,
            'details':coverage}

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--date',required=True);ap.add_argument('--output',required=True)
    args=ap.parse_args();path=Path(args.output)
    if path.exists():ap.error('Refusing to overwrite existing file')
    url=os.environ.get('SUPABASE_URL');secret=os.environ.get('SUPABASE_SERVICE_ROLE_KEY') or os.environ.get('SUPABASE_KEY')
    if not url or not secret:ap.error('Supabase credentials required')
    from supabase import create_client
    db=create_client(url,secret);rows=[];offset=0
    while True:
        batch=(db.table('v061_prospective_snapshots')
               .select('race_date,track,race_number,created_at,payload')
               .eq('race_date',args.date).range(offset,offset+499).execute().data or [])
        rows+=batch
        if len(batch)<500:break
        offset+=500
    result=summarise(rows)
    with path.open('x',encoding='utf-8') as f:json.dump(result,f,indent=2)
    print('P614_AUDIT',result['races'],result['statuses'],'output='+str(path))
if __name__=='__main__':main()
