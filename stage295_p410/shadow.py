"""P4.10 prospective, odds-independent trainer/jockey research-only receipt.

No writes; no modification of existing snapshots or any official/research rankings.
Explicit failures ABSTAIN/ERROR without preventing the original lock. Historical
positions use the conservative pre-lock imported_at AND result_updated_at rule:
a later margin-only edit is *not* reconstructed here until P2.8 provenance
is independently validated. The initial release makes no P2.8 claim.
"""
from __future__ import annotations
from datetime import datetime, timezone, timedelta, date
import os
from stage295_p410.engine import evaluate, norm, stamp, VERSION as ENGINE_VERSION

VERSION = 'stage2.9.5-p4.10-prospective-v1'
FIELD = 'stage295_p410'
RESULT_FIELDS = ('race_date,track,race_number,horse,finishing_position,'
                 'scratched,result_status,imported_at,result_updated_at,jockey,trainer')
PAGE_SIZE = 1000
MAX_HISTORY = 60000
LOOKBACK_DAYS = 100


def utc_now():
    return datetime.now(timezone.utc)


def _base(payload, now, reason):
    return {
        'version': VERSION, 'engine_version': ENGINE_VERSION,
        'mode': 'PROSPECTIVE_AT_LOCK_RESEARCH_ONLY',
        'status': 'ABSTAIN', 'reason': reason, 'captured_at_utc': now.isoformat(),
        'research_only': True, 'promotion_approved': False,
        'odds_used_for_ranking': False, 'calibrated_probabilities': False,
        'official_model_unchanged': True, 'database_writes': 0,
        'results_timestamp_policy': 'STRICT_IMPORT_AND_LAST_UPDATE_BEFORE_LOCK',
        'p28_vintage_audit_applied': False,
        'ranking_changes_authoritative': False,
        'source_vintage_independently_certified': False,
        'actual_off_time_certified': False,
        'form_response_sha256': payload.get('form_response_sha256'),
        'production_model_version': payload.get('model_version'),
        'rankings': [], 'top1': None, 'exploratory_top1': None,
        'exploratory_top1_changed': False,
    }


def read_history(db, date_string, lock):
    """Read completed earlier race days only. Fail closed on a truncated data set."""
    start = (lock.date() - timedelta(days=LOOKBACK_DAYS)).isoformat()
    rows, offset = [], 0
    while True:
        chunk = (db.table('runner_results').select(RESULT_FIELDS)
                 .gte('race_date', start).lt('race_date', date_string)
                 .order('race_date').range(offset, offset + PAGE_SIZE - 1)
                 .execute().data or [])
        if not isinstance(chunk, list):
            raise ValueError('INVALID_RESULT_PAGE')
        rows.extend(chunk)
        if len(rows) > MAX_HISTORY:
            raise ValueError('RESULT_HISTORY_LIMIT_EXCEEDED')
        if len(chunk) < PAGE_SIZE:
            return rows
        offset += len(chunk)


def attach_trainer_jockey_nonblocking(payload, db_client, *, now=None,
                                      history_loader=None, clock=utc_now):
    """Add a receipt to the pre-race payload without changing any other field."""
    if FIELD in payload:
        return payload
    out = dict(payload)
    now = now if now is not None else clock()
    if not isinstance(now, datetime) or now.tzinfo is None:
        raise ValueError('An aware current timestamp is required')
    receipt = _base(payload, now, 'NOT_EVALUATED')
    out[FIELD] = receipt
    if os.environ.get('STAGE295_P410_ENABLED', '1').strip().lower() in ('0','off','false','no'):
        receipt['reason'] = 'DISABLED_BY_OPERATOR'
        return out
    schedule = stamp(payload.get('scheduled_start_utc'))
    source = stamp((payload.get('source_times') or {}).get('form_response_received_utc'))
    if not schedule or not source or not (source < now < schedule):
        receipt['reason'] = 'NOT_PROVABLY_BEFORE_SCHEDULE'
        return out
    target_date = str(payload.get('race_date') or '')[:10]
    try:
        d = date.fromisoformat(target_date)
    except (ValueError, TypeError):
        receipt['reason'] = 'INVALID_RACE_DATE'
        return out
    if abs((d - now.date()).days) > 1:
        receipt['reason'] = 'INCONSISTENT_TARGET_DATE'
        return out
    rankings = payload.get('rankings')
    if not payload.get('form_response_sha256') or not isinstance(rankings, list) or len(rankings) < 2:
        receipt['reason'] = 'MISSING_FROZEN_RANKINGS'
        return out
    if len({norm(r.get('horse')) for r in rankings if isinstance(r, dict)}) != len(rankings):
        receipt['reason'] = 'AMBIGUOUS_FIELD'
        return out
    if any(not isinstance(r, dict) or not norm(r.get('horse')) or not isinstance(r.get('rank'), int)
           for r in rankings):
        receipt['reason'] = 'INVALID_FROZEN_FIELD'
        return out
    try:
        loader = history_loader or read_history
        history = loader(db_client, target_date, now)
        if not isinstance(history, list):
            raise ValueError('INVALID_RESULT_HISTORY')
        if len(history) > MAX_HISTORY:
            raise ValueError('RESULT_HISTORY_LIMIT_EXCEEDED')
        e = evaluate({'created_at': now.isoformat(), 'race_date':target_date,
                      'rankings': rankings}, history)
        receipt.update({k:v for k,v in e.items() if k not in ('version','mode','research_only',
                       'promotion_approved','official_model_unchanged','database_writes',
                       'bookmaker_odds_used','calibrated_probability')})
        receipt['history_rows_fetched'] = len(history)
        receipt['lookback_days'] = LOOKBACK_DAYS
        if e.get('status') == 'ABSTAIN':
            return out
        # Explicitly counterfactual, not a wager/score/rank change. Use the
        # frozen P3 score only when its field is complete; otherwise abstain
        # from a cross-engine rerank. No fabricated baseline score.
        p37 = payload.get('stage295_p37') or {}
        if p37.get('status') == 'FULL_FIELD' and len(p37.get('rankings') or []) == len(rankings):
            baseline = {norm(x['horse']):x for x in p37['rankings']}
            if set(baseline) == {norm(x['horse']) for x in rankings} and all(
                isinstance(x.get('p3_score'),(int,float)) for x in baseline.values()):
                counterfactual = []
                for r in receipt['rankings']:
                    b = baseline[r['horse_key']]
                    counterfactual.append({'horse': r['horse'], 'horse_key':r['horse_key'],
                        'baseline_p3_rank':b['p3_rank'],
                        'baseline_p3_score':b['p3_score'],
                        'jockey_trainer_signal':r['jockey_trainer_signal'],
                        'exploratory_score':round(b['p3_score'] + r['jockey_trainer_signal'],8)})
                counterfactual.sort(key=lambda x:(-x['exploratory_score'],x['horse_key']))
                for i,r in enumerate(counterfactual,1):
                    r['exploratory_rank'] = i
                receipt['exploratory_ranking'] = counterfactual
                receipt['exploratory_top1'] = counterfactual[0]['horse']
                receipt['exploratory_top1_changed'] = (
                    norm(counterfactual[0]['horse']) != norm(p37.get('top1')))
                receipt['exploratory_rank_changes'] = sum(
                    x['exploratory_rank'] != x['baseline_p3_rank'] for x in counterfactual)
                receipt['exploratory_baseline'] = 'P3.7_SCORE_PLUS_UNVALIDATED_HEURISTIC'
        # Any post-start completion must not be labeled prospective.
        if clock() >= schedule:
            receipt['status'] = 'ABSTAIN'
            receipt['reason'] = 'RESEARCH_COMPLETED_AFTER_SCHEDULE'
            receipt['rankings'] = []
            receipt.pop('exploratory_ranking', None)
            receipt['exploratory_top1'] = None
            receipt['exploratory_top1_changed'] = False
    except Exception as exc:
        receipt['status'] = 'ERROR'
        receipt['reason'] = 'P410_CAPTURE_FAILED_' + type(exc).__name__
        receipt['rankings'] = []
        receipt.pop('exploratory_ranking',None)
        receipt['exploratory_top1'] = None
    return out
