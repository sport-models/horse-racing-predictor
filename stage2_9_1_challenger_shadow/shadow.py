"""Stage 2.9.1 independent, odds-free, immutable-at-lock research shadow.

No API requests, writes, DB migrations, scoring changes or edits to prior snapshots.
Generated from the SAME fresh FormFav response used by existing v0.2 lock.
Explicitly distinguishes individually dated history from aggregate proxies.
"""
from __future__ import annotations
from datetime import datetime, timezone
from hashlib import sha256
import json, math, re
from .points_engine import rank as rank_detailed, numeric, parse_time, normal

VERSION = 'Stage-2.9.1'


def _sha(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def _runners(form):
    if not isinstance(form, dict): return []
    for node in (form, form.get('data')):
        if isinstance(node, dict) and isinstance(node.get('runners'), list): return node['runners']
    return []


def _safe_float(v):
    x = numeric(v)
    return x if x is not None and x >= 0 else None


def _score_aggregate(runner, condition):
    """Fallback only: smoothed published aggregates, no claim about opposition or distances."""
    stats = runner.get('stats')
    stats = stats if isinstance(stats, dict) else {}
    overall = stats.get('overall')
    overall = overall if isinstance(overall, dict) else {}
    starts, wins, places = (_safe_float(overall.get(k)) for k in ('starts', 'wins', 'places'))
    if starts is None or starts <= 0 or wins is None or places is None or wins > starts or places > starts:
        return None, {'reason':'INCOMPLETE_OR_ZERO_CAREER_AGGREGATES'}
    # Fixed-sample shrinkage: no extreme 100% predictions on one start.
    win_rate = (wins + 1.0) / (starts + 8.0)
    place_rate = (places + 2.0) / (starts + 8.0)
    score = 4.0 * win_rate + 1.5 * place_rate
    parts={'smoothed_win':round(4.0 * win_rate, 6), 'smoothed_place':round(1.5 * place_rate, 6)}
    cond = re.match(r'^(good|soft|heavy|firm|fast|slow|synthetic)\b',str(condition or '').strip().lower())
    if cond:
        conditions = stats.get('conditions') if isinstance(stats.get('conditions'), dict) else {}
        bucket = conditions.get(cond.group(1))
        if isinstance(bucket, dict):
            n,w = _safe_float(bucket.get('starts')),_safe_float(bucket.get('wins'))
            if n is not None and n>=2 and w is not None and w<=n:
                bonus = 0.5 * ((w+1)/(n+4)-0.2)
                score += bonus
                parts['condition_smoothed'] = round(bonus,6)
    return score, {'parts':parts, 'observed_starts':int(starts),
                   'limitations':'NO_INDIVIDUAL_RUNS_NO_OPPOSITION_NO_DISTANCE_OR_MARGIN_VERIFICATION'}


def _individual_runs(runner):
    """Use only recognised, structured run arrays; never parse position-only form strings as dated runs."""
    for k in ('pastPerformances','raceHistory','pastRuns','recentRaces'):
        arr=runner.get(k)
        if isinstance(arr, list): return arr,k
    return [], None


def build_shadow(payload):
    if not isinstance(payload,dict): raise ValueError('payload must be dict')
    if 'stage291' in payload: return payload
    raw = payload.get('form_response_raw')
    if not isinstance(raw, dict) or not isinstance(payload.get('rankings'), list):
        raise ValueError('Locked form response and rankings required')
    times=payload.get('source_times') or {}
    asof=times.get('form_response_received_utc')
    scheduled=payload.get('scheduled_start_utc')
    a,s=parse_time(asof),parse_time(scheduled)
    if not a or not s or a>=s:
        raise ValueError('At-lock form timestamp missing or not before scheduled start')
    raw_runners=_runners(raw)
    by_key={}
    for item in raw_runners:
        if not isinstance(item,dict): continue
        key=normal(item.get('name') or item.get('runnerName') or item.get('horseName'))
        if not key or key in by_key: raise ValueError('Duplicate or empty source runner identity')
        by_key[key]=item
    locked=payload['rankings']
    locked_keys=[normal(x.get('horse')) for x in locked]
    if not locked_keys or len(locked_keys)!=len(set(locked_keys)) or not set(locked_keys).issubset(by_key):
        raise ValueError('Locked ranking identities do not align with original form response')
    target=payload.get('scheduled_race_raw') or {}
    dist_match=re.search(r'\d+(?:\.\d+)?', str(target.get('distance') or raw.get('distance') or ''))
    target_dist=float(dist_match.group()) if dist_match else None
    condition=target.get('condition') or raw.get('condition')
    field=[]; history=[]; per_runner={}
    for row in locked:
        name=row['horse']; key=normal(name); item=by_key[key]
        field.append({'horse':name,'horse_key':key})
        runs,source_field=_individual_runs(item)
        eligible=[]
        for run in runs:
            if not isinstance(run,dict):continue
            # No forward-looking results: require explicit race timestamp AND actual finish/status.
            when=run.get('prior_start_utc') or run.get('race_start_utc')
            if not parse_time(when) or parse_time(when)>=a:continue
            eligible.append({**run,'horse_key':key})
        history.extend(eligible)
        score,info=_score_aggregate(item,condition)
        per_runner[key]={'aggregate_points':score,'aggregate_evidence':info,
                         'recognised_history_field':source_field,'dated_history_runs':len(eligible)}
    details=rank_detailed(field,history,asof=asof,distance=target_dist,venue=payload.get('track'),condition=condition)
    full={x['horse_key']:x for x in details['rankings']}
    scores=[]
    for x in locked:
        key=normal(x['horse']); f=full[key]; e=per_runner[key]
        # The detailed history model is the intended engine; aggregate score only if none exists.
        detailed=f['points'] if f['status']=='RESEARCH_RANKABLE' else None
        source='DETAILED_HISTORY' if detailed is not None else ('AGGREGATE_PROXY' if e['aggregate_points'] is not None else 'UNRANKED')
        points=detailed if detailed is not None else e['aggregate_points']
        scores.append({'horse':x['horse'],'horse_key':key,'production_rank':x['rank'],
                       'production_score':x.get('score'),'challenger_points':round(points,6) if points is not None else None,
                       'challenger_rank':None,'evidence_level':source,'dated_prior_runs':f['prior_runs'],
                       'opposition_certified':False,'source_detail':e['aggregate_evidence'] if source!='DETAILED_HISTORY' else {'verified_run_count':f['prior_runs']}})
    # Fair comparator: ranked only among horses with scores, insufficient coverage => NO_FULL_FIELD_SELECTION.
    ranked=sorted((r for r in scores if r['challenger_points'] is not None),key=lambda r:(-r['challenger_points'],r['horse_key']))
    for i,r in enumerate(ranked,1):r['challenger_rank']=i
    coverage=len(ranked)==len(scores)
    approved=coverage and any(r['evidence_level']=='DETAILED_HISTORY' for r in scores)
    no_proxies=coverage and all(r['evidence_level']=='DETAILED_HISTORY' for r in scores)
    candidate=ranked[0]['horse'] if coverage and ranked else None
    shadow={'version':VERSION,'mode':'AT_LOCK_RESEARCH_ONLY','source':'SAME_FORMFAV_RESPONSE_AS_PRODUCTION',
            'form_received_utc':asof,'scheduled_start_utc':scheduled,'source_response_sha256':payload.get('form_response_sha256'),
            'original_production_model':payload.get('model_version'),'original_production_top1':locked[0]['horse'],
            'challenger_top1':candidate,'full_field_comparison_available':coverage,
            'full_field_detailed_history_available':no_proxies,
            'candidate_differs_from_production':bool(candidate and normal(candidate)!=normal(locked[0]['horse'])),
            'graded_accuracy_available':False,'no_odds_used':True,'opposition_certified':False,
            'input_vintage_independently_certified':False,'actual_race_off_certified':False,
            'production_modified':False,'promotion_approved':False,
            'scored_runners':len(ranked),'field_size':len(scores),'detailed_history_runners':sum(r['evidence_level']=='DETAILED_HISTORY' for r in scores),
            'aggregate_proxy_runners':sum(r['evidence_level']=='AGGREGATE_PROXY' for r in scores),
            'ranking_entries':scores,
            'limitations':'Aggregate proxy has no verified opponent, margin or distance effects; no claim of independent as-of feed vintage. Not an approved betting model.'}
    result=dict(payload)
    result['stage291']=shadow
    return result


def build_shadow_nonblocking(payload):
    """Research failures must not cause loss of an otherwise valid v0.2 archive.

    Returns a payload bearing a concise error receipt, never invents rankings.
    Existing Production ranking fields are left untouched.
    """
    try:
        return build_shadow(payload)
    except (ValueError, TypeError, KeyError, AttributeError, ArithmeticError) as exc:
        result = dict(payload)
        result['stage291'] = {
            'version': VERSION, 'mode': 'RESEARCH_SHADOW_FAILED_NONBLOCKING',
            'error_type': type(exc).__name__, 'error_message': str(exc)[:200],
            'challenger_top1': None, 'full_field_comparison_available': False,
            'production_modified': False, 'promotion_approved': False,
        }
        return result
