"""Read-only audit of P6.11 receipts from actual frozen race locks.

Usage: python -m stage295_p611.audit --date YYYY-MM-DD --output p611_receipts.json
"""
from __future__ import annotations
import argparse
import json
import os
from collections import Counter
from datetime import date
from pathlib import Path
from .shadow import FIELD, _utc


def audit_rows(rows):
    out=[]
    for item in rows:
        p=item.get('payload') or {}
        r=p.get(FIELD) or {}
        state=r.get('status','NOT_CAPTURED')
        issues=[]
        if r:
            try:
                t=_utc(r['generated_at_utc'])
                s=_utc(item.get('scheduled_start_utc') or p.get('scheduled_start_utc'))
                c=_utc(item['created_at'])
                if not t <= c < s: issues.append('PRELOCK_ORDER_UNVERIFIED')
                if r.get('promotion_eligible') is not False: issues.append('PROMOTION_FLAG_INVALID')
                if r.get('odds_used_in_ranking') is not False: issues.append('ODDS_FLAG_INVALID')
                if state=='RESEARCH_SHADOW_READY' and len(r.get('full_field_rankings') or []) != len(p.get('rankings') or []):
                    issues.append('FIELD_NOT_COMPLETE')
                if not r.get('evidence_hash_sha256') and state=='RESEARCH_SHADOW_READY':
                    issues.append('MISSING_INPUT_HASH')
            except (KeyError,ValueError,TypeError): issues.append('INCOMPLETE_AUDIT_TIMESTAMPS')
        out.append({'batch_id':item.get('batch_id'),'date':item.get('race_date'),
                    'track':item.get('track'),'race_number':item.get('race_number'),
                    'state':state,'candidate_top1':r.get('candidate_top1'),
                    'baseline_top1':r.get('baseline_top1'),
                    'candidate_changed_top1':(r.get('candidate_top1') is not None and r.get('candidate_top1')!=r.get('baseline_top1')),
                    'selected_configuration':r.get('selected_configuration'),
                    'component_coverage':r.get('component_coverage'),
                    'issues':issues})
    return {'snapshots':len(out),'statuses':dict(Counter(x['state'] for x in out)),
            'errors':sum(bool(x['issues']) for x in out),'races':out,
            'note':'Read-only audit of immutable, prospectively captured P6.11 shadows; not promotion-approved.'}


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--date',required=True)
    ap.add_argument('--output',required=True)
    args=ap.parse_args(); date.fromisoformat(args.date)
    path=Path(args.output)
    if path.exists():ap.error('Output exists, refusing overwrite')
    url=os.getenv('SUPABASE_URL');key=os.getenv('SUPABASE_SERVICE_ROLE_KEY') or os.getenv('SUPABASE_KEY')
    if not url or not key:ap.error('Supabase credentials required')
    from supabase import create_client
    db=create_client(url,key)
    all_rows=[];offset=0
    while True:
        chunk=(db.table('v061_prospective_snapshots').select('batch_id,race_date,track,race_number,created_at,scheduled_start_utc,payload')
               .eq('race_date',args.date).range(offset,offset+499).execute().data or [])
        all_rows.extend(chunk)
        if len(chunk)<500:break
        offset+=len(chunk)
    result=audit_rows(all_rows)
    with path.open('x',encoding='utf-8') as f:json.dump(result,f,indent=2,allow_nan=False)
    print(f"P611_AUDIT snapshots={result['snapshots']} statuses={result['statuses']} errors={result['errors']} output={path}")

if __name__=='__main__':main()
