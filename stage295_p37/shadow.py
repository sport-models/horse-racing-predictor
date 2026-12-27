"""P3.7 suitability research receipt for an original prospective locked archive.

Additive and nonblocking: NO external calls, odds, outcome data, credentials, DB
writes, or alteration to existing model outputs. Operates on the already frozen
FormFav, Stage 2.9.1 and (where complete) Stage P2.7 payload evidence.
"""
from __future__ import annotations
from datetime import datetime, timezone
import os
from stage295_p224.engine import iso, norm
from stage295_p3.engine import VERSION as SUITABILITY_VERSION, candidate, features, COMPONENT_WEIGHTS, MAX_ADJUSTMENT

VERSION='stage2.9.5-p3.7-prospective-v1'
FIELD='stage295_p37'


def utc_now():
    return datetime.now(timezone.utc)


def _receipt(payload, now, reason):
    return {
        'version':VERSION, 'suitability_model_version':SUITABILITY_VERSION,
        'mode':'PROSPECTIVE_AT_LOCK_RESEARCH_ONLY',
        'captured_at_utc':now.isoformat(), 'status':'ABSTAIN', 'reason':reason,
        'top1':None, 'rankings':[], 'field_size':0,
        'baseline_cohort':None, 'baseline_top1':None, 'top1_changed':False,
        'form_response_sha256':payload.get('form_response_sha256'),
        'production_model_version':payload.get('model_version'),
        'no_bookmaker_odds_in_ranking':True, 'additional_api_calls':0,
        'database_reads':0, 'database_writes':0,
        'research_only':True,'promotion_approved':False,
        'win_place_probabilities_calibrated':False,
        'input_source_vintage_independently_certified':False,
        'actual_off_time_certified':False,
        'component_weights':dict(COMPONENT_WEIGHTS),
        'fixed_overlay_max_adjustment':MAX_ADJUSTMENT,
    }


def attach_suitability_nonblocking(payload, *, now=None, clock=utc_now):
    """Attach P3.7 to same immutable archive row, or record explicit failure.

    Never updates an existing receipt and never changes any prior payload key.
    Failures are visible, but must not prevent Production locking. A caller's
    original schedule enforcement remains authoritative for the whole archive.
    """
    if FIELD in payload:
        return payload
    out=dict(payload)
    now=now or clock()
    if not isinstance(now,datetime) or now.tzinfo is None:
        # A deterministic abstention, not a new model failure blocking lock.
        now=clock()
    r=_receipt(payload,now,'NOT_EVALUATED')
    out[FIELD]=r
    if os.getenv('STAGE295_P37_ENABLED','1').strip().lower() in ('0','false','off','no'):
        r['reason']='DISABLED_BY_OPERATOR'
        return out
    schedule=iso(payload.get('scheduled_start_utc'))
    form_received=iso((payload.get('source_times') or {}).get('form_response_received_utc'))
    if schedule is None or form_received is None or not form_received < now < schedule:
        r['reason']='NOT_PROVABLY_BEFORE_SCHEDULE'
        return out
    if not isinstance(payload.get('rankings'),list) or not payload.get('form_response_sha256'):
        r['reason']='MISSING_FROZEN_FORM_EVIDENCE'
        return out
    try:
        source_v2=payload.get('stage295_p27') or {}
        if source_v2.get('status')=='FULL_FIELD' and isinstance(source_v2.get('rankings'),list):
            baseline=source_v2['rankings']
            r['v2_receipt_status']='FULL_FIELD'
        else:
            baseline=None
            r['v2_receipt_status']=source_v2.get('status') or 'MISSING'
        snap={'race_date':payload.get('race_date'),'track':payload.get('track'),
              'race_number':payload.get('race_number'), 'payload':payload}
        result=candidate(snap,baseline=baseline,
                         baseline_origin='FROZEN_V2' if baseline else 'FROZEN_CHALLENGER_ONLY')
        if result.get('status')!='RESEARCH_FULL_FIELD':
            r['reason']='CANDIDATE_'+str(result.get('reason') or result.get('status'))[:90]
            return out
        rows=result['runners']
        originals=[norm(x.get('horse')) for x in payload['rankings']]
        keys=[x.get('horse_key') for x in rows]
        n=len(originals)
        if (not n or len(rows)!=n or len(set(originals))!=n or not all(originals)
                or set(keys)!=set(originals) or len(set(keys))!=n
                or sorted(x['p3_rank'] for x in rows)!=list(range(1,n+1))):
            r['reason']='INCOMPLETE_OR_AMBIGUOUS_FIELD'
            return out
        finished=clock()
        if finished>=schedule:
            r['reason']='SUITABILITY_COMPLETED_AT_OR_AFTER_SCHEDULE'
            return out
        r.update({
            'status':'FULL_FIELD','reason':None,
            'field_size':n,'top1':rows[0]['horse'],
            'baseline_cohort':result['cohort'],
            'baseline_top1':result['baseline_top1'],
            'top1_changed':bool(result['changed_top1']),
            'target_distance_m':result.get('target_distance_m'),
            'target_condition':result.get('target_condition'),
            'estimated_leaders':result.get('estimated_leaders'),
            'rankings':[{k:x.get(k) for k in (
                'horse','horse_key','production_rank','challenger_rank',
                'base_rank','base_score','p3_rank','p3_score',
                'suitability_signal','suitability_evidence','parts',
                'evidence','samples','running_style','early_speed_index',
                'weight','barrier')} for x in rows],
            'finished_at_utc':finished.isoformat(),
            'captured_before_scheduled_start':True,
        })
    except Exception as exc:
        r['status']='ERROR'
        r['reason']='SUITABILITY_CAPTURE_FAILED_'+type(exc).__name__
        r['rankings']=[]
        r['top1']=None
    return out
