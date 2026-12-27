"""P5 speed-map / race-tempo research, explicitly sourced, odds-free, read-only.

Only supplied observations with independently recorded timestamps are eligible.
No inferred early speed or settling position is invented from finishing positions.
"""
from __future__ import annotations
import hashlib
import json
import math
import re
from datetime import datetime, timezone
from collections import Counter

VERSION = 'stage2.9.5-p5-sandbox-v1'
STYLES = {'leader','on_pace','midfield','backmarker'}
STYLE_DEFAULT = {'leader':0.95, 'on_pace':0.7, 'midfield':0.4, 'backmarker':0.15}

def norm(v):
    return re.sub(r'[^a-z0-9]', '', str(v or '').casefold())

def timestamp(v):
    try:
        d = v if isinstance(v,datetime) else datetime.fromisoformat(str(v).replace('Z','+00:00'))
        return d.astimezone(timezone.utc) if d.tzinfo is not None else None
    except (ValueError,TypeError,OverflowError):
        return None

def iso(d):
    return d.isoformat().replace('+00:00','Z')

def digest(obj):
    payload = {k:v for k,v in obj.items() if k != 'receipt_sha256'}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False,
          separators=(',',':'),allow_nan=False).encode()).hexdigest()

def _rankings(snapshot):
    raw = snapshot.get('payload',snapshot)
    return raw.get('rankings') if isinstance(raw,dict) else None

def _start(snapshot):
    payload = snapshot.get('payload') or {}
    return timestamp(snapshot.get('scheduled_start_utc') or payload.get('scheduled_start_utc'))

def _observed(e, lock):
    # Strictly require evidence availability and last edit not later than lock.
    for f in ('observed_at_utc','imported_at_utc','updated_at_utc'):
        t=timestamp(e.get(f))
        if t is None or t > lock:
            return False
    return True

def _score_fields(e, field_size):
    """Return observed early-speed normalisation, style; unknowns remain unknown."""
    speed=e.get('early_speed_index')
    style=str(e.get('running_style') or '').strip().casefold().replace('-','_').replace(' ','_')
    if speed is not None and (type(speed) not in (int,float) or not math.isfinite(speed) or not 0 <= speed <= 100):
        return None
    if style and style not in STYLES:
        return None
    pos=e.get('settling_position')
    if pos is not None and (type(pos) is not int or not 1 <= pos <= field_size):
        return None
    if speed is None and not style and pos is None:
        return None
    parts=[]
    if speed is not None:
        parts.append((speed/100, 0.60))
    if style:
        parts.append((STYLE_DEFAULT[style], 0.25))
    if pos is not None:
        parts.append(((field_size-pos)/max(1,field_size-1), 0.15))
    return round(sum(v*w for v,w in parts)/sum(w for _,w in parts),6), style or None

def _base(snapshot):
    return {'version':VERSION,'status':'ABSTAIN','reason':None,'mode':'OFFLINE_SANDBOX_RESEARCH_ONLY',
            'research_only':True,'promotion_approved':False,'production_model_unchanged':True,
            'database_writes':0,'odds_used_in_ranking':False,'calibrated_probability':False}

def audit(snapshot, evidence, *, now=None):
    """Audit and compute sandbox speed-map candidate; never edit inputs.

    Evidence is a JSON array of observations with horse, early_speed_index (0..100)
    and/or running_style and/or settling_position, source, observed_at_utc,
    imported_at_utc and updated_at_utc. All three timestamps must be <= lock.
    If complete coverage cannot be established, do not alter any ranks.
    """
    out=_base(snapshot)
    if not isinstance(snapshot,dict) or not isinstance(evidence,list):
        out['reason']='INVALID_INPUT'; return out
    rows=_rankings(snapshot)
    lock=timestamp(snapshot.get('created_at'))
    start=_start(snapshot)
    current=timestamp(now) if now is not None else datetime.now(timezone.utc)
    if not isinstance(rows,list) or len(rows)<2 or lock is None or start is None or current is None or not lock <= current < start:
        out['reason']='NOT_FROZEN_PRESTART_SNAPSHOT'; return out
    if not snapshot.get('race_date') or not snapshot.get('track') or snapshot.get('race_number') is None:
        out['reason']='MISSING_RACE_IDENTITY'; return out
    keys=[norm(r.get('horse')) for r in rows if isinstance(r,dict)]
    ranks=[r.get('rank') for r in rows if isinstance(r,dict)]
    if len(keys)!=len(rows) or not all(keys) or len(set(keys)) != len(keys) or any(type(r) is not int for r in ranks) or sorted(ranks)!=list(range(1,len(rows)+1)):
        out['reason']='INCOMPLETE_FROZEN_RANKINGS'; return out
    # Scan all candidate evidence; duplicates and late edits cannot be selected opportunistically.
    matches={k:[] for k in keys}
    diagnostics=Counter()
    for e in evidence:
        if not isinstance(e,dict):
            diagnostics['invalid_row']+=1;continue
        key=norm(e.get('horse'))
        if key not in matches:
            diagnostics['not_in_field']+=1;continue
        if not _observed(e,lock):
            diagnostics['late_or_unverifiable']+=1;continue
        if not str(e.get('source') or '').strip():
            diagnostics['missing_source']+=1;continue
        score=_score_fields(e,len(rows))
        if score is None:
            diagnostics['missing_or_invalid_speed_fields']+=1;continue
        matches[key].append((e,score))
    chosen={}
    for key,entries in matches.items():
        if len(entries)>1:
            diagnostics['ambiguous_duplicate_evidence']+=1
        if len(entries)==1:
            chosen[key]=entries[0]
    covered=len(chosen)
    out.update({'race_date':str(snapshot['race_date'])[:10],'track':snapshot['track'],
        'race_number':str(snapshot['race_number']),'lock_utc':iso(lock),'capture_utc':iso(current),
        'scheduled_start_utc':iso(start),'field_size':len(rows),'covered_runners':covered,
        'coverage_fraction':round(covered/len(rows),6),'excluded':dict(sorted(diagnostics.items())),
        'baseline': [{'horse':r['horse'],'rank':r['rank']} for r in sorted(rows,key=lambda r:r['rank'])],
        'source_audit':[], 'speed_map':[], 'research_rankings':[]})
    for r in sorted(rows,key=lambda x:x['rank']):
        k=norm(r['horse'])
        entry=chosen.get(k)
        out['source_audit'].append({'horse':r['horse'],'status':'ELIGIBLE' if entry else
          ('AMBIGUOUS' if len(matches[k])>1 else 'MISSING_OR_UNVERIFIED'),
          'source':entry[0]['source'] if entry else None})
    if covered != len(rows):
        out['reason']='INCOMPLETE_VERIFIED_SPEED_COVERAGE'
        out['receipt_sha256']=digest(out)
        return out
    # Field interaction: multiple committed leaders imply potential tempo pressure.
    ordered=sorted(rows,key=lambda x:x['rank'])
    strengths={norm(r['horse']):chosen[norm(r['horse'])][1][0] for r in ordered}
    lead_candidates=sum(v>=0.78 for v in strengths.values())
    high_tempo=lead_candidates>=3
    slow_tempo=lead_candidates<=1
    tempo='HIGH' if high_tempo else 'LOW' if slow_tempo else 'MODERATE'
    # Research-only, bounded 3% overlay; *not* probabilities or approved betting edges.
    effects={}
    for r in ordered:
        key=norm(r['horse']); speed=strengths[key]
        # pace-dynamic preference for more conserving profiles under competitive lead
        effect=(-0.03*(speed-0.5) if high_tempo else 0.03*(speed-0.5) if slow_tempo else 0.0)
        effects[key]=round(effect,6)
    # Ranking is a transparent, limited rank-position experiment, not a conversion
    # of ordinal rankings into calibrated ability measurements.
    research=sorted(ordered,key=lambda r:(r['rank']-effects[norm(r['horse'])]*len(rows),r['rank'],norm(r['horse'])))
    new_rank={norm(r['horse']):i+1 for i,r in enumerate(research)}
    out['status']='RESEARCH_ONLY';out['reason']=None
    out['tempo_scenario']=tempo;out['lead_candidates']=lead_candidates
    out['speed_map']=[{'horse':r['horse'],'baseline_rank':r['rank'],
        'speed_index_normalized':strengths[norm(r['horse'])],
        'running_style':chosen[norm(r['horse'])][1][1],
        'expected_early_speed_order':i+1,
        'pace_overlay':effects[norm(r['horse'])]} for i,r in enumerate(sorted(ordered,key=lambda r:(-strengths[norm(r['horse'])],r['rank'])),1)]
    out['research_rankings']=[{'horse':r['horse'],'rank':new_rank[norm(r['horse'])],
        'baseline_rank':r['rank']} for r in sorted(ordered,key=lambda r:new_rank[norm(r['horse'])])]
    out['note']='No barrier/track-bias assumption. No field adjustment without verified complete speed observations.'
    out['receipt_sha256']=digest(out)
    return out

def verify(receipt):
    if not isinstance(receipt,dict) or not isinstance(receipt.get('receipt_sha256'),str):
        return False
    try:
        return receipt['receipt_sha256']==digest(receipt)
    except (TypeError, ValueError):
        return False
