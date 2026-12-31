"""P6.14: strictly pre-lock, opponent-relative *measured* sectional evidence.

The current FormFav /v1/form archive contains no actual sectional split records.
Only the explicit, timestamped schema below may supply split times. We never
convert speedMap, last20Starts, or finishing position into fictional splits.
"""
from __future__ import annotations
from datetime import datetime, timezone
from math import isfinite
from collections import defaultdict
import hashlib, json, re

SCHEMA = 'P614_SECTIONAL_V1'

def _time(v):
    if not isinstance(v,str):raise ValueError('MISSING_SECTIONAL_TIME')
    try:d=datetime.fromisoformat(v.replace('Z','+00:00'))
    except ValueError as exc:raise ValueError('INVALID_SECTIONAL_TIME') from exc
    if d.tzinfo is None or d.utcoffset() is None:raise ValueError('NAIVE_SECTIONAL_TIME')
    return d.astimezone(timezone.utc)

def _number(v,low,high):
    if type(v) not in (int,float) or not isfinite(v) or not low<=v<=high:
        raise ValueError('INVALID_SECTIONAL_NUMBER')
    return float(v)

def _key(v):return re.sub(r'[^a-z0-9]','',str(v or '').casefold())

def fingerprint(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()

def validate(records, *, cutoff_utc, runner_keys):
    """Validate *observed* historical runner splits, never re-create them.

    Required record: {schema,horse_key,race_id,race_date_utc,published_at_utc,
    source,source_record_id,race_distance_m,finish_position,field_size,
    segments:[{segment_number,distance_m,seconds},...]}.
    No implied distance, assumed place terms, inferred opponents or missing splits.
    At least two segments must cover the exact historical race distance.
    """
    cutoff=_time(cutoff_utc) if isinstance(cutoff_utc,str) else cutoff_utc
    if cutoff.tzinfo is None:raise ValueError('NAIVE_CUTOFF')
    cutoff=cutoff.astimezone(timezone.utc)
    if not isinstance(records,list):raise ValueError('SECTIONAL_DATA_NOT_LIST')
    accepted=[];rejected=[];seen=set()
    for idx,raw in enumerate(records):
        try:
            if not isinstance(raw,dict) or raw.get('schema')!=SCHEMA:raise ValueError('BAD_SECTIONAL_SCHEMA')
            k=_key(raw.get('horse_key'))
            if not k or k not in runner_keys:raise ValueError('HORSE_NOT_IN_TARGET_FIELD')
            race=str(raw.get('race_id') or '').strip()
            source=str(raw.get('source') or '').strip()
            rid=str(raw.get('source_record_id') or '').strip()
            if not race or not source or not rid:raise ValueError('MISSING_SECTIONAL_PROVENANCE')
            if (source,rid) in seen:raise ValueError('DUPLICATE_SECTIONAL_RECORD')
            run=_time(raw.get('race_date_utc'));publication=_time(raw.get('published_at_utc'))
            if not run<=publication<=cutoff:raise ValueError('SECTIONAL_FUTURE_OR_POSTLOCK')
            distance=_number(raw.get('race_distance_m'),400,5000)
            pos=raw.get('finish_position');field=raw.get('field_size')
            if type(pos)!=int or type(field)!=int or not 1<=pos<=field<=30:raise ValueError('INVALID_PRIOR_FINISH')
            segments=raw.get('segments')
            if not isinstance(segments,list) or len(segments)<2 or len(segments)>30:raise ValueError('INVALID_SEGMENT_COUNT')
            pieces=[]
            for n,s in enumerate(segments,1):
                if not isinstance(s,dict) or s.get('segment_number')!=n:raise ValueError('SEGMENTS_NOT_ORDERED')
                meters=_number(s.get('distance_m'),50,600)
                seconds=_number(s.get('seconds'),2,150)
                meters_per_second=meters/seconds
                if not 8<=meters_per_second<=25:raise ValueError('IMPLAUSIBLE_SECTIONAL_SPEED')
                pieces.append((meters,seconds))
            if abs(sum(x for x,_ in pieces)-distance)>1e-6:raise ValueError('INCOMPLETE_SECTIONAL_DISTANCE')
            accepted.append({'horse_key':k,'race_id':race,'race_distance_m':distance,
               'finish_position':pos,'field_size':field,'source':source,'source_record_id':rid,
               'published_at_utc':publication.isoformat(), 'segments':pieces,
               'record_sha256':fingerprint(raw)})
            seen.add((source,rid))
        except (ValueError,TypeError,KeyError) as exc:
            rejected.append({'index':idx,'reason':str(exc) if isinstance(exc,ValueError) else 'INVALID_SECTIONAL_RECORD'})
    return {'accepted':accepted,'rejected':rejected,'input_count':len(records),
        'accepted_count':len(accepted),'rejected_count':len(rejected)}

def opponent_relative(accepted):
    """Compare *matching segment distances* within each witnessed past race.

    A standalone split cannot be certified as the fastest against unknown horses.
    At least two distinct competitors with complete splits in that same race
    must exist. Positional/extension inference remains a separate hypothesis.
    """
    groups=defaultdict(list)
    for row in accepted:groups[row['race_id']].append(row)
    relative=[];unmatched=[]
    for race,rows in groups.items():
        if len({r['horse_key'] for r in rows})<2:
            unmatched.extend({'horse_key':r['horse_key'],'race_id':race,'reason':'NO_COMPARABLE_OPPONENT_SPLITS'} for r in rows)
            continue
        # Match the recorded whole-race split segmentation precisely.
        byshape=defaultdict(list)
        for r in rows:byshape[tuple(x[0] for x in r['segments'])].append(r)
        for group in byshape.values():
            if len({r['horse_key'] for r in group})<2:
                unmatched.extend({'horse_key':r['horse_key'],'race_id':race,'reason':'UNMATCHED_SPLIT_SEGMENTATION'} for r in group)
                continue
            for r in group:
                segments=[]
                for i,(meters,seconds) in enumerate(r['segments']):
                    mine=meters/seconds
                    competitors=[c['segments'][i][0]/c['segments'][i][1] for c in group if c['horse_key']!=r['horse_key']]
                    # Positive means runner's measured sectional was faster.
                    edge=mine/(sum(competitors)/len(competitors))-1
                    segments.append({'segment_number':i+1,'distance_m':meters,'mps':round(mine,6),
                         'relative_speed_edge':round(edge,6),'opponents_compared':len(competitors)})
                relative.append({'horse_key':r['horse_key'],'race_id':race,
                                 'race_distance_m':r['race_distance_m'],
                                 'finish_position':r['finish_position'],
                                 'segments':segments})
    return {'relative_runs':relative,'unmatched':unmatched}

def distance_hypothesis(relative_runs, target_distance_m):
    """Observations only: insufficient evidence is NOT evidence of stamina.

    This model deliberately does not generate a longer-distance *score* until
    independently validated rules and multiple comparable race observations
    exist. Preserves the second/third split observation as testable metadata.
    """
    byhorse=defaultdict(list)
    for r in relative_runs:byhorse[r['horse_key']].append(r)
    out={}
    for horse,rows in byhorse.items():
        middles=[]
        for r in rows:
            parts=r['segments']; selection=parts[1:-1] if len(parts)>2 else parts[1:]
            if selection:middles.append(sum(x['relative_speed_edge'] for x in selection)/len(selection))
        out[horse]={'status':'UNVALIDATED_DISTANCE_HYPOTHESIS',
             'prior_comparable_runs':len(rows),'middle_sectional_relative_edges':middles,
             'target_distance_m':target_distance_m,'distance_extension_rating':None,
             'reason':'NO_VALIDATED_DISTANCE_EXTENSION_MAPPING'}
    return out
