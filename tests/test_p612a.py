"""Tests for real FormFav trial_form badge bridge. No external services required."""
from copy import deepcopy
from stage295_p612.smoke import NOW, sample
from stage295_p612.shadow import attach_nonblocking, FIELD, stage273_sha
from stage295_p612.audit import audit_rows


def with_badge(detail='Placed in trial 15d ago', extras=None):
    p=sample(False)
    target=p['form_response_raw']['runners'][1]
    target.pop('trials', None)
    target['decorators']=[{'type':'trial_form','category':'fitness','sentiment':'+',
                           'detail':detail,'label':'Trial Form'},
                          {'type':'market_mover','category':'market','sentiment':'+',
                           'detail':'Fixed odds shortened 25%'}]
    if extras is not None:
        target['decorators'].extend(extras)
    p['form_response_sha256']=stage273_sha(p['form_response_raw'])
    p['stage273']['form_response_sha256']=p['form_response_sha256']
    e=p['stage273']['runners'][1]
    e['runner_evidence_sha256']=stage273_sha(target)
    e['trial_count']=0
    e['prelock_trial_count']=0
    e['trial_evidence']=[]
    return p

def score(p): return attach_nonblocking(p,clock=lambda:NOW)[FIELD]

def test_known_atlock_badge_creates_separate_unverified_research_forecast():
    r=score(with_badge())
    assert r['status']=='RESEARCH_BADGE_ASSISTED_FULL_FIELD'
    assert r['badge_assisted_runners']==['b']
    assert r['trial_assisted_runners']==['b']
    assert r['rankings'][1]['source']=='PROVIDER_AT_LOCK_TRIAL_BADGE_PROXY_UNQUANTIFIED'
    assert r['rankings'][1]['trial_n']==0
    assert r['promotion_eligible'] is False
    assert r['probabilities_calibrated'] is False
    assert r['badge_provider_publication_time_independently_verified'] is False
    assert r['badge_supports_official_trial_scoring'] is False

def test_win_claim_does_not_create_official_trial():
    r=score(with_badge('Won trial 8d ago'))
    assert r['status']=='RESEARCH_BADGE_ASSISTED_FULL_FIELD'
    assert r['rankings'][1]['trial_n']==0

def test_unsupported_language_abstains():
    assert score(with_badge('Excellent last trial'))['status']=='ABSTAIN_INCOMPLETE_TRIAL_EVIDENCE'

def test_too_old_badge_abstains():
    assert score(with_badge('Placed in trial 100d ago'))['status']=='ABSTAIN_INCOMPLETE_TRIAL_EVIDENCE'

def test_market_only_never_triggers():
    p=with_badge(); p['form_response_raw']['runners'][1]['decorators'][0]['type']='market_mover'
    p['form_response_sha256']=stage273_sha(p['form_response_raw'])
    p['stage273']['form_response_sha256']=p['form_response_sha256']
    p['stage273']['runners'][1]['runner_evidence_sha256']=stage273_sha(p['form_response_raw']['runners'][1])
    assert score(p)['status']=='ABSTAIN_INCOMPLETE_TRIAL_EVIDENCE'

def test_input_hash_mismatch_blocks_badge():
    p=with_badge();p['form_response_raw']['runners'][1]['decorators'][0]['detail']='Won trial 15d ago'
    assert score(p)['status']=='ABSTAIN_INVALID_TRIAL_PROVENANCE'

def test_odds_never_influence_badge_ranking():
    p=with_badge();p['odds_quotes']={'B':[{'win':100,'place':4}]}
    a=score(p)
    p['odds_quotes']={'B':[{'win':2,'place':1}]}
    assert a==score(p)

def test_input_not_mutated_and_no_other_engine_modified():
    p=with_badge();p['stage295_p611']={'status':'ABSTAIN_NO_FULL_FIELD_BASELINE'}
    original=deepcopy(p);r=attach_nonblocking(p,clock=lambda:NOW)
    assert p==original
    assert r['stage295_p611']==p['stage295_p611']

def test_original_structured_trial_path_unchanged():
    assert score(sample())['status']=='RESEARCH_TRIAL_ASSISTED_FULL_FIELD'

def test_mixed_trial_and_badge_prioritises_structured():
    p=sample()
    p['form_response_raw']['runners'][1]['decorators']=[{'type':'trial_form','category':'fitness','sentiment':'+','detail':'Placed in trial 3d ago'}]
    p['form_response_sha256']=stage273_sha(p['form_response_raw'])
    p['stage273']['form_response_sha256']=p['form_response_sha256']
    p['stage273']['runners'][1]['runner_evidence_sha256']=stage273_sha(p['form_response_raw']['runners'][1])
    assert score(p)['status']=='RESEARCH_TRIAL_ASSISTED_FULL_FIELD'

def test_audit_surfaces_badge_evidence():
    p=with_badge();p[FIELD]=score(p)
    row={'payload':p,'batch_id':'x','race_date':'2026-12-31','track':'Warrnambool','race_number':1,'created_at':NOW.isoformat()}
    r=audit_rows([row])
    assert r['statuses']=={'RESEARCH_BADGE_ASSISTED_FULL_FIELD':1}
    assert r['races'][0]['badge_assisted_runners']==['b']

def test_read_only_source_audit_surfaces_badge_not_scores():
    from stage295_p612.trial_audit import summarise
    p=with_badge()
    row={'payload':p,'batch_id':'a','race_date':'2026-12-31','track':'Warrnambool','race_number':1}
    original=deepcopy(row)
    out=summarise([row])
    assert row==original
    assert out['unranked_with_badge']==1
    assert out['races']==1 and out['active_runners']==2
    assert out['details'][0]['unranked'][0]['official_trial_result_verified'] is False
