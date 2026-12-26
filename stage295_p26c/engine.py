"""P2.6C: provenance-separated, odds-independent opposition challenger comparison.

Research only. The result field is never supplied to the rating/scoring engine.
Retrospective replay is never relabelled as an at-lock model prediction.
"""
from __future__ import annotations
from collections import Counter,defaultdict
from decimal import Decimal,InvalidOperation
from datetime import datetime,timezone
from copy import deepcopy

from stage295_p26b.engine import recover_snapshot,grade_recovered,official_index,racekey,norm
from stage295_p256.engine import research_candidate
from stage295_p224.engine import rank_target,iso

VERSION='stage2.9.5-p2.6c-r1'
MODELS=('production','challenger','hybrid50','challenger_v2')
STRATEGIES={'win10':(Decimal('10'),Decimal('0')),
            'place10':(Decimal('0'),Decimal('10')),
            'five_each_way':(Decimal('5'),Decimal('5')),
            'five_win_ten_place':(Decimal('5'),Decimal('10'))}

def _dec(v):
    try:
        d=Decimal(str(v))
        return d if d.is_finite() and d>1 else None
    except (ValueError,TypeError,InvalidOperation):return None

def locked_quote(snapshot,horse,bookmaker):
    """Single exact pre-lock bookmaker quote; no substitution or assumed settlement terms."""
    p=snapshot.get('payload') or {}; qs=p.get('odds_quotes') or {}
    if not isinstance(qs,dict):return None,'INVALID_QUOTE_OBJECT'
    found=[]
    for name,arr in qs.items():
        if norm(name)!=norm(horse):continue
        if not isinstance(arr,list):return None,'INVALID_QUOTE_LIST'
        for q in arr:
            if isinstance(q,dict) and str(q.get('bookmaker') or q.get('key') or '').casefold()==bookmaker.casefold():found.append(q)
    if len(found)!=1:return None,'MISSING_OR_DUPLICATE_BOOKMAKER'
    q=found[0]
    if q.get('stale') is not False:return None,'STALE_QUOTE'
    seen=iso(q.get('last_update')); lock=iso(snapshot.get('created_at'))
    if seen is None or lock is None or seen>lock:return None,'QUOTE_NOT_VERIFIED_PRELOCK'
    win,place=_dec(q.get('win')),_dec(q.get('place'))
    if not win and not place:return None,'NO_VALID_WIN_OR_PLACE_PRICE'
    places=q.get('places_paid')
    # Only bookmaker explicitly recorded terms count as verified settlement eligibility.
    if type(places) is not int or places<1 or places>6 or q.get('places_paid_source')!='bookmaker_quote':
        places=None
    return {'win':win,'place':place,'places_paid':places,'bookmaker':bookmaker,
            'timestamp':seen.isoformat(),'terms_source':q.get('places_paid_source')},None

def settle(price,finish,strategy,assumed_top3=False):
    """Return None if either market/terms cannot be settled. No automatic odds inference."""
    win_stake,place_stake=STRATEGIES[strategy]
    win,place,terms=price['win'],price['place'],price['places_paid']
    if win_stake and win is None:return None,'MISSING_WIN_PRICE'
    if place_stake:
        if place is None:return None,'MISSING_PLACE_PRICE'
        if terms is None and not assumed_top3:return None,'UNVERIFIED_PLACE_TERMS'
        terms=terms if terms is not None else 3
    returned=(win_stake*win if win_stake and finish==1 else Decimal('0'))
    if place_stake and finish<=terms:returned+=place_stake*place
    stake=win_stake+place_stake
    return {'stake':float(stake),'returned':float(returned),'profit':float(returned-stake),
            'roi_pct':round(float((returned-stake)*100/stake),4),
            'terms':'BOOKMAKER_RECORDED' if price['places_paid'] is not None else 'ASSUMED_TOP3_RESEARCH',
            'win_leg_return':float(win_stake*win if win_stake and finish==1 else 0),
            'place_leg_return':float(place_stake*place if place_stake and finish<=terms else 0)},None

def position_index(snapshot,official,duplicates):
    prod=(snapshot.get('payload') or {}).get('rankings') or []
    positions={}
    for r in prod:
        hk=norm(r.get('horse'));key=(*racekey(snapshot),hk)
        if key in duplicates or key not in official:return None,'MISSING_OR_AMBIGUOUS_OFFICIAL_RUNNER'
        actual=official[key]
        if actual.get('result_status')!='final' or actual.get('scratched') is True:
            return None,'NONFINAL_OR_POST_LOCK_SCRATCH'
        pos=actual.get('finishing_position')
        if type(pos) is not int or pos<=0:return None,'INVALID_OFFICIAL_POSITION'
        positions[hk]=pos
    if len(positions)!=len(prod) or sum(v==1 for v in positions.values())!=1:
        return None,'FIELD_OR_WINNER_INVALID'
    return positions,None

def ranks_by_model(snapshot,shadow,candidate):
    p=snapshot.get('payload') or {};raw=p.get('rankings') or []
    expected={norm(r['horse']) for r in raw}
    def validate(rows,rank_key):
        if len(rows)!=len(expected):return None
        got={norm(x.get('horse')):x.get(rank_key) for x in rows}
        if set(got)!=expected or sorted(got.values())!=list(range(1,len(expected)+1)):
            return None
        return got
    prod=validate(raw,'rank')
    chal=validate(shadow.get('ranking_entries') or [],'challenger_rank') if shadow else None
    v2=validate(candidate.get('runners') or [],'v2_rank') if candidate.get('status')=='RESEARCH_FULL_FIELD' else None
    hybrid=(p.get('stage293') or {})
    hyr=validate(hybrid.get('rankings') or [],'rank') if hybrid.get('status')=='FULL_FIELD' else None
    return {'production':prod,'challenger':chal,'hybrid50':hyr,'challenger_v2':v2}

def aggregate(grade_rows,return_rows):
    result=[]
    for cohort in ('ORIGINAL_AT_LOCK','RETROSPECTIVE_ARCHIVED_INPUT'):
        for model in MODELS:
            rows=[x for x in grade_rows if x.get('cohort')==cohort and x.get('model')==model and x.get('status')=='GRADED']
            result.append({'cohort':cohort,'model':model,'races':len(rows),
                'top1_winners':sum(x['top1_win'] for x in rows),
                'top1_placegetters':sum(x['top1_top3'] for x in rows),
                'winner_in_top3':sum(x['winner_in_top3'] for x in rows),
                'win_pct':round(100*sum(x['top1_win'] for x in rows)/len(rows),2) if rows else None,
                'top1_place_pct':round(100*sum(x['top1_top3'] for x in rows)/len(rows),2) if rows else None})
    returns=[]
    for cohort in ('ORIGINAL_AT_LOCK','RETROSPECTIVE_ARCHIVED_INPUT'):
        for model in MODELS:
            for st in STRATEGIES:
                rr=[x for x in return_rows if x['cohort']==cohort and x['model']==model and x['strategy']==st and x['status']=='SETTLED']
                wager=sum(x['stake'] for x in rr);gross=sum(x['returned'] for x in rr)
                returns.append({'cohort':cohort,'model':model,'strategy':st,'settled_bets':len(rr),
                    'staked':round(wager,2),'returned':round(gross,2),
                    'profit':round(gross-wager,2),'roi_pct':round(100*(gross-wager)/wager,2) if wager else None})
    return result,returns

def evaluate(snapshots,prior,results,classes,shadow_builder,bookmaker='sportsbet',assumed_top3=False):
    """Day-frozen pre-lock research state, distinct historical cohorts and separate ROI denominators."""
    official,duplicates=official_index(results)
    day_groups=defaultdict(list)
    for s in snapshots:day_groups[str(s.get('race_date'))[:10]].append(s)
    grade_rows=[];return_rows=[];runner_rows=[];diagnostics=[];date_cutoffs={}
    seen=set()
    for dt,targets in sorted(day_groups.items()):
        times=[iso(s.get('created_at')) for s in targets]
        state=None
        if all(times):
            cutoff=min(times)
            anchor={'race_date':dt,'created_at':cutoff.isoformat()}
            state=rank_target(anchor,prior,classes)
            date_cutoffs[dt]=cutoff.isoformat()
        for s in sorted(targets,key=lambda x:(str(x.get('track')),int(x.get('race_number') or 0))):
            rk=racekey(s);ident={'race_date':rk[0],'track':s.get('track'),'race_number':rk[2]}
            if rk in seen:
                diagnostics.append({**ident,'status':'DUPLICATE_SNAPSHOT'});continue
            seen.add(rk)
            detail,shadow=recover_snapshot(s,shadow_builder)
            cohort=detail['comparison_cohort']
            if state is None or shadow is None:
                diagnostics.append({**ident,'cohort':cohort,'status':detail['recovery_status'],
                                    'reason':detail['recovery_reason'],'rating_status':'NOT_RUN'})
                continue
            # In-memory copy only, never mutate locked payload.
            copied={**s,'payload':{**s['payload'],'stage291':deepcopy(shadow)}}
            candidate=research_candidate(copied,prior,classes,state=state)
            positions,issue=position_index(s,official,duplicates)
            diag={**ident,'cohort':cohort,'status':detail['recovery_status'],
                  'rating_status':candidate['status'],'rating_reason':candidate.get('reason'),
                  'opposition_evidence_ratio':(candidate.get('coverage') or {}).get('evidence_ratio'),
                  'grade_issue':issue or ''}
            diagnostics.append(diag)
            if positions is None or candidate['status']!='RESEARCH_FULL_FIELD':continue
            rankmaps=ranks_by_model(copied,shadow,candidate)
            winner=next(h for h,pos in positions.items() if pos==1)
            for x in candidate['runners']:
                runner_rows.append({**ident,'cohort':cohort,'horse':x['horse'],'horse_key':x['horse_key'],
                    'challenger_rank':x['challenger_rank'],'v2_rank':x['v2_rank'],
                    'opposition_delta':x['opposition_delta'],'evidence_confidence':x['opposition_evidence_confidence'],
                    'prior_observed_starts':x['prior_observed_starts'],'finish':positions[x['horse_key']]})
            for model,ranks in rankmaps.items():
                if ranks is None:continue
                top=min(ranks,key=ranks.get);finish=positions[top]
                ranked_winner=ranks[winner]
                graderow={**ident,'cohort':cohort,'model':model,'status':'GRADED',
                    'top1_horse':top,'top1_finish':finish,'top1_win':int(finish==1),
                    'top1_top3':int(finish<=3),'winner_in_top3':int(ranked_winner<=3),
                    'winner_rank':ranked_winner,'evidence_ratio':diag['opposition_evidence_ratio']}
                grade_rows.append(graderow)
                quote,qissue=locked_quote(s,top,bookmaker)
                for strategy in STRATEGIES:
                    base={**ident,'cohort':cohort,'model':model,'horse':top,'finish':finish,
                          'strategy':strategy,'bookmaker':bookmaker,'price_used_for_ranking':False}
                    if quote is None:
                        return_rows.append({**base,'status':'NOT_SETTLED','reason':qissue});continue
                    settled,settlement_issue=settle(quote,finish,strategy,assumed_top3)
                    if settled is None:
                        return_rows.append({**base,'status':'NOT_SETTLED','reason':settlement_issue});continue
                    return_rows.append({**base,'status':'SETTLED',**settled,
                        'win_odds':float(quote['win']) if quote['win'] else None,
                        'place_odds':float(quote['place']) if quote['place'] else None,
                        'places_paid':quote['places_paid'],'quote_time':quote['timestamp']})
    model_summary,return_summary=aggregate(grade_rows,return_rows)
    # Fair within-cohort matched model comparisons; Hybrid may be absent on older dates.
    paired=[]
    groups=defaultdict(dict)
    for x in grade_rows:groups[(x['race_date'],norm(x['track']),x['race_number'],x['cohort'])][x['model']]=x
    for (dt,track,n,cohort),m in sorted(groups.items()):
        if not all(k in m for k in ('production','challenger','challenger_v2')):continue
        paired.append({'race_date':dt,'track':track,'race_number':n,'cohort':cohort,
            'all_four': 'hybrid50' in m,
            'challenger_vs_v2_top1_changed':int(m['challenger']['top1_horse']!=m['challenger_v2']['top1_horse']),
            **{key+'_'+metric:m[key][metric] for key in m for metric in ('top1_win','top1_top3','winner_in_top3')}})
    # Paired returns are separately restricted to identical race IDs and the chosen strategy.
    matched_returns=[]
    for strategy in STRATEGIES:
        settled={(r['race_date'],norm(r['track']),r['race_number'],r['cohort'],r['model']):r
            for r in return_rows if r['status']=='SETTLED' and r['strategy']==strategy}
        for cohort in ('ORIGINAL_AT_LOCK','RETROSPECTIVE_ARCHIVED_INPUT'):
            keys={(r['race_date'],norm(r['track']),r['race_number'],cohort)
                 for r in return_rows if r['cohort']==cohort}
            for scope in (('production','challenger','challenger_v2'),MODELS):
                eligible=[k for k in keys if all((*k,m) in settled for m in scope)]
                for model in scope:
                    vals=[settled[(*k,model)] for k in eligible];st=sum(v['stake'] for v in vals);r=sum(v['returned'] for v in vals)
                    matched_returns.append({'cohort':cohort,'model':model,'scope':'+'.join(scope),
                        'strategy':strategy,'races':len(vals),'staked':round(st,2),
                        'returned':round(r,2),'profit':round(r-st,2),
                        'roi_pct':round(100*(r-st)/st,2) if st else None})
    audit={'stage':VERSION,'research_only':True,'supabase_writes':0,'production_modified':False,
        'odds_used_for_ranking':False,'promotion_approved':False,
        'data_provenance':'ARCHIVED_INPUT_RECONSTRUCTION_NOT_PROSPECTIVE_WHEN_NO_FROZEN_SHADOW',
        'bookmaker':bookmaker,'place_settlement':'ASSUMED_TOP3_RESEARCH_NOT_REAL' if assumed_top3 else 'BOOKMAKER_RECORDED_TERMS_ONLY',
        'snapshots':len(snapshots),'original_at_lock_races':sum(x['cohort']=='ORIGINAL_AT_LOCK' and x['model']=='challenger' for x in grade_rows),
        'retrospective_graded_races':sum(x['cohort']=='RETROSPECTIVE_ARCHIVED_INPUT' and x['model']=='challenger' for x in grade_rows),
        'matched_three_races':len(paired),'matched_four_races':sum(x['all_four'] for x in paired),
        'v2_top1_changes':sum(x['challenger_vs_v2_top1_changed'] for x in paired),
        'graded_rows':len(grade_rows),'settled_bet_rows':sum(x['status']=='SETTLED' for x in return_rows),
        'unsettled_reasons':dict(Counter(x.get('reason') for x in return_rows if x['status']!='SETTLED')),
        'date_cutoffs':date_cutoffs,'issues':dict(Counter(x.get('grade_issue') or x.get('status') for x in diagnostics)),
        'limitations':['Historical provider source vintage is not independently certified',
        'Old retrospective Challenger replays are never genuine prospective locks',
        'Short historical warmup; name-based identities may collide',
        'Hypothetical outcomes do not establish expected value: no calibrated win/place probabilities',
        'Win/place odds are evaluated AFTER rankings; no hindsight bet selection',
        'Bookmaker quote prices are snapshots, not proof of executable bets or settled tickets',
        'Only fully matched non-scratched official result fields are graded',
        'No weights fitted and no model promoted']}
    return {'audit':audit,'model_summary':model_summary,'roi_summary':return_summary,
            'matched_roi_summary':matched_returns,'paired_comparison':paired,
            'race_grades':grade_rows,'value_ticket_ledger':return_rows,
            'challenger_v2_rankings':runner_rows,'diagnostics':diagnostics}
