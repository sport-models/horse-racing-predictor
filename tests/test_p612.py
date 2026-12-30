from datetime import datetime,timezone,timedelta
import pytest
from stage295_p612.smoke import NOW,sample
from stage295_p612.shadow import attach_nonblocking,calculate,FIELD,stage273_sha
from stage295_p612.audit import audit_rows
from install_p612 import check,install,ANCHOR,INSERT

def do(p):return attach_nonblocking(p,clock=lambda:NOW)

def test_trial_fills_one_missing():
    r=do(sample())[FIELD]
    assert r['status']=='RESEARCH_TRIAL_ASSISTED_FULL_FIELD'
    assert len(r['rankings'])==2
    assert r['trial_assisted_runners']==['b']
    assert r['promotion_eligible'] is False and r['probabilities_calibrated'] is False
    assert r['rankings'][1]['source']=='PROVIDER_TIMESTAMPED_TRIAL_PROXY'

def test_no_trial_abstains():
    r=do(sample(False))[FIELD]
    assert r['status']=='ABSTAIN_INCOMPLETE_TRIAL_EVIDENCE'
    assert r['unresolved_missing_runners'][0]['horse_key']=='b'

def test_no_mutation_existing():
    p=sample();p['stage295_p611']={'status':'ABSTAIN'}
    original=dict(p);new=do(p)
    assert p==original and new['stage295_p611']==p['stage295_p611']

def test_original_hash_mismatch_abstains():
    p=sample();p['form_response_raw']['runners'][1]['name']='Mismatch'
    assert do(p)[FIELD]['status']=='ABSTAIN_INVALID_TRIAL_PROVENANCE'

def test_unpublished_trial_abstains():
    p=sample()
    trial=p['form_response_raw']['runners'][1]['trials'][0]
    trial['publishedAt']=(NOW+timedelta(hours=2)).isoformat()
    p['form_response_sha256']=stage273_sha(p['form_response_raw'])
    p['stage273']['form_response_sha256']=p['form_response_sha256']
    e=p['stage273']['runners'][1]
    e['runner_evidence_sha256']=stage273_sha(p['form_response_raw']['runners'][1])
    e['trial_evidence'][0]['record_sha256']=stage273_sha(trial)
    assert do(p)[FIELD]['status']=='ABSTAIN_INCOMPLETE_TRIAL_EVIDENCE'

def test_no_quantified_result_abstains():
    p=sample();trial=p['form_response_raw']['runners'][1]['trials'][0]
    del trial['position'];p['form_response_sha256']=stage273_sha(p['form_response_raw'])
    p['stage273']['form_response_sha256']=p['form_response_sha256']
    e=p['stage273']['runners'][1];e['runner_evidence_sha256']=stage273_sha(p['form_response_raw']['runners'][1])
    e['trial_evidence'][0]['record_sha256']=stage273_sha(trial)
    assert do(p)[FIELD]['status']=='ABSTAIN_INCOMPLETE_TRIAL_EVIDENCE'

def test_full_field_no_fallback():
    p=sample();p['stage291']['full_field_comparison_available']=True
    assert do(p)[FIELD]['status']=='BASELINE_ALREADY_FULL_FIELD'

def test_unchanged_odds():
    p=sample();p['odds_quotes']={'B':[{'win':2.1}]}
    a=do(p)[FIELD]
    p['odds_quotes']={'B':[{'win':100.0}]}
    b=do(p)[FIELD]
    assert a==b

def test_reject_late():
    p=sample();p['scheduled_start_utc']=(NOW-timedelta(seconds=1)).isoformat()
    with pytest.raises(ValueError,match='P612_AFTER_SCHEDULE'):do(p)

def test_reject_duplicate():
    p=do(sample())
    with pytest.raises(ValueError,match='P612_ALREADY_ATTACHED'):do(p)

def test_unproven_time_fails_closed():
    p=sample();p['source_times']['form_response_received_utc']=(NOW+timedelta(seconds=1)).isoformat()
    with pytest.raises(ValueError,match='P612_INVALID_SOURCE_TIMES'):do(p)

def test_installer(tmp_path):
    source='def archive_locked_batch():\n'+ANCHOR+'    payload_sha256=1\n'
    (tmp_path/'v061_prospective.py').write_text(source)
    assert check(source)=='READY'
    assert install(tmp_path)=='INSTALLED'
    assert install(tmp_path)=='ALREADY_INSTALLED'
    assert INSERT in (tmp_path/'v061_prospective.py').read_text()
    assert (tmp_path/'v061_prospective.py.pre_p612.bak').read_text()==source

def test_installer_unknown_source_blocked():
    with pytest.raises(ValueError):check('def fake(): pass')

def test_audit_read_only():
    p=do(sample());r=audit_rows([{'payload':p,'batch_id':'a','race_date':'2026-12-30',
            'race_number':3,'track':'Bendigo','created_at':NOW.isoformat()}])
    assert r['statuses']=={'RESEARCH_TRIAL_ASSISTED_FULL_FIELD':1}

def test_does_not_use_random_or_results():
    p=sample();p['results']={'B':1}
    a=do(p)[FIELD]
    p['results']={'B':10}
    assert do(p)[FIELD]==a
