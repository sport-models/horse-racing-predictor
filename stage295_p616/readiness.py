"""P6.16: inspect the EXISTING at-lock FormFav response, without a new API call.

This does not obtain a Premium entitlement. FormFav filters recentStarts by tier.
It is not evidence that any observed sectionals will predict today's winner.
"""
from __future__ import annotations
from datetime import datetime, timezone
from hashlib import sha256
import json
from stage295_p615.sectionals import iso, norm, validate_splits, FIELD as P615_FIELD

VERSION='P6.16-provider-readiness-v1'
FIELD='stage295_p616'


def inspect_form(form, *, race_date=None):
    if not isinstance(form, dict) or not isinstance(form.get('runners'), list):
        raise ValueError('INVALID_FORM_PAYLOAD')
    active=[r for r in form['runners'] if isinstance(r,dict) and r.get('scratched') is not True]
    names=[norm(r.get('name') or r.get('runnerName') or r.get('horseName')) for r in active]
    if not all(names) or len(names)!=len(set(names)):
        raise ValueError('AMBIGUOUS_RUNNERS')
    total=len(active); with_arrays=0; with_splits=0; valid_horses=0; valid_starts=0
    diagnostics=[]
    for k,r in zip(names,active):
        starts=r.get('recentStarts')
        valid=0; raw_splits=0; reasons={}
        if isinstance(starts,list):
            with_arrays+=1
            for st in starts:
                if not isinstance(st,dict):
                    reasons['INVALID_START']=reasons.get('INVALID_START',0)+1
                    continue
                if isinstance(st.get('splits'),list) and st.get('splits'): raw_splits+=1
                evaluated,why=validate_splits(st)
                # The schema is validated, but the pre-race prior-start cutoff is
                # ultimately enforced by P6.15.extract during the actual lock.
                if why:reasons[why]=reasons.get(why,0)+1
                else:
                    from datetime import date
                    try: prior=date.fromisoformat(st['date'])
                    except (KeyError,ValueError,TypeError):
                        reasons['MISSING_START_DATE']=reasons.get('MISSING_START_DATE',0)+1;continue
                    if race_date is not None and prior>=date.fromisoformat(str(race_date)):
                        reasons['NOT_A_PRIOR_START']=reasons.get('NOT_A_PRIOR_START',0)+1;continue
                    valid+=1
        else:
            reasons['PREMIUM_RECENTSTARTS_OMITTED' if starts is None else 'INVALID_RECENTSTARTS']=1
        if raw_splits:with_splits+=1
        if valid:valid_horses+=1
        valid_starts+=valid
        diagnostics.append({'horse_key':k,'recentStarts_array':isinstance(starts,list),
                            'has_raw_split_records':raw_splits>0,
                            'validated_prior_splits':valid,
                            'issues':reasons})
    return {'active_runners':total,'runners_with_recentStarts_arrays':with_arrays,
            'runners_with_any_raw_splits':with_splits,
            'runners_with_valid_prior_splits':valid_horses,
            'prior_starts_with_valid_splits':valid_starts,
            'provider_access_signal':('NO_PREMIUM_RECENTSTARTS_IN_RESPONSE' if not with_arrays
                else 'RECENTSTARTS_PRESENT_WITH_SECTIONALS' if valid_starts
                else 'RECENTSTARTS_PRESENT_NO_VALID_SECTIONALS'),
            'coverage_by_runner':diagnostics}


def calculate(payload, *, clock=None):
    if not isinstance(payload,dict) or payload.get('model_version')!='v0.2':
        raise ValueError('NOT_FROZEN_PRODUCTION')
    now=clock() if clock else datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:raise ValueError('NAIVE_CLOCK')
    now=now.astimezone(timezone.utc)
    start=iso(payload.get('scheduled_start_utc'))
    received=iso((payload.get('source_times') or {}).get('form_response_received_utc'))
    generated=iso((payload.get('source_times') or {}).get('ranking_generated_utc'))
    if not received<=generated<=now<start:raise ValueError('INVALID_PRELOCK_TIMELINE')
    form=payload.get('form_response_raw')
    report=inspect_form(form,race_date=payload.get('race_date'))
    # Do not equate presence of recentStarts with measured 200m timing coverage.
    measured=payload.get(P615_FIELD) or {}
    p615_coverage=measured.get('coverage') or {}
    status='SOURCE_MEASURED_SECTIONALS_AVAILABLE' if report['prior_starts_with_valid_splits'] else 'SOURCE_SECTIONALS_UNAVAILABLE'
    source_digest=sha256(json.dumps(form,sort_keys=True,ensure_ascii=False,default=str,separators=(',',':')).encode()).hexdigest()
    return {'version':VERSION,'status':status,'captured_at_utc':now.isoformat(),
            'scheduled_start_utc':start.isoformat(),'research_only':True,
            'ranking_generated':False,'rankings':[], 'betting_decision':None,
            'odds_used_for_ranking':False,'production_modified':False,
            'external_provider_calls':0, 'database_reads':0, 'database_writes':0,
            'source':'SAME_FROZEN_FORMFAV_RESPONSE',
            'source_response_sha256':payload.get('form_response_sha256'),
            'source_digest_sha256':source_digest,
            'coverage':{k:v for k,v in report.items() if k!='coverage_by_runner'},
            'coverage_by_runner':report['coverage_by_runner'],
            'p615_reported_coverage':p615_coverage,
            'provider_tier_independently_confirmed':False,
            'external_historical_sectional_feed_connected':False,
            'note':'FormFav recentStarts is Premium-gated. No licence or Premium access was changed by this release.'}


def attach_nonblocking(payload, *, clock=None):
    if FIELD in payload:return payload
    out=dict(payload)
    try:out[FIELD]=calculate(out,clock=clock)
    except ValueError as exc:
        if str(exc) in ('NAIVE_CLOCK','INVALID_PRELOCK_TIMELINE','MISSING_AWARE_TIMESTAMP','NAIVE_TIMESTAMP','INVALID_TIMESTAMP'):
            raise
        out[FIELD]={'version':VERSION,'status':'ABSTAIN_INVALID_SOURCE','reason':str(exc),
                    'research_only':True,'rankings':[],'production_modified':False}
    except Exception as exc:
        out[FIELD]={'version':VERSION,'status':'ABSTAIN_RESEARCH_ERROR','reason':type(exc).__name__,
                    'research_only':True,'rankings':[],'production_modified':False}
    return out
