"""Offline P4.10 prospective validation; read-only, no odds in rankings.

Only immutable post-lock/pre-start capture receipts are compared. Captures from
past races cannot be manufactured retrospectively and called prospective.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
import json

from .engine import digest, norm, parse_time

SCENARIOS = ('baseline', 'challenger', 'trainer', 'jockey', 'combined')


def race_key(record):
    return (str(record.get('race_date') or '')[:10], norm(record.get('track')),
            str(record.get('race_number') or ''))


def _decimal(value):
    try:
        d = Decimal(str(value))
        return d if d.is_finite() else None
    except (TypeError, InvalidOperation, ValueError):
        return None


def _ranking_view(capture, mode):
    rankings = capture['rankings']
    if mode == 'challenger':
        rows = rankings['combined']
        # Challenger ranks are preserved in the research receipt, NOT inferred
        # from the research-adjusted ordering.
        return sorted(rows, key=lambda x: (x['challenger_rank'], x['horse_key']))
    return sorted(rankings[mode], key=lambda x: (x['rank'], x['horse_key']))


def validate_capture(c):
    if not isinstance(c, dict):
        return 'INVALID_CAPTURE'
    if not isinstance(c.get('capture_sha256'), str) or c['capture_sha256'] != digest(c):
        return 'CAPTURE_DIGEST_MISMATCH'
    if c.get('status') != 'RESEARCH_ONLY' or c.get('promotion_approved') is not False:
        return 'NOT_RESEARCH_CAPTURE'
    if c.get('odds_used_in_ranking') is not False or c.get('production_model_unchanged') is not True:
        return 'RESEARCH_GUARD_FAILED'
    lock, captured, start = (parse_time(c.get(k)) for k in ('lock_utc', 'capture_utc', 'scheduled_start_utc'))
    if None in (lock, captured, start) or not lock <= captured < start:
        return 'CAPTURE_NOT_PRE_START'
    try:
        date.fromisoformat(str(c.get('race_date') or '')[:10])
    except ValueError:
        return 'INVALID_RACE_DATE'
    if not norm(c.get('track')) or not str(c.get('race_number') or ''):
        return 'MISSING_RACE_IDENTITY'
    rankings = c.get('rankings')
    if not isinstance(rankings, dict) or not all(isinstance(rankings.get(m), list) for m in ('baseline','trainer','jockey','combined')):
        return 'MISSING_RANKING_VIEWS'
    keys = None
    for mode in ('baseline','trainer','jockey','combined'):
        rows = rankings[mode]
        horse_keys = [norm(row.get('horse')) for row in rows if isinstance(row, dict)]
        if len(rows) < 2 or len(horse_keys) != len(rows) or not all(horse_keys) or len(horse_keys) != len(set(horse_keys)):
            return 'INCOMPLETE_RANKINGS'
        if any(type(row.get('rank')) is not int for row in rows) or sorted(row['rank'] for row in rows) != list(range(1,len(rows)+1)):
            return 'INVALID_RANKING_ORDINALS'
        if keys is not None and keys != set(horse_keys):
            return 'FIELD_MISMATCH'
        keys = set(horse_keys)
    challenger = rankings['combined']
    if any(type(x.get('challenger_rank')) is not int for x in challenger) or sorted(x['challenger_rank'] for x in challenger) != list(range(1,len(challenger)+1)):
        return 'INVALID_CHALLENGER_RANKS'
    return None


def _outcome_index(outcomes):
    grouped = defaultdict(list)
    for row in outcomes:
        if isinstance(row, dict):
            grouped[race_key(row)].append(row)
    return grouped


def _grade(capture, outcomes):
    if not outcomes:
        return None, 'MISSING_OUTCOME'
    expected = {norm(r['horse']) for r in capture['rankings']['baseline']}
    seen = [norm(r.get('horse_key') or r.get('horse')) for r in outcomes]
    if not all(seen) or len(seen) != len(set(seen)) or set(seen) != expected:
        return None, 'INCOMPLETE_OR_DUPLICATE_RESULTS'
    if any(r.get('result_status') != 'final' or not isinstance(r.get('scratched'),bool) for r in outcomes):
        return None, 'NONFINAL_RESULTS'
    starters = [r for r in outcomes if r['scratched'] is False]
    positions = [r.get('finishing_position') for r in starters]
    if not starters or any(type(p) is not int or p < 1 for p in positions) or len(set(positions)) != len(positions):
        return None, 'INVALID_FINISH_ORDER'
    if any(r.get('finishing_position') is not None for r in outcomes if r['scratched']):
        return None, 'SCRATCHED_WITH_POSITION'
    return {norm(r.get('horse_key') or r.get('horse')): r for r in outcomes}, None


def _price_index(prices):
    grouped = defaultdict(list)
    for row in prices:
        if isinstance(row, dict):
            grouped[race_key(row)].append(row)
    return grouped


def _settlement(c, horse, outcome, prices):
    """Return audited Win/Place profits (1 unit), or explicit abstention.

    Prices are archived and independently verified at or before research capture.
    Place terms are recorded race-specific fields, never inferred from field size.
    """
    if outcome['scratched']:
        return {'status':'VOID_SCRATCHED','win_profit':None,'place_profit':None}
    options = [p for p in prices if norm(p.get('horse_key') or p.get('horse')) == norm(horse)]
    if len(options) != 1:
        return {'status':'MISSING_OR_DUPLICATE_PRICE','win_profit':None,'place_profit':None}
    p=options[0]
    timestamp = parse_time(p.get('captured_at_utc'))
    captime = parse_time(c['capture_utc'])
    if p.get('verified') is not True or timestamp is None or timestamp > captime:
        return {'status':'UNVERIFIED_OR_LATE_PRICE','win_profit':None,'place_profit':None}
    win, place = _decimal(p.get('win_decimal_odds')), _decimal(p.get('place_decimal_odds'))
    places = p.get('paid_places')
    if win is None or place is None or win <= 1 or place <= 1 or type(places) is not int or places < 1:
        return {'status':'INVALID_PRICE_OR_PLACE_TERMS','win_profit':None,'place_profit':None}
    # Terms need recorded eligibility; no assumptions about EW / scratched-runners adjustments.
    if places > len(c['rankings']['baseline']) or p.get('place_eligible') is not True or p.get('win_eligible') is not True:
        return {'status':'INELIGIBLE_BET_TERMS','win_profit':None,'place_profit':None}
    pos = outcome['finishing_position']
    return {'status':'VERIFIED',
            'win_profit':str(win - 1 if pos == 1 else Decimal(-1)),
            'place_profit':str(place - 1 if pos <= places else Decimal(-1))}


def evaluate_receipts(captures, outcomes, prices=None):
    """Return deterministic JSON-compatible proof-aware research report.

    Does not claim independent certification of historical vintage or source
    snapshot hash. Those remain mandatory separate promotion gates.
    """
    if not all(isinstance(x, list) for x in (captures, outcomes)) or (prices is not None and not isinstance(prices,list)):
        raise ValueError('Expected JSON arrays: captures, outcomes, prices')
    prices = prices or []
    outcome_idx, price_idx = _outcome_index(outcomes), _price_index(prices)
    capture_freq = Counter(race_key(c) for c in captures if isinstance(c,dict))
    rows=[]
    summary=defaultdict(lambda: {'graded':0,'top1_wins':0,'top1_places_top3':0,'win_staked':0,'place_staked':0,
                                 'win_profit':Decimal(0),'place_profit':Decimal(0)})
    for c in sorted(captures, key=lambda c: (race_key(c) if isinstance(c,dict) else ('','',''))):
        key = race_key(c) if isinstance(c,dict) else None
        problem = validate_capture(c)
        if problem is None and capture_freq[key] != 1:
            problem='DUPLICATE_CAPTURE_RACE'
        results = None
        if problem is None:
            results, problem = _grade(c, outcome_idx[key])
        row={'race':list(key) if key else None, 'status':'ABSTAIN' if problem else 'GRADED',
             'reason':problem, 'source_hash_independently_verified':False,
             'results_vintage_independently_certified':False, 'promotion_approved':False,
             'scenarios':{}}
        if problem:
            rows.append(row)
            continue
        for mode in SCENARIOS:
            selected = _ranking_view(c,mode)[0]
            horse = selected['horse']
            outcome = results[norm(horse)]
            result={'top1':horse,'finish':outcome.get('finishing_position'),
                    'won':outcome.get('finishing_position') == 1 and not outcome['scratched'],
                    'top3':(not outcome['scratched'] and outcome['finishing_position'] <= 3)}
            result['roi'] = _settlement(c, horse, outcome, price_idx[key])
            row['scenarios'][mode]=result
            s=summary[mode]
            s['graded']+=1
            s['top1_wins']+=int(result['won'])
            s['top1_places_top3']+=int(result['top3'])
            if result['roi']['status']=='VERIFIED':
                s['win_staked']+=1
                s['place_staked']+=1
                s['win_profit']+=Decimal(result['roi']['win_profit'])
                s['place_profit']+=Decimal(result['roi']['place_profit'])
        rows.append(row)
    formatted={}
    for mode in SCENARIOS:
        s=summary[mode]
        win_n, place_n=s['win_staked'],s['place_staked']
        formatted[mode]={'graded_races':s['graded'],'top1_wins':s['top1_wins'],
            'top1_top3_finishes':s['top1_places_top3'],
            'top1_win_rate':round(s['top1_wins']/s['graded'],6) if s['graded'] else None,
            'top1_top3_rate':round(s['top1_places_top3']/s['graded'],6) if s['graded'] else None,
            'verified_win_bets':win_n,'verified_place_bets':place_n,
            'win_profit_units':str(s['win_profit']),'place_profit_units':str(s['place_profit']),
            'win_roi':round(float(s['win_profit']/win_n),6) if win_n else None,
            'place_roi':round(float(s['place_profit']/place_n),6) if place_n else None,
            'combined_profit_units':str(s['win_profit']+s['place_profit']),
            'combined_roi':round(float((s['win_profit']+s['place_profit'])/(win_n+place_n)),6) if (win_n+place_n) else None}
    return {'schema_version':'p410-prospective-validation-v1', 'mode':'OFFLINE_READ_ONLY',
        'prospective_definition':'EXISTING_VERIFIED_POST_LOCK_PRE_START_CAPTURE_ONLY',
        'promotion_approved':False,'production_model_unchanged':True,'database_writes':0,
        'limitations':['Capture digest verifies local integrity, not independent source authenticity.',
                       'Receipt does not certify historical result-update vintage.',
                       'P4.10 research factor is unvalidated; no automatic promotion.',
                       'Top-three finish rate is descriptive and NOT recorded place eligibility.'],
        'captured_races':len(captures),'graded_races':sum(r['status']=='GRADED' for r in rows),
        'abstained_races':sum(r['status']=='ABSTAIN' for r in rows),
        'scenarios':formatted,'race_receipts':rows}
