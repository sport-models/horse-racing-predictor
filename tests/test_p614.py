import copy,importlib.util,json,sys
from datetime import datetime,timezone,timedelta
from pathlib import Path
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from stage295_p614 import pace,sectionals,shadow,audit
import install_p614

NOW=datetime(2027,1,1,0,0,tzinfo=timezone.utc)

def runner(name,idx,style='P',speed=6):
    return {'name':name,'scratched':False,'speedMap':{
      'runningStyle':style,'earlySpeedIndex':speed,'settlingPosition':idx}}

def payload(n=3,blank=False):
    names=['Horse A','Horse B','Horse C'][:n]
    raw=[runner(name,i, ['L','P','B'][i],8-i) for i,name in enumerate(names)]
    if blank:raw[-1].pop('speedMap')
    return {'model_version':'v0.2','scheduled_start_utc':(NOW+timedelta(hours=2)).isoformat(),
       'source_times':{'form_response_received_utc':(NOW-timedelta(minutes=2)).isoformat(),
                       'ranking_generated_utc':(NOW-timedelta(minutes=1)).isoformat()},
       'form_response_sha256':'frozen_digest','race_date':'2027-01-01','track':'Example',
       'race_number':1,'form_response_raw':{'runners':raw,'distance':'1700m'},
       'rankings':[{'horse':n,'rank':i+1} for i,n in enumerate(names)],
       'stage291':{'ranking_entries':[{'horse':n,'horse_key':pace.key(n),
                   'challenger_rank':i+1 if i!=2 else None} for i,n in enumerate(names)]}}

def sectional(horse='Horse A',race_id='previous',rid='a',race_day=-8,published_day=-7,secs=(12.5,12.1,12.7)):
    return {'schema':sectionals.SCHEMA,'horse_key':pace.key(horse),
            'race_id':race_id,'race_date_utc':(NOW+timedelta(days=race_day)).isoformat(),
            'published_at_utc':(NOW+timedelta(days=published_day)).isoformat(),
            'source':'OfficialProbe','source_record_id':rid,
            'race_distance_m':600,'finish_position':3,'field_size':8,
            'segments':[{'segment_number':i+1,'distance_m':200,'seconds':s} for i,s in enumerate(secs)]}

@pytest.mark.parametrize('txt,expected', [('Horse A','horsea'),('A-B','ab'),('A B','ab'),('', '')])
def test_keys(txt,expected):assert pace.key(txt)==expected

def test_parse():
    found=pace.parse(payload()['form_response_raw'],payload()['rankings'])
    assert found['horsea']['early_speed_index']==8
    assert found['horsec']['speedmap_style']=='BACKMARKER'

def test_missing_speed_map_not_fabricated():
    p=payload(blank=True);found=pace.parse(p['form_response_raw'],p['rankings'])
    assert found['horsec']['early_speed_index'] is None
    assert pace.race_shape(found)['coverage']==2

@pytest.mark.parametrize('bad', [float('nan'),float('inf'),-1,300,'9.0',None])
def test_bad_speed_index(bad):
    p=payload();p['form_response_raw']['runners'][0]['speedMap']['earlySpeedIndex']=bad
    assert pace.parse(p['form_response_raw'],p['rankings'])['horsea']['speedmap_available'] is False

def test_duplicated_runner_fail():
    p=payload();p['form_response_raw']['runners'][1]['name']='Horse A'
    with pytest.raises(ValueError):pace.parse(p['form_response_raw'],p['rankings'])

def test_changed_runner_fail():
    p=payload();p['form_response_raw']['runners'][1]['name']='Other'
    with pytest.raises(ValueError):pace.parse(p['form_response_raw'],p['rankings'])

def test_partial_candidate():
    p=payload();m=pace.parse(p['form_response_raw'],p['rankings'])
    r=pace.speedmap_candidate(m,{'horsea':1,'horseb':2})
    assert r['status']=='PARTIAL_FIELD_RESEARCH'
    assert len(r['rankings'])==2 and r['unranked_horses']==['Horse C']
    assert r['rankings'][0]['horse']=='Horse A'

def test_full_candidate():
    p=payload();m=pace.parse(p['form_response_raw'],p['rankings'])
    r=pace.speedmap_candidate(m,{'horsea':1,'horseb':2,'horsec':3})
    assert r['status']=='FULL_FIELD_RESEARCH'

def test_unavailable_partial():
    p=payload();m=pace.parse(p['form_response_raw'],p['rankings'])
    assert pace.speedmap_candidate(m,{'horsea':1})['status']=='NOT_COMPUTABLE'

def test_no_map_abstains():
    p=payload();
    for r in p['form_response_raw']['runners']:r.pop('speedMap')
    m=pace.parse(p['form_response_raw'],p['rankings'])
    assert pace.speedmap_candidate(m,{'horsea':1,'horseb':2})['status']=='NO_SPEEDMAP_SIGNAL'

def test_shadow_preserves_existing():
    p=payload();old=copy.deepcopy(p)
    result=shadow.attach_nonblocking(p,clock=lambda:NOW)
    assert p==old
    for k,v in old.items():assert result[k]==v
    assert result['stage295_p614']['status']=='RESEARCH_SPEEDMAP_READY'
    assert len(result['stage295_p614']['rankings'])==2
    assert result['stage295_p614']['sectional_records_accepted']==0
    assert result['stage295_p614']['distance_extension_ratings_generated']==0
    assert not result['stage295_p614']['odds_used_in_ranking']

def test_no_sectional_time_from_speedmap():
    p=payload();r=shadow.calculate(p,clock=lambda:NOW)
    assert r['sectional_status']=='NO_VALIDATED_COMPARABLE_SECTIONALS'
    assert r['sectional_measured_speed_derived_from_speedmap'] is False

def test_no_odds_independence():
    p=payload();q=copy.deepcopy(p);q['odds_quotes']={'Horse A':[{'bookmaker':'Sportsbet','win':1.05}]}
    one=shadow.calculate(p,clock=lambda:NOW);two=shadow.calculate(q,clock=lambda:NOW)
    assert one['rankings']==two['rankings']
    assert one['race_shape']==two['race_shape']

def test_no_retrospective_recompute():
    p=payload();p['stage295_p614']={'old':True}
    assert shadow.attach_nonblocking(p) is p

def test_late_lock_refused():
    p=payload()
    with pytest.raises(ValueError,match='AFTER_SCHEDULE'):
        shadow.attach_nonblocking(p,clock=lambda:NOW+timedelta(hours=3))

def test_bad_clock_refused():
    p=payload()
    with pytest.raises(ValueError,match='NAIVE_CLOCK'):
        shadow.attach_nonblocking(p,clock=lambda:datetime(2027,1,1))

def test_valid_sectional():
    x=sectionals.validate([sectional()],cutoff_utc=NOW.isoformat(),runner_keys={'horsea'})
    assert x['accepted_count']==1 and x['rejected_count']==0

def test_future_sectional_rejected():
    x=sectionals.validate([sectional(published_day=2)],cutoff_utc=NOW.isoformat(),runner_keys={'horsea'})
    assert x['accepted_count']==0 and x['rejected'][0]['reason']=='SECTIONAL_FUTURE_OR_POSTLOCK'

def test_no_segment_fabrication():
    s=sectional();s['segments']=s['segments'][:2]
    x=sectionals.validate([s],cutoff_utc=NOW.isoformat(),runner_keys={'horsea'})
    assert x['accepted_count']==0 and x['rejected'][0]['reason']=='INCOMPLETE_SECTIONAL_DISTANCE'

def test_invalid_speed_rejected():
    s=sectional();s['segments'][0]['seconds']=1
    x=sectionals.validate([s],cutoff_utc=NOW.isoformat(),runner_keys={'horsea'})
    assert x['accepted_count']==0

def test_same_race_opposition_comparison():
    a=sectional('Horse A',rid='a');b=sectional('Horse B',rid='b',secs=(13,12.7,13.4))
    v=sectionals.validate([a,b],cutoff_utc=NOW.isoformat(),runner_keys={'horsea','horseb'})
    r=sectionals.opponent_relative(v['accepted']);assert len(r['relative_runs'])==2
    arow=next(x for x in r['relative_runs'] if x['horse_key']=='horsea')
    assert all(x['relative_speed_edge']>0 for x in arow['segments'])
    d=sectionals.distance_hypothesis(r['relative_runs'],1700)
    assert d['horsea']['distance_extension_rating'] is None

def test_solo_sectionals_no_opponents():
    a=sectionals.validate([sectional()],cutoff_utc=NOW.isoformat(),runner_keys={'horsea'})
    r=sectionals.opponent_relative(a['accepted'])
    assert not r['relative_runs'] and len(r['unmatched'])==1

def test_shadow_sectionals_accepted_but_not_scored():
    p=payload();p['p614_sectional_history']=[sectional('Horse A',rid='a'),sectional('Horse B',rid='b',secs=(13,12.7,13.4))]
    r=shadow.calculate(p,clock=lambda:NOW)
    assert r['sectional_comparable_runs']==2
    assert r['sectional_status']=='MEASURED_OPPONENT_RELATIVE'
    assert r['distance_extension_ratings_generated']==0

def test_audit_no_backfill():
    r=audit.summarise([{'race_date':'2026-12-31','track':'A','race_number':1,'payload':{}}])
    assert r['statuses']=={'NOT_CAPTURED':1} and r['historic_recomputation_performed'] is False

def test_installer_idempotent(tmp_path):
    (tmp_path/'v061_prospective.py').write_text(install_p614.OLD_LOCK)
    (tmp_path/'v063_fast_navigation.py').write_text(install_p614.OLD_NAV+install_p614.OLD_DISPATCH)
    assert 'NEEDS_INSTALL' in set(install_p614.process(root=tmp_path).values())
    installed=install_p614.process(install=True,root=tmp_path)
    assert all(x=='UPDATED' for x in installed.values())
    assert all(x=='INSTALLED' for x in install_p614.process(root=tmp_path).values())
    assert all(x=='INSTALLED' for x in install_p614.process(install=True,root=tmp_path).values())

def test_installer_unknown_base_aborts(tmp_path):
    (tmp_path/'v061_prospective.py').write_text('wrong')
    (tmp_path/'v063_fast_navigation.py').write_text(install_p614.OLD_NAV+install_p614.OLD_DISPATCH)
    with pytest.raises(ValueError,match='ANCHOR'):install_p614.process(install=True,root=tmp_path)
    assert (tmp_path/'v061_prospective.py').read_text()=='wrong'
from stage295_p614 import source_audit

def test_source_audit_coverage_not_measured():
    p=payload()
    report=source_audit.inspect_rows([{'track':'Example','race_number':1,'payload':p}])
    assert report['counts']['active_runners']==3
    assert report['counts']['speedmap_projected_runners']==3
    assert report['counts']['runners_with_candidate_measured_split_fields']==0
    assert report['historical_snapshots_modified'] is False

def test_source_audit_exact_sectional_field_only():
    p=payload();p['form_response_raw']['runners'][0]['splits']=[{'seconds':99}]
    report=source_audit.inspect_rows([{'track':'Example','race_number':1,'payload':p}])
    assert report['counts']['runners_with_candidate_measured_split_fields']==1
    # Mere presence is NOT validation or sufficient comparison proof.
    assert 'strict validation' in report['note']
