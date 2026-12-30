import importlib
import json
from datetime import datetime, timezone, timedelta
from pathlib import Path

import pytest

from stage295_p611.shadow import calculate, attach_nonblocking, FIELD
from stage295_p611.audit import audit_rows
from install_p611 import check, install, ANCHOR, INSERT

NOW=datetime(2026,12,30,1,0,tzinfo=timezone.utc)

def payload(opp=True,suit=True,pace=True):
    ranks=[{'horse':'A','rank':1,'score':10},{'horse':'B','rank':2,'score':9},{'horse':'C','rank':3,'score':8}]
    d={'model_version':'v0.2','rankings':ranks,
       'scheduled_start_utc':(NOW+timedelta(minutes=15)).isoformat(),
       'source_times':{'ranking_generated_utc':(NOW-timedelta(minutes=2)).isoformat()},
       'stage291':{'full_field_comparison_available':True,'ranking_entries':[
           {'horse':horse,'challenger_rank':i+1} for i,horse in enumerate(['A','B','C'])]}}
    if opp:d['stage295_p27']={'status':'FULL_FIELD','rankings':[
        {'horse':horse,'rating_index':v} for horse,v in [('A',1450),('B',1550),('C',1500)]]}
    if suit:d['stage295_p37']={'status':'FULL_FIELD','rankings':[
        {'horse':horse,'parts':{'distance':ds,'track':0,'condition':0,'weight_barrier':0,'pace':pc}}
        for horse,ds,pc in [('A',-3,-1),('B',3,1),('C',0,0)]]}
    return d

def clock():return NOW

def test_additive_receipt_complete():
    p=payload()
    saved=attach_nonblocking(p,clock=clock)
    assert FIELD not in p
    r=saved[FIELD]
    assert r['status']=='RESEARCH_SHADOW_READY'
    assert r['candidate_top1'] is not None
    assert r['selected_configuration']=='C4_OPPOSITION_SUITABILITY'
    assert len(r['full_field_rankings'])==3
    assert set(x['horse_key'] for x in r['full_field_rankings'])=={'a','b','c'}
    assert r['promotion_eligible'] is False
    assert r['odds_used_in_ranking'] is False
    assert r['probabilities_calibrated'] is False
    assert len(r['evidence_hash_sha256'])==64
    assert json.dumps(saved,allow_nan=False)

def test_does_not_touch_other_engines():
    p=payload();p['stage293']={'top1':'A'}
    saved=attach_nonblocking(p,clock=clock)
    for k in p:assert saved[k]==p[k]

def test_abstains_without_opposition():
    r=calculate(payload(opp=False),clock=clock)
    assert r['status']=='ABSTAIN_C4_COMPONENT_MISSING'
    assert r['candidate_top1'] is None
    assert r['selected_configuration'] is None
    assert r['alternatives']['C0_CHALLENGER']['top1']=='a'

def test_abstains_without_suitability():
    assert calculate(payload(suit=False),clock=clock)['status']=='ABSTAIN_C4_COMPONENT_MISSING'

def test_pace_not_needed_for_c4():
    p=payload();
    for row in p['stage295_p37']['rankings']:row['parts']['pace']=0
    r=calculate(p,clock=clock)
    assert r['status']=='RESEARCH_SHADOW_READY'
    assert 'C6_ALL' not in r['alternatives']

def test_invalid_challenger_abstains():
    p=payload();p['stage291']['full_field_comparison_available']=False
    assert calculate(p,clock=clock)['status']=='ABSTAIN_NO_FULL_FIELD_BASELINE'

def test_late_lock_rejected():
    p=payload();p['scheduled_start_utc']=(NOW-timedelta(seconds=1)).isoformat()
    with pytest.raises(ValueError,match='P6_SHADOW_AFTER_SCHEDULE'):attach_nonblocking(p,clock=clock)

def test_after_start_source_rejected():
    p=payload();p['source_times']['ranking_generated_utc']=(NOW+timedelta(seconds=5)).isoformat()
    with pytest.raises(ValueError,match='SOURCE_TIMESTAMP_INVALID'):attach_nonblocking(p,clock=clock)

def test_duplicate_receipt_rejected():
    p=attach_nonblocking(payload(),clock=clock)
    with pytest.raises(ValueError,match='SHADOW_ALREADY_EXISTS'):attach_nonblocking(p,clock=clock)

def test_odds_invariance():
    p=payload();p['odds_quotes']={'A':[{'bookmaker':'sportsbet','win':2,'place':1.2}]}
    first=calculate(p,clock=clock)
    p['odds_quotes']={'A':[{'bookmaker':'sportsbet','win':999,'place':200}]}
    second=calculate(p,clock=clock)
    assert first==second

def test_no_prelock_reconstruction_without_source():
    p=payload(); del p['source_times']
    with pytest.raises(ValueError,match='MISSING_TIME'):attach_nonblocking(p,clock=clock)

def test_installer_idempotent_and_backup(tmp_path):
    contents='def archive_locked_batch():\n    from stage295_p37.shadow import attach_suitability_nonblocking\n'+ANCHOR+'    payload_sha256 = 1\n'
    (tmp_path/'v061_prospective.py').write_text(contents)
    assert check(contents)=='READY'
    assert install(tmp_path).startswith('INSTALLED')
    assert install(tmp_path)=='ALREADY_INSTALLED'
    assert (tmp_path/'v061_prospective.py.pre_p611.bak').read_text()==contents
    assert INSERT in (tmp_path/'v061_prospective.py').read_text()

def test_installer_refuses_unknown_revision():
    with pytest.raises(ValueError,match='exactly one'):check('def archive_locked_batch(): pass')

def test_audit_of_unchanged_receipt():
    p=attach_nonblocking(payload(),clock=clock)
    r=audit_rows([{'payload':p,'batch_id':'batch','race_date':'2026-12-30',
                   'track':'Track','race_number':1,'created_at':(NOW+timedelta(seconds=1)).isoformat(),
                   'scheduled_start_utc':p['scheduled_start_utc']}])
    assert r['errors']==0
    assert r['statuses']=={'RESEARCH_SHADOW_READY':1}

def test_failclosed_on_invalid_scheduled_time():
    p=payload();p['scheduled_start_utc']='bad'
    with pytest.raises(ValueError):attach_nonblocking(p,clock=clock)

def test_no_mutation_hash_stable():
    p=payload();r1=calculate(p,clock=clock);r2=calculate(p,clock=clock)
    assert r1['evidence_hash_sha256']==r2['evidence_hash_sha256']
