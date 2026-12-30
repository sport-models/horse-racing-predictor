"""Offline P6 combined rank engine, strictly reusing frozen at-lock evidence.
Every component emits its *own* rank-percentile; never reapply p37's p27-based
base_score as a second feature (double counting).
"""
from __future__ import annotations
import math,re
from dataclasses import dataclass

WEIGHTS={
 'C0_CHALLENGER':{},
 'C1_OPPOSITION':{'opposition':.15},
 'C2_SUITABILITY':{'suitability':.15},
 'C3_PACE':{'pace':.15},
 'C4_OPPOSITION_SUITABILITY':{'opposition':.10,'suitability':.10},
 'C5_SUITABILITY_PACE':{'suitability':.10,'pace':.10},
 'C6_ALL':{'opposition':.10,'suitability':.10,'pace':.10},
}

def key(s):return re.sub('[^a-z0-9]','',str(s or '').casefold())
def isnum(x):return isinstance(x,(int,float)) and not isinstance(x,bool) and math.isfinite(x)
class InvalidEvidence(ValueError):pass

def field_from_snapshot(s):
    p=s.get('payload') or {}
    prod=p.get('rankings')
    if not isinstance(prod,list) or len(prod)<2:raise InvalidEvidence('NO_PRODUCTION_FIELD')
    field=[key(row.get('horse')) for row in prod]
    if not all(field) or len(set(field))!=len(field):raise InvalidEvidence('INVALID_PRODUCTION_FIELD')
    chal=p.get('stage291') or {}
    if chal.get('full_field_comparison_available') is not True:raise InvalidEvidence('NO_FULL_FIELD_CHALLENGER')
    rankmap={}
    for r in chal.get('ranking_entries') or []:
        k=key(r.get('horse') or r.get('horse_key'))
        rank=r.get('challenger_rank')
        if not k or k in rankmap or type(rank)!=int:raise InvalidEvidence('INVALID_CHALLENGER_RANKS')
        rankmap[k]=rank
    n=len(field)
    if set(rankmap)!=set(field) or set(rankmap.values())!=set(range(1,n+1)):
        raise InvalidEvidence('CHALLENGER_FIELD_MISMATCH')
    return field,rankmap

def rank_percentiles(values, keys, reverse=True):
    if len(values)!=len(keys):raise InvalidEvidence('COMPONENT_FIELD_MISMATCH')
    ordered=sorted(keys,key=lambda k:((-values[k] if reverse else values[k]),k))
    n=len(ordered)
    return {k:(n-i-1)/(n-1) for i,k in enumerate(ordered)}

def component_ranks(s,field):
    p=s.get('payload') or {};fieldset=set(field); comps={};diagnostics={}
    def get_stage(stage,score_name,ranking_name,rank_name):
        raw=p.get(stage)
        if not isinstance(raw,dict) or raw.get('status')!='FULL_FIELD':
            return None,'NO_FULL_FIELD_'+stage.upper()
        rows=raw.get(ranking_name)
        if not isinstance(rows,list) or len(rows)!=len(field):return None,'COMPONENT_FIELD_MISMATCH_'+stage.upper()
        vals={}
        for row in rows:
            k=key(row.get('horse_key') or row.get('horse'))
            v=row.get(score_name)
            if k in vals or not k or not isnum(v):return None,'INVALID_SCORE_'+stage.upper()
            vals[k]=float(v)
        if set(vals)!=fieldset:return None,'COMPONENT_FIELD_MISMATCH_'+stage.upper()
        return rank_percentiles(vals,field),None
    opp,reason=get_stage('stage295_p27','rating_index','rankings','v2_rank')
    if opp is not None:comps['opposition']=opp
    else:diagnostics['opposition']=reason
    raw=p.get('stage295_p37')
    if not isinstance(raw,dict) or raw.get('status')!='FULL_FIELD' or len(raw.get('rankings') or [])!=len(field):
        diagnostics['suitability']='NO_FULL_FIELD_P37';diagnostics['pace']='NO_FULL_FIELD_P37'
    else:
        rows={key(r.get('horse_key') or r.get('horse')):r for r in raw['rankings']}
        if len(rows)!=len(field) or set(rows)!=fieldset:
            diagnostics['suitability']='P37_FIELD_MISMATCH';diagnostics['pace']='P37_FIELD_MISMATCH'
        else:
            # Recombine ONLY frozen P3 parts unrelated to pace, to avoid
            # double-counting the pace overlay when C5/C6 include both.
            # Fixed equal weights are experimental, not an assertion that
            # P3's native component weights are known.
            suitability={}
            for k,r in rows.items():
                parts=r.get('parts') or {}
                names=('distance','track','condition','weight_barrier')
                if all(isnum(parts.get(x)) for x in names):
                    suitability[k]=sum(float(parts[x]) for x in names)/4
            if len(suitability)==len(field) and max(suitability.values())-min(suitability.values())>1e-10:
                comps['suitability']=rank_percentiles(suitability,field)
            else:diagnostics['suitability']='NO_DISCRIMINATIVE_P3_SUITABILITY_PARTS'
            # Pace component may be zero for every horse: this is no information.
            # Requires at least one material numeric difference and a pre-lock source.
            pace={k:(r.get('parts') or {}).get('pace') for k,r in rows.items()}
            if all(isnum(v) for v in pace.values()) and max(pace.values())-min(pace.values())>1e-10:
                comps['pace']=rank_percentiles(pace,field)
            else:diagnostics['pace']='NO_DISCRIMINATIVE_PACE_EVIDENCE'
    return comps,diagnostics

def predict(s,configs=WEIGHTS,*,allow_subset=False):
    field,chal=field_from_snapshot(s)
    comps,missing=component_ranks(s,field)
    n=len(field);base={k:(n-chal[k])/(n-1) for k in field}
    preds={};missing_by_config={}
    for cfg,weights in configs.items():
        unavailable=[c for c in weights if c not in comps]
        if unavailable:
            missing_by_config[cfg]=unavailable
            if not allow_subset:continue
        # For explicit partial diagnostics, don't falsely label partial scores as C6.
        if unavailable:continue
        scores={k:(1-sum(weights.values()))*base[k] + sum(w*comps[c][k] for c,w in weights.items()) for k in field}
        ranked=sorted(field,key=lambda k:(-scores[k],chal[k],k))
        preds[cfg]={'top1':ranked[0],'top3':ranked[:min(3,n)],'scores':scores,'ranking':ranked}
    return {'predictions':preds,'missing_by_config':missing_by_config,
            'component_missing':missing,'field':field,'baseline_ranks':chal,
            'component_coverage':sorted(comps)}
