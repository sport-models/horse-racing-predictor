"""Stage 2.9.5 P2.2-P2.4: read-only, point-in-time opposition research.

No production scorer changes, no odds, no Supabase writes. Relative indices, NOT
calibrated probabilities. Only official results already visible at the target lock
are used. Day-level timestamps are intentionally conservative.
"""
from __future__ import annotations
from collections import defaultdict
from datetime import datetime, timezone
from statistics import mean, median
from math import isfinite
import re

BASE = 1500.0
K = 20.0


def norm(value):
    return re.sub(r'[^a-z0-9]', '', str(value or '').casefold())


def iso(value):
    if not value:
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        try:
            dt = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        except (ValueError, TypeError):
            return None
    return dt.astimezone(timezone.utc) if dt.tzinfo else None


def day(value):
    return str(value or '')[:10]


def class_key(label):
    """Conservative same-family groupings; don't assert arbitrary BM to G1 conversion."""
    s = str(label or '').upper().strip()
    if not s:
        return None
    for pattern, fn in (
        (r'\b(?:G1|GROUP\s*1)\b', lambda m:'G1'),
        (r'\b(?:G2|GROUP\s*2)\b', lambda m:'G2'),
        (r'\b(?:G3|GROUP\s*3)\b', lambda m:'G3'),
        (r'\b(?:LR|LISTED)\b', lambda m:'LISTED'),
        (r'\bBM\s*(?:0\s*[-–]\s*)?(\d{2,3})', lambda m:'BM'+m.group(1)),
        (r'\bCL\s*(\d+)\b', lambda m:'CL'+m.group(1)),
        (r'\b(?:MDN|MAIDEN)\b', lambda m:'MAIDEN'),
        (r'\bOPEN\b', lambda m:'OPEN'),
    ):
        m = re.search(pattern, s)
        if m:
            return fn(m)
    return None


def key_of(row):
    return (day(row.get('race_date')), norm(row.get('track')), int(row.get('race_number') or 0))


def horse_of(row):
    # Name-only matching is explicitly provisional (homonyms possible).
    return norm(row.get('horse_key') or row.get('horse'))


def valid_past(row, target):
    """Strict cutoff; late imported/updated results not available at lock."""
    t=iso(target.get('created_at'))
    if not t or not day(row.get('race_date')) or day(row.get('race_date')) >= day(target.get('race_date')):
        return False
    if row.get('scratched') is not False or str(row.get('result_status','')).lower() != 'final':
        return False
    pos=row.get('finishing_position')
    if not isinstance(pos,int) or pos<=0:
        return False
    imported=iso(row.get('imported_at'))
    updated=iso(row.get('result_updated_at'))
    if imported is None or imported>t or updated is None or updated>t:
        return False
    return True


def pairs_update(competitors, current, k=K):
    """Frozen pre-event ratings for every opponent; simultaneous pairwise Elo update."""
    positions={}
    for r in competitors:
        h=horse_of(r)
        if h in positions or not h or not isinstance(r.get('finishing_position'),int):
            raise ValueError('AMBIGUOUS_RACE_OR_INVALID_FINISH')
        positions[h]=r['finishing_position']
    old={h:float(current.get(h,BASE)) for h in positions}
    updates={}
    for h,p in positions.items():
        others=[(g,q) for g,q in positions.items() if g!=h]
        if not others:
            updates[h]=0.0
            continue
        delta=0.0
        for g,q in others:
            actual=1.0 if p<q else 0.5 if p==q else 0.0
            expected=1/(1+10**((old[g]-old[h])/400))
            delta+=actual-expected
        updates[h]=k*delta/len(others)
    return updates


def _usable_class_map(classes,target):
    t=iso(target.get('created_at'))
    items={}
    for x in classes:
        stamp=iso(x.get('created_at'))
        if stamp is None or stamp>t:
            continue
        ky=key_of(x)
        klass=class_key(x.get('race_class'))
        if not klass:
            continue
        # Mixed provenance and conflicting class labels are quarantined.
        if ky in items and items[ky] != klass:
            items[ky]=None
        elif ky not in items:
            items[ky]=klass
    return items


def rank_target(target, results, classes):
    """Calculate independent research ratings using only records known at target lock.

    Replay events chronologically, freezing each day before same-day updates.
    Benchmark class means use ratings BEFORE their own historic races.
    """
    lock=iso(target.get('created_at'))
    if not lock or day(target.get('race_date')) == '':
        raise ValueError('MISSING_TARGET_CUTOFF')
    past=[r for r in results if valid_past(r,target)]
    groups=defaultdict(list)
    for r in past:
        groups[key_of(r)].append(r)
    classmap=_usable_class_map(classes,target)
    ratings={}
    history=defaultdict(list)
    classtotals=defaultdict(list)
    quarantined=[]
    # Safe to batch by day: no information from other races on the same date.
    dates=defaultdict(list)
    for ky,rs in groups.items():
        dates[ky[0]].append((ky,rs))
    for dt in sorted(dates):
        frozen=dict(ratings)
        daily_changes=defaultdict(float)
        for ky,rows in sorted(dates[dt]):
            names=[horse_of(r) for r in rows]
            positions=[r.get('finishing_position') for r in rows]
            if len(rows)<2 or not all(names) or len(names)!=len(set(names)) or len(positions)!=len(set(positions)):
                # Dead heats are possible; tied positions are handled by Elo, but
                # a missing or inconsistent finisher is quarantined.
                if len(rows)<2 or not all(names) or len(names)!=len(set(names)):
                    quarantined.append((ky,'INSUFFICIENT_OR_AMBIGUOUS_RUNNERS'))
                    continue
            field_strength=mean(frozen.get(h,BASE) for h in names)
            # Do not treat all-unknown 1500 fields as empirical class strength.
            known=sum(1 for h in names if h in frozen)
            ck=classmap.get(ky)
            if ck and known>=2 and known/len(names)>=0.4:
                classtotals[ck].append((dt,field_strength,known,len(names)))
            for r in rows:
                h=horse_of(r)
                opponents=[frozen.get(x,BASE) for x in names if x!=h]
                history[h].append({
                    'date':dt,'race_key':'|'.join(map(str,ky)),
                    'position':r['finishing_position'],'field_size':len(names),
                    'opponents_mean_pre_rating':round(mean(opponents),3),
                    'opponents_known_pre':sum(x in frozen for x in names if x!=h),
                    'race_class':ck or '',
                    'own_pre_rating':round(frozen.get(h,BASE),3),
                })
            try:
                changes=pairs_update(rows,frozen)
            except ValueError:
                quarantined.append((ky,'INVALID_PAIRWISE_RESULTS'))
                continue
            for h,d in changes.items():
                daily_changes[h]+=d
        # No same-day ordering implied. Multiple same-day runs are flagged.
        for h,delta in daily_changes.items():
            ratings[h]=frozen.get(h,BASE)+delta
    return {'ratings':ratings,'history':history,'class_samples':classtotals,
            'excluded_races':quarantined,'eligible_previous_rows':len(past),
            'eligible_previous_races':len(groups)}


def class_baselines(class_samples,min_races=8,prior_weight=12):
    """Empirical pre-race class-field indices, shrunk to global observed mean.

    This is NOT a regulatory class conversion or externally validated calibration.
    """
    pooled=[v for arr in class_samples.values() for _,v,_,_ in arr]
    if not pooled:
        return {},None
    global_mean=mean(pooled)
    out={}
    for klass,arr in sorted(class_samples.items()):
        n=len(arr)
        raw=mean(x[1] for x in arr)
        out[klass]={'class':klass,'races':n,
                    'raw_mean_pre_rating':round(raw,3),
                    'shrunken_mean_pre_rating':round((n*raw+prior_weight*global_mean)/(n+prior_weight),3),
                    'evidence':'RESEARCH_EMPIRICAL' if n>=min_races else 'LOW_SAMPLE_EXPLORATORY'}
    return out,round(global_mean,3)


def compare_field(target, state, classes):
    candidates=target.get('runners') or []
    seen=set(); rows=[]
    for x in candidates:
        if x.get('scratched') is True:
            continue
        key=norm(x.get('horse'))
        if not key or key in seen:
            return [],'AMBIGUOUS_TARGET_RUNNER'
        seen.add(key)
        h=state['history'].get(key,[])
        rating=state['ratings'].get(key,BASE)
        rows.append({'horse':x['horse'],'horse_key':key,
                     'rating_index':round(rating,4),
                     'prior_observed_starts':len(h),
                     'last_prior_race_date':h[-1]['date'] if h else '',
                     'prior_opponents_mean_pre_rating':round(mean(y['opponents_mean_pre_rating'] for y in h),3) if h else None,
                     'opponent_evidence_coverage':round(sum(y['opponents_known_pre'] for y in h)/max(1,sum(y['field_size']-1 for y in h)),4) if h else 0.0,
                     'production_rank':x.get('production_rank'),
                     'challenger_rank':x.get('challenger_rank'),
                     'hybrid_rank':x.get('hybrid_rank')})
    if len(rows)<2:
        return rows,'INSUFFICIENT_TARGET_FIELD'
    for x in rows:
        others=[v['rating_index'] for v in rows if v is not x]
        x['rating_vs_other_starters']=round(x['rating_index']-median(others),4)
        x['reference_other_starters_median']=round(median(others),4)
    ordered=sorted(rows,key=lambda x:(-x['rating_index'],x['horse_key']))
    for i,r in enumerate(ordered,1):
        r['opposition_research_rank']=i
    with_history=sum(r['prior_observed_starts']>0 for r in rows)
    status='RESEARCH_FULL_FIELD_PARTIAL_HISTORY' if with_history>=2 else 'ABSTAIN_INSUFFICIENT_HISTORY'
    # No winners/probabilities claimed; no promotion.
    return ordered,status
