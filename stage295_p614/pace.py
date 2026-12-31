"""P6.14 pre-race FormFav speed-map feature engine. No outcome/odds access.

These are *provider projections* (earlySpeedIndex/settlingPosition), NOT
measured split times or certified historical speed. Research only.
"""
from __future__ import annotations
from math import isfinite
import re

VERSION='P6.14-speedmap-research-v1'
STYLES={'l':'LEADER','leader':'LEADER','f':'LEADER','front':'LEADER',
        'p':'ON_PACE','on pace':'ON_PACE','m':'MIDFIELD','midfield':'MIDFIELD',
        'b':'BACKMARKER','back':'BACKMARKER','backmarker':'BACKMARKER',
        'closer':'BACKMARKER','s':'BACKMARKER'}

def key(x):return re.sub('[^a-z0-9]','',str(x or '').casefold())

def numeric(v,lo,hi):
    if type(v) not in (int,float) or not isfinite(v):return None
    v=float(v)
    return v if lo<=v<=hi else None

def _runners(form):
    if not isinstance(form,dict):return None
    data=form.get('runners')
    if not isinstance(data,list) and isinstance(form.get('data'),dict):data=form['data'].get('runners')
    return data if isinstance(data,list) else None

def parse(form,production):
    """Exactly match active frozen form runners to Production field."""
    runners=_runners(form)
    if runners is None or not isinstance(production,list):raise ValueError('MISSING_RAW_FORM')
    prod={}
    for x in production:
        if not isinstance(x,dict):raise ValueError('INVALID_PRODUCTION_ROW')
        k=key(x.get('horse'))
        if not k or k in prod:raise ValueError('AMBIGUOUS_PRODUCTION')
        prod[k]=x
    active={}
    for raw in runners:
        if not isinstance(raw,dict) or raw.get('scratched') is True:continue
        k=key(raw.get('name') or raw.get('runnerName') or raw.get('horseName'))
        if not k or k in active:raise ValueError('AMBIGUOUS_FORM_HORSES')
        active[k]=raw
    if not prod or set(active)!=set(prod):raise ValueError('FORM_PRODUCTION_FIELD_MISMATCH')
    mapped={}
    for k,raw in active.items():
        speed=raw.get('speedMap');speed=speed if isinstance(speed,dict) else {}
        style=STYLES.get(str(speed.get('runningStyle') or '').strip().lower())
        idx=numeric(speed.get('earlySpeedIndex'),0,20)
        settle=numeric(speed.get('settlingPosition'),0,40)
        mapped[k]={'horse_key':k,'horse':prod[k]['horse'],
                   'speedmap_style':style,'early_speed_index':idx,
                   'settling_position_projection':settle,
                   'speedmap_available':idx is not None and style is not None,
                   'production_rank':prod[k].get('rank')}
    return mapped

def race_shape(formed):
    """Heuristic congestion using each runner's provider-labelled style.

    No 'race pace measured' claim, no numerical pace-forecast calibration.
    """
    if not formed:raise ValueError('NO_FIELD')
    useful=[x for x in formed.values() if x['speedmap_available']]
    leaders=sum(x['speedmap_style']=='LEADER' for x in useful)
    onpace=sum(x['speedmap_style']=='ON_PACE' for x in useful)
    total=len(formed)
    if len(useful)<2:return {'status':'INSUFFICIENT_SPEEDMAP_DATA','field_size':total,
       'coverage':len(useful),'leaders':leaders,'on_pace':onpace,
       'race_shape':'UNKNOWN','assumed_tempo':False}
    if leaders>=3 or (leaders>=2 and onpace>=3):shape='CONTESTED_LEAD_HYPOTHESIS'
    elif leaders==1 and onpace<=2:shape='POSSIBLE_UNCONTESTED_LEAD'
    elif leaders==0:shape='NO_IDENTIFIED_LEADER'
    else:shape='MIXED_OR_UNCERTAIN'
    return {'status':'RACE_SHAPE_ESTIMATED','field_size':total,
       'coverage':len(useful),'leaders':leaders,'on_pace':onpace,
       'race_shape':shape,'assumed_tempo':False}

def _percentile(vs):
    order=sorted(vs,key=lambda k:(-vs[k],k));n=len(order)
    return {k:(n-i-1)/max(1,n-1) for i,k in enumerate(order)}

def speedmap_candidate(formed,challenger_ranks):
    """Experimental ranking: 90% frozen Challenger + <=10% projected race shape.

    Does not invent ranks for runners with missing Challenger scores. A speed
    map cannot repair a lack of form/opposition evidence. For missing maps,
    retains the baseline percentile with no speed-map adjustment.
    """
    known={k:r for k,r in challenger_ranks.items() if k in formed and type(r)==int and r>=1}
    if len(known)<2:return {'status':'NOT_COMPUTABLE','reason':'FEWER_THAN_TWO_CHALLENGER_RANKS','rankings':[]}
    n=len(known)
    if len(set(known.values()))!=n:return {'status':'NOT_COMPUTABLE','reason':'DUPLICATE_CHALLENGER_RANKS','rankings':[]}
    baseline_order=sorted(known,key=lambda k:(known[k],k))
    baseline={k:(n-i-1)/max(1,n-1) for i,k in enumerate(baseline_order)}
    shape=race_shape(formed)
    available={k:v for k,v in formed.items() if k in known and v['speedmap_available']}
    if len(available)<2:return {'status':'NO_SPEEDMAP_SIGNAL','reason':'FEWER_THAN_TWO_ELIGIBLE_SPEEDMAPS',
        'rankings':[],'race_shape':shape}
    # A within-race relative ranking of the *provider projected* speed indices.
    sp=_percentile({k:x['early_speed_index'] for k,x in available.items()})
    scores={}
    for k in known:
        v=formed[k];adj=0.0
        if k in sp:
            # Existing speed-map signal is not a win probability. Its use is
            # deliberately bounded. No historical pace outcome is referenced.
            if shape['race_shape']=='CONTESTED_LEAD_HYPOTHESIS':
                adj=(0.5-sp[k])*0.1
            elif shape['race_shape']=='POSSIBLE_UNCONTESTED_LEAD':
                adj=(sp[k]-0.5)*0.1
            else:adj=(sp[k]-0.5)*0.04
        scores[k]=baseline[k]+adj
    ordered=sorted(scores,key=lambda k:(-scores[k],known[k],k))
    return {'status':'PARTIAL_FIELD_RESEARCH' if n<len(formed) else 'FULL_FIELD_RESEARCH',
        'reason':None,'rankings':[{'rank':i+1,'horse':formed[k]['horse'],'horse_key':k,
              'research_score':round(scores[k],9),'baseline_challenger_rank':known[k],
              'provider_speed_index':formed[k]['early_speed_index'],
              'provider_running_style':formed[k]['speedmap_style'],
              'measured_sectional_available':False}
            for i,k in enumerate(ordered)],
        'scored_runners':n,'speedmap_scored_runners':len(available),'full_field_size':len(formed),
        'unranked_horses':[formed[k]['horse'] for k in formed if k not in known],
        'race_shape':shape,'component_weights':{'baseline':0.9,'max_speedmap_overlay_abs':0.05},
        'method':'FROZEN_CHALLENGER_WITH_EXPLORATORY_SPEEDMAP_RACE_SHAPE_OVERLAY'}
