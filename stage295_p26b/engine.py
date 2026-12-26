"""P2.6B: read-only provenance-aware archived Challenger recovery.

A retrospective replay from archived form is NEVER an at-lock recorded shadow.
No live predictions, odds in ranking, DB writes, score tuning or scratch reranking.
"""
from __future__ import annotations
from collections import Counter, defaultdict
from datetime import datetime, timezone
from hashlib import sha256
import json, csv, math, re
from pathlib import Path

VERSION='stage2.9.5-p2.6b-r1'

def ts(value):
    if not value: return None
    try:
        z=datetime.fromisoformat(str(value).replace('Z','+00:00'))
        return z.astimezone(timezone.utc) if z.tzinfo else None
    except (ValueError,TypeError,OverflowError):return None

def norm(value):return re.sub('[^a-z0-9]','',str(value or '').casefold())

def racekey(row):return (str(row.get('race_date'))[:10],norm(row.get('track')),int(row.get('race_number')))

def raw_runners(payload):
    raw=payload.get('form_response_raw') or {}
    if not isinstance(raw,dict):return []
    return raw.get('runners') if isinstance(raw.get('runners'),list) else ((raw.get('data') or {}).get('runners') or [])

def archive_provenance(snapshot):
    """Internal timestamp sanity, NOT independent provider vintage certification."""
    p=snapshot.get('payload') or {}
    times=p.get('source_times') or {}
    received=ts(times.get('form_response_received_utc'))
    locked=ts(snapshot.get('created_at'))
    scheduled=ts(snapshot.get('scheduled_start_utc') or p.get('scheduled_start_utc'))
    if not all([received,locked,scheduled]):return 'MISSING_PROVENANCE_TIMESTAMPS'
    if not (received<=locked<scheduled):return 'BAD_SOURCE_LOCK_START_SEQUENCE'
    return 'ARCHIVED_TIMESTAMP_SEQUENCE_OK_UNCERTIFIED'

def inspect_snapshot(s):
    p=s.get('payload') or {}
    prod=p.get('rankings') or []
    form=raw_runners(p)
    shadow=p.get('stage291')
    hybrid=p.get('stage293')
    prod_keys=[norm(x.get('horse')) for x in prod if isinstance(x,dict)]
    form_keys=[norm(x.get('name') or x.get('runnerName') or x.get('horseName')) for x in form if isinstance(x,dict)]
    missing=[x for x in prod_keys if x not in set(form_keys)]
    field_nonempty=bool(prod_keys) and bool(form_keys)
    integrity='OK'
    if not field_nonempty:integrity='EMPTY_PRODUCTION_OR_FORM_FIELD'
    elif len(prod_keys)!=len(prod) or len(set(prod_keys))!=len(prod_keys) or not all(prod_keys):integrity='INVALID_PRODUCTION_IDENTITIES'
    elif len(form_keys)!=len(form) or len(set(form_keys))!=len(form_keys) or not all(form_keys):integrity='INVALID_FORM_IDENTITIES'
    elif missing:integrity='PRODUCTION_NOT_SUBSET_FORM'
    elif not all(isinstance(x,dict) and isinstance(x.get('rank'),int) for x in prod):integrity='INVALID_PRODUCTION_RANKS'
    prov=archive_provenance(s)
    frozen=('FROZEN_STAGE291_FULL_FIELD' if isinstance(shadow,dict) and shadow.get('full_field_comparison_available') is True
            else 'FROZEN_STAGE291_INCOMPLETE' if isinstance(shadow,dict) else 'STAGE291_NOT_CAPTURED')
    return {'race_date':str(s.get('race_date'))[:10],'track':s.get('track'), 'race_number':s.get('race_number'),
            'archive_origin':frozen,'snapshot_lock_utc':s.get('created_at'),
            'form_received_utc':(p.get('source_times') or {}).get('form_response_received_utc'),
            'scheduled_start_utc':s.get('scheduled_start_utc') or p.get('scheduled_start_utc'),
            'provenance':prov,'integrity':integrity,'production_field_size':len(prod),
            'original_form_size':len(form),'form_scratched_count':sum(bool(x.get('scratched')) for x in form if isinstance(x,dict)),
            'production_missing_from_form':len(missing),
            'has_frozen_hybrid':isinstance(hybrid,dict),
            'has_raw_form':isinstance(p.get('form_response_raw'),dict),
            'has_rankings':isinstance(p.get('rankings'),list)}

def recover_snapshot(s, shadow_builder):
    """Use EXACT existing scorer from repository, never a recreated/retrained implementation."""
    d=inspect_snapshot(s)
    p=s.get('payload') or {}
    d.update({'recovery_status':'NOT_ATTEMPTED','recovery_reason':'', 'research_top1':'',
              'scored_runners':'','unranked_runners':'','comparison_cohort':'NONE'})
    if d['archive_origin']=='FROZEN_STAGE291_FULL_FIELD':
        d.update({'recovery_status':'FROZEN_COMPLETE','comparison_cohort':'ORIGINAL_AT_LOCK'})
        return d, p.get('stage291')
    if d['archive_origin']=='FROZEN_STAGE291_INCOMPLETE':
        d.update({'recovery_status':'FROZEN_INCOMPLETE','recovery_reason':'PRESERVE_ORIGINAL_FAILED_SHADOW'})
        return d,None
    if d['integrity']!='OK':
        d.update({'recovery_status':'ABSTAIN','recovery_reason':d['integrity']})
        return d,None
    if d['provenance']!='ARCHIVED_TIMESTAMP_SEQUENCE_OK_UNCERTIFIED':
        d.update({'recovery_status':'ABSTAIN','recovery_reason':d['provenance']})
        return d,None
    # Shallow in-memory copy; original snapshot's payload remains unchanged.
    try:
        ret=shadow_builder(dict(p))
        shadow=ret.get('stage291')
        if not isinstance(shadow,dict):raise ValueError('Missing stage291 from scorer')
        expected=len(p['rankings'])
        ranks=shadow.get('ranking_entries') or []
        complete=(shadow.get('full_field_comparison_available') is True and len(ranks)==expected
                  and sorted(x.get('challenger_rank') for x in ranks)==list(range(1,expected+1)))
        d.update({'research_top1':shadow.get('challenger_top1') or '',
                  'scored_runners':shadow.get('scored_runners'),
                  'unranked_runners':expected-(shadow.get('scored_runners') or 0),
                  'recovery_status':'RETROSPECTIVE_COMPLETE' if complete else 'RETROSPECTIVE_INCOMPLETE',
                  'comparison_cohort':'RETROSPECTIVE_ARCHIVED_INPUT' if complete else 'NONE',
                  'recovery_reason':'' if complete else 'ORIGINAL_AGGREGATES_UNSCORABLE'})
        return d,shadow if complete else None
    except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError) as exc:
        d.update({'recovery_status':'ABSTAIN','recovery_reason':type(exc).__name__+': '+str(exc)[:150]})
        return d,None

def official_index(results):
    out={};duplicates=set()
    for x in results:
        k=(*racekey(x),norm(x.get('horse_key') or x.get('horse')))
        if k in out:duplicates.add(k)
        out[k]=x
    return out,duplicates

def grade_recovered(s,d,shadow,official,dup):
    """Full non-scratched locked field only. Retrospective group NEVER pooled with original."""
    base={k:d.get(k) for k in ('race_date','track','race_number','recovery_status','comparison_cohort')}
    if not shadow or d['comparison_cohort']=='NONE':return {**base,'grade_status':'NOT_ELIGIBLE','reason':d['recovery_reason']}
    prod=s['payload']['rankings']; ranks=shadow.get('ranking_entries') or []
    allkeys=[norm(x.get('horse')) for x in prod]
    if not allkeys or len(allkeys)!=len(ranks):return {**base,'grade_status':'EXCLUDED','reason':'RANKING_FIELD_MISMATCH'}
    finished={}
    for horse in allkeys:
        key=(*racekey(s),horse)
        if key in dup or key not in official:return {**base,'grade_status':'EXCLUDED','reason':'OFFICIAL_RUNNER_MISSING_OR_AMBIGUOUS'}
        r=official[key]
        if r.get('result_status')!='final':return {**base,'grade_status':'EXCLUDED','reason':'NONFINAL_RESULT'}
        if r.get('scratched') is True:return {**base,'grade_status':'EXCLUDED','reason':'POST_LOCK_SCRATCH_MISMATCH'}
        pos=r.get('finishing_position')
        if type(pos) is not int or pos<=0:return {**base,'grade_status':'EXCLUDED','reason':'INVALID_OFFICIAL_POSITION'}
        finished[horse]=pos
    if sum(pos==1 for pos in finished.values())!=1:return {**base,'grade_status':'EXCLUDED','reason':'NO_UNIQUE_WINNER'}
    expected=list(range(1,len(prod)+1))
    if sorted(x['rank'] for x in prod)!=expected:return {**base,'grade_status':'EXCLUDED','reason':'INVALID_PROD_RANK_ORDER'}
    if sorted(x['challenger_rank'] for x in ranks)!=expected:return {**base,'grade_status':'EXCLUDED','reason':'INVALID_CHALLENGER_RANK_ORDER'}
    prod_order=sorted(prod,key=lambda x:x['rank']); chal_order=sorted(ranks,key=lambda x:x['challenger_rank'])
    pkey=norm(prod_order[0]['horse']);ckey=norm(chal_order[0]['horse'])
    winner=next(k for k,v in finished.items() if v==1)
    return {**base,'grade_status':'RESEARCH_GRADED','reason':'',
            'winner_key':winner,'production_top1':prod_order[0]['horse'], 'challenger_top1':chal_order[0]['horse'],
            'production_win':int(pkey==winner),'challenger_win':int(ckey==winner),
            'production_top1_place':int(finished[pkey]<=3),'challenger_top1_place':int(finished[ckey]<=3),
            'production_winner_top3':int(winner in [norm(x['horse']) for x in prod_order[:3]]),
            'challenger_winner_top3':int(winner in [norm(x['horse']) for x in chal_order[:3]]),
            'changed_top1':int(pkey!=ckey),'odds_used':False,
            'note':'RETROSPECTIVE NOT AT-LOCK' if d['comparison_cohort']=='RETROSPECTIVE_ARCHIVED_INPUT' else 'ORIGINAL AT-LOCK SHADOW'}

def summarise(rows,grades):
    counts=Counter(x['recovery_status'] for x in rows)
    gradecounts=Counter(x['grade_status']+':'+x.get('reason','') for x in grades)
    summary=[]
    for cohort in ('ORIGINAL_AT_LOCK','RETROSPECTIVE_ARCHIVED_INPUT'):
        valid=[g for g in grades if g.get('comparison_cohort')==cohort and g['grade_status']=='RESEARCH_GRADED']
        for model in ('production','challenger'):
            n=len(valid)
            summary.append({'cohort':cohort,'model':model,'graded_races':n,
               'top1_wins':sum(g[model+'_win'] for g in valid),
               'top1_top3_finishes':sum(g[model+'_top1_place'] for g in valid),
               'winner_in_top3':sum(g[model+'_winner_top3'] for g in valid),
               'top1_win_pct':round(100*sum(g[model+'_win'] for g in valid)/n,2) if n else None,
               'win_place_roi':'NOT_CALCULATED_NO_ARCHIVED_SPORTSBET_SETTLEMENT_VERIFICATION'})
    audit={'version':VERSION,'research_only':True,'production_modified':False,'supabase_writes':0,
      'original_stage291_unchanged':True,'historical_data_rewritten':False,
      'records_analysed':len(rows),'recovery_status_counts':dict(counts),
      'grading_reason_counts':dict(gradecounts),
      'original_at_lock_graded':sum(g['grade_status']=='RESEARCH_GRADED' and g['comparison_cohort']=='ORIGINAL_AT_LOCK' for g in grades),
      'retrospective_recovered_graded':sum(g['grade_status']=='RESEARCH_GRADED' and g['comparison_cohort']=='RETROSPECTIVE_ARCHIVED_INPUT' for g in grades),
      'not_prospective':True,'provider_source_vintage_independently_certified':False,
      'promotion_approved':False,
      'major_warning':'Retrospective reconstructions were not recorded as predictions at lock. Never combine or re-label cohorts as prospective.',
      'limits':['No automatic past-scratch reranking','Name-based identity collisions possible','Provider vintage independently unverified',
                'No claims of Hybrid or V2 historical matched improvements','No ROI without verifiable archived odds and actual place terms']}
    return audit,summary

def analyse(snapshots,results,shadow_builder):
    official,dup=official_index(results)
    diagnostics=[];grades=[]
    seen=set()
    for s in sorted(snapshots,key=lambda z:(str(z.get('race_date')),str(z.get('track')),str(z.get('race_number')))):
        ky=racekey(s)
        if ky in seen:
            d=inspect_snapshot(s);d.update({'recovery_status':'ABSTAIN','recovery_reason':'DUPLICATE_SNAPSHOT_RACE','comparison_cohort':'NONE'})
            diagnostics.append(d);grades.append({'race_date':d['race_date'],'track':d['track'],'race_number':d['race_number'],'grade_status':'NOT_ELIGIBLE','reason':'DUPLICATE_SNAPSHOT_RACE'});continue
        seen.add(ky)
        d,shadow=recover_snapshot(s,shadow_builder)
        diagnostics.append(d)
        grades.append(grade_recovered(s,d,shadow,official,dup))
    audit,summary=summarise(diagnostics,grades)
    return {'audit':audit,'source_diagnostics':diagnostics,'recovered_research_grades':grades,
            'cohort_summary':summary}

def save_reports(result,out):
    out=Path(out);out.mkdir(parents=True,exist_ok=True)
    (out/'audit.json').write_text(json.dumps(result['audit'],indent=2)+'\n',encoding='utf-8')
    for k in ('source_diagnostics','recovered_research_grades','cohort_summary'):
        rows=result[k]
        cols=sorted({name for x in rows for name in x}) or ['status']
        with (out/(k+'.csv')).open('w',newline='',encoding='utf-8') as f:
            w=csv.DictWriter(f,fieldnames=cols);w.writeheader();w.writerows(rows)
