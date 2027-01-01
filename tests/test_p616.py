import copy
import io
import json
from datetime import datetime,timezone
from pathlib import Path
from unittest.mock import Mock
import pytest
from stage295_p616 import readiness,connection,audit
from stage295_p615.sectionals import FIELD as P615

UTC=timezone.utc
CLOCK=lambda:datetime(2027,1,1,1,0,tzinfo=UTC)

def start(*,valid=True, day='2026-12-20'):
    split=[{'mark':f'{m}m','time':12.0,'position':i+1} for i,m in enumerate(range(1200,0,-200))]
    split.append({'mark':'finish','time':12.0,'position':3})
    return {'date':day,'track':'Flemington','raceNumber':2,'distance':'1400m','splits':split} if valid else {'date':day,'track':'Flemington','raceNumber':2,'distance':'1400m'}

def form(starts=None):
    return {'date':'2027-01-01','raceNumber':2,
       'runners':[{'name':'Horse A','scratched':False,'recentStarts':starts if starts is not None else []},
                  {'name':'Horse B','scratched':False}]}

def payload(f=None):
    return {'model_version':'v0.2','race_date':'2027-01-01',
        'scheduled_start_utc':'2027-01-01T04:00:00+00:00',
        'source_times':{'form_response_received_utc':'2027-01-01T00:00:00Z',
                        'ranking_generated_utc':'2027-01-01T00:01:00Z'},
        'form_response_raw':f or form([start()]),
        'form_response_sha256':'fake-archive-sha',
        'rankings':[{'horse':'Horse A','rank':1},{'horse':'Horse B','rank':2}],
        P615:{'coverage':{'prior_runs_with_sectionals':1}}}

@pytest.mark.parametrize('variant',('none','empty','good'))
def test_form_access_signals(variant):
    f=form([start()] if variant=='good' else [])
    if variant=='none':f['runners'][0].pop('recentStarts')
    result=readiness.inspect_form(f,race_date='2027-01-01')
    assert result['active_runners']==2
    assert result['prior_starts_with_valid_splits']==(1 if variant=='good' else 0)

@pytest.mark.parametrize('broken',('dup','no_names','wrong_list','invalid_payload'))
def test_fail_closed_invalid_form(broken):
    f=form()
    if broken=='dup':f['runners'][1]['name']='Horse A'
    if broken=='no_names':f['runners'][1].pop('name')
    if broken=='wrong_list':f['runners']='not-list'
    if broken=='invalid_payload':f=None
    with pytest.raises(ValueError):readiness.inspect_form(f)

@pytest.mark.parametrize('event_day',('2027-01-01','2027-01-02'))
def test_same_day_and_future_not_used(event_day):
    f=form([start(day=event_day)])
    r=readiness.inspect_form(f,race_date='2027-01-01')
    assert r['prior_starts_with_valid_splits']==0
    assert r['coverage_by_runner'][0]['issues']['NOT_A_PRIOR_START']==1

def test_measured_split_validation():
    report=readiness.inspect_form(form([start()]),race_date='2027-01-01')
    assert report['runners_with_valid_prior_splits']==1
    assert report['provider_access_signal']=='RECENTSTARTS_PRESENT_WITH_SECTIONALS'

def test_no_split_is_not_measured():
    report=readiness.inspect_form(form([start(valid=False)]))
    assert report['runners_with_valid_prior_splits']==0
    assert report['runners_with_recentStarts_arrays']==1

def test_no_sectionals_is_not_a_failure():
    r=readiness.calculate(payload(form([])),clock=CLOCK)
    assert r['status']=='SOURCE_SECTIONALS_UNAVAILABLE'
    assert r['rankings']==[]
    assert r['external_provider_calls']==0

def test_capture_provenance_and_no_side_effects():
    original=payload();before=copy.deepcopy(original)
    result=readiness.attach_nonblocking(original,clock=CLOCK)
    assert original==before
    assert 'stage295_p616' not in original
    receipt=result['stage295_p616']
    assert receipt['status']=='SOURCE_MEASURED_SECTIONALS_AVAILABLE'
    assert receipt['production_modified'] is False
    assert receipt['database_reads']==0
    assert receipt['database_writes']==0
    assert receipt['odds_used_for_ranking'] is False
    assert receipt['provider_tier_independently_confirmed'] is False

def test_idempotence():
    first=readiness.attach_nonblocking(payload(),clock=CLOCK)
    assert readiness.attach_nonblocking(first,clock=CLOCK)==first

@pytest.mark.parametrize('clock',[
    lambda:datetime(2027,1,1,5,tzinfo=UTC),
    lambda:datetime(2026,12,31,21,tzinfo=UTC),
])
def test_prelock_guard(clock):
    with pytest.raises(ValueError):readiness.calculate(payload(),clock=clock)

def test_naive_clock():
    with pytest.raises(ValueError):readiness.attach_nonblocking(payload(),clock=lambda:datetime(2027,1,1,1))

def test_bad_source_receipt_abstains():
    p=payload();p['form_response_raw']={'runners':'bad'}
    assert readiness.attach_nonblocking(p,clock=CLOCK)['stage295_p616']['status']=='ABSTAIN_INVALID_SOURCE'

def test_error_does_not_expose_credentials():
    p=payload();p['form_response_raw']={'runners':[{'name':'a'},{'name':'a'}]}
    x=readiness.attach_nonblocking(p,clock=CLOCK)['stage295_p616']
    assert x['status']=='ABSTAIN_INVALID_SOURCE'
    assert 'secret' not in str(x)

def test_scratched_ignored():
    f=form();f['runners'].append({'name':'Horse C','scratched':True})
    assert readiness.inspect_form(f)['active_runners']==2

def test_form_does_not_echo_names():
    x=readiness.inspect_form(form())
    assert 'Horse A' not in json.dumps(x)

class Response:
    def __init__(self,data):self.data=data;self.headers={'X-RateLimit-Remaining-Day':'234'}
    def json(self):return self.data
    def raise_for_status(self):return None


def test_explicit_network_probe_exact_one_request():
    calls=[]
    def get(*args,**kwargs):calls.append((args,kwargs));return Response(form([]))
    r=connection.request_form(api_key='test_faked_secure_key',race_date='2027-01-01',track='flemington',race=2,now=CLOCK(),request_get=get)
    assert r['request_count']==1
    assert len(calls)==1
    assert calls[0][1]['headers']['X-API-Key']=='test_faked_secure_key'
    assert 'test_faked_secure_key' not in json.dumps(r)
    assert r['no_archival_side_effect'] is True

@pytest.mark.parametrize('invalid',('Flemington','/evil','https://test','flemington?q',''))
def test_bad_track_slug(invalid):
    with pytest.raises(ValueError):connection.request_form(api_key='long_test_key_here',race_date='2027-01-01',track=invalid,race=1,now=CLOCK(),request_get=lambda *a,**k:None)

@pytest.mark.parametrize('when',('2026-12-31','2027-01-12'))
def test_no_historical_or_far_future_probe(when):
    with pytest.raises(ValueError):connection.request_form(api_key='long_test_key_here',race_date=when,track='flemington',race=1,now=CLOCK(),request_get=lambda *a,**k:None)

@pytest.mark.parametrize('n',(0,21,'1'))
def test_bad_race_number(n):
    with pytest.raises(ValueError):connection.request_form(api_key='long_test_key_here',race_date='2027-01-01',track='flemington',race=n,now=CLOCK(),request_get=lambda *a,**k:None)

def test_bad_identity_response():
    f=form([]);f['raceNumber']=3
    with pytest.raises(ValueError):connection.request_form(api_key='long_test_key_here',race_date='2027-01-01',track='flemington',race=2,now=CLOCK(),request_get=lambda *a,**k:Response(f))

def test_audit_nonbackfill():
    rows=[{'race_date':'2026-12-31','track':'Gosford','race_number':1,'payload':{}},
          {'race_date':'2027-01-01','track':'Gosford','race_number':2,'payload':{'stage295_p616':{'status':'SOURCE_SECTIONALS_UNAVAILABLE','coverage':{'provider_access_signal':'NO_PREMIUM_RECENTSTARTS_IN_RESPONSE'}}}}]
    x=audit.summarize(rows)
    assert x['statuses']=={'NOT_CAPTURED':1,'SOURCE_SECTIONALS_UNAVAILABLE':1}
    assert x['read_only'] is True

def test_installer_idempotence():
    from install_p616 import update, ANCHOR, NAV_ANCHOR, LABEL_ANCHOR
    src='payload = attach_p615_shadow(payload)\n'+ANCHOR
    nav="names=['Overview (fast)',"+LABEL_ANCHOR+"]\n"+NAV_ANCHOR+'        pass\n'
    first=update(src,nav)
    assert first==update(*first)
    assert 'payload = attach_p616(payload)' in first[0]

