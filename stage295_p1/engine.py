"""Pure offline scoring diagnostics. No writes, odds, re-ranking, or data refresh.

Data source: immutable at-lock payloads and separately held official results.
A winner ranked in the Top 3 is NOT equivalent to a Top-3-finishing *selection*.
"""
from collections import Counter, defaultdict
from datetime import datetime
import re

ENGINES = ('production', 'challenger', 'hybrid')


def normalise(value):
    return re.sub(r'[^a-z0-9]', '', str(value or '').casefold())


def _dt(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except (ValueError, TypeError):
        return None


def _race_key(x):
    try:
        return str(x['race_date'])[:10], normalise(x['track']), int(x['race_number'])
    except (TypeError, ValueError, KeyError):
        return None


def _race_status(rows):
    # No inference about dead-heat or special settlement. Only explicit final results.
    if not rows or any(str(r.get('result_status') or '').lower() != 'final' for r in rows):
        return 'RESULT_NOT_FINAL'
    seen = [r for r in rows if not r.get('scratched')]
    if not seen or not any(r.get('finishing_position') == 1 for r in seen):
        return 'WINNER_UNVERIFIED'
    if sum(r.get('finishing_position') == 1 for r in seen) > 1:
        return 'JOINT_FIRST_REVIEW'
    return 'FINAL'


def _as_ranks(rows, rank_key, score_key=None):
    out = []
    for x in rows or []:
        if not isinstance(x, dict) or not x.get('horse'):
            continue
        rank = x.get(rank_key)
        try:
            rank = int(rank) if rank is not None else None
        except (ValueError, TypeError):
            rank = None
        out.append({'horse':str(x['horse']), 'key':normalise(x['horse']), 'rank':rank,
                    'score':x.get(score_key) if score_key else None})
    return sorted(out, key=lambda a:(a['rank'] if a['rank'] is not None else 10**9, a['key']))


def _engines(payload):
    prod = _as_ranks(payload.get('rankings'), 'rank', 'score')
    chal_evidence = payload.get('stage291') or {}
    hyb_evidence = payload.get('stage293') or {}
    chal = _as_ranks(chal_evidence.get('ranking_entries'), 'challenger_rank', 'challenger_points')
    hyb = _as_ranks(hyb_evidence.get('rankings'), 'rank', 'hybrid_score')
    return {
        'production':(prod, bool(prod) and any(x['rank'] == 1 for x in prod), 'PRODUCTION_ARCHIVED'),
        'challenger':(chal, chal_evidence.get('full_field_comparison_available') is True, 'NO_FULL_FIELD' if chal_evidence.get('full_field_comparison_available') is not True else 'FULL_FIELD'),
        'hybrid':(hyb, hyb_evidence.get('status') == 'FULL_FIELD', hyb_evidence.get('reason') or hyb_evidence.get('status') or 'MISSING_HYBRID'),
    }


def analyse(snapshots, results):
    """Return (per_engine_rows, per_race_rows, summary_rows, exception_rows).

    Privacy: report contains no provider payloads, credentials or bookmaker odds.
    Only the requested frozen evidence is used. No scoring or odds calculations.
    """
    indexed = defaultdict(list)
    for x in results:
        k = _race_key(x)
        if k:
            indexed[k].append(x)
    per_engine, per_race, exceptions = [], [], []
    keys_seen = set()
    for s in sorted(snapshots, key=lambda x:(_race_key(x) or ('', '', 0))):
        key = _race_key(s)
        if key is None:
            exceptions.append({'type':'INVALID_SNAPSHOT_ID','race':str(s.get('batch_id') or '')})
            continue
        date, venue, number = key
        race_id = f'{date}|{venue}|{number}'
        if key in keys_seen:
            exceptions.append({'type':'DUPLICATE_LOCK','race':race_id})
            continue
        keys_seen.add(key)
        payload = s.get('payload') or {}
        result_rows = indexed.get(key, [])
        status = _race_status(result_rows)
        if not isinstance(payload,dict):
            exceptions.append({'type':'BAD_PAYLOAD','race':race_id})
            continue
        created, scheduled = _dt(s.get('created_at')), _dt(s.get('scheduled_start_utc'))
        if not created or not scheduled or created >= scheduled:
            status = 'LOCK_TIMING_NOT_VALIDATED'
        officials = {normalise(x['horse']):x for x in result_rows if x.get('horse')}
        winner = next((normalise(x['horse']) for x in result_rows if x.get('finishing_position') == 1 and not x.get('scratched')), None)
        selection_keys = []
        for engine, (ranks, full, reason) in _engines(payload).items():
            ordered = [x for x in ranks if x['rank'] is not None]
            winner_record = next((x for x in ranks if x['key'] == winner), None)
            top = next((x for x in ordered if x['rank'] == 1),None) if full else None
            top3 = [x for x in ordered if x['rank'] in (1,2,3)] if full else []
            if top:
                selection_keys.append(top['key'])
            topresult = officials.get(top['key']) if top else None
            pos = topresult.get('finishing_position') if topresult else None
            scratched = topresult.get('scratched') if topresult else None
            top1 = next((x for x in ranks if x['rank'] == 1),None)
            missing_count = sum(x['score'] is None for x in ranks)
            winner_rank = winner_record['rank'] if winner_record is not None else None
            out = {
                'race_id':race_id,'date':date,'track':s.get('track'),'race_number':number,
                'engine':engine,'result_state':status,'full_field':full,'availability_reason':reason,
                'ranked_runners':len(ordered),'missing_component_scores':missing_count,
                'winner':next((x['horse'] for x in result_rows if normalise(x.get('horse')) == winner),None),
                'winner_rank':winner_rank if status=='FINAL' else None,
                'winner_in_top3':int(bool(full and winner_rank in (1,2,3))) if status=='FINAL' else None,
                'top1_horse':top['horse'] if top else None,
                'top1_score':top1['score'] if top else None,
                'top1_finish':pos if status=='FINAL' else None,
                'top1_scratched':scratched if status=='FINAL' else None,
                'top1_win':int(pos==1) if (status=='FINAL' and top and not scratched and pos is not None) else None,
                'top1_place_top3':int(pos in (1,2,3)) if (status=='FINAL' and top and not scratched and pos is not None) else None,
                'top3_runner_horses':'|'.join(x['horse'] for x in top3),
                'top3_runner_finishes':'|'.join(str(officials[x['key']]['finishing_position']) if x['key'] in officials and officials[x['key']].get('finishing_position') is not None else 'SCR/UNKNOWN' for x in top3),
                'attribution': ('NOT_EVALUABLE' if status!='FINAL' else
                               'NO_FULL_FIELD' if not full else
                               'WINNER_RANKED_1' if winner_rank == 1 else
                               'WINNER_RANKED_2_3' if winner_rank in (2,3) else
                               'WINNER_RANKED_4_5' if winner_rank in (4,5) else
                               'WINNER_OUTSIDE_TOP5' if winner_rank and winner_rank>5 else 'WINNER_NOT_RANKED'),
            }
            if status=='FINAL' and full and top and topresult is None:
                out['attribution'] = 'TOP_CHOICE_RESULT_NOT_MATCHED'
            per_engine.append(out)
        per_race.append({'race_id':race_id,'date':date,'track':s.get('track'),'race_number':number,
                         'result_state':status,'distinct_top1_horses':len(set(selection_keys)),
                         'engine_agreement':('NO_FULL_FIELD' if len(selection_keys)<3 else 'ALL_AGREE' if len(set(selection_keys))==1 else 'ALL_DIFFER' if len(set(selection_keys))==3 else 'TWO_AGREE'),
                         'any_top1_winner':(int(winner in selection_keys) if status=='FINAL' else None),
                         'official_winner': next((x.get('horse') for x in result_rows if normalise(x.get('horse'))==winner),None)})
    summary_rows = []
    for engine in ENGINES:
        rows=[x for x in per_engine if x['engine']==engine]
        eligible=[x for x in rows if x['result_state']=='FINAL' and x['full_field'] and x['top1_win'] is not None]
        summary = {'engine':engine,'races_in_inventory':len(rows),
                   'complete_field_final_races':len(eligible),
                   'top1_wins':sum(x['top1_win'] for x in eligible),
                   'selected_top1_top3_finishes':sum(x['top1_place_top3'] for x in eligible),
                   'winner_in_top3':sum(x['winner_in_top3'] for x in eligible),
                   'winner_ranks_2_3':sum(x['winner_rank'] in (2,3) for x in eligible),
                   'winner_ranks_4_5':sum(x['winner_rank'] in (4,5) for x in eligible),
                   'winner_outside_top5':sum(bool(x['winner_rank'] and x['winner_rank']>5) for x in eligible),
                   'abstentions':sum(not x['full_field'] for x in rows),
                   'top_selection_scratches':sum(x['top1_scratched'] is True for x in rows)}
        summary['top1_win_rate'] = round(summary['top1_wins']/len(eligible),6) if eligible else None
        summary['winner_in_top3_rate'] = round(summary['winner_in_top3']/len(eligible),6) if eligible else None
        summary['eligible_caveat']='Requires complete final results, pre-schedule archive, full-field ranks; no independently verified actual-off/input vintage.'
        summary['common_race_comparable']=False  # paired output calculated in CLI separately
        summary_rows.append(summary)
    return per_engine, per_race, summary_rows, exceptions
