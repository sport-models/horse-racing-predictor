"""Re-settle locked Sportsbet model picks, assuming three place dividends.

Pure local research: no live odds, external service or database writes.
"""
from __future__ import annotations

import csv
import json
import re
from collections import Counter, defaultdict
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from . import VERSION

D = Decimal
CENT = D('0.01')
ELIGIBLE_PRICE_STATUSES = {'SETTLED_WIN', 'SETTLED_EW', 'EW_TERMS_NOT_ARCHIVED'}


def key(text):
    return re.sub('[^a-z0-9]', '', str(text or '').lower())


def dec(v):
    try:
        x = D(str(v))
        return x if x.is_finite() else None
    except (ValueError, TypeError, ArithmeticError):
        return None


def money(x):
    return float(D(str(x)).quantize(CENT, rounding=ROUND_HALF_UP))


def load_jsonl(path):
    with open(path, encoding='utf-8-sig') as fp:
        data = fp.read().strip()
    if not data: return []
    if data.startswith('['): return json.loads(data)
    return [json.loads(line) for line in data.splitlines() if line.strip()]


def index_results(rows):
    idx = defaultdict(dict)
    for r in rows:
        k = (str(r.get('race_date',''))[:10], key(r.get('track')), int(r.get('race_number') or 0))
        h = key(r.get('horse_key') or r.get('horse'))
        if not h or h in idx[k]:
            raise ValueError(f'Duplicate/blank result horse key {k} {h}')
        idx[k][h] = r
    return idx


def race_key(row):
    return (str(row.get('date') or row.get('race_date') or '')[:10],
            key(row.get('track')), int(row.get('race_number') or 0))


def finish_status(result, all_results):
    if not result: return 'MISSING_HORSE_RESULT', None, None
    if result.get('scratched') is True: return 'SCRATCHED_NO_SUBSTITUTION', None, None
    if not all_results or any(r.get('result_status') != 'final' for r in all_results.values()):
        return 'RESULTS_NOT_FINAL', None, None
    winners = sum(r.get('scratched') is False and dec(r.get('finishing_position')) == D(1) for r in all_results.values())
    if winners not in (1, 2): return 'WINNERS_UNVERIFIED', None, None
    pos = dec(result.get('finishing_position'))
    if pos is None or pos <= 0 or pos != pos.to_integral_value(): return 'POSITION_UNVERIFIED', None, None
    return 'FINAL', int(pos), winners


def settle(position, win_odds, place_odds, winners=1):
    """Return (stake, win_return, place_return, total_return, profit, bet_type).

    A two-way first-place dead heat halves the win gross return. Place dividends
    are assumed for finish positions 1-3, WITHOUT a place dead-heat reduction.
    The latter is a scenario assumption, not verified bookmaker settlement.
    """
    w, p = dec(win_odds), dec(place_odds)
    if w is None or w <= 1 or p is None or p < 1: raise ValueError('Invalid Sportsbet odds')
    if position is None or position < 1: raise ValueError('Invalid finish position')
    if winners not in (1, 2): raise ValueError('Unknown win dead-heat terms')
    each_way = p >= D(2)
    stake = D(20) if each_way else D(10)
    win_gross = D(10) * w / D(winners) if position == 1 else D(0)
    place_gross = D(10) * p if each_way and position <= 3 else D(0)
    total = win_gross + place_gross
    return dict(stake=money(stake), win_return=money(win_gross), place_return=money(place_gross),
                total_return=money(total), profit=money(total-stake), bet_type='EW' if each_way else 'WIN',
                first=int(position == 1), second=int(position == 2), third=int(position == 3),
                places_1_3=int(position <= 3), win_dead_heat=int(position == 1 and winners == 2))


def process_rows(observations, result_rows):
    results=index_results(result_rows)
    out=[]
    for row in observations:
        o={k:row.get(k) for k in ('date','track','race_number','candidate','selected_horse','performance_status','bet_status','production_reconstruction_parity')}
        o.update(version=VERSION, settlement_policy='ASSUMED_TOP_3_PLACES_SPORTSBET', status=None, position=None,
                 stake=None, win_return=None, place_return=None, total_return=None, profit=None,
                 bet_type=None, first=None, second=None, third=None, places_1_3=None,win_dead_heat=None,
                 win_odds=row.get('win_odds'),place_odds=row.get('place_odds'))
        if row.get('performance_status') != 'VALID':
            o['status']='RANKING_OR_RACE_NOT_EVALUABLE'
        elif not row.get('selected_horse'):
            o['status']='MISSING_SELECTION'
        elif row.get('bet_status') not in ELIGIBLE_PRICE_STATUSES:
            o['status']=str(row.get('bet_status') or 'PRICE_NOT_ELIGIBLE')
        else:
            k=race_key(row)
            r=results.get(k,{})
            status,pos,winners=finish_status(r.get(key(row['selected_horse'])),r)
            o['status']=status
            if status=='FINAL':
                o['position']=pos
                try:
                    o.update(settle(pos,row.get('win_odds'),row.get('place_odds'),winners))
                    o['status']='SETTLED_ASSUMED_TOP3'
                except ValueError:
                    o['status']='INVALID_LOCKED_SPORTSBET_PRICE'
        out.append(o)
    return out


def summary(rows, grouping=('candidate',)):
    groups=defaultdict(list)
    for r in rows:
        groups[tuple(r.get(f) for f in grouping)].append(r)
    output=[]
    for group,items in sorted(groups.items(), key=lambda x:tuple(str(v) for v in x[0])):
        complete=[r for r in items if r['status']=='SETTLED_ASSUMED_TOP3']
        stake=sum(D(str(r['stake'])) for r in complete)
        win=sum(D(str(r['win_return'])) for r in complete)
        place=sum(D(str(r['place_return'])) for r in complete)
        profit=sum(D(str(r['profit'])) for r in complete)
        counts=Counter(r['status'] for r in items)
        result={**dict(zip(grouping,group)), 'eligible_bets':len(complete),'candidate_rows':len(items),
                'excluded_rows':len(items)-len(complete), 'win_only_bets':sum(r['bet_type']=='WIN' for r in complete),
                'each_way_bets':sum(r['bet_type']=='EW' for r in complete),
                'first':sum(r['first'] for r in complete),'second':sum(r['second'] for r in complete),
                'third':sum(r['third'] for r in complete),'top3_finishes':sum(r['places_1_3'] for r in complete),
                'win_return':money(win),'place_return':money(place), 'total_stake':money(stake),
                'total_return':money(win+place),'profit':money(profit),
                'roi_pct':round(float(100*profit/stake),2) if stake else None,
                'exclusion_breakdown':json.dumps(dict(counts),sort_keys=True)}
        output.append(result)
    return output


def common_races(rows, candidates):
    """Same races with a settled qualifying top pick for every chosen engine."""
    if len(set(candidates)) != len(candidates): raise ValueError('Duplicate engine')
    chosen=set(candidates)
    grouped=defaultdict(dict)
    for r in rows:
        if r.get('candidate') not in chosen: continue
        k=race_key(r)
        c=r['candidate']
        if c in grouped[k]: raise ValueError(f'Duplicate candidate for race: {k} {c}')
        grouped[k][c]=r
    return [r for values in grouped.values() if len(values)==len(chosen) and
            all(x['status']=='SETTLED_ASSUMED_TOP3' for x in values.values())
            for r in values.values()]


def write_csv(path,rows):
    if not rows:return
    keys=list(dict.fromkeys(k for row in rows for k in row))
    with open(path,'w',newline='',encoding='utf-8') as f:
        writer=csv.DictWriter(f,fieldnames=keys)
        writer.writeheader();writer.writerows(rows)


def read_csv(path):
    with open(path,newline='',encoding='utf-8-sig') as f:
        return list(csv.DictReader(f))


def _saved_sportsbet_quote(payload,horse):
    quotes=payload.get('odds_quotes') or {}
    matched=[value for name,value in quotes.items() if key(name)==key(horse)]
    if len(matched)!=1 or not isinstance(matched[0],list): return None,'SPORTSBET_PRICE_MISSING'
    qs=[q for q in matched[0] if isinstance(q,dict) and str(q.get('bookmaker')).lower()=='sportsbet']
    if len(qs)!=1:return None,'SPORTSBET_PRICE_MISSING_OR_DUPLICATED'
    q=qs[0]
    if q.get('stale') is not False:return None,'SPORTSBET_PRICE_STALE'
    if dec(q.get('win')) is None or dec(q.get('place')) is None:return None,'SPORTSBET_PRICE_INVALID'
    return q,None


def prospective_hybrid_observations(snapshot_rows):
    """Locked Stage293 picks, not retroactively generated hybrid_50 selections.

    Requires original archived snapshot and uses its own locked Hybrid ranking.
    """
    out=[]
    for snap in snapshot_rows:
        p=snap.get('payload') or {};h=p.get('stage293') or {}
        if not h:continue
        ranks=h.get('rankings') or []
        horse=h.get('top1') if h.get('status')=='FULL_FIELD' and ranks else None
        quote,err=_saved_sportsbet_quote(p,horse) if horse else (None,'RACE_NOT_EVALUABLE')
        out.append({'date':str(snap.get('race_date',''))[:10], 'track':snap.get('track'),
                    'race_number':snap.get('race_number'),'candidate':'hybrid_locked_293',
                    'selected_horse':horse,
                    'production_reconstruction_parity':'NOT_APPLICABLE_AT_LOCK',
                    'performance_status':'VALID' if horse else 'NO_FULL_FIELD',
                    'bet_status':err or ('EW_TERMS_NOT_ARCHIVED' if dec(quote['place'])>=D(2) else 'SETTLED_WIN'),
                    'win_odds':quote.get('win') if quote else None,
                    'place_odds':quote.get('place') if quote else None})
    return out


def run(observations_path, results_path, out_dir, snapshots_path=None):
    original=read_csv(observations_path)
    if snapshots_path:
        snaps=load_jsonl(snapshots_path)
        original.extend(prospective_hybrid_observations(snaps))
    results=load_jsonl(results_path)
    output=process_rows(original,results)
    path=Path(out_dir);path.mkdir(parents=True,exist_ok=True)
    write_csv(path/'assumed_top3_settlements.csv',output)
    write_csv(path/'assumed_top3_model_summary.csv',summary(output))
    write_csv(path/'assumed_top3_by_meeting.csv',summary(output,('date','track','candidate')))
    prospective=('prod_original','chal_original','hybrid_locked_293')
    historic=('prod_original','chal_frozen','hybrid_50')
    common_prospective=common_races(output,prospective)
    common_historic=common_races(output,historic)
    write_csv(path/'assumed_top3_common_races.csv',common_prospective)
    write_csv(path/'assumed_top3_common_summary.csv',summary(common_prospective))
    write_csv(path/'assumed_top3_historical_matched_races.csv',common_historic)
    write_csv(path/'assumed_top3_historical_matched_summary.csv',summary(common_historic))
    reasons=Counter(r['status'] for r in output)
    with open(path/'assumed_top3_audit.json','w') as f:
        json.dump({'version':VERSION,'assumption':'All positions 1,2,3 pay place dividend for each-way bets',
                   'not_actual_sportsbet_settlement':True,'assume_full_place_dividend_for_dead_heats':True,
                   'locked_prices_only':True,'does_not_change_archived_predictions':True,
                   'rows':len(output),'status_counts':dict(reasons),
                   'prospective_common_engines':list(prospective), 'prospective_common_races':len(common_prospective)//3, 'historical_common_engines':list(historic), 'historical_common_races':len(common_historic)//3},f,indent=2)
    return {'rows':len(output),'status_counts':dict(reasons), 'model_summary':summary(output),
            'prospective_common_races':len(common_prospective)//3, 'historical_common_races':len(common_historic)//3, 'output':str(path)}
