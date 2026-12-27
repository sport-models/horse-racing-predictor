"""Read-only P3.7 archive coverage inspector. No writes or outcome joins."""
from __future__ import annotations
import argparse, csv, json
from collections import Counter
from pathlib import Path
from datetime import date
from stage295_p224.__main__ import get_client, fetch_all
from stage295_p224.engine import norm, iso
from .shadow import FIELD, VERSION


def inspect(snapshots):
    rows=[]
    for s in sorted(snapshots,key=lambda x:(str(x.get('race_date')),str(x.get('track')),int(x.get('race_number') or 0))):
        p=s.get('payload') or {}
        stage=p.get(FIELD) or {}
        ranking=stage.get('rankings') or []
        prod=p.get('rankings') or []
        keys={norm(r.get('horse')) for r in prod if isinstance(r,dict)}
        recovered={norm(r.get('horse')) for r in ranking if isinstance(r,dict)}
        valid=(bool(keys) and len(keys)==len(prod) and len(ranking)==len(prod)
               and keys==recovered and len(recovered)==len(ranking)
               and sorted(r.get('p3_rank') for r in ranking)==list(range(1,len(prod)+1))) if ranking else False
        t=iso(stage.get('finished_at_utc')); start=iso(p.get('scheduled_start_utc'))
        timing=bool(t and start and t<start)
        status=stage.get('status','MISSING')
        rows.append({'race_date':s.get('race_date'),'track':s.get('track'),
            'race_number':s.get('race_number'),'p27_status':(p.get('stage295_p27') or {}).get('status','MISSING'),
            'p37_status':status,'p37_reason':stage.get('reason'),
            'baseline_cohort':stage.get('baseline_cohort'),
            'field_size':len(prod),'p37_rankings':len(ranking),
            'full_field_verified':valid if status=='FULL_FIELD' else False,
            'finished_before_schedule_verified':timing if status=='FULL_FIELD' else False,
            'top1_changed':stage.get('top1_changed') if status=='FULL_FIELD' else None,
            'model_version':stage.get('version'),
            'form_hash_matches_original':stage.get('form_response_sha256')==p.get('form_response_sha256') if stage else None,
            'research_only':stage.get('research_only') if stage else None})
    counts=Counter(x['p37_status'] for x in rows)
    return rows,{'version':VERSION,'research_only':True,'supabase_writes':0,
                 'snapshots':len(rows),'status_counts':dict(counts),
                 'valid_full_fields':sum(x['full_field_verified'] and x['finished_before_schedule_verified'] for x in rows),
                 'invalid_full_fields':sum(x['p37_status']=='FULL_FIELD' and not (x['full_field_verified'] and x['finished_before_schedule_verified']) for x in rows),
                 'prospective_source_vintage_independently_certified':False,
                 'notes':['Read-only inspection of immutable archives',
                          'Missing P3.7 on older locks is expected; do not backfill as prospective',
                          'Capture before scheduled start does not independently verify actual-off time',
                          'P3.7 research rankings are not promoted or calibrated probabilities']}


def main():
    a=argparse.ArgumentParser(description='Inspect already-locked P3.7 prospective receipts (read-only)')
    a.add_argument('--date',required=True,help='Locked calendar race date YYYY-MM-DD')
    a.add_argument('--out',default='stage295_p37_outputs')
    args=a.parse_args();date.fromisoformat(args.date)
    c=get_client()
    snaps=fetch_all(c,'v061_prospective_snapshots','race_date,track,race_number,created_at,payload',
                    (('race_date','eq',args.date),))
    rows,audit=inspect(snaps)
    out=Path(args.out);out.mkdir(parents=True,exist_ok=True)
    (out/'audit.json').write_text(json.dumps(audit,indent=2)+'\n',encoding='utf-8')
    with (out/'capture_diagnostics.csv').open('w',newline='',encoding='utf-8') as f:
        cols=list(rows[0]) if rows else ['race_date','track','race_number','p37_status']
        w=csv.DictWriter(f,fieldnames=cols);w.writeheader();w.writerows(rows)
    print(json.dumps(audit,indent=2))
if __name__=='__main__':main()
