"""P6.14 additive nonblocking at-lock research receipt. NO DB / HTTP calls.

Never edits Production, Challenger, P6.11/12/12B or historical locks.
"""
from __future__ import annotations
from datetime import datetime,timezone
import hashlib,json,re
from . import pace,sectionals

FIELD='stage295_p614'
VERSION='P6.14-sectional-speedmap-distance-research-v1'

def utc(v):return sectionals._time(v) if isinstance(v,str) else v.astimezone(timezone.utc)

def _sha(obj):return hashlib.sha256(json.dumps(obj,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()).hexdigest()

def calculate(payload, *, clock=None):
    if not isinstance(payload,dict) or payload.get('model_version')!='v0.2':raise ValueError('INVALID_P614_PAYLOAD')
    if FIELD in payload:raise ValueError('DUPLICATE_P614_RECEIPT')
    now=(clock or (lambda:datetime.now(timezone.utc)))()
    if now.tzinfo is None:raise ValueError('NAIVE_CLOCK')
    now=now.astimezone(timezone.utc)
    schedule=utc(payload['scheduled_start_utc'])
    form_received=utc((payload.get('source_times') or {})['form_response_received_utc'])
    ranked=utc((payload.get('source_times') or {})['ranking_generated_utc'])
    if not form_received<=ranked<=now<schedule:raise ValueError('P614_INVALID_PRELOCK_ORDER')
    form=payload.get('form_response_raw') or {}
    entries=(payload.get('stage291') or {}).get('ranking_entries') or []
    frozen=pace.parse(form,payload['rankings'])
    ch={}
    for row in entries:
        k=pace.key(row.get('horse_key') or row.get('horse'))
        if not k or k in ch:raise ValueError('INVALID_CHALLENGER_IDENTITIES')
        if type(row.get('challenger_rank')) is int:ch[k]=row['challenger_rank']
    if set(pace.key(r.get('horse_key') or r.get('horse')) for r in entries)!=set(frozen):
        raise ValueError('CHALLENGER_FIELD_MISMATCH')
    shape=pace.race_shape(frozen)
    scored=pace.speedmap_candidate(frozen,ch)
    # Only accept explicitly embedded, non-backfilled, timestamped independent
    # measured split feed. FormFav speedMap can never satisfy this contract.
    candidate_sectionals=payload.get('p614_sectional_history') or []
    validated=sectionals.validate(candidate_sectionals,cutoff_utc=form_received.isoformat(),
                                    runner_keys=set(frozen))
    comparable=sectionals.opponent_relative(validated['accepted'])
    distance_text=str(form.get('distance') or (payload.get('scheduled_race_raw') or {}).get('distance') or '')
    match=re.search(r'(\d+(?:\.\d+)?)\s*m\b',distance_text.lower())
    target=float(match.group(1)) if match else None
    if target is not None and not 400<=target<=5000:target=None
    distance=sectionals.distance_hypothesis(comparable['relative_runs'],target)
    # Diagnostic only: no extrapolated distance score, probability or opposition
    # rating fabricated from earlySpeedIndex or finishes.
    return {'version':VERSION,'status':'RESEARCH_SPEEDMAP_READY' if scored['rankings'] else 'ABSTAIN_INSUFFICIENT_SPEEDMAP',
      'reason':scored.get('reason'),'research_only':True,'production_modified':False,
      'existing_engines_modified':False,'odds_used_in_ranking':False,
      'promotion_eligible':False,'eligible_for_roi':False,'probabilities_calibrated':False,
      'generated_at_utc':now.isoformat(),'scheduled_start_utc':schedule.isoformat(),
      'form_response_sha256':payload.get('form_response_sha256'),
      'full_field_size':len(frozen),'speedmap_runner_count':sum(x['speedmap_available'] for x in frozen.values()),
      'scored_challenger_runners':len(ch),'race_shape':shape,
      'rankings':scored.get('rankings') or [],'ranking_status':scored['status'],
      'unranked_horses':scored.get('unranked_horses',[]),
      'sectional_status':'MEASURED_OPPONENT_RELATIVE' if comparable['relative_runs'] else 'NO_VALIDATED_COMPARABLE_SECTIONALS',
      'sectional_records_accepted':validated['accepted_count'],
      'sectional_records_rejected':validated['rejected_count'],
      'sectional_rejection_reasons':[x['reason'] for x in validated['rejected']],
      'sectional_comparable_runs':len(comparable['relative_runs']),
      'sectional_unmatched_runs':len(comparable['unmatched']),
      'sectional_measured_speed_derived_from_speedmap':False,
      'distance_extension_status':'UNVALIDATED_DIAGNOSTIC_ONLY',
      'distance_extension_ratings_generated':0,
      'distance_hypotheses':distance,
      'target_distance_m':target,
      'evidence_digest':_sha({'form':payload.get('form_response_sha256'),
                'challenger':payload.get('stage291'),'sectionals':candidate_sectionals}),
      'limitations':'Provider projected speed maps only; zero measured splits in archived FormFav; no calibrated prediction or validated extension inference.'}

def attach_nonblocking(payload, *, clock=None):
    if FIELD in payload:return payload
    out=dict(payload)
    try:out[FIELD]=calculate(out,clock=clock)
    except Exception as exc:
        now=(clock or (lambda:datetime.now(timezone.utc)))()
        if now.tzinfo is None:raise ValueError('NAIVE_CLOCK') from exc
        schedule=utc(payload['scheduled_start_utc'])
        if now.astimezone(timezone.utc)>=schedule:raise ValueError('P614_AFTER_SCHEDULE') from exc
        if str(exc) in ('P614_INVALID_PRELOCK_ORDER','NAIVE_CLOCK'):
            raise
        out[FIELD]={'version':VERSION,'status':'ABSTAIN_RESEARCH_ERROR',
          'reason':type(exc).__name__,'research_only':True,'promotion_eligible':False,
          'generated_at_utc':now.astimezone(timezone.utc).isoformat(),'rankings':[],
          'odds_used_in_ranking':False,'existing_engines_modified':False}
    return out
