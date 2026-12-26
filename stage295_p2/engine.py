"""Stage 2.9.5 P2: immutable-at-lock opposition evidence audit and gated research features.

No odds, no post-result feature engineering, no mutation or model promotion.
"""
from collections import Counter
from datetime import datetime, timezone
import re

VERSION='stage2.9.5-P2-audit-v1'
HISTORY_FIELDS=('pastPerformances','raceHistory','pastRuns','recentRaces')
OPPONENT_FIELDS=('opponents','field','runners','opponent_ratings','opponentRatings')


def norm(x):
    return re.sub('[^a-z0-9]','',str(x or '').lower())


def parse_dt(value):
    try:
        t=datetime.fromisoformat(str(value).replace('Z','+00:00'))
        return t.astimezone(timezone.utc) if t.tzinfo else None
    except (TypeError,ValueError,OverflowError):
        return None


def src_runners(payload):
    raw=payload.get('form_response_raw') or {}
    for node in (raw,raw.get('data') if isinstance(raw,dict) else None):
        if isinstance(node,dict) and isinstance(node.get('runners'),list):
            return node['runners']
    return []


def _key(row):
    return f"{str(row.get('race_date'))[:10]}|{norm(row.get('track'))}|{row.get('race_number')}"


def extract(snapshots):
    """Inventory prelock evidence only. NOT a calibrated model; no result rows needed."""
    runs=[]; runners=[]; races=[]; problems=[]; ids=set()
    for snap in sorted(snapshots,key=lambda s:_key(s)):
        rid=_key(snap)
        if rid in ids:
            problems.append({'race_id':rid,'reason':'DUPLICATE_SNAPSHOT'})
            continue
        ids.add(rid)
        p=snap.get('payload') or {}
        raw=p.get('form_response_raw') or {}
        source=src_runners(p)
        asof=parse_dt((p.get('source_times') or {}).get('form_response_received_utc'))
        created=parse_dt(snap.get('created_at'))
        scheduled=parse_dt(snap.get('scheduled_start_utc'))
        timing=bool(asof and created and scheduled and asof<scheduled and created<scheduled)
        if not timing: problems.append({'race_id':rid,'reason':'SCHEDULE_TIME_EVIDENCE_INCOMPLETE'})
        seen=set(); field_keys={norm(x.get('horse')) for x in (p.get('rankings') or []) if isinstance(x,dict)}
        for r in source:
            if not isinstance(r,dict):continue
            name=r.get('name') or r.get('runnerName') or r.get('horseName')
            key=norm(name)
            if not key or key in seen:
                problems.append({'race_id':rid,'reason':'EMPTY_OR_DUPLICATE_RUNNER_ID'})
            seen.add(key)
            individual=[]; fields=[]
            for field in HISTORY_FIELDS:
                if isinstance(r.get(field),list):
                    fields.append(field)
                    individual.extend((field,run) for run in r[field] if isinstance(run,dict))
            dated=0; eligible=0; opp_evidence=0; suspicious=0
            for field,run in individual:
                raw_start=run.get('prior_start_utc') or run.get('race_start_utc')
                start=parse_dt(raw_start)
                if not start:
                    suspicious+=1; status='NO_VERIFIED_PRIOR_START'
                elif asof is None or start>=asof:
                    suspicious+=1; status='RUN_NOT_STRICTLY_BEFORE_LOCK_INPUT'
                else:
                    dated+=1
                    status='DATED_BEFORE_SOURCE'
                    if any(isinstance(run.get(k),(list,dict)) and bool(run.get(k)) for k in OPPONENT_FIELDS):
                        opp_evidence+=1
                        status='HAS_OPPONENT_DATA_UNCERTIFIED'
                    # An explicitly dated run is not verified as independently vintaged.
                runs.append({'race_id':rid,'horse':name,'source_field':field,'prior_start_utc':raw_start or '',
                             'evidence_status':status,'opposition_fields_present':'|'.join(k for k in OPPONENT_FIELDS if run.get(k)),
                             'runner_ref_present':bool(r.get('runnerId'))})
            stats=r.get('stats') if isinstance(r.get('stats'),dict) else {}
            overall=stats.get('overall') if isinstance(stats.get('overall'),dict) else {}
            row={'race_id':rid,'date':str(snap.get('race_date'))[:10],'track':snap.get('track'),
                 'race_number':snap.get('race_number'),'horse':name,'runner_ref':str(r.get('runnerId') or ''),
                 'in_production_rankings':key in field_keys,'scratched_at_lock':r.get('scratched') is True,
                 'source_received_before_schedule':timing,'overall_starts':overall.get('starts'),
                 'overall_wins':overall.get('wins'),'overall_places':overall.get('places'),
                 'recent_form_string_present':bool(r.get('form')),'class_profile_present':bool(r.get('classProfile')),
                 'individual_history_fields':'|'.join(fields),'prior_structured_runs':len(individual),
                 'prior_dated_runs':dated,'prior_runs_with_opponents':opp_evidence,
                 'runs_missing_or_future_date':suspicious,
                 'opposition_status': ('NO_STRUCTURED_PRIOR_RUNS' if not individual else
                    'DATED_PRIOR_RUNS_NO_OPPONENTS' if dated and not opp_evidence else
                    'UNCERTIFIED_OPPONENT_FIELDS' if opp_evidence else 'PRIOR_RUN_DATE_UNVERIFIED'),
                 'certified_opponent_strength_available':False,
                 'ranking_candidate_eligible':False}
            runners.append(row)
        races.append({'race_id':rid,'date':str(snap.get('race_date'))[:10],'track':snap.get('track'),
                      'race_number':snap.get('race_number'),'form_runner_count':len(source),
                      'archived_ranking_count':len(p.get('rankings') or []),'timing_schedule_only_pass':timing,
                      'structured_history_runners':sum(x['prior_structured_runs']>0 for x in runners if x['race_id']==rid),
                      'opposition_eligible_runners':0,
                      'opposition_candidate_status':'BLOCK_UNCERTIFIED_OPPONENT_ABILITIES'})
    c=Counter(x['opposition_status'] for x in runners)
    audit={'version':VERSION,'locked_races':len(races),'source_runners':len(runners),
           'structured_history_runners':sum(x['prior_structured_runs']>0 for x in runners),
           'dated_history_runners':sum(x['prior_dated_runs']>0 for x in runners),
           'runners_with_uncertified_opponent_fields':sum(x['prior_runs_with_opponents']>0 for x in runners),
           'certified_opponent_strength_runners':0,
           'status_counts':dict(c),'issues':len(problems),'read_only':True,
           'opposition_model_trained':False,'production_modified':False,'promotion_approved':False,
           'source_vintage_certified':False,'actual_off_certified':False,
           'limitation':'Even dated prior runs in raw form are not verified opponent ratings or independently certified source vintage; retrospective results must never be used to fill historical pre-lock inputs.'}
    return {'race_inventory':races,'runner_evidence':runners,'prior_run_evidence':runs,'issues':problems,'audit':audit}


def controlled_field_strength(target_ability, weaker, stronger, temperature=1.0):
    """Synthetic mathematical CONTROL only; not an empirical predictive horse model."""
    from math import exp
    if not (weaker and stronger and len(weaker)==len(stronger) and temperature>0):
        raise ValueError('Comparable nonempty opponent fields and positive temperature required')
    def prob(field):
        z=[target_ability,*field]
        shift=max(z)
        v=[exp((x-shift)/temperature) for x in z]
        return v[0]/sum(v)
    return {'weak_field_relative_probability':prob(weaker),
            'strong_field_relative_probability':prob(stronger),
            'weak_field_rank':1+sum(x>target_ability for x in weaker),
            'strong_field_rank':1+sum(x>target_ability for x in stronger),
            'synthetic_only':True,'calibrated_win_probability':False,
            'evidence_of_real_world_lift':False}


def gated_opposition_feature(runs, asof):
    """Accept only independently certified *already computed pre-race opponent abilities*.

    No fallback to finishing position, race class, starting price or fictional zeros.
    """
    cutoff=parse_dt(asof)
    if not cutoff: raise ValueError('Valid timezone-aware cutoff required')
    values=[]
    for r in runs:
        started=parse_dt(r.get('prior_start_utc'))
        certified=r.get('opponent_strength_certified') is True
        vintage=parse_dt(r.get('evidence_captured_at_utc'))
        score=r.get('pre_race_opponents_mean_ability')
        if not (started and started<cutoff and vintage and vintage<=cutoff and certified and score is not None):
            raise ValueError('BLOCK_UNCERTIFIED_OR_FORWARD_LOOKING_OPPONENT_EVIDENCE')
        try:
            import math
            strength=float(score)
            if not math.isfinite(strength):raise ValueError()
        except (TypeError,ValueError,OverflowError):
            raise ValueError('BLOCK_INVALID_PRE_RACE_OPPONENT_ABILITY')
        values.append(strength)
    if not values:raise ValueError('BLOCK_NO_CERTIFIED_PRIOR_OPPONENTS')
    return {'descriptive_mean_prior_opponent_ability':sum(values)/len(values),
            'certified_prior_runs':len(values),'research_only':True,'rank_delta':None,
            'prediction_probability':None,'empirical_validated':False}
