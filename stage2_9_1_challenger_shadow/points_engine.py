"""Stage 2.9 transparent historical-form ranking, offline research-only.

Input snapshots and historical form are *not* certified pre-lock evidence in the bundled
Wangaratta sample. No current race result, bookmaker odds or post-lock data is used.
"""
import argparse
import csv
import json
import math
import re
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

DEFAULTS = {
    "win_points": 2.0,
    "place_points": 0.75,
    "win_margin_two_lengths_bonus": 2.0,
    "loss_margin_penalty_per_length": 0.5,
    "loss_margin_penalty_cap": 4.0,
    "finish_percentile_weight": 1.0,
    "distance_match_bonus": 1.0,
    "distance_near_bonus": 0.4,
    "distance_match_tolerance_m": 200,
    "distance_near_tolerance_m": 400,
    "same_venue_bonus": 0.6,
    "same_condition_bonus": 0.5,
    "opponent_strength_weight": 1.0,
    "decay_half_life_days": 180,
    "min_history_runs_for_rank": 2,
    "maximum_runs": 8,
}

def normal(s):
    return re.sub(r'[^a-z0-9]', '', str(s or '').lower())

def parse_time(s):
    if not s:
        return None
    try:
        out = datetime.fromisoformat(str(s).replace('Z', '+00:00'))
        return out.astimezone(timezone.utc) if out.tzinfo else None
    except (ValueError, TypeError):
        return None

def numeric(s):
    if s is None or str(s).strip() == '':
        return None
    try:
        x = float(s)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None

def lengths(s):
    if s is None:
        return None
    m = re.fullmatch(r'\s*(\d+(?:\.\d+)?)\s*(?:L|lengths?)?\s*', str(s), re.I)
    return float(m.group(1)) if m else None

def truth(s):
    return s is True or str(s).lower() in ('true', '1', 'yes')

def run_component(run, *, asof, target_distance=None, target_venue=None, target_condition=None, config=None):
    cfg = {**DEFAULTS, **(config or {})}
    when = parse_time(run.get('prior_start_utc') or run.get('race_start_utc'))
    cutoff = parse_time(asof)
    if when is None or cutoff is None or when >= cutoff:
        return None, 'INVALID_OR_NOT_PRIOR_TO_ASOF'
    if str(run.get('prior_status') or run.get('status') or '').lower() not in ('ran', 'finish', 'finished'):
        return None, 'NOT_A_FINISHER'
    pos = numeric(run.get('prior_position') or run.get('position'))
    field = numeric(run.get('prior_field_size') or run.get('field_size'))
    if pos is None or field is None or pos < 1 or field < 2 or pos > field or int(pos) != pos:
        return None, 'INVALID_FINISH_OR_FIELD'
    points = {}
    points['win'] = cfg['win_points'] if pos == 1 else 0.0
    points['place'] = cfg['place_points'] if 1 < pos <= 3 else 0.0
    # Explicit winning-margin field only: loser's beaten lengths are *not* winning lengths.
    win_margin = lengths(run.get('winning_margin_lengths'))
    points['winning_margin'] = cfg['win_margin_two_lengths_bonus'] if pos == 1 and win_margin is not None and win_margin >= 2 else 0.0
    beaten = lengths(run.get('prior_margin') or run.get('margin'))
    points['beaten_margin'] = -min(beaten * cfg['loss_margin_penalty_per_length'], cfg['loss_margin_penalty_cap']) if pos > 1 and beaten is not None else 0.0
    points['finish_percentile'] = cfg['finish_percentile_weight'] * (1-(pos-1)/(field-1))
    dist = numeric(run.get('prior_distance_m') or run.get('distance_m'))
    td = numeric(target_distance)
    gap = abs(dist-td) if dist is not None and td is not None else None
    points['distance'] = cfg['distance_match_bonus'] if gap is not None and gap <= cfg['distance_match_tolerance_m'] else (cfg['distance_near_bonus'] if gap is not None and gap <= cfg['distance_near_tolerance_m'] else 0.0)
    venue = normal(run.get('prior_venue') or run.get('venue'))
    points['venue'] = cfg['same_venue_bonus'] if venue and normal(target_venue) and venue == normal(target_venue) else 0.0
    condition = normal(run.get('prior_condition') or run.get('track_condition'))
    points['condition'] = cfg['same_condition_bonus'] if condition and normal(target_condition) and condition == normal(target_condition) else 0.0
    quality = numeric(run.get('prior_opponents_mean_ability'))
    proven = truth(run.get('prior_opponents_ability_certified'))
    # Standardized opponent strength expected 0..1. Never infer from race class label.
    points['opposition'] = cfg['opponent_strength_weight']*(quality-0.5)*2 if proven and quality is not None and 0<=quality<=1 else 0.0
    days = (cutoff-when).total_seconds()/86400
    weight = 2 ** (-days/cfg['decay_half_life_days'])
    return {'date':when.isoformat(), 'venue':run.get('prior_venue') or run.get('venue'), 'distance_m':dist,
            'position':int(pos), 'field_size':int(field), 'beaten_lengths':beaten,
            'winning_margin_lengths':win_margin, 'points':points, 'raw_total':sum(points.values()),
            'recency_weight':weight, 'opponent_strength_certified':proven and quality is not None and 0<=quality<=1}, None

def rank(field, history, *, asof, distance=None, venue=None, condition=None, config=None):
    cfg = {**DEFAULTS, **(config or {})}
    if not parse_time(asof):
        raise ValueError('asof must be a timezone-aware timestamp')
    if not field:
        raise ValueError('field cannot be empty')
    by_horse=defaultdict(list)
    for r in history:
        by_horse[normal(r.get('horse_key') or r.get('horse'))].append(r)
    output=[]; details=[]; issues=[]
    for horse in field:
        if str(horse.get('status','')).lower() in ('scratched','scr','nonstarter'):
            continue
        key = normal(horse.get('horse_key') or horse.get('horse'))
        if not key:
            raise ValueError('horse identity missing')
        eligible=[]
        for run in by_horse[key]:
            result,reason=run_component(run, asof=asof, target_distance=distance,target_venue=venue,target_condition=condition,config=cfg)
            if result:
                eligible.append(result)
            else:
                issues.append({'horse':horse.get('horse'), 'reason':reason,'run_date':run.get('prior_date')})
        eligible.sort(key=lambda x:x['date'], reverse=True)
        selected=eligible[:int(cfg['maximum_runs'])]
        weighted=sum(r['raw_total']*r['recency_weight'] for r in selected)
        denom=sum(r['recency_weight'] for r in selected)
        score=weighted/denom if denom else None
        n=len(selected)
        status='RESEARCH_RANKABLE' if n>=cfg['min_history_runs_for_rank'] else 'INSUFFICIENT_HISTORY'
        output.append({'horse':horse.get('horse'), 'horse_key':key, 'rank':None, 'points':round(score,6) if score is not None else None,
                       'prior_runs':n, 'certified_opponent_runs':sum(r['opponent_strength_certified'] for r in selected),
                       'opposition_status':'PARTIAL_CERTIFIED' if any(r['opponent_strength_certified'] for r in selected) else 'UNVERIFIED_NOT_SCORED',
                       'status':status, 'certified_asof':False, 'production_eligible':False})
        for run in selected:
            details.append({'horse':horse.get('horse'), **{k:v for k,v in run.items() if k!='points'}, **{f'component_{k}':v for k,v in run['points'].items()}})
    output.sort(key=lambda r:(r['status']!='RESEARCH_RANKABLE',-r['points'] if r['points'] is not None else float('inf'),r['horse_key']))
    i=0
    for o in output:
        if o['status']=='RESEARCH_RANKABLE':
            i+=1; o['rank']=i
    return {'rankings':output, 'run_details':details, 'issues':issues,
            'decision':{'mode':'OFFLINE_RESEARCH_ONLY','rankable':i,'insufficient_history':len(output)-i,
                        'opponent_strength_certified':False,'source_vintage_certified':False,
                        'production_changed':False,'promotion_approved':False,
                        'note':'Historical opponent quality is deliberately excluded unless independently pre-race certified. Unscored runners abstain. Scores are not probabilities.'}}

def read_csv(path):
    with open(path, newline='', encoding='utf-8-sig') as f:
        return list(csv.DictReader(f))

def write_csv(path, rows, headers=None):
    headers = headers or list(rows[0]) if rows else (headers or [])
    with open(path, 'w', newline='', encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=headers,extrasaction='ignore');w.writeheader();w.writerows(rows)

def main():
    p=argparse.ArgumentParser(description='Read-only standalone transparent points-based ranking research')
    p.add_argument('--field', required=True)
    p.add_argument('--history', required=True)
    p.add_argument('--asof', required=True)
    p.add_argument('--distance-m', type=float)
    p.add_argument('--venue')
    p.add_argument('--condition')
    p.add_argument('--config', help='optional JSON override of point weights')
    p.add_argument('--output', default='stage29_outputs')
    a=p.parse_args()
    cfg=json.loads(Path(a.config).read_text()) if a.config else None
    if cfg and (set(cfg)-set(DEFAULTS)):
        p.error('Unknown config keys: '+', '.join(set(cfg)-set(DEFAULTS)))
    result=rank(read_csv(a.field), read_csv(a.history),asof=a.asof,distance=a.distance_m,venue=a.venue,condition=a.condition,config=cfg)
    dest=Path(a.output);dest.mkdir(parents=True,exist_ok=True)
    write_csv(dest/'rankings.csv',result['rankings'])
    write_csv(dest/'run_breakdown.csv',result['run_details'])
    write_csv(dest/'issues.csv',result['issues'],['horse','reason','run_date'])
    (dest/'decision.json').write_text(json.dumps(result['decision'],indent=2)+'\n')
    print(json.dumps(result['decision'],indent=2))
    for row in result['rankings']:
        print(f"{str(row['rank'] or '-'):>2} {row['horse']:<25} {str(row['points']):>10}  {row['status']}")
if __name__=='__main__':main()
