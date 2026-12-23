"""Reconstruct v0.2 and Challenger 2.9.1 scoring from archived pre-lock inputs.

No odds or results are accepted by any ranking function.
"""
from __future__ import annotations
import math
import re
from dataclasses import dataclass
from typing import Any

PROD_WEIGHTS = (0.35, 0.15, 0.15, 0.15, 0.10, 0.10)
# Explicit, intentionally small research candidates; no live weights are modified.
PROD_CANDIDATES = {
    'prod_frozen': PROD_WEIGHTS,
    'prod_recent_40': (0.40, 0.10, 0.15, 0.15, 0.10, 0.10),
    'prod_suitability_30': (0.30, 0.15, 0.15, 0.20, 0.10, 0.10),
    'prod_context_05': (0.35, 0.15, 0.15, 0.15, 0.15, 0.05),
}
CHAL_CANDIDATES = {
    'chal_frozen': (4.0, 1.5, 0.5),
    'chal_place_2': (3.5, 2.0, 0.5),
    'chal_win_3': (3.0, 2.0, 0.5),
    'chal_condition_0': (4.0, 1.5, 0.0),
}
HYBRID_CANDIDATES = {'hybrid_25': 0.25, 'hybrid_50': 0.5, 'hybrid_75': 0.75}
ALL_CANDIDATES = tuple(PROD_CANDIDATES) + tuple(CHAL_CANDIDATES) + tuple(HYBRID_CANDIDATES)


def norm(value: Any) -> str:
    return re.sub('[^a-z0-9]', '', str(value or '').lower())


def numeric(value, default=None):
    try:
        x = float(value)
        return x if math.isfinite(x) else default
    except (TypeError, ValueError, OverflowError):
        return default


def win_rate(stats):
    if not isinstance(stats, dict):
        return 0.0, 0
    starts = max(0, int(numeric(stats.get('starts'), 0)))
    wins = max(0., numeric(stats.get('wins'), 0))
    return (min(wins / starts, 1.), starts) if starts else (0., 0)


def recent_form_score(form):
    digits = re.findall('[0-9]', str(form or ''))[-5:]
    if not digits:
        return None
    values = {'1': 1., '2': .7, '3': .5, '4': .3, '5': .2}
    return sum(i * values.get(d, 0.) for i, d in enumerate(digits, 1)) / sum(range(1, len(digits)+1))


def prod_features(runner):
    """Exact v0.2 component definitions from app.py main as of 24 Dec 2026."""
    stats = runner.get('stats') or {}
    if not isinstance(stats, dict):
        stats = {}
    career, n = win_rate(stats.get('overall', {}))
    track, tn = win_rate(stats.get('track', {}))
    distance, dn = win_rate(stats.get('distance', {}))
    td, tdn = win_rate(stats.get('trackDistance', {}))
    recent = recent_form_score(runner.get('form'))
    if recent is None or not n:
        return None
    def smooth(rate, starts):
        return (starts * rate + 5 * career) / (starts + 5)
    barrier = numeric(runner.get('barrier'), 8)
    weight = numeric(runner.get('weight'), 56)
    barrier_score = max(0., min(1., 1 - (barrier - 1) / 16))
    weight_score = max(0., min(1., 1 - (weight - 48) / 16))
    return recent, career, smooth(track,tn), smooth(distance,dn), smooth(td,tdn), (barrier_score + weight_score)/2


def prod_score(features, weights):
    if features is None:
        return None
    return round(100 * sum(a*b for a,b in zip(features,weights)),2)


def chal_features(runner, condition):
    stats = runner.get('stats') or {}
    stats = stats if isinstance(stats,dict) else {}
    overall = stats.get('overall') or {}
    overall = overall if isinstance(overall,dict) else {}
    starts, wins, places = (numeric(overall.get(k)) for k in ('starts','wins','places'))
    if starts is None or starts <= 0 or wins is None or places is None or wins < 0 or places < 0 or wins > starts or places > starts:
        return None
    win = (wins + 1)/(starts + 8)
    place = (places + 2)/(starts + 8)
    cond = re.match(r'^(good|soft|heavy|firm|fast|slow|synthetic)\b', str(condition or '').strip().lower())
    bonus = 0.
    if cond:
        conds = stats.get('conditions') or {}
        bucket = conds.get(cond.group(1)) if isinstance(conds,dict) else None
        if isinstance(bucket,dict):
            n,w = numeric(bucket.get('starts')),numeric(bucket.get('wins'))
            if n is not None and n>=2 and w is not None and 0 <= w <=n:
                bonus = (w+1)/(n+4)-0.2
    return win,place,bonus


def chal_score(features, weights):
    if features is None:
        return None
    return sum(a*b for a,b in zip(features,weights))


def rank_scores(scores, *, missing_last=False):
    """Mirror Production pandas default descending sort for baseline candidates.

    Production app.py calls DataFrame.sort_values('Form Score', ascending=False,
    na_position='last'), without kind='stable'. On equal rounded scores,
    pandas' default quicksort can reorder horses even when insertion order
    was preserved by Python's stable sort. The all-null case must also use
    the same source-order behaviour as the production DataFrame.

    Challenger/Hybrid sorting is unchanged; this is a *parity-only* fix.
    """
    if not scores:
        return None
    valid = [(h, v) for h, v in scores.items() if v is not None]
    if not valid or (not missing_last and len(valid) != len(scores)):
        # All-null Production is still an archived ranking. Do not abstain.
        if missing_last and not valid:
            return list(scores)
        return None
    if missing_last:
        import pandas as pd
        df = pd.DataFrame({'horse': list(scores), 'Form Score': list(scores.values())})
        return df.sort_values('Form Score', ascending=False, na_position='last')['horse'].tolist()
    return [h for h, _ in sorted(valid, key=lambda kv: (-kv[1], norm(kv[0])))]


def percentiles(scores):
    """Within-race ranking strength; never combine scores from incompatible scales."""
    ordering = rank_scores(scores)
    if ordering is None:
        return None
    n=len(ordering)
    return {h: (n-i-1)/max(1,n-1) for i,h in enumerate(ordering)}


def model_ranking(raw_runners, condition, model_name):
    """Return full-field ordering, or None to abstain on any missing score."""
    horses={}
    for r in raw_runners:
        if not isinstance(r,dict) or r.get('scratched') is True:
            continue
        h = r.get('name') or r.get('runnerName') or r.get('horseName')
        k=norm(h)
        if not k or k in horses:
            return None
        horses[k]=(str(h),r)
    if not horses:
        return None
    p_features={k:prod_features(r) for k,(_,r) in horses.items()}
    c_features={k:chal_features(r,condition) for k,(_,r) in horses.items()}
    if model_name in PROD_CANDIDATES:
        scores={k:prod_score(p_features[k],PROD_CANDIDATES[model_name]) for k in horses}
    elif model_name in CHAL_CANDIDATES:
        scores={k:chal_score(c_features[k],CHAL_CANDIDATES[model_name]) for k in horses}
    elif model_name in HYBRID_CANDIDATES:
        p=percentiles({k:prod_score(p_features[k],PROD_WEIGHTS) for k in horses})
        c=percentiles({k:chal_score(c_features[k],CHAL_CANDIDATES['chal_frozen']) for k in horses})
        if p is None or c is None:
            return None
        w=HYBRID_CANDIDATES[model_name]
        scores={k:(1-w)*p[k]+w*c[k] for k in horses}
    else:
        raise ValueError('Unknown candidate: '+model_name)
    ranked=rank_scores(scores, missing_last=model_name in PROD_CANDIDATES)
    return ([horses[k][0] for k in ranked] if ranked else None)


def original_candidates(payload):
    """Archived real outputs, *not* reconstructed and not changed by lab."""
    rows=payload.get('rankings') or []
    prod=[r.get('horse') for r in sorted(rows,key=lambda x:x.get('rank',9999))]
    shadow=payload.get('stage291') or {}
    challenger=None
    if shadow.get('full_field_comparison_available'):
        ordered=sorted(shadow.get('ranking_entries') or [], key=lambda x:x.get('challenger_rank') or 9999)
        if ordered and len(ordered)==len(prod) and all(x.get('challenger_rank') is not None for x in ordered):
            challenger=[x.get('horse') for x in ordered]
    return {'prod_original':prod if prod else None,'chal_original':challenger}
