"""P3 experimental race suitability overlay: distance, surface/condition, weight,
barrier and running-style/pace. Reads only archived, pre-lock FormFav response.
No model promotion, calibrated probabilities or bookmaker input to ranking.

Inputs are mostly AGGREGATE career statistics. In particular, `stats.distance`
does not disclose the actual distances of past runs or distance changes.
Pace congestion is an exploratory heuristic, NOT an observed race outcome.
"""
from __future__ import annotations
from collections import Counter
from math import isfinite
import re
from stage295_p224.engine import norm

VERSION='stage2.9.5-p3.1-p3.6-research-v1'
# Pre-registered illustrative weights, NOT optimized using race results.
COMPONENT_WEIGHTS={'distance':0.30, 'track':0.20, 'condition':0.25,
                   'weight_barrier':0.10, 'pace':0.15}
MAX_ADJUSTMENT=0.20


def number(x):
    try:
        if x is None or isinstance(x,bool): return None
        v=float(x)
        return v if isfinite(v) else None
    except (TypeError,ValueError,OverflowError): return None


def _stat(runner, key):
    v=(runner.get('stats') or {}).get(key)
    return v if isinstance(v,dict) else {}


def _bucket(score):
    if score is None:return None
    s=str(score).strip().lower()
    m=re.match(r'^(good|soft|heavy|firm|fast|slow|synthetic)\b',s)
    return m.group(1) if m else None


def _smoothed_relative(sub, overall, prior=6):
    """Evidence-aware smoothed place-rate advantage relative to career place rate.

    Returns (signal in [-1,1], effective evidence 0..1, sample size) and never
    interprets zero observed starts as proof of poor suitability.
    """
    n,w,p=number(sub.get('starts')),number(sub.get('wins')),number(sub.get('places'))
    total,tw,tp=(number(overall.get(k)) for k in ('starts','wins','places'))
    if any(x is None for x in (n,p,total,tp)) or n<=0 or total<=0 or p<0 or p>n or tp<0 or tp>total:
        return 0.0,0.0,0
    if w is not None and (w<0 or w>n):return 0.0,0.0,0
    # Rate is a *place* indicator; winners count among placegetters.
    career=(tp+2)/(total+6)
    specific=(p+prior*career)/(n+prior)
    evidence=n/(n+prior)
    return max(-1.0,min(1.0,2*(specific-career))),evidence,int(n)


def _active_raw(snapshot):
    p=snapshot.get('payload') or {}
    raw=p.get('form_response_raw') or {}
    prod=p.get('rankings') or []
    if not isinstance(raw,dict) or not isinstance(raw.get('runners'),list) or not isinstance(prod,list) or not prod:
        return None,'NO_FROZEN_RAW_OR_RANKINGS'
    active={};duplicates=set()
    for item in raw['runners']:
        if not isinstance(item,dict) or item.get('scratched') is True:continue
        k=norm(item.get('name') or item.get('runnerName') or item.get('horseName'))
        if not k or k in active:duplicates.add(k)
        active[k]=item
    rankkeys=[norm(x.get('horse')) for x in prod if isinstance(x,dict)]
    if duplicates or not all(rankkeys) or len(rankkeys)!=len(set(rankkeys)) or set(rankkeys)!=set(active):
        return None,'FROZEN_FIELD_MISMATCH_OR_DUPLICATE'
    try:
        if sorted(int(x['rank']) for x in prod)!=list(range(1,len(prod)+1)):
            return None,'INVALID_PRODUCTION_RANKS'
    except (ValueError,TypeError,KeyError):
        return None,'INVALID_PRODUCTION_RANKS'
    return (p,active,prod),None


def _speed(item):
    m=item.get('speedMap') or {}
    if not isinstance(m,dict):return None,None
    style=str(m.get('runningStyle') or '').strip().lower()
    speed=number(m.get('earlySpeedIndex'))
    return style,speed


def features(snapshot):
    """Build complete pre-lock feature table without referencing results or odds."""
    prepared,error=_active_raw(snapshot)
    if error:return {'status':'ABSTAIN','reason':error,'runners':[]}
    p,items,prod=prepared
    race=p.get('scheduled_race_raw') or {}
    raw=p.get('form_response_raw') or {}
    dtext=str(race.get('distance') or raw.get('distance') or '')
    dm=re.search(r'(\d+(?:\.\d+)?)\s*(m|metres|meters)\b',dtext.lower())
    target_distance=number(dm.group(1)) if dm else None
    if target_distance is not None and not 400<=target_distance<=5000:target_distance=None
    condition=_bucket(race.get('condition') or raw.get('condition'))
    weights=[number(x.get('weight')) for x in items.values()]
    barriers=[number(x.get('barrier')) for x in items.values()]
    known_weights=[x for x in weights if x is not None and 40<=x<=75]
    known_barriers=[x for x in barriers if x is not None and 1<=x<=30]
    meanweight=sum(known_weights)/len(known_weights) if known_weights else None
    meanbarrier=sum(known_barriers)/len(known_barriers) if known_barriers else None
    # A leader congestion hypothesis, independent of outcomes.
    leader_count=sum(1 for x in items.values() if _speed(x)[0] in ('l','leader','lead','f','front','front runner','front-runner'))
    scored=[]
    for row in prod:
        key=norm(row['horse']);item=items[key]
        overall=_stat(item,'overall')
        parts={};evidence={};samples={}
        for label,sub in [('distance',_stat(item,'distance')),
                          ('track',_stat(item,'track')),
                          ('condition',((_stat(item,'conditions')).get(condition) or {}) if condition else {})]:
            signal,conf,n=_smoothed_relative(sub,overall)
            # No confirmed distance start-to-start transitions in aggregate data.
            if label=='distance' and target_distance is None:signal,conf,n=0.,0.,0
            parts[label]=signal*conf; evidence[label]=conf;samples[label]=n
        w,b=number(item.get('weight')),number(item.get('barrier'))
        bw_signal=0.0;bw_conf=0.0
        if meanweight is not None and w is not None and 40<=w<=75:
            bw_signal+=max(-1.,min(1.,(meanweight-w)/8))*0.5;bw_conf+=0.5
        if meanbarrier is not None and b is not None and 1<=b<=30 and len(items)>=3:
            bw_signal+=max(-1.,min(1.,(meanbarrier-b)/max(4,len(items))))*0.5;bw_conf+=0.5
        parts['weight_barrier']=bw_signal; evidence['weight_barrier']=bw_conf
        style,speed=_speed(item)
        pace=0.;pc=0.
        if style and speed is not None and 0<=speed<=20:
            pc=0.35 # low confidence: a speed map is not an observed race tempo
            if style in ('l','leader','lead','f','front','front runner','front-runner'):
                pace= -0.35 if leader_count>=3 else (0.15 if leader_count==1 else 0.)
            elif style in ('p','on pace','on-pace','prominent'):
                pace= 0.10 if leader_count>=3 else 0.
            elif style in ('b','backmarker','back','closer'):
                pace= 0.20 if leader_count>=3 else -0.05
        parts['pace']=pace*pc;evidence['pace']=pc
        composite=sum(COMPONENT_WEIGHTS[name]*parts[name] for name in COMPONENT_WEIGHTS)
        scored.append({'horse':row['horse'],'horse_key':key,'production_rank':row['rank'],
                       'parts':parts,'evidence':evidence,'samples':samples,
                       'suitability_signal':round(composite,8),
                       'suitability_evidence':round(sum(COMPONENT_WEIGHTS[x]*evidence[x] for x in COMPONENT_WEIGHTS),6),
                       'running_style':style or 'UNKNOWN','early_speed_index':speed,
                       'weight':w,'barrier':b})
    return {'status':'FEATURES_ONLY','reason':None,'target_distance_m':target_distance,
            'target_condition':condition,'estimated_leaders':leader_count,
            'runners':scored,'version':VERSION,'research_only':True}


def candidate(snapshot, baseline=None, baseline_origin=None):
    """Overlay fixed suitability onto V2, or frozen Challenger when V2 unavailable.

    Baseline rows must be from archived Challenger/V2 models, never recreated
    from eventual finishing positions. Distinct cohort statuses are recorded.
    """
    f=features(snapshot)
    if f['status']=='ABSTAIN':return f
    p=snapshot['payload']; entries=(p.get('stage291') or {}).get('ranking_entries') or []
    chal={norm(x.get('horse')):x for x in entries if isinstance(x,dict)}
    n=len(f['runners'])
    if len(chal)!=n or not (p.get('stage291') or {}).get('full_field_comparison_available'):
        return {**f,'status':'ABSTAIN','reason':'NO_COMPLETE_CAPTURED_CHALLENGER','runners':[]}
    # Prefer a fully pre-lock captured V2 for prospective P3 research.
    v2rows=baseline
    cohort=baseline_origin or ('FROZEN_V2' if baseline else 'FROZEN_CHALLENGER_ONLY')
    if not v2rows:
        receipt=p.get('stage295_p27') or {}
        if receipt.get('status')=='FULL_FIELD' and isinstance(receipt.get('rankings'),list):
            v2rows=receipt['rankings'];cohort='FROZEN_V2'
    v2map={norm(x.get('horse')):x for x in v2rows if isinstance(x,dict)} if v2rows else {}
    use_v2=bool(v2map) and set(v2map)=={x['horse_key'] for x in f['runners']}
    if not use_v2:cohort='FROZEN_CHALLENGER_ONLY'
    out=[]
    for r in f['runners']:
        key=r['horse_key']; cr=chal.get(key,{}).get('challenger_rank')
        if not isinstance(cr,int) or not 1<=cr<=n:
            return {**f,'status':'ABSTAIN','reason':'INVALID_CHALLENGER_RANK','runners':[]}
        baseline_rank=cr
        baseline_score=(n-cr)/max(1,n-1)
        if use_v2:
            v=v2map[key]
            vr=v.get('v2_rank') or v.get('rank')
            if not isinstance(vr,int) or not 1<=vr<=n:
                return {**f,'status':'ABSTAIN','reason':'INVALID_V2_RANK','runners':[]}
            baseline_rank=vr
            score=number(v.get('v2_score'))
            baseline_score=score if score is not None else (n-vr)/max(1,n-1)
        out.append({**r,'base_rank':baseline_rank,'challenger_rank':cr,
                    'base_score':round(baseline_score,9),
                    'p3_score':round(baseline_score+MAX_ADJUSTMENT*r['suitability_signal'],9)})
    if sorted(x['base_rank'] for x in out)!=list(range(1,n+1)):
        return {**f,'status':'ABSTAIN','reason':'INVALID_BASELINE_FULL_FIELD','runners':[]}
    out.sort(key=lambda x:(-x['p3_score'],x['horse_key']))
    for i,r in enumerate(out,1):r['p3_rank']=i
    return {**f,'status':'RESEARCH_FULL_FIELD','cohort':cohort,'runners':out,
            'top1':out[0]['horse'],'baseline_top1':next(x['horse'] for x in out if x['base_rank']==1),
            'changed_top1':out[0]['base_rank']!=1,
            'odds_used':False,'probabilities_calibrated':False,'promotion_approved':False}
