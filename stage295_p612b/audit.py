"""Read-only daily audit of the frozen P6.12B partial-field receipt."""
from __future__ import annotations
import argparse,json,os
from collections import Counter
from datetime import date
from pathlib import Path


def summarise(rows):
    statuses=Counter();engines={};details=[]
    for row in rows:
        p=row.get('payload') or {}
        r=p.get('stage295_p612b') or {}
        status=r.get('status','NOT_CAPTURED')
        statuses[status]+=1
        line={'date':row.get('race_date'),'track':row.get('track'),'race_number':row.get('race_number'),
              'status':status,'scored':r.get('scored_challenger_count'),
              'field_size':r.get('full_field_size'), 'unranked_horses':r.get('unranked_horses') or [],
              'engines':{}}
        for name,e in (r.get('engines') or {}).items():
            state=e.get('status','NO_STATUS')
            engines.setdefault(name,Counter())[state]+=1
            line['engines'][name]={'status':state,'reason':e.get('reason'),
                 'top1':e.get('top1'),'ranking_count':len(e.get('rankings') or [])}
        details.append(line)
    return {'mode':'READ_ONLY_FROZEN_P612B_AUDIT','races':len(rows),
            'statuses':dict(statuses),'engines':{k:dict(v) for k,v in engines.items()},
            'details':details,'no_historical_recalculation':True}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--date',required=True)
    parser.add_argument('--output',required=True)
    args=parser.parse_args()
    date.fromisoformat(args.date)
    out=Path(args.output)
    if out.exists():parser.error('Output already exists, refusing overwrite')
    from supabase import create_client
    url=os.environ.get('SUPABASE_URL')
    token=os.environ.get('SUPABASE_SERVICE_ROLE_KEY') or os.environ.get('SUPABASE_KEY')
    if not url or not token:parser.error('Missing Supabase credentials')
    db=create_client(url,token)
    rows=[];off=0
    while True:
        chunk=(db.table('v061_prospective_snapshots')
               .select('race_date,track,race_number,created_at,payload')
               .eq('race_date',args.date).range(off,off+499).execute().data or [])
        rows.extend(chunk)
        if len(chunk)<500:break
        off+=len(chunk)
    summary=summarise(rows)
    with out.open('x',encoding='utf-8') as fh:json.dump(summary,fh,indent=2,allow_nan=False)
    print('P612B_AUDIT',summary['races'],summary['statuses'],'output='+str(out))
    for name,states in summary['engines'].items():print(' ',name,states)

if __name__=='__main__':main()
