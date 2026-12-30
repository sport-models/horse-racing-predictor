"""Prospective, SAME-INSERT, research-only P6 shadow, no network, DB or odds reads.

Attached inside v061_prospective.archive_locked_batch *after* both P2.7 and
P3.7 have finished and *before* the immutable snapshot hash and insert.
Never recompute an old prediction or change an existing engine ranking.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math

FIELD = 'stage295_p611'
VERSION = 'P6.11-prospective-shadow-v1'
CANDIDATE = 'C4_OPPOSITION_SUITABILITY'
BASELINE = 'C0_CHALLENGER'


def _now():
    return datetime.now(timezone.utc)


def _utc(value):
    if not isinstance(value, str):
        raise ValueError('MISSING_TIME')
    t = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if t.tzinfo is None or t.utcoffset() is None:
        raise ValueError('NAIVE_TIME')
    return t.astimezone(timezone.utc)


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                      ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def _empty(status, reason, timestamp, schedule, baseline=''):
    return {'version': VERSION, 'status': status, 'reason': reason,
            'generated_at_utc': timestamp.isoformat(),
            'scheduled_start_utc': schedule.isoformat() if schedule else None,
            'research_only': True, 'promotion_eligible': False,
            'odds_used_in_ranking': False, 'probabilities_calibrated': False,
            'win_place_roi': None, 'candidate_configuration': CANDIDATE,
            'baseline_configuration': BASELINE, 'selected_configuration': None,
            'baseline_top1': baseline, 'candidate_top1': None,
            'full_field_rankings': [], 'alternatives': {}, 'component_coverage': [],
            'component_missing': {}, 'config_missing': {}, 'evidence_hash_sha256': None}


def calculate(payload, *, clock=_now):
    """Generate independent candidate ranking based on only prelock frozen inputs.

    C4 is a preregistered RESEARCH HYPOTHESIS, not a trained or promoted model.
    No C4 score is manufactured if a required component is unavailable.
    """
    if not isinstance(payload, dict):
        raise ValueError('INVALID_PAYLOAD')
    if FIELD in payload:
        raise ValueError('SHADOW_ALREADY_EXISTS')
    now = clock()
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError('NAIVE_CLOCK')
    now = now.astimezone(timezone.utc)
    schedule = _utc(payload.get('scheduled_start_utc'))
    if now >= schedule:
        # This is an absolute lock guard; caller also guards before DB insert.
        raise ValueError('P6_SHADOW_AFTER_SCHEDULE')
    source_times = payload.get('source_times') or {}
    generated = _utc(source_times.get('ranking_generated_utc'))
    if generated > now or generated >= schedule:
        raise ValueError('SOURCE_TIMESTAMP_INVALID')
    if payload.get('model_version') != 'v0.2':
        raise ValueError('PRODUCTION_VERSION_MISMATCH')
    if not payload.get('original_prediction_batch_id'):
        # The legacy batch ID is attached *after* these research shadows;
        # no reliance on it at the shadow calculation stage.
        pass
    from stage295_p6.engine import predict, WEIGHTS, InvalidEvidence
    from stage295_p6.engine import key
    frozen = {'payload': payload}
    try:
        result = predict(frozen)
    except InvalidEvidence as exc:
        return _empty('ABSTAIN_NO_FULL_FIELD_BASELINE',str(exc), now, schedule)
    except (ValueError, TypeError, KeyError, ZeroDivisionError) as exc:
        return _empty('ABSTAIN_INVALID_EVIDENCE',type(exc).__name__, now, schedule)
    baseline = result['predictions'].get(BASELINE)
    if baseline is None:
        return _empty('ABSTAIN_NO_BASELINE','P6_BASELINE_MISSING', now, schedule)
    field = result['field']
    candidates = result['predictions']
    output = _empty('RESEARCH_SHADOW_READY', None, now, schedule, baseline['top1'])
    output['component_coverage'] = result['component_coverage']
    output['component_missing'] = result['component_missing']
    output['config_missing'] = result['missing_by_config']
    output['field_size'] = len(field)
    output['baseline_rankings'] = list(baseline['ranking'])
    output['alternatives'] = {
        name: {'top1': prediction['top1'], 'top3': list(prediction['top3']),
               'ranking': list(prediction['ranking'])}
        for name, prediction in candidates.items()
    }
    c4 = candidates.get(CANDIDATE)
    if c4 is None:
        output['status'] = 'ABSTAIN_C4_COMPONENT_MISSING'
        output['reason'] = ','.join(result['missing_by_config'].get(CANDIDATE, [])) or 'NO_C4_EVIDENCE'
        output['selected_configuration'] = None
    else:
        # C4 always remains an experimental candidate; not a production upgrade.
        output['selected_configuration'] = CANDIDATE
        output['candidate_top1'] = c4['top1']
        output['candidate_top3'] = list(c4['top3'])
        output['full_field_rankings'] = [
            {'horse_key': k, 'rank': i+1, 'research_score': float(c4['scores'][k])}
            for i,k in enumerate(c4['ranking'])
        ]
        if len(output['full_field_rankings']) != len(field):
            raise ValueError('P6_FIELD_LENGTH_MISMATCH')
        if any(not math.isfinite(r['research_score']) for r in output['full_field_rankings']):
            raise ValueError('P6_NONFINITE_SCORE')
    # Hash the selected input fields, allowing a later audit without mutating it.
    output['evidence_hash_sha256'] = _digest({
        'production_rankings': payload.get('rankings'),
        'challenger': payload.get('stage291'),
        'opposition': payload.get('stage295_p27'),
        'suitability': payload.get('stage295_p37'),
        'config': WEIGHTS,
    })
    # Code/coefficients are inherited from frozen stage295_p6.engine; P6 doesn't
    # use bookmaker odds, post-race results, independent speed-map or trainer overlays.
    if clock().astimezone(timezone.utc) >= schedule:
        raise ValueError('P6_SHADOW_FINISHED_AFTER_SCHEDULE')
    return output


def attach_nonblocking(payload, *, clock=_now):
    """Return a new dict with P6 receipt; don't disrupt other engine outputs.

    Late-race/invalid scheduled time errors are NOT swallowed: these must fail
    the entire existing lock rather than falsely archive a pre-race receipt.
    Other research evidence failures abstain without affecting Production.
    """
    if FIELD in payload:
        raise ValueError('SHADOW_ALREADY_EXISTS')
    copy = dict(payload)
    try:
        copy[FIELD] = calculate(copy, clock=clock)
    except ValueError as exc:
        if str(exc) in {'P6_SHADOW_AFTER_SCHEDULE', 'P6_SHADOW_FINISHED_AFTER_SCHEDULE',
                        'NAIVE_TIME', 'MISSING_TIME', 'SOURCE_TIMESTAMP_INVALID'}:
            raise
        now=clock().astimezone(timezone.utc)
        schedule=_utc(copy.get('scheduled_start_utc'))
        if now >= schedule:
            raise ValueError('P6_SHADOW_AFTER_SCHEDULE') from exc
        copy[FIELD]=_empty('ABSTAIN_RESEARCH_EXCEPTION', type(exc).__name__,now,schedule)
    except Exception as exc:
        now=clock().astimezone(timezone.utc)
        schedule=_utc(copy.get('scheduled_start_utc'))
        if now >= schedule:
            raise ValueError('P6_SHADOW_AFTER_SCHEDULE') from exc
        copy[FIELD]=_empty('ABSTAIN_RESEARCH_EXCEPTION', type(exc).__name__,now,schedule)
    return copy
