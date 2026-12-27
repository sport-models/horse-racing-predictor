"""Attach Challenger V2 to the ORIGINAL immutable, pre-race evidence archive.

Research-only: no wagers/odds/probabilities, no historical mutations. Errors must
never change Production, Challenger 2.9.1, Hybrid50 or the existing lock flow.
The only database operations here are SELECTs against historical runner results.
"""
from __future__ import annotations

from datetime import datetime, timezone, timedelta, date
import os
from stage295_p224.engine import iso, norm, rank_target
from stage295_p256.engine import VERSION as CANDIDATE_VERSION, research_candidate

VERSION = 'stage2.9.5-p2.7-prospective-v1'
FIELD = 'stage295_p27'
RESULT_FIELDS = ('race_date,track,race_number,horse,horse_key,finishing_position,'
                 'scratched,result_status,imported_at,result_updated_at,source')
MAX_RESULTS = 60000
PAGE_SIZE = 1000
LOOKBACK_DAYS = 100  # Explicit, conservative sliding window; not all-time horse skill.


def utc_now():
    return datetime.now(timezone.utc)


def _receipt(status, reason, *, at, payload):
    return {
        'version': VERSION, 'candidate_version': CANDIDATE_VERSION,
        'mode': 'PROSPECTIVE_AT_LOCK_RESEARCH_ONLY', 'status': status,
        'reason': reason, 'captured_at_utc': at.isoformat(),
        'rankings': [], 'top1': None,
        'form_response_sha256': payload.get('form_response_sha256'),
        'production_model_version': payload.get('model_version'),
        'research_only': True, 'promotion_approved': False,
        'odds_used_for_ranking': False, 'calibrated_win_probability': False,
        'source_vintage_independently_certified': False,
        'actual_off_time_certified': False,
        'name_identity_independently_verified': False,
        'database_writes_by_shadow': 0,
    }


def _read_previous_results(db, target_date, lock_time):
    """Read prior results only; engine enforces both dated-import and update cutoffs.

    Fail closed rather than truncating a large history and silently biasing ratings.
    """
    start = (lock_time.date() - timedelta(days=LOOKBACK_DAYS)).isoformat()
    rows, offset = [], 0
    while True:
        q = (db.table('runner_results').select(RESULT_FIELDS)
             .gte('race_date', start).lt('race_date', target_date)
             .order('race_date').range(offset, offset + PAGE_SIZE - 1))
        chunk = q.execute().data or []
        rows.extend(chunk)
        if len(rows) > MAX_RESULTS:
            raise ValueError('RESULT_HISTORY_LIMIT_EXCEEDED')
        if len(chunk) < PAGE_SIZE:
            return rows
        offset += len(chunk)


def attach_challenger_v2_nonblocking(payload, db_client, *, now=None, history_loader=None, clock=utc_now):
    """Make one additive, versioned receipt before the existing archive INSERT.

    Incoming payload must already contain a frozen Stage 2.9.1 challenger shadow.
    No fallback to today's raw/form quotes, no retroactive modification, no
    credential logging. DB read failures are explicit ABSTAIN, never silent.
    """
    if FIELD in payload:
        return payload  # idempotence; never replace an existing recorded receipt
    out = dict(payload)
    now = now or clock()
    if not isinstance(now, datetime) or now.tzinfo is None:
        raise ValueError('An aware current timestamp is required')
    r = _receipt('ABSTAIN', 'NOT_EVALUATED', at=now, payload=payload)
    out[FIELD] = r
    if os.environ.get('STAGE295_P27_ENABLED', '1').strip().lower() in ('0','false','off','no'):
        r['reason'] = 'DISABLED_BY_OPERATOR'
        return out
    start = iso(payload.get('scheduled_start_utc'))
    received = iso((payload.get('source_times') or {}).get('form_response_received_utc'))
    if start is None or received is None or not (received < now < start):
        r['reason'] = 'NOT_PROVABLY_BEFORE_SCHEDULE'
        return out
    shadow = payload.get('stage291') or {}
    if shadow.get('full_field_comparison_available') is not True:
        r['reason'] = 'NO_COMPLETE_FROZEN_CHALLENGER_FIELD'
        return out
    if not payload.get('form_response_sha256') or not isinstance(payload.get('rankings'),list):
        r['reason'] = 'MISSING_ORIGINAL_FORM_EVIDENCE'
        return out
    target_date = str(payload.get('race_date') or '')[:10]
    if not target_date or abs((date.fromisoformat(target_date) - now.date()).days) > 1:
        # Australian local race day may differ from UTC; reject distant dates.
        r['reason'] = 'INCONSISTENT_TARGET_DATE'
        return out
    try:
        history = (history_loader(db_client, target_date, now)
                   if history_loader is not None else _read_previous_results(db_client, target_date, now))
        if not isinstance(history,list):
            raise ValueError('INVALID_HISTORICAL_RESULT_PAYLOAD')
        snap = {'race_date':target_date, 'track':payload.get('track'),
                'race_number':payload.get('race_number'),
                'created_at':now.isoformat(),
                'scheduled_start_utc':payload.get('scheduled_start_utc'),
                'payload':payload}
        target={'race_date':target_date,'created_at':now.isoformat()}
        # Freeze historical results BEFORE the current race date and timestamp.
        state=rank_target(target, history, [])
        candidate=research_candidate(snap, history, [], state=state)
        r['history_rows_fetched'] = len(history)
        r['eligible_previous_rows'] = state['eligible_previous_rows']
        r['eligible_previous_races'] = state['eligible_previous_races']
        r['lookback_days'] = LOOKBACK_DAYS
        r['research_context_class_calibration_applied'] = False
        if candidate.get('status') != 'RESEARCH_FULL_FIELD':
            r['reason'] = 'CANDIDATE_' + str(candidate.get('reason') or candidate.get('status'))[:90]
            return out
        field = candidate['runners']
        original_keys = [norm(x.get('horse')) for x in payload['rankings']]
        if (not field or len(field)!=len(original_keys) or
            {x['horse_key'] for x in field} != set(original_keys) or
            len(set(original_keys)) != len(original_keys) or
            sorted(x['v2_rank'] for x in field) != list(range(1,len(field)+1))):
            r['reason'] = 'INCOMPLETE_OR_AMBIGUOUS_FIELD'
            return out
        r.update({
            'status':'FULL_FIELD','reason':None,'top1':field[0]['horse'],
            'field_size':len(field),
            'top1_differs_from_challenger':norm(field[0]['horse']) != norm(shadow.get('challenger_top1')),
            'coverage':candidate['coverage'],
            'rankings':[{
                'horse':x['horse'],'horse_key':x['horse_key'],
                'v2_rank':x['v2_rank'],'v2_score':x['v2_score'],
                'original_challenger_rank':x['challenger_rank'],
                'production_rank':x['production_rank'],
                'rating_index':x['rating_index'],
                'rating_gap_vs_field':x['rating_gap_vs_field'],
                'prior_observed_starts':x['prior_observed_starts'],
                'opponent_evidence_coverage':x['opponent_evidence_coverage'],
                'opposition_evidence_confidence':x['opposition_evidence_confidence'],
                'opposition_delta':x['opposition_delta'],
            } for x in field],
        })
        # If expensive historical lookup ran past schedule, fail closed: NEVER
        # record that as a pre-race V2 selection.
        finish = clock()
        if finish >= start:
            r['status']='ABSTAIN';r['reason']='RATING_COMPLETED_AT_OR_AFTER_SCHEDULE'
            r['rankings']=[];r['top1']=None
    except Exception as exc:
        r['status']='ERROR'
        r['reason']='RATING_CAPTURE_FAILED_'+type(exc).__name__
        r['rankings']=[];r['top1']=None
    return out
