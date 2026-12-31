"""P6.12 research-only trial assisted full-field *candidate*, pre-scheduled same-INSERT.

Never modifies Production, Challenger, Hybrid, P6.11, previous archives, or bets.
Only explicitly timestamped trial results from the exact original FormFav payload
are considered. Training/calibration not established; do not use as bets.
"""
from __future__ import annotations
from datetime import datetime, timezone
import hashlib
import json
import math
import re

FIELD = 'stage295_p612'
VERSION = 'P6.12A-trial-badge-bridge-v1'
TRIAL_FIELDS = ('trials', 'trialResults', 'officialTrials')
TRIAL_BADGE_MAX_DAYS = 90


def identity(value):
    return re.sub(r'[^a-z0-9]', '', str(value or '').casefold())


def time(value):
    if not isinstance(value, str):
        raise ValueError('MISSING_TIMESTAMP')
    try:
        t = datetime.fromisoformat(value.replace('Z','+00:00'))
    except ValueError as exc:
        raise ValueError('INVALID_TIMESTAMP') from exc
    if t.tzinfo is None or t.utcoffset() is None:
        raise ValueError('NAIVE_TIMESTAMP')
    return t.astimezone(timezone.utc)


def sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                separators=(',', ':'), allow_nan=False).encode('utf-8')).hexdigest()


def stage273_sha(value):
    # Stage 2.7.3 uses default=str for the exact FormFav raw runner payload.
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                  default=str, separators=(',', ':')).encode('utf-8')).hexdigest()


def receipt(status, reason, at, scheduled, rows=None, **data):
    return {'version':VERSION,'status':status,'reason':reason,
            'generated_at_utc':at.isoformat(),'scheduled_start_utc':scheduled.isoformat(),
            'research_only':True,'promotion_eligible':False,
            'probabilities_calibrated':False,'odds_used_in_ranking':False,
            'financial_roi':None,'production_modified':False,
            'existing_engines_modified':False,'confidence_label':'EXPLORATORY_UNCALIBRATED',
            'rankings':rows or [], **data}


def _runner_index(form):
    for node in (form, form.get('data')):
        if isinstance(node,dict) and isinstance(node.get('runners'),list):
            result={}
            for r in node['runners']:
                if not isinstance(r,dict):continue
                name=identity(r.get('name') or r.get('runnerName') or r.get('horseName'))
                if not name or name in result:
                    raise ValueError('AMBIGUOUS_FORM_RUNNER')
                result[name]=r
            return result
    raise ValueError('NO_ORIGINAL_RUNNERS')


def _trial_quality(runner, evidence, cutoff):
    """Provider timestamp-consistent trial finish percentile. No invented opponents."""
    accepted=[]; rejected=[]
    known={x.get('record_sha256') for x in evidence.get('trial_evidence',[])
           if x.get('status')=='VERIFIED_AT_SNAPSHOT'}
    for field in TRIAL_FIELDS:
        for trial in runner.get(field,[]) if isinstance(runner.get(field),list) else []:
            if not isinstance(trial,dict):continue
            if stage273_sha(trial) not in known:
                rejected.append('UNMATCHED_STAGE273_RECEIPT');continue
            if str(trial.get('eventType') or trial.get('type') or '').casefold() not in ('trial','jumpout','jump-out'):
                rejected.append('NOT_EXPLICIT_TRIAL');continue
            try:
                event=time(trial.get('trial_start_utc') or trial.get('trialStartUtc') or trial.get('startTime'))
                published=time(trial.get('published_at_utc') or trial.get('publishedAt') or trial.get('resultAvailableAt'))
                if not event <= published <= cutoff:
                    rejected.append('NOT_PRELOCK_PUBLISHED');continue
            except ValueError:
                rejected.append('MISSING_EVENT_PROVENANCE');continue
            # Do not assume unrecognised provider keys denote finishing position.
            pos=trial.get('position',trial.get('finishingPosition'))
            field_size=trial.get('fieldSize',trial.get('runners'))
            if type(pos)!=int or type(field_size)!=int or field_size<2 or not 1<=pos<=field_size:
                rejected.append('NO_QUANTIFIED_TRIAL_RESULT');continue
            accepted.append((field_size-pos)/(field_size-1))
    return accepted,rejected


def _trial_badge(runner):
    """At-lock FormFav trial_form badge: weak, unquantified provider evidence.

    A badge is not an official, timestamp-certified trial result. It must never
    be reported as a measured placing, time, margin or opposition strength.
    Ignore all market-related decorators completely.
    """
    import re
    items = runner.get('decorators')
    if not isinstance(items, list):
        return None
    qualified = []
    for badge in items:
        if not isinstance(badge, dict) or badge.get('type') != 'trial_form':
            continue
        if badge.get('category') != 'fitness' or badge.get('sentiment') != '+':
            continue
        description = str(badge.get('detail') or '').strip()
        match = re.fullmatch(r'(Placed in trial|Won trial) (\d{1,3})d ago', description, re.I)
        if not match:
            continue
        days = int(match.group(2))
        if days > TRIAL_BADGE_MAX_DAYS:
            continue
        qualified.append({'badge_type':'trial_form',
                          'provider_description':description,
                          'provider_relative_days':days,
                          'provider_claim':'WIN' if match.group(1).lower().startswith('won') else 'PLACED',
                          'qualifying_record_type':'AT_LOCK_PROVIDER_BADGE_NOT_OFFICIAL_TRIAL_RESULT',
                          'time_and_trial_result_independently_verified':False,
                          'record_sha256':stage273_sha(badge)})
    if not qualified:
        return None
    return sorted(qualified,key=lambda x:x['provider_relative_days'])[0]


def calculate(payload, *, clock=None):
    if not isinstance(payload,dict) or FIELD in payload:
        raise ValueError('INVALID_OR_DUPLICATE_P612')
    now = clock() if clock else datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError('NAIVE_CLOCK')
    now=now.astimezone(timezone.utc)
    scheduled=time(payload.get('scheduled_start_utc'))
    if now >= scheduled:
        raise ValueError('P612_AFTER_SCHEDULE')
    times=payload.get('source_times') or {}
    form_at=time(times.get('form_response_received_utc'))
    ranked_at=time(times.get('ranking_generated_utc'))
    if not form_at <= ranked_at <= now < scheduled:
        raise ValueError('P612_INVALID_SOURCE_TIMES')
    if payload.get('model_version')!='v0.2':
        raise ValueError('P612_WRONG_PRODUCTION_VERSION')
    original=payload.get('rankings')
    if not isinstance(original,list) or len(original)<2:
        raise ValueError('P612_NO_PRODUCTION_FIELD')
    field=[identity(r.get('horse')) for r in original]
    if not all(field) or len(field)!=len(set(field)):
        raise ValueError('P612_AMBIGUOUS_FIELD')
    if sorted(r.get('rank') for r in original)!=list(range(1,len(field)+1)):
        raise ValueError('P612_INVALID_PRODUCTION_RANKS')
    base=payload.get('stage291') or {}
    if base.get('full_field_comparison_available') is True:
        return receipt('BASELINE_ALREADY_FULL_FIELD','P6.11_HANDLES_FULL_FIELD',now,scheduled,
                       field_size=len(field),missing_runners=[],trial_assisted_runners=[])
    ranking_entries=base.get('ranking_entries') or []
    entries={}
    for r in ranking_entries:
        k=identity(r.get('horse_key') or r.get('horse'))
        if not k or k in entries:
            raise ValueError('P612_INVALID_CHALLENGER_IDS')
        entries[k]=r
    if set(entries)!=set(field):
        return receipt('ABSTAIN_CHALLENGER_FIELD_MISMATCH','CHALLENGER_RUNNER_IDS_DIFFER',now,scheduled,
                       field_size=len(field),missing_runners=[],trial_assisted_runners=[])
    missing=[k for k in field if type(entries[k].get('challenger_rank')) is not int]
    if not missing:
        return receipt('ABSTAIN_INVALID_CHALLENGER','UNRANKED_FLAG_BUT_NO_NULLS',now,scheduled,
                       field_size=len(field),missing_runners=[],trial_assisted_runners=[])
    fullform=payload.get('form_response_raw')
    stage273=payload.get('stage273') or {}
    if not isinstance(fullform,dict) or not isinstance(stage273,dict):
        return receipt('ABSTAIN_NO_TRIAL_PROVENANCE','NO_ORIGINAL_SOURCE_OR_STAGE273',now,scheduled,
                       field_size=len(field),missing_runners=missing,trial_assisted_runners=[])
    if stage273.get('form_response_sha256')!=payload.get('form_response_sha256') or stage273.get('form_received_utc')!=form_at.isoformat():
        # ISO string formatting varies across providers, so compare as timestamps after hash check.
        try:
            same = time(stage273['form_received_utc'])==form_at
        except (KeyError,ValueError):
            same=False
        if stage273.get('form_response_sha256')!=payload.get('form_response_sha256') or not same:
            return receipt('ABSTAIN_INVALID_TRIAL_PROVENANCE','STAGE273_RECEIPT_MISMATCH',now,scheduled,
                           field_size=len(field),missing_runners=missing,trial_assisted_runners=[])
    if stage273_sha(fullform)!=payload.get('form_response_sha256'):
        return receipt('ABSTAIN_INVALID_TRIAL_PROVENANCE','RAW_FORM_HASH_MISMATCH',now,scheduled,
                       field_size=len(field),missing_runners=missing,trial_assisted_runners=[])
    try:
        forms=_runner_index(fullform)
    except ValueError as exc:
        return receipt('ABSTAIN_INVALID_TRIAL_PROVENANCE',str(exc),now,scheduled,
                       field_size=len(field),missing_runners=missing,trial_assisted_runners=[])
    ev={}
    for r in stage273.get('runners') or []:
        k=identity(r.get('horse_key') or r.get('horse'))
        if not k or k in ev:
            raise ValueError('P612_DUPLICATE_STAGE273_RUNNER')
        ev[k]=r
    scored={}
    n=len(field)
    known_ranks=[entries[k].get('challenger_rank') for k in field if k not in missing]
    if any(type(r)!=int or not 1<=r<=n for r in known_ranks) or len(set(known_ranks))!=len(known_ranks):
        return receipt('ABSTAIN_INVALID_CHALLENGER','INVALID_EXISTING_RANKS',now,scheduled,
                       field_size=n,missing_runners=missing,trial_assisted_runners=[])
    for k in field:
        if k not in missing:
            scored[k]={'horse_key':k,'candidate_score':(n-entries[k]['challenger_rank'])/(n-1),
                       'source':'FROZEN_CHALLENGER_RANK','trial_n':0,
                       'confidence':'EXISTING_CHALLENGER_UNCALIBRATED'}
    unresolved=[];used=[]; rejected={};badge_used=[];badge_evidence={}
    for k in missing:
        if k not in ev or k not in forms or stage273_sha(forms[k])!=ev[k].get('runner_evidence_sha256'):
            unresolved.append({'horse_key':k,'reason':'MISSING_OR_UNVERIFIED_ORIGINAL_RUNNER'});continue
        if ev[k].get('starter_status')!='LISTED_AT_CAPTURE':
            unresolved.append({'horse_key':k,'reason':'NOT_ACTIVE_AT_CAPTURE'});continue
        quality,issues=_trial_quality(forms[k],ev[k],form_at)
        rejected[k]=issues
        if not quality:
            badge=_trial_badge(forms[k])
            if badge is None:
                unresolved.append({'horse_key':k,'reason':'NO_QUANTIFIED_TRIAL_OR_RECOGNISED_AT_LOCK_BADGE'});continue
            # Only a *small, uncalibrated, research-only* proxy. Badge claims
            # must never be mislabelled as official trial results or certified
            # ability against quantified opposition. No bookmaker information.
            proxy = 0.525 if badge['provider_claim']=='PLACED' else 0.55
            scored[k]={'horse_key':k,'candidate_score':proxy,
                       'source':'PROVIDER_AT_LOCK_TRIAL_BADGE_PROXY_UNQUANTIFIED',
                       'trial_n':0,'trial_badge':badge,
                       'confidence':'VERY_LOW_PROVIDER_BADGE_ONLY_UNCALIBRATED'}
            used.append(k);badge_used.append(k);badge_evidence[k]=badge
            continue
        # Conservative, preregistered heuristic. It is NOT a calibrated ability
        # estimate, nor a substitute for a verified trial-opponent-strength model.
        average=sum(quality)/len(quality)
        proxy=.5+.15*(average-.5)
        scored[k]={'horse_key':k,'candidate_score':proxy,'source':'PROVIDER_TIMESTAMPED_TRIAL_PROXY',
                   'trial_n':len(quality),'trial_percentile_mean':average,
                   'confidence':'LOW_UNCALIBRATED_TRIAL_ONLY'}
        used.append(k)
    metadata={'field_size':n,'missing_runners':missing,
              'trial_assisted_runners':used,'badge_assisted_runners':badge_used,
              'badge_evidence_by_horse':badge_evidence,'unresolved_missing_runners':unresolved,
              'rejected_trial_reason_by_horse':rejected,
              'ranking_policy':'FROZEN_CHALLENGER_PLUS_UNCALIBRATED_TRIAL_OR_BADGE_PROXY',
              'badge_supports_official_trial_scoring':False,
              'badge_provider_publication_time_independently_verified':False,
              'trial_evidence_independently_certified':False,
              'source_digest_sha256':sha({'form_response_sha256':payload.get('form_response_sha256'),
                                           'stage273':stage273,'stage291':base})}
    if unresolved:
        return receipt('ABSTAIN_INCOMPLETE_TRIAL_EVIDENCE','ONE_OR_MORE_UNRANKED_RUNNERS_NO_QUALIFYING_TRIAL',
                       now,scheduled,**metadata)
    if len(scored)!=n:
        raise ValueError('P612_INTERNAL_FIELD_MISMATCH')
    ranked=sorted(scored,key=lambda k:(-scored[k]['candidate_score'],
                                      original[field.index(k)]['rank'], k))
    rows=[]
    for idx,k in enumerate(ranked,1):
        rows.append({'horse_key':k,'rank':idx,**scored[k]})
    if datetime.now(timezone.utc)>=scheduled and clock is None:
        raise ValueError('P612_FINISHED_AFTER_SCHEDULE')
    return receipt('RESEARCH_BADGE_ASSISTED_FULL_FIELD' if badge_used else 'RESEARCH_TRIAL_ASSISTED_FULL_FIELD',
                   'UNCALIBRATED_BADGE_PROXY_NOT_FOR_BETTING' if badge_used else 'EXPLORATORY_NOT_FOR_BETTING',
                   now,scheduled,rows,top1=ranked[0],top3=ranked[:3],**metadata)


def attach_nonblocking(payload, *, clock=None):
    if FIELD in payload:
        raise ValueError('P612_ALREADY_ATTACHED')
    out=dict(payload)
    try:
        out[FIELD]=calculate(out,clock=clock)
    except ValueError as exc:
        if str(exc) in ('P612_AFTER_SCHEDULE','P612_FINISHED_AFTER_SCHEDULE',
                        'P612_INVALID_SOURCE_TIMES','MISSING_TIMESTAMP','NAIVE_TIMESTAMP',
                        'INVALID_TIMESTAMP','NAIVE_CLOCK'):
            raise
        now=clock() if clock else datetime.now(timezone.utc)
        schedule=time(payload.get('scheduled_start_utc'))
        if now>=schedule:
            raise ValueError('P612_AFTER_SCHEDULE') from exc
        out[FIELD]=receipt('ABSTAIN_RESEARCH_ERROR',type(exc).__name__,now,schedule)
    except Exception as exc:
        now=clock() if clock else datetime.now(timezone.utc)
        schedule=time(payload.get('scheduled_start_utc'))
        if now>=schedule:
            raise ValueError('P612_AFTER_SCHEDULE') from exc
        out[FIELD]=receipt('ABSTAIN_RESEARCH_ERROR',type(exc).__name__,now,schedule)
    return out
