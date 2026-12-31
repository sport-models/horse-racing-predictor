"""FormFav Premium recentStarts adapter: measured 200m splits, as-of captured form.

Only archived pre-lock FormFav response is accepted. No post-lock fetching or
historical recomputation of pre-race predictions. Every missing datum abstains.
A runner's finishing time is not a 200m split. raceSectionals is LEADER data,
not that runner's own split. Do not infer otherwise.
"""
from __future__ import annotations
from datetime import date, datetime, timezone
from hashlib import sha256
import json, math, re

VERSION = 'P6.15-historical-sectionals-v1'
FIELD = 'stage295_p615'

def norm(s):
    return re.sub(r'[^a-z0-9]','',str(s or '').casefold())

def iso(value):
    if not isinstance(value,str): raise ValueError('MISSING_AWARE_TIMESTAMP')
    try: t=datetime.fromisoformat(value.replace('Z','+00:00'))
    except ValueError as e: raise ValueError('INVALID_TIMESTAMP') from e
    if t.tzinfo is None or t.utcoffset() is None:raise ValueError('NAIVE_TIMESTAMP')
    return t.astimezone(timezone.utc)

def num(v):
    if not isinstance(v,(float,int)) or isinstance(v,bool) or not math.isfinite(v):return None
    return float(v)

def distance(value):
    if isinstance(value,str):
        m=re.fullmatch(r'\s*(\d{3,4})\s*m\s*',value,re.I)
        return int(m.group(1)) if m else None
    return None

def _source_hash(obj):
    return sha256(json.dumps(obj,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()

def validate_splits(start):
    """Validate ordered FormFav split marks, distances and realistic elapsed times.

    A mark means distance remaining at END of each consecutive segment. The
    first segment may exceed 200m. A split's `time` is interval seconds.
    """
    if not isinstance(start,dict):return None,'NOT_AN_OBJECT'
    d=distance(start.get('distance'))
    if d is None or not 800<=d<=4000:return None,'MISSING_VALID_RACE_DISTANCE'
    rows=start.get('splits')
    if not isinstance(rows,list) or not rows:return None,'NO_INDIVIDUAL_SPLITS'
    if len(rows)>30:return None,'EXCESSIVE_SPLITS'
    result=[];previous=d;elapsed=0
    for i,s in enumerate(rows):
        if not isinstance(s,dict):return None,'INVALID_SPLIT_OBJECT'
        mark=s.get('mark')
        if mark=='finish' and i!=len(rows)-1:return None,'INVALID_SPLIT_MARK_ORDER'
        m=0 if mark=='finish' else distance(mark)
        if m is None or m>=previous or m<0:return None,'INVALID_SPLIT_MARK_ORDER'
        metres=previous-m
        if i>0 and metres!=200:return None,'NON_200M_SPLIT_INTERVAL'
        sec=num(s.get('time'))
        if sec is None or not (0.5*metres/20<=sec<=metres/3):return None,'IMPLAUSIBLE_SPLIT_TIME'
        pos=s.get('position')
        if pos is not None and (type(pos)!=int or pos<=0 or pos>40):return None,'INVALID_RUNNING_POSITION'
        elapsed+=sec
        result.append({'from_remaining_m':previous,'to_remaining_m':m,'segment_m':metres,
                       'time_s':sec,'speed_mps':metres/sec,'position':pos})
        previous=m
    if previous!=0:return None,'SPLITS_DO_NOT_REACH_FINISH'
    rt=num(start.get('runTime'))
    if rt is not None and abs(rt-elapsed)>1.5:return None,'SPLITS_RUN_TIME_MISMATCH'
    # A finite, nonzero total must be supported by each individual segment.
    return {'race_distance_m':d,'segments':result,'elapsed_s':round(elapsed,3),
            'last600_s':round(sum(x['time_s'] for x in result if x['to_remaining_m']<600 and x['from_remaining_m']<=600),3)
                        if sum(x['segment_m'] for x in result if x['to_remaining_m']<600 and x['from_remaining_m']<=600)==600 else None,
            'first_half_pace_mps':round(sum(x['segment_m'] for x in result if x['from_remaining_m']>d/2)/
                           sum(x['time_s'] for x in result if x['from_remaining_m']>d/2),4),
            'source':'FORMFAV_PREMIUM_RECENTSTARTS_SPLITS'},None

def extract(payload):
    """Validate and extract prior-run measured sectionals from frozen at-lock form."""
    if not isinstance(payload,dict) or payload.get('model_version')!='v0.2':raise ValueError('NOT_FROZEN_PRODUCTION')
    form=payload.get('form_response_raw')
    if not isinstance(form,dict) or not isinstance(form.get('runners'),list):raise ValueError('MISSING_FROZEN_FORM')
    cutoff=iso(payload['scheduled_start_utc'])
    received=iso((payload.get('source_times') or {})['form_response_received_utc'])
    ranking=iso((payload.get('source_times') or {})['ranking_generated_utc'])
    if not received<=ranking<cutoff:raise ValueError('FORM_NOT_PROVABLY_PRELOCK')
    race_date=date.fromisoformat(payload['race_date'])
    # Check current runner identities against Production: no ambiguous horse joins.
    production=payload.get('rankings')
    if not isinstance(production,list) or not production:raise ValueError('NO_FROZEN_RANKINGS')
    names={norm(x.get('horse')):x.get('horse') for x in production}
    if '' in names or len(names)!=len(production):raise ValueError('AMBIGUOUS_PRODUCTION_NAMES')
    seen=set();parsed={};diagnostics={};count_recent=0
    for runner in form['runners']:
        if not isinstance(runner,dict) or runner.get('scratched') is True:continue
        k=norm(runner.get('name') or runner.get('horseName') or runner.get('runnerName'))
        if not k or k in seen or k not in names:raise ValueError('AMBIGUOUS_FORM_RUNNER')
        seen.add(k)
        starts=runner.get('recentStarts')
        if starts is None:
            diagnostics[k]='NO_PREMIUM_RECENTSTARTS';parsed[k]=[];continue
        if not isinstance(starts,list):diagnostics[k]='INVALID_RECENTSTARTS';parsed[k]=[];continue
        count_recent+=1
        accepted=[];excluded=[];keys=set()
        for start in starts:
            if not isinstance(start,dict):excluded.append('INVALID_START');continue
            try: rd=date.fromisoformat(start['date'])
            except (KeyError,ValueError,TypeError):excluded.append('NO_HISTORICAL_RACE_DATE');continue
            if rd>=race_date:excluded.append('FUTURE_OR_SAME_DAY_START');continue
            track=norm(start.get('track'));numrace=start.get('raceNumber')
            if not track or type(numrace)!=int or not 1<=numrace<=20:
                excluded.append('INVALID_PREVIOUS_RACE_KEY');continue
            rid=(str(rd),track,numrace)
            if rid in keys:excluded.append('DUPLICATE_PREVIOUS_RACE');continue
            keys.add(rid)
            validated,why=validate_splits(start)
            if why:excluded.append(why);continue
            accepted.append({'race_key':list(rid),'race_date':str(rd),'track':start['track'],
              'race_number':numrace,'race_distance_m':validated['race_distance_m'],
              'class':start.get('raceClass'),'condition':start.get('condition'),
              'finish_position':start.get('position'),'sectionals':validated,
              'raw_split_sha256':_source_hash(start['splits'])})
        parsed[k]=accepted
        diagnostics[k]={'valid_prior_runs':len(accepted),'excluded_reasons':excluded}
    if seen!=set(names):raise ValueError('FORM_PRODUCTION_FIELD_MISMATCH')
    coverage={'runners':len(names),'premium_runner_arrays':count_recent,
              'runners_with_sectionals':sum(bool(x) for x in parsed.values()),
              'prior_runs_with_sectionals':sum(len(x) for x in parsed.values())}
    return {'source_received_utc':received.isoformat(),'race_date':str(race_date),
            'names':names,'runs_by_horse':parsed,'diagnostics':diagnostics,
            'coverage':coverage,'form_sha256':payload.get('form_response_sha256')}

def compare(data, target_distance_m=None):
    """Compare only genuinely shared prior-race splits; no fabricated opponents.

    Different races, courses, distances or timing methods are not treated as
    interchangeable. Distance suitability is an evidence descriptor, not a
    calibrated prediction or guaranteed preference for further distances.
    """
    runs=data['runs_by_horse']; peers={}
    for horse,starts in runs.items():
        for run in starts:peers.setdefault(tuple(run['race_key']),[]).append((horse,run))
    output=[]
    for horse,starts in runs.items():
        samples=[]
        for start in starts:
            s=start['sectionals']; last600=s['last600_s']
            if last600 is None:continue
            opponents=[(k,r['sectionals']['last600_s']) for k,r in peers[tuple(start['race_key'])]
                       if r['sectionals']['last600_s'] is not None]
            other_times=[v for k,v in opponents if k!=horse]
            margin= (sum(other_times)/len(other_times)-last600) if other_times else None
            samples.append({'prior_race':start['race_key'],'last600_s':last600,
              'current_race_distance_m':target_distance_m,
              'prior_race_distance_m':start['race_distance_m'],
              'distance_delta_m':target_distance_m-start['race_distance_m'] if target_distance_m is not None else None,
              'observed_peer_count':len(other_times),
              'last600_advantage_s_vs_observed_peers':round(margin,4) if margin is not None else None,
              'peer_evidence_scope':'ONLY_PRIOR_RUNNERS_ALSO_IN_TODAYS_FIELD' if other_times else 'NO_DIRECT_PAST_RACE_PEERS',
              'distance_extension_is_supported':None})
        output.append({'horse':data['names'][horse],'horse_key':horse,
                       'valid_last600_samples':len(samples),'samples':samples,
                       'status':'DESCRIPTIVE_ONLY' if samples else 'NO_MEASURED_LAST600',
                       'distance_suitability_claim':'NOT_ESTABLISHED'})
    return output

def evaluate(payload, *, clock=None):
    now=clock() if clock else datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:raise ValueError('NAIVE_CLOCK')
    scheduled=iso(payload['scheduled_start_utc'])
    if now>=scheduled:raise ValueError('P615_AFTER_SCHEDULE')
    info=extract(payload)
    target_distance=distance((payload.get('form_response_raw') or {}).get('distance'))
    rows=compare(info,target_distance)
    has_splits=info['coverage']['prior_runs_with_sectionals']>0
    return {'version':VERSION,'status':'MEASURED_SECTIONALS_DESCRIPTIVE' if has_splits else 'ABSTAIN_NO_MEASURED_SECTIONALS',
      'research_only':True,'promotion_eligible':False,'odds_used_for_scoring':False,
      'rankings':[], 'predicted_winner':None,'probabilities_calibrated':False,
      'distance_extension_model_active':False,
      'historical_source':'FROZEN_FORMFAV_PREMIUM_RECENTSTARTS_ONLY',
      'source_received_utc':info['source_received_utc'],
      'generated_at_utc':now.astimezone(timezone.utc).isoformat(),
      'scheduled_start_utc':scheduled.isoformat(),
      'coverage':info['coverage'], 'horses':rows,
      'source_diagnostics':info['diagnostics'],
      'source_form_sha256':info['form_sha256'],
      'limitations':'No independent opponent strength benchmark; no calibrated distance or betting model.'}

def attach_nonblocking(payload, *, clock=None):
    if FIELD in payload:return payload
    out=dict(payload)
    try:out[FIELD]=evaluate(payload,clock=clock)
    except ValueError as exc:
        if str(exc) in ('P615_AFTER_SCHEDULE','NAIVE_CLOCK','MISSING_AWARE_TIMESTAMP','NAIVE_TIMESTAMP','INVALID_TIMESTAMP','FORM_NOT_PROVABLY_PRELOCK'):
            raise
        out[FIELD]={'version':VERSION,'status':'ABSTAIN_INVALID_SOURCE', 'reason':str(exc),
            'rankings':[], 'research_only':True,'promotion_eligible':False,
            'odds_used_for_scoring':False,'distance_extension_model_active':False}
    except Exception as exc:
        out[FIELD]={'version':VERSION,'status':'ABSTAIN_RESEARCH_ERROR', 'reason':type(exc).__name__,
            'rankings':[], 'research_only':True,'promotion_eligible':False,
            'odds_used_for_scoring':False,'distance_extension_model_active':False}
    return out
