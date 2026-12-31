from __future__ import annotations
import copy
from datetime import datetime, timezone
import importlib.util
from pathlib import Path
import pytest
from stage295_p615.smoke import sample
from stage295_p615.sectionals import (
    validate_splits, distance, extract, compare, evaluate, attach_nonblocking, FIELD)
from stage295_p615.source_probe import inspect
from stage295_p615.audit import audit_rows

NOW=lambda:datetime(2027,1,2,2,tzinfo=timezone.utc)

def form():return copy.deepcopy(sample())

def test_sample():
    result=evaluate(form(),clock=NOW)
    assert result['status']=='MEASURED_SECTIONALS_DESCRIPTIVE'
    assert result['predicted_winner'] is None
    assert result['distance_extension_model_active'] is False
    assert result['coverage']['runners_with_sectionals']==1
    assert result['coverage']['prior_runs_with_sectionals']==1
    assert result['horses'][0]['samples'][0]['last600_s']==36.0
    assert result['horses'][0]['samples'][0]['distance_delta_m']==300
    assert result['horses'][0]['distance_suitability_claim']=='NOT_ESTABLISHED'
    assert result['odds_used_for_scoring'] is False

@pytest.mark.parametrize('value,expected',[
    ('1200m',1200),(' 1700m ',1700),('800M',800),('1.2km',None),('1700',None),('none',None),('',None),(None,None),('1200 metres',None)])
def test_distance_parsing(value,expected):assert distance(value)==expected

@pytest.mark.parametrize('change,expected_reason',[
    (lambda s:s.update(distance='invalid'),'MISSING_VALID_RACE_DISTANCE'),
    (lambda s:s.update(splits=None),'NO_INDIVIDUAL_SPLITS'),
    (lambda s:s['splits'][0].update(mark='finish'),'INVALID_SPLIT_MARK_ORDER'),
    (lambda s:s['splits'][2].update(mark='700m'),'NON_200M_SPLIT_INTERVAL'),
    (lambda s:s['splits'][4].update(time=-0.1),'IMPLAUSIBLE_SPLIT_TIME'),
    (lambda s:s['splits'][0].update(time='12'),'IMPLAUSIBLE_SPLIT_TIME'),
    (lambda s:s['splits'][0].update(position=0),'INVALID_RUNNING_POSITION'),
    (lambda s:s.update(runTime=99.9),'SPLITS_RUN_TIME_MISMATCH'),
    (lambda s:s['splits'].pop(),'SPLITS_DO_NOT_REACH_FINISH'),
    (lambda s:s['splits'].append({'mark':'finish','time':12}),'INVALID_SPLIT_MARK_ORDER'),
])
def test_bad_splits(change,expected_reason):
    s=form()['form_response_raw']['runners'][0]['recentStarts'][0]
    change(s)
    assert validate_splits(s)[1]==expected_reason

def test_no_sectionals():
    p=form()
    for r in p['form_response_raw']['runners']:r.pop('recentStarts',None)
    result=evaluate(p,clock=NOW)
    assert result['status']=='ABSTAIN_NO_MEASURED_SECTIONALS'
    assert result['rankings']==[]
    assert result['coverage']['premium_runner_arrays']==0

@pytest.mark.parametrize('modification,error',[
 (lambda p:p.update(model_version='v1'),'NOT_FROZEN_PRODUCTION'),
 (lambda p:p['source_times'].update(form_response_received_utc='2027-01-03T01:00:00Z'),'FORM_NOT_PROVABLY_PRELOCK'),
 (lambda p:p['rankings'].append({'rank':3,'horse':'Sample A'}),'AMBIGUOUS_PRODUCTION_NAMES'),
 (lambda p:p['form_response_raw']['runners'][0].update(name='Bad'),'AMBIGUOUS_FORM_RUNNER'),
 (lambda p:p['form_response_raw']['runners'][0]['recentStarts'][0].update(date='2027-01-02'),None),
])
def test_evidence_gates(modification,error):
    p=form();modification(p)
    if error:
        with pytest.raises(ValueError,match=error):extract(p)
    else:
        r=extract(p)
        assert r['coverage']['prior_runs_with_sectionals']==0
        assert 'FUTURE_OR_SAME_DAY_START' in r['diagnostics']['samplea']['excluded_reasons']

def test_after_schedule_fails_closed():
    with pytest.raises(ValueError,match='P615_AFTER_SCHEDULE'):
        attach_nonblocking(form(),clock=lambda:datetime(2027,1,2,7,tzinfo=timezone.utc))

def test_existing_original_untouched():
    p=form();baseline=copy.deepcopy(p)
    out=attach_nonblocking(p,clock=NOW)
    assert p==baseline
    assert out[FIELD]['status']=='MEASURED_SECTIONALS_DESCRIPTIVE'
    assert {k:v for k,v in out.items() if k!=FIELD}==baseline
    assert attach_nonblocking(out,clock=NOW)==out

def test_real_peer_comparison_only():
    p=form()
    a=p['form_response_raw']['runners'][0]['recentStarts'][0]
    b=copy.deepcopy(a)
    b['splits'][-1]['time']=14.0
    b['runTime']=86.0
    p['form_response_raw']['runners'][1]['recentStarts']=[b]
    out=evaluate(p,clock=NOW)
    arow=out['horses'][0]['samples'][0]
    assert arow['observed_peer_count']==1
    assert arow['last600_advantage_s_vs_observed_peers']==2.0
    assert arow['distance_extension_is_supported'] is None
    assert out['rankings']==[]

def test_different_previous_races_not_joined():
    p=form()
    b=copy.deepcopy(p['form_response_raw']['runners'][0]['recentStarts'][0]);b['raceNumber']=5
    p['form_response_raw']['runners'][1]['recentStarts']=[b]
    out=evaluate(p,clock=NOW)
    assert all(x['samples'][0]['observed_peer_count']==0 for x in out['horses'])

def test_no_leader_sectionals_as_individual_splits():
    p=form();start=p['form_response_raw']['runners'][0]['recentStarts'][0]
    start.pop('splits');start['raceSectionals']={'leaderLast600':34.0}
    result=evaluate(p,clock=NOW)
    assert result['status']=='ABSTAIN_NO_MEASURED_SECTIONALS'


def test_unverified_start_not_backfilled():
    p=form();p['form_response_raw']['runners'][0]['recentStarts'][0]['date']='2027-01-03'
    result=evaluate(p,clock=NOW)
    assert result['status']=='ABSTAIN_NO_MEASURED_SECTIONALS'


def test_source_probe():
    raw=form()['form_response_raw'];x=inspect(raw)
    assert x['with_recentStarts_arrays']==2
    assert x['prior_starts_with_splits']==1
    for r in raw['runners']:r.pop('recentStarts',None)
    assert inspect(raw)['probable_formfav_tier']=='BELOW_PREMIUM_OR_NO_RECENTSTARTS'


def test_audit_rows():
    x=audit_rows([{'race_date':'2027-01-02','track':'Flemington','race_number':1,
                   'payload':{FIELD:{'status':'ABSTAIN_NO_MEASURED_SECTIONALS'}}},
                  {'race_date':'2026-12-31','track':'Warrnambool','race_number':1,'payload':{}}])
    assert x['races']==2
    assert x['statuses']=={'ABSTAIN_NO_MEASURED_SECTIONALS':1,'NOT_CAPTURED':1}


def _installer():
    path=Path(__file__).resolve().parents[1]/'install_p615.py'
    spec=importlib.util.spec_from_file_location('install_p615',path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module

def test_installer_idempotence():
    i=_installer()
    source="    # Preserve scheduled-start guard after P3 as well as after P2.7.\n"
    nav="names=['Overview (fast)','Partial-field research (P6.12B)']\n" + \
        "    if selected=='Partial-field research (P6.12B)':\n        pass\n"
    after=i.update((source,nav))
    assert 'attach_p615_shadow' in after[0]
    assert 'render_p615(secret)' in after[1]
    assert after==i.update(after)

def test_installer_anchor_failclosed():
    with pytest.raises(ValueError,match='PROSPECTIVE_ANCHOR'):_installer().update(('wrong','wrong'))
