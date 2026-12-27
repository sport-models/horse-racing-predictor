"""Research Challenger V2 candidate and leakage-controlled evaluation.

NO production hooks, writes, odds in ranking, learned weights or retroactive locks.
The old Challenger score and opposition Elo evidence are read from frozen snapshots
and a strictly as-of pre-race P2.2/P2.4 replay respectively.
"""
from __future__ import annotations
from collections import Counter
from math import isfinite
from statistics import mean
from decimal import Decimal, InvalidOperation
from stage295_p224.engine import rank_target, compare_field, norm, iso

VERSION='stage2.9.5-p2.5-p2.6-r1'
# Deliberate constants chosen before observing evaluation results, NOT fitted.
OPPOSITION_FACTOR=0.15
RATING_SCALE=30.0


def _finite(value):
    try:
        if value is None or isinstance(value, bool):
            return None
        z=float(value)
        return z if isfinite(z) else None
    except (ValueError, TypeError, OverflowError):
        return None


def field_from_snapshot(s):
    p=s.get('payload') or {}
    prod=p.get('rankings') or []
    c=(p.get('stage291') or {}).get('ranking_entries') or []
    h=(p.get('stage293') or {}).get('rankings') or []
    c_map={norm(x.get('horse')):x for x in c if isinstance(x,dict)}
    h_map={norm(x.get('horse')):x for x in h if isinstance(x,dict)}
    runners=[]
    for x in prod:
        if not isinstance(x,dict): continue
        name=x.get('horse')
        ky=norm(name)
        runners.append({'horse':name,'horse_key':ky,
          'production_rank':x.get('rank'),
          'challenger_rank':c_map.get(ky,{}).get('challenger_rank'),
          'hybrid_rank':h_map.get(ky,{}).get('rank'),
          'scratched':False})
    return {'race_date':s.get('race_date'),'track':s.get('track'),
       'race_number':s.get('race_number'),'created_at':s.get('created_at'),
       'scheduled_start_utc':s.get('scheduled_start_utc'),
       'runners':runners,'race_class':(p.get('form_response_raw') or {}).get('raceClass') or
                 (p.get('scheduled_race_raw') or {}).get('raceClass')}


def _ranked(vals):
    return sorted(vals,key=lambda r:(-r['v2_score'],r['horse_key']))


def research_candidate(s, history, classes, state=None):
    """Single snapshot, frozen-past only; never accesses target finishing positions.

    Missing opponent history contributes zero rating adjustment; it does NOT count
    as verified evidence. Strongest candidate confidence is explicitly exploratory.
    """
    t=field_from_snapshot(s)
    p=s.get('payload') or {}
    version=(p.get('stage291') or {})
    reason=None
    if not version.get('full_field_comparison_available'):
        reason='CHALLENGER_INCOMPLETE_FIELD'
    elif not t.get('created_at') or not iso(t['created_at']):
        reason='MISSING_OR_INVALID_LOCK_TIME'
    elif not t['runners']:
        reason='EMPTY_FIELD'
    if reason:
        return {'status':'ABSTAIN','reason':reason,'runners':[], 'baseline':{},'coverage':{}}
    names=[r['horse_key'] for r in t['runners']]
    if any(not n for n in names) or len(set(names))!=len(names):
        return {'status':'ABSTAIN','reason':'DUPLICATE_OR_EMPTY_TARGET_NAMES','runners':[], 'baseline':{},'coverage':{}}
    n=len(names)
    for k in ['production_rank','challenger_rank','hybrid_rank']:
        rs=[r[k] for r in t['runners'] if r.get(k) is not None]
        if k=='challenger_rank' and sorted(rs)!=list(range(1,n+1)):
            return {'status':'ABSTAIN','reason':'INVALID_FROZEN_CHALLENGER_RANKS',
                    'runners':[],'baseline':{},'coverage':{}}
    state=state if state is not None else rank_target(t,history,classes)
    evidence,status=compare_field(t,state,classes)
    if len(evidence)!=n or status=='AMBIGUOUS_TARGET_RUNNER':
        return {'status':'ABSTAIN','reason':'RATING_FIELD_MISMATCH',
                'runners':[],'baseline':{},'coverage':{}}
    bykey={x['horse_key']:x for x in evidence}
    out=[]
    for r in t['runners']:
        ev=bykey[r['horse_key']]
        runs=ev['prior_observed_starts']
        coverage=ev['opponent_evidence_coverage']
        # Each one-start/unknown horse shrunk towards 0 evidence; zero known
        # previous opponents => no confident Elo adjustment.
        confidence=(runs/(runs+3.0))*min(1.0,coverage/0.5)
        rating_gap=ev.get('rating_vs_other_starters') or 0.0
        delta=OPPOSITION_FACTOR*max(-1.0,min(1.0,rating_gap/RATING_SCALE))*confidence
        # Preserves frozen Challenger ordering absent verified evidence.
        base=(n-r['challenger_rank'])/max(1,n-1)
        out.append({**r,'v2_score':round(base+delta,9),
            'base_challenger_pct':round(base,9),
            'opposition_delta':round(delta,9),
            'opposition_evidence_confidence':round(confidence,6),
            'prior_observed_starts':runs,
            'opponent_evidence_coverage':coverage,
            'rating_index':ev['rating_index'],
            'rating_gap_vs_field':rating_gap,
            'status':'EXPERIMENTAL_NO_PROMOTION'})
    ordered=_ranked(out)
    for i,r in enumerate(ordered,1):r['v2_rank']=i
    covered=sum(r['prior_observed_starts']>0 for r in ordered)
    supported=sum(r['opposition_evidence_confidence']>=0.25 for r in ordered)
    return {'status':'RESEARCH_FULL_FIELD','reason':None,'runners':ordered,
       'baseline':{'prod_top1':next((r['horse'] for r in t['runners'] if r['production_rank']==1),None),
          'chal_top1':next((r['horse'] for r in t['runners'] if r['challenger_rank']==1),None),
          'hyb_top1':next((r['horse'] for r in t['runners'] if r['hybrid_rank']==1),None)},
       'coverage':{'field_size':n,'with_prior_results':covered,
             'with_material_opposition_evidence':supported,
             'evidence_ratio':round(supported/n,4),
             'rating_starts':state['eligible_previous_rows'],
             'class_calibration_applied':False},
       'limitations':'Name-only identity, short warmup, synthetic confidence cap; not approved for bets'}


def result_index(rows):
    """Reject ambiguous official joins, duplicate identities, nonfinal positions."""
    grouped={}; ambiguous=set()
    for x in rows:
        race=(str(x.get('race_date'))[:10],norm(x.get('track')),x.get('race_number'))
        horse=norm(x.get('horse_key') or x.get('horse'))
        ky=(*race,horse)
        if ky in grouped: ambiguous.add(ky)
        grouped[ky]=x
    return grouped,ambiguous



def _sportsbet_for(snapshot,horse):
    """Source-specific, no odds substitutions, no fabricated prices."""
    p=snapshot.get('payload') or {}
    quotes=p.get('odds_quotes') or {}
    items=[]
    for name,arr in quotes.items():
        if norm(name)!=norm(horse): continue
        if not isinstance(arr,list):return None,'INVALID_QUOTES'
        for q in arr:
            if isinstance(q,dict) and str(q.get('bookmaker') or q.get('key') or '').casefold()=='sportsbet':
                items.append(q)
    if len(items)!=1:return None,'MISSING_OR_DUPLICATE_SPORTSBET'
    q=items[0]
    if q.get('stale') is not False:return None,'STALE_SPORTSBET'
    when=iso(q.get('last_update'))
    lock=iso(snapshot.get('created_at'))
    if when is None or lock is None or when>lock:return None,'INVALID_QUOTE_CUTOFF'
    try:
        w=Decimal(str(q['win'])); pl=Decimal(str(q['place']))
        if not w.is_finite() or not pl.is_finite() or w<=1 or pl<=1:
            return None,'INVALID_SPORTSBET_PRICE'
    except (KeyError,TypeError,ValueError,InvalidOperation):
        return None,'INVALID_SPORTSBET_PRICE'
    return (w,pl),None


def _simulated_stakes(prices,finish,mode='original'):
    """Hypothetical top-3 place settlement, NOT actual Sportsbet settlement."""
    win_odds,place_odds=prices
    if mode=='original': win=Decimal('10')
    elif mode=='five_ew':win=Decimal('5')
    elif mode=='mixed':win=Decimal('5') if place_odds>=2 else Decimal('10')
    else: raise ValueError('UNRECOGNISED_STAKES')
    place=Decimal('10') if place_odds>=2 and mode!='five_ew' else Decimal('5') if mode=='five_ew' else Decimal('0')
    stake=win+place
    returns=(win*win_odds if finish==1 else Decimal('0'))+(place*place_odds if finish<=3 else Decimal('0'))
    return stake,returns


def grade(snapshot,candidate,official,ambiguities):
    """Grade ONLY AFTER candidate generated, not using results for features."""
    t=field_from_snapshot(snapshot)
    ky=(str(t['race_date'])[:10],norm(t['track']),t['race_number'])
    if candidate['status']!='RESEARCH_FULL_FIELD':
        return {'status':'ABSTAIN','reason':candidate['reason'],'race_key':ky}
    field=candidate['runners']
    rows=[]
    for r in field:
        key=(*ky,r['horse_key'])
        if key in ambiguities or key not in official:
            return {'status':'EXCLUDED','reason':'MISSING_OR_AMBIGUOUS_OFFICIAL_RUNNER','race_key':ky}
        x=official[key]
        if x.get('result_status')!='final':
            return {'status':'EXCLUDED','reason':'NOT_FINAL','race_key':ky}
        if x.get('scratched') is True:
            return {'status':'EXCLUDED','reason':'SCRATCHED_IN_LOCKED_FIELD','race_key':ky}
        pos=x.get('finishing_position')
        if not isinstance(pos,int) or pos<=0:
            return {'status':'EXCLUDED','reason':'UNVERIFIED_POSITION','race_key':ky}
        rows.append({**r,'finish':pos})
    winners=[r for r in rows if r['finish']==1]
    if len(winners)!=1:
        return {'status':'EXCLUDED','reason':'NO_UNIQUE_WINNER','race_key':ky}
    result={'status':'GRADED','race_key':ky,'winner':winners[0]['horse'],
       'v2_rank_of_winner':winners[0]['v2_rank'],
       'field_size':len(rows),'changes_top1':candidate['baseline']['chal_top1']!=field[0]['horse'],
       'evidence_ratio':candidate['coverage']['evidence_ratio']}
    rankkeys={'production':'production_rank','challenger':'challenger_rank',
              'hybrid':'hybrid_rank','challenger_v2':'v2_rank'}
    for model,key in rankkeys.items():
        subset=[r for r in rows if isinstance(r.get(key),int)]
        if sorted([r[key] for r in subset])!=list(range(1,len(rows)+1)) or len(subset)!=len(rows):
            result[model+'_eligible']=False
            continue
        chosen=min(subset,key=lambda x:x[key]); result[model+'_eligible']=True
        result[model+'_selection']=chosen['horse']
        result[model+'_finish']=chosen['finish']
        result[model+'_win']=int(chosen['finish']==1)
        result[model+'_placed']=int(chosen['finish']<=3)
        result[model+'_winner_in_top3']=int(winners[0][key]<=3)
        prices,price_issue=_sportsbet_for(snapshot,chosen['horse'])
        result[model+'_sportsbet_eligible']=prices is not None
        result[model+'_sportsbet_issue']=price_issue
        if prices:
            for strategy in ('original','five_ew','mixed'):
                stake,returned=_simulated_stakes(prices,chosen['finish'],strategy)
                result[model+'_'+strategy+'_stake']=float(stake)
                result[model+'_'+strategy+'_return']=float(returned)
    return result


def _strategy_aggregate(rows,model,strategy):
    bets=[g for g in rows if g.get(model+'_sportsbet_eligible')]
    s=sum(g.get(model+'_'+strategy+'_stake',0) for g in bets)
    r=sum(g.get(model+'_'+strategy+'_return',0) for g in bets)
    return {strategy+'_sportsbet_bets':len(bets),
            strategy+'_sportsbet_staked':round(s,2),
            strategy+'_sportsbet_returned':round(r,2),
            strategy+'_sportsbet_profit':round(r-s,2),
            strategy+'_sportsbet_roi_pct':round(100*(r-s)/s,2) if s else None}


def aggregate(grades):
    out=[]
    for model in ['production','challenger','hybrid','challenger_v2']:
        subset=[g for g in grades if g.get('status')=='GRADED' and g.get(model+'_eligible')]
        out.append({'model':model,'races':len(subset),
            'top1_wins':sum(g[model+'_win'] for g in subset),
            'top1_top3_finishes':sum(g[model+'_placed'] for g in subset),
            'winner_in_top3':sum(g[model+'_winner_in_top3'] for g in subset),
            'top1_win_pct':round(100*mean(g[model+'_win'] for g in subset),2) if subset else None,
            'top1_top3_pct':round(100*mean(g[model+'_placed'] for g in subset),2) if subset else None,
            **{k:v for strategy in ('original','five_ew','mixed') for k,v in
              _strategy_aggregate(subset,model,strategy).items()}})
    return out
