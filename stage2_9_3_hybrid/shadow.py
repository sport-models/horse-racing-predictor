"""Frozen 50/50 rank-percentile hybrid, Stage 2.9.2-compatible.

Uses only the at-lock /v1/form runner attributes and recorded Production ranks.
No bookmaker odds, results, API calls, storage writes, or changes to Production.
Unlike the Stage 2.9.1 challenger, this frozen hybrid intentionally uses the
Stage 2.9.2 *aggregate proxy* challenger features for reproducibility, even if
Stage 2.9.1 eventually has rich prior-run data.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

import pandas as pd

VERSION = 'stage2.9.3-hybrid50-aggregate-v1'
LAB_CANDIDATE = 'hybrid_50'
WEIGHT_PROD = 0.5
WEIGHT_CHAL = 0.5


def _norm(value):
    return re.sub('[^a-z0-9]', '', str(value or '').lower())


def _num(v, default=None):
    try:
        x=float(v)
        from math import isfinite
        return x if isfinite(x) else default
    except (ValueError, TypeError, OverflowError):
        return default


def _rate(stats):
    if not isinstance(stats,dict):
        return 0.0,0
    starts=max(0,int(_num(stats.get('starts'),0)))
    wins=max(0.,_num(stats.get('wins'),0))
    return (min(wins/starts,1.),starts) if starts else (0.,0)


def _recent(form):
    ds=re.findall('[0-9]',str(form or ''))[-5:]
    if not ds:
        return None
    points={'1':1.0,'2':.7,'3':.5,'4':.3,'5':.2}
    return sum(i*points.get(d,0.) for i,d in enumerate(ds,1))/sum(range(1,len(ds)+1))


def production_score(r):
    stats=r.get('stats') or {}
    stats=stats if isinstance(stats,dict) else {}
    career,n=_rate(stats.get('overall',{}))
    track,tn=_rate(stats.get('track',{}))
    dist,dn=_rate(stats.get('distance',{}))
    td,tdn=_rate(stats.get('trackDistance',{}))
    recent=_recent(r.get('form'))
    if recent is None or not n:
        return None
    def smooth(rate, starts):
        return (starts*rate+5*career)/(starts+5)
    barrier=_num(r.get('barrier'),8)
    weight=_num(r.get('weight'),56)
    barrier_score=max(0.,min(1.,1-(barrier-1)/16))
    weight_score=max(0.,min(1.,1-(weight-48)/16))
    context=(barrier_score+weight_score)/2
    return round(100*(.35*recent+.15*career+.15*smooth(track,tn)+.15*smooth(dist,dn)+.10*smooth(td,tdn)+.10*context),2)


def challenger_proxy_score(r,condition):
    stats=r.get('stats') or {}
    stats=stats if isinstance(stats,dict) else {}
    overall=stats.get('overall') or {}
    overall=overall if isinstance(overall,dict) else {}
    starts,wins,places=(_num(overall.get(k)) for k in ('starts','wins','places'))
    if (starts is None or starts<=0 or wins is None or places is None or
            wins<0 or places<0 or wins>starts or places>starts):
        return None
    win=(wins+1)/(starts+8)
    place=(places+2)/(starts+8)
    m=re.match(r'^(good|soft|heavy|firm|fast|slow|synthetic)\b',str(condition or '').strip().lower())
    bonus=0.
    if m:
        conds=stats.get('conditions') or {}
        bucket=conds.get(m.group(1)) if isinstance(conds,dict) else None
        if isinstance(bucket,dict):
            n,w=_num(bucket.get('starts')),_num(bucket.get('wins'))
            if n is not None and n>=2 and w is not None and 0<=w<=n:
                bonus=(w+1)/(n+4)-.2
    return 4.0*win+1.5*place+0.5*bonus


def _rank(scores, *, prod=False):
    if not scores or any(v is None for v in scores.values()):
        return None
    if prod:
        return pd.DataFrame({'horse':list(scores),'score':list(scores.values())}).sort_values('score',ascending=False,na_position='last')['horse'].tolist()
    return [h for h,v in sorted(scores.items(),key=lambda x:(-x[1],_norm(x[0])))]


def _percentiles(order):
    n=len(order)
    return {h:(n-i-1)/max(1,n-1) for i,h in enumerate(order)}


def calculate_hybrid(payload):
    """Pure function; return a versioned evidence object, or explicit abstention.

    Parity with frozen 2.9.2 hybrid_50: same runner filtering, scoring,
    percentile ranks and alphabetical tie breaker. Does not fall back to
    unsupported incomplete fields or extrapolate odds/probabilities.
    """
    raw=payload.get('form_response_raw') or {}
    runners=raw.get('runners') or []
    if not isinstance(runners,list):
        raise ValueError('INVALID_RAW_RUNNERS')
    saved=payload.get('rankings') or []
    if not isinstance(saved,list) or not saved:
        raise ValueError('MISSING_FROZEN_PRODUCTION_RANKINGS')
    condition=(payload.get('scheduled_race_raw') or {}).get('condition') or raw.get('condition')
    horses={}
    for r in runners:
        if not isinstance(r,dict) or r.get('scratched') is True:
            continue
        name=r.get('name') or r.get('runnerName') or r.get('horseName')
        k=_norm(name)
        if not k or k in horses:
            raise ValueError('DUPLICATE_OR_MISSING_RUNNER_KEY')
        horses[k]=(str(name),r)
    result={'version':VERSION,'candidate':LAB_CANDIDATE,'status':'ABSTAIN',
            'research_only':True,'uses_bookmaker_odds':False,'additional_api_calls':0,
            'prod_weight':WEIGHT_PROD,'challenger_proxy_weight':WEIGHT_CHAL,
            'challenger_component':'stage292_chal_frozen_aggregate_proxy',
            'production_component':'stage292_prod_frozen',
            'field_size':len(horses),'rankings':[], 'reason':None}
    if not horses:
        result['reason']='EMPTY_FIELD';return result
    original={_norm(row.get('horse')):row for row in saved if isinstance(row,dict)}
    if len(original)!=len(saved) or set(original)!=set(horses):
        result['reason']='PRODUCTION_FIELD_MISMATCH';return result
    # Check every finite score; all-null Production rankings are legitimate, but
    # the lab hybrid abstains on missing component scores.
    for k,(_,r) in horses.items():
        expected=production_score(r)
        actual=_num(original[k].get('score'))
        if (expected is None)!=(actual is None) or (expected is not None and abs(expected-actual)>1e-6):
            result['reason']='PRODUCTION_SCORE_PARITY_FAILURE';return result
    p={k:production_score(r) for k,(_,r) in horses.items()}
    c={k:challenger_proxy_score(r,condition) for k,(_,r) in horses.items()}
    if any(v is None for v in p.values()):
        result['reason']='PRODUCTION_SCORE_MISSING';return result
    if any(v is None for v in c.values()):
        result['reason']='CHALLENGER_PROXY_SCORE_MISSING';return result
    prod_order=_rank(p,prod=True)
    chal_order=_rank(c)
    if prod_order is None or chal_order is None:
        result['reason']='COMPONENT_RANKING_UNAVAILABLE';return result
    frozen_order=[_norm(r.get('horse')) for r in sorted(saved,key=lambda x:int(x['rank']))]
    if frozen_order!=prod_order:
        result['reason']='PRODUCTION_RANK_PARITY_FAILURE';return result
    p_pct=_percentiles(prod_order)
    c_pct=_percentiles(chal_order)
    hybrid={k:WEIGHT_PROD*p_pct[k]+WEIGHT_CHAL*c_pct[k] for k in horses}
    rank=_rank(hybrid)
    result['status']='FULL_FIELD'
    result['reason']=None
    result['rankings']=[{'rank':i+1,'horse':horses[k][0],'horse_key':k,
                         'hybrid_score':round(hybrid[k],10),
                         'production_rank':prod_order.index(k)+1,
                         'challenger_proxy_rank':chal_order.index(k)+1}
                        for i,k in enumerate(rank)]
    result['top1']=result['rankings'][0]['horse']
    return result


def attach_hybrid_nonblocking(payload):
    """Append before archive hash/INSERT; never alter Production or Challenger."""
    out=dict(payload)
    if 'stage293' in out:
        # Prevent accidental second attachment (and keep locks immutable).
        return out
    try:
        evidence=calculate_hybrid(out)
    except Exception as exc:
        # Even nonblocking errors are visible and auditable at lock time.
        evidence={'version':VERSION,'candidate':LAB_CANDIDATE,
                  'research_only':True,'status':'ERROR','reason':type(exc).__name__,
                  'rankings':[],'uses_bookmaker_odds':False,'additional_api_calls':0}
    evidence['captured_at_utc']=datetime.now(timezone.utc).isoformat()
    # Link to the exact same frozen raw form evidence and original batch.
    evidence['form_response_sha256']=out.get('form_response_sha256')
    evidence['production_model_version']=out.get('model_version')
    out['stage293']=evidence
    return out
