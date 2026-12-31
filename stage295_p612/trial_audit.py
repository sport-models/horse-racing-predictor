"""Read-only audit of trial badges inside originally frozen FormFav race locks.

No retrospective scoring, writes or backfills. Archive timestamps do not certify
independent trial results or a source's original publication date.
"""
from __future__ import annotations
import argparse
import json
import os
from collections import Counter
from datetime import date
from pathlib import Path
from .shadow import _runner_index, _trial_badge, identity


def summarise(rows):
    detail=[]; total_runners=0; badges=0; missing=0; missing_badges=0
    statuses=Counter()
    for record in rows:
        p=record.get('payload') or {}
        field=p.get('rankings') or []
        base=p.get('stage291') or {}
        try:
            source=_runner_index(p.get('form_response_raw') or {})
        except ValueError:
            source={}
        entries={identity(x.get('horse_key') or x.get('horse')):x
                 for x in base.get('ranking_entries') or []}
        affected=[]
        total=0
        for runner in field:
            k=identity(runner.get('horse'))
            raw=source.get(k,{})
            badge=_trial_badge(raw)
            total+=1
            if badge:badges+=1
            unranked=entries.get(k,{}).get('challenger_rank') is None
            if unranked:
                missing+=1
                if badge:missing_badges+=1
                affected.append({'horse':runner.get('horse'),'trial_badge_at_lock':bool(badge),
                                 'badge_claim':badge.get('provider_claim') if badge else None,
                                 'badge_relative_days':badge.get('provider_relative_days') if badge else None,
                                 'official_trial_result_verified':False})
        total_runners+=total
        p612=(p.get('stage295_p612') or {}).get('status','NOT_CAPTURED')
        statuses[p612]+=1
        detail.append({'race_date':record.get('race_date'),'track':record.get('track'),
                       'race_number':record.get('race_number'),'batch_id':record.get('batch_id'),
                       'created_at':record.get('created_at'),'field_size':total,
                       'unranked':affected,'p612_frozen_status':p612,
                       'badge_audit_only_no_prediction_backfill':True})
    return {'version':'P6.12A-TRIAL-BADGE-SOURCE-AUDIT','read_only':True,
            'races':len(rows),'active_runners':total_runners,
            'runner_badges_recognised':badges,'unranked_runners':missing,
            'unranked_with_badge':missing_badges,
            'frozen_p612_statuses':dict(statuses),'details':detail,
            'warning':'A provider trial_form badge is an unverified, unquantified, at-lock claim, not a certified trial placing or new historical prediction.'}


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--date',required=True)
    ap.add_argument('--output',required=True)
    args=ap.parse_args();date.fromisoformat(args.date)
    path=Path(args.output)
    if path.exists():ap.error('output exists; refusing overwrite')
    url=os.getenv('SUPABASE_URL');key=os.getenv('SUPABASE_SERVICE_ROLE_KEY') or os.getenv('SUPABASE_KEY')
    if not url or not key:ap.error('Supabase credentials required')
    from supabase import create_client
    db=create_client(url,key)
    rows=[];offset=0
    while True:
        batch=(db.table('v061_prospective_snapshots')
               .select('batch_id,race_date,track,race_number,created_at,payload')
               .eq('race_date',args.date).range(offset,offset+499).execute().data or [])
        rows.extend(batch)
        if len(batch)<500:break
        offset+=len(batch)
    result=summarise(rows)
    with path.open('x',encoding='utf-8') as fp:json.dump(result,fp,indent=2,allow_nan=False)
    print(f"P612A_SOURCE_AUDIT races={result['races']} unranked={result['unranked_runners']} unranked_with_badge={result['unranked_with_badge']} output={path}")

if __name__=='__main__':main()
