"""P6.14A FormFav pre-race source coverage audit (read-only, no replay)."""
from __future__ import annotations
import argparse,json,os
from collections import Counter
from pathlib import Path
from .pace import parse,race_shape

MEASURED_KEYS=('sectionals','sectionalTimes','splits','splitTimes','timings')

def inspect_rows(rows):
    totals=Counter();bymeeting={};diagnostics=[]
    for row in rows:
        p=row.get('payload') or {};form=p.get('form_response_raw') or {}
        raw=form.get('runners') if isinstance(form,dict) else None
        runners=raw if isinstance(raw,list) else []
        active=[r for r in runners if isinstance(r,dict) and r.get('scratched') is not True]
        present={k for r in active for k in MEASURED_KEYS if k in r}
        count_speed=sum(isinstance(r.get('speedMap'),dict) and
              isinstance(r['speedMap'].get('earlySpeedIndex'),(float,int)) and
              type(r['speedMap'].get('earlySpeedIndex')) is not bool and
              r['speedMap'].get('runningStyle') is not None for r in active)
        count_measured=sum(any(k in r for k in MEASURED_KEYS) for r in active)
        totals['locks']+=1;totals['active_runners']+=len(active)
        totals['speedmap_projected_runners']+=count_speed
        totals['runners_with_candidate_measured_split_fields']+=count_measured
        totals['explicit_p614_sectional_records']+=len(p.get('p614_sectional_history') or [])
        track=row.get('track','UNKNOWN');bymeeting.setdefault(track,{'locks':0,'speedmap_runners':0})
        bymeeting[track]['locks']+=1;bymeeting[track]['speedmap_runners']+=count_speed
        diagnostics.append({'track':track,'race_number':row.get('race_number'),
          'active_runners':len(active),'projected_speedmap_runners':count_speed,
          'candidate_measured_split_runners':count_measured,'measured_fields':sorted(present)})
    return {'status':'SOURCE_COVERAGE_AUDIT','research_only':True,
       'historical_snapshots_modified':False,'counts':dict(totals),
       'by_meeting':bymeeting,'races':diagnostics,
       'note':'Projected speedMap attributes are not observed sectional splits. Candidate fields require strict validation.'}

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--start',required=True)
    ap.add_argument('--end',required=True);ap.add_argument('--output',required=True)
    args=ap.parse_args();p=Path(args.output)
    if p.exists():ap.error('Output exists: refusing overwrite')
    url=os.environ.get('SUPABASE_URL');token=os.environ.get('SUPABASE_SERVICE_ROLE_KEY') or os.environ.get('SUPABASE_KEY')
    if not url or not token:ap.error('Supabase credentials required')
    from supabase import create_client
    client=create_client(url,token);rows=[];off=0
    while True:
        batch=(client.table('v061_prospective_snapshots')
           .select('race_date,track,race_number,created_at,payload')
           .gte('race_date',args.start).lte('race_date',args.end)
           .order('race_date').order('track').order('race_number')
           .range(off,off+499).execute().data or [])
        rows.extend(batch)
        if len(batch)<500:break
        off+=500
    result=inspect_rows(rows)
    with p.open('x',encoding='utf-8') as f:json.dump(result,f,indent=2)
    print('P614_SOURCE_AUDIT',result['counts'],'output='+str(p))
if __name__=='__main__':main()
