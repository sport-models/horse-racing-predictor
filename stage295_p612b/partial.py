"""P6.12B: separate partial-field RESEARCH view; original engine receipts stay intact.

When a full-field component exists the view references the original receipt.
For incomplete fields, derived subset calculations use the frozen inputs and
original model formulas. They are NOT eligible full-field forecasts or ROI bets.
No bookmaker odds, forward results, database mutation, or retrospective backfill.
"""
from __future__ import annotations

from datetime import datetime, timezone
from copy import deepcopy
import hashlib
import json
import math
import re

FIELD = 'stage295_p612b'
VERSION = 'P6.12B-partial-field-research-v1'


def key(value):
    return re.sub('[^a-z0-9]', '', str(value or '').casefold())


def utc(value):
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str):
        dt = datetime.fromisoformat(value.replace('Z', '+00:00'))
    else:
        raise ValueError('MISSING_TIME')
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError('NAIVE_TIME')
    return dt.astimezone(timezone.utc)


def pct_scores(values):
    if not values or any(not isinstance(v,(int,float)) or isinstance(v,bool) or not math.isfinite(v) for v in values.values()):
        return None
    order=sorted(values,key=lambda k:(-values[k],k))
    n=len(order)
    return {k:(n-i-1)/max(1,n-1) for i,k in enumerate(order)}


def _rows(values, names, label='score'):
    order=sorted(values,key=lambda k:(-values[k],k))
    return [{'rank':i+1,'horse':names[k],'horse_key':k,label:round(float(values[k]),10)}
            for i,k in enumerate(order)]


def _view(status, rows=None, reason=None, **extra):
    rows=rows or []
    return {'status':status,'reason':reason,'rankings':rows,
            'top1':rows[0]['horse'] if rows else None,
            'research_only':True,'full_field_eligible':False,'eligible_for_roi':False,
            'probabilities_calibrated':False,**extra}


def calculate(payload, *, now=None, history_loader=None):
    """Calculate a separate partial-field view from the exact at-lock inputs.

    history_loader must return *previous* results as-of this lock. It is invoked
    only on incomplete fields; no grades or outcomes of the current race enter.
    """
    if not isinstance(payload,dict) or payload.get('model_version')!='v0.2':
        raise ValueError('WRONG_OR_INVALID_PAYLOAD')
    now=utc(now or datetime.now(timezone.utc))
    cutoff=utc(payload['scheduled_start_utc'])
    received=utc((payload.get('source_times') or {})['form_response_received_utc'])
    generated=utc((payload.get('source_times') or {})['ranking_generated_utc'])
    if not received<=generated<=now<cutoff:
        raise ValueError('P612B_INVALID_PRELOCK_TIMES')
    production=payload.get('rankings')
    if not isinstance(production,list) or len(production)<2:
        raise ValueError('P612B_INVALID_PRODUCTION')
    prodkeys=[key(x.get('horse')) for x in production]
    if not all(prodkeys) or len(set(prodkeys))!=len(prodkeys) or sorted(x.get('rank') for x in production)!=list(range(1,len(production)+1)):
        raise ValueError('P612B_INVALID_FIELD')
    names={key(x['horse']):x['horse'] for x in production}
    original_rank={key(x['horse']):x['rank'] for x in production}
    shadow=payload.get('stage291') or {}
    stored=shadow.get('ranking_entries') or []
    if not isinstance(stored,list):raise ValueError('P612B_INVALID_CHALLENGER')
    entries={}
    for x in stored:
        k=key(x.get('horse_key') or x.get('horse'))
        if not k or k in entries or k not in names:raise ValueError('P612B_AMBIGUOUS_CHALLENGER')
        entries[k]=x
    if set(entries)!=set(prodkeys):raise ValueError('P612B_CHALLENGER_MISMATCH')
    known={k:x['challenger_rank'] for k,x in entries.items() if type(x.get('challenger_rank')) is int}
    if len(set(known.values()))!=len(known) or any(r<1 or r>len(prodkeys) for r in known.values()):
        raise ValueError('P612B_INVALID_CHALLENGER_RANKS')
    unranked=[{'horse':names[k], 'horse_key':k,
               'reason':(entries[k].get('source_detail') or {}).get('reason') or 'NO_ELIGIBLE_CHALLENGER_SCORE',
               'trial_badge_available':False} for k in prodkeys if k not in known]
    # These are only source claims, not official trial results.
    form=payload.get('form_response_raw') or {}
    raw=form.get('runners') if isinstance(form,dict) else None
    rawmap={}
    if isinstance(raw,list):
        for item in raw:
            if not isinstance(item,dict) or item.get('scratched') is True:continue
            k=key(item.get('name') or item.get('runnerName') or item.get('horseName'))
            if not k or k in rawmap:raise ValueError('P612B_AMBIGUOUS_RAW_FORM')
            rawmap[k]=item
    for x in unranked:
        badges=rawmap.get(x['horse_key'],{}).get('decorators') or []
        x['trial_badge_available']=any(isinstance(b,dict) and b.get('type')=='trial_form' for b in badges)
    result={'version':VERSION,'mode':'READ_ONLY_RESEARCH_SHADOW','generated_at_utc':now.isoformat(),
            'scheduled_start_utc':cutoff.isoformat(),'research_only':True,
            'production_modified':False,'existing_engines_modified':False,
            'odds_used_in_ranking':False,'promotion_eligible':False,
            'full_field_size':len(prodkeys),'scored_challenger_count':len(known),
            'missing_count':len(unranked),'unranked_horses':unranked,
            'form_response_sha256':payload.get('form_response_sha256'),
            'engines':{},'original_receipt_statuses':{
                n:(payload.get(f) or {}).get('status') for n,f in (
                    ('hybrid','stage293'),('opposition','stage295_p27'),
                    ('suitability','stage295_p37'),('consolidated','stage295_p611'),
                    ('trial_assisted','stage295_p612'))},
            'notes':'Subset-only relative rankings; excluded from full-field accuracy and ROI.'}
    engines=result['engines']
    if len(known)==len(prodkeys) and shadow.get('full_field_comparison_available') is True:
        for n in ('challenger','hybrid','opposition','suitability','consolidated'):
            engines[n]=_view('ORIGINAL_FULL_FIELD_RECEIPT','', 'SEE_EXISTING_FROZEN_RECEIPT')
        result['status']='FULL_FIELD_ALREADY_CAPTURED'
        return result
    if len(known)<2:
        for n in ('challenger','hybrid','opposition','suitability','consolidated'):
            engines[n]=_view('NOT_COMPUTABLE',reason='FEWER_THAN_TWO_ELIGIBLE_RUNNERS')
        result['status']='INSUFFICIENT_PARTIAL_FIELD'
        return result
    eligible=sorted(known,key=lambda k:(known[k],k))
    # Rebased ranks give each partial model a well-defined, explicitly subset-relative index.
    cr={k:i+1 for i,k in enumerate(eligible)}
    n=len(eligible)
    base={k:(n-cr[k])/max(1,n-1) for k in eligible}
    engines['challenger']=_view('PARTIAL_FIELD',_rows(base,names,'challenger_percentile'),
                                covered=n,missing=len(unranked),method='FROZEN_STAGE291_SUBSET_RANKS')
    # Hybrid: reuse independent Stage 2.9.3 source scoring functions on eligible
    # horses. Crucially, not a copy of Challenger's score.
    from stage2_9_3_hybrid.shadow import production_score, challenger_proxy_score
    condition=(payload.get('scheduled_race_raw') or {}).get('condition') or form.get('condition')
    scores_p={};scores_c={};failure={}
    for k in eligible:
        item=rawmap.get(k)
        if not item:failure[k]='MISSING_RAW_RUNNER';continue
        p=production_score(item)
        c=challenger_proxy_score(item,condition)
        frozen=next((x.get('score') for x in production if key(x.get('horse'))==k),None)
        if p is None or c is None or type(frozen) not in (float,int) or abs(p-frozen)>1e-6:
            failure[k]='MISSING_COMPONENT_OR_PRODUCTION_SCORE_PARITY';continue
        scores_p[k]=p;scores_c[k]=c
    if len(scores_p)>=2:
        pp=pct_scores(scores_p);cp=pct_scores(scores_c)
        scores={k:.5*pp[k]+.5*cp[k] for k in scores_p}
        engines['hybrid']=_view('PARTIAL_FIELD',_rows(scores,names,'hybrid_score'),
              covered=len(scores),missing=len(prodkeys)-len(scores),
              excluded=[{'horse':names[k],'reason':failure[k]} for k in failure],
              method='ORIGINAL_STAGE293_50_50_ELIGIBLE_SUBSET')
    else:
        engines['hybrid']=_view('NOT_COMPUTABLE',reason='FEWER_THAN_TWO_VALID_HYBRID_COMPONENTS',excluded=failure)
    # P2.7 opposition: real as-of historical evidence, using its original
    # research_candidate/compare_field logic on the eligible subset.
    p27rows=None
    if history_loader is None:
        engines['opposition']=_view('NOT_COMPUTABLE',reason='NO_AS_OF_HISTORY_LOADER')
    else:
        try:
            from stage295_p224.engine import rank_target
            from stage295_p256.engine import research_candidate
            history=history_loader()
            if not isinstance(history,list):raise ValueError('INVALID_HISTORY')
            subpayload=dict(payload)
            subpayload['rankings']=[dict(x,rank=i+1) for i,x in enumerate(sorted((x for x in production if key(x['horse']) in known),key=lambda x:x['rank']))]
            subpayload['stage291']=dict(shadow,full_field_comparison_available=True,
                ranking_entries=[dict(entries[k],challenger_rank=cr[k]) for k in eligible])
            snap={'race_date':payload['race_date'],'track':payload['track'],'race_number':payload['race_number'],
                  'created_at':now.isoformat(),'scheduled_start_utc':cutoff.isoformat(),'payload':subpayload}
            state=rank_target({'race_date':payload['race_date'],'created_at':now.isoformat()},history,[])
            cand=research_candidate(snap,history,[],state=state)
            if cand.get('status')=='RESEARCH_FULL_FIELD':
                p27rows=cand['runners']
                engines['opposition']=_view('PARTIAL_FIELD',[
                    {'rank':x['v2_rank'],'horse':x['horse'],'horse_key':x['horse_key'],
                     'v2_score':x['v2_score'],'rating_index':x['rating_index'],
                     'opposition_evidence_confidence':x['opposition_evidence_confidence']}
                    for x in p27rows],covered=n,missing=len(unranked),
                    method='ORIGINAL_P27_RESEARCH_CANDIDATE_AS_OF_SUBSET',
                    historical_rows=len(history))
            else:engines['opposition']=_view('NOT_COMPUTABLE',reason=cand.get('reason') or 'NO_P27_CANDIDATE')
        except Exception as exc:
            engines['opposition']=_view('NOT_COMPUTABLE',reason='P27_'+type(exc).__name__)
    # P3.7 suitability: use existing P3 frozen *whole-race* feature computation;
    # restrict ranking to eligible cohort, preserving original field pace context.
    p3rows=None
    try:
        from stage295_p3.engine import features, MAX_ADJUSTMENT
        f=features({'payload':payload})
        if f.get('status')!='FEATURES_ONLY':raise ValueError('P3_FEATURES_UNAVAILABLE')
        fmap={x['horse_key']:x for x in f['runners']}
        if not set(eligible)<=set(fmap):raise ValueError('P3_MISSING_ELIGIBLE_FEATURES')
        baseline={x['horse_key']:x for x in p27rows} if p27rows else {}
        p3rows=[]
        for k in eligible:
            b=baseline[k]['v2_score'] if k in baseline else base[k]
            p3rows.append({**fmap[k],'base_score':b,'p3_score':round(b+MAX_ADJUSTMENT*fmap[k]['suitability_signal'],9),
                           'baseline_origin':'P27_PARTIAL' if baseline else 'CHALLENGER_PARTIAL'})
        p3rows.sort(key=lambda x:(-x['p3_score'],x['horse_key']))
        for i,x in enumerate(p3rows,1):x['p3_rank']=i
        engines['suitability']=_view('PARTIAL_FIELD',[
           {'rank':x['p3_rank'],'horse':x['horse'],'horse_key':x['horse_key'],
            'p3_score':x['p3_score'],'suitability_signal':x['suitability_signal'],
            'evidence':x['suitability_evidence'],'parts':x['parts']}
           for x in p3rows],covered=n,missing=len(unranked),
           method='ORIGINAL_P3_FEATURES_WITH_PARTIAL_BASELINE')
    except Exception as exc:
        engines['suitability']=_view('NOT_COMPUTABLE',reason='P3_'+type(exc).__name__)
    # C4: reproduce original P6.11 C4 component math ONLY if both independent
    # P2.7 rating_index and P3 parts exist. Never synthesize unavailable components.
    if p27rows and p3rows:
        try:
            oppvals={x['horse_key']:x['rating_index'] for x in p27rows}
            partnames=('distance','track','condition','weight_barrier')
            suitvals={x['horse_key']:sum(float(x['parts'][part]) for part in partnames)/4 for x in p3rows}
            if max(suitvals.values())-min(suitvals.values())<=1e-10:raise ValueError('NO_DISCRIMINATIVE_SUITABILITY')
            op=pct_scores(oppvals);su=pct_scores(suitvals)
            if op is None or su is None:raise ValueError('INVALID_COMPONENT_SCORE')
            c4scores={k:.8*base[k]+.1*op[k]+.1*su[k] for k in eligible}
            engines['consolidated']=_view('PARTIAL_FIELD',_rows(c4scores,names,'research_score'),
                covered=n,missing=len(unranked),method='ORIGINAL_C4_SUBSET_COMPONENT_WEIGHTS',
                weights={'challenger':.8,'opposition':.1,'suitability':.1})
        except Exception as exc:
            engines['consolidated']=_view('NOT_COMPUTABLE',reason='C4_'+type(exc).__name__)
    else:
        engines['consolidated']=_view('NOT_COMPUTABLE',reason='C4_REQUIRES_P27_AND_P3_COMPONENTS')
    result['status']='PARTIAL_RESEARCH_ONLY'
    return result


def attach_nonblocking(payload, db_client=None, *, clock=None, history_loader=None):
    """Add one immutable receipt; failures abstain, never change old engines.

    The existing lock cutoff remains authoritative. Cannot silently call this
    after start to manufacture a false prospective research receipt.
    """
    if FIELD in payload:
        raise ValueError('P612B_ALREADY_ATTACHED')
    now=utc(clock() if clock else datetime.now(timezone.utc))
    schedule=utc(payload['scheduled_start_utc'])
    if now>=schedule:raise ValueError('P612B_AFTER_SCHEDULE')
    out=dict(payload)
    if history_loader is None and db_client is not None:
        from stage295_p27.shadow import _read_previous_results
        history_loader=lambda:_read_previous_results(db_client,str(payload['race_date'])[:10],now)
    try:
        out[FIELD]=calculate(out,now=now,history_loader=history_loader)
    except Exception as exc:
        out[FIELD]={'version':VERSION,'status':'ABSTAIN_RESEARCH_ERROR',
                    'reason':type(exc).__name__,'research_only':True,
                    'promotion_eligible':False,'production_modified':False,
                    'odds_used_in_ranking':False,'generated_at_utc':now.isoformat(),
                    'scheduled_start_utc':schedule.isoformat(),'engines':{}}
    if utc(clock() if clock else datetime.now(timezone.utc))>=schedule:
        raise ValueError('P612B_FINISHED_AFTER_SCHEDULE')
    return out
