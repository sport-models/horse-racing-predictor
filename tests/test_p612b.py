"""P6.12B research-only partial scoring and safe non-retroactive display."""
from __future__ import annotations
from copy import deepcopy
from datetime import datetime,timezone,timedelta
from pathlib import Path
import sys,types
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from stage295_p612b.partial import calculate,attach_nonblocking,pct_scores,key
from stage295_p612b.audit import summarise
from install_p612ab import edit,ANCHOR,HOOK,CHOICE,CHOICE_ANCHOR,REPORT_ANCHOR,REPORT

NOW=datetime(2026,12,31,0,30,tzinfo=timezone.utc)
HORSES=('Moab','Our Zina','Slivi Heaven','Pistolero Pete')


def fixture(*,incomplete=True):
    rankings=[{'rank':i+1,'horse':h,'score':float(50-i*10)} for i,h in enumerate(HORSES)]
    entries=[{'horse':h,'horse_key':key(h),
              'challenger_rank':(i+1 if not incomplete or i<3 else None),
              'source_detail':({'reason':'NO_CAREER_AGGREGATES'} if i==3 else {})}
             for i,h in enumerate(HORSES)]
    raw=[]
    for h in HORSES:
        r={'name':h,'scratched':False,'form':'1234','stats':{'overall':{'starts':4,'wins':1,'places':2}},
           'barrier':2,'weight':56,'decorators':[]}
        if h=='Pistolero Pete':r['decorators']=[{'type':'trial_form','detail':'Placed in trial 15d ago'}]
        raw.append(r)
    return {'race_date':'2026-12-31','track':'Warrnambool','race_number':1,
        'model_version':'v0.2','rankings':rankings,
        'scheduled_start_utc':(NOW+timedelta(hours=2)).isoformat(),
        'source_times':{'form_response_received_utc':(NOW-timedelta(minutes=4)).isoformat(),
                        'ranking_generated_utc':(NOW-timedelta(minutes=1)).isoformat()},
        'form_response_sha256':'form-hash',
        'form_response_raw':{'runners':raw,'condition':'Good4'},
        'stage291':{'ranking_entries':entries,'full_field_comparison_available':not incomplete},
        'stage293':{'status':'ABSTAIN'},'stage295_p27':{'status':'ABSTAIN'},
        'stage295_p37':{'status':'ABSTAIN'},'stage295_p611':{'status':'ABSTAIN_NO_FULL_FIELD_BASELINE'},
        'stage295_p612':{'status':'ABSTAIN_INCOMPLETE_TRIAL_EVIDENCE'}}


def fake_modules(monkeypatch):
    # Exact formula delegation and methods tested separately in original
    # core engine regression suites in the full repository.
    hybrid=types.ModuleType('stage2_9_3_hybrid.shadow')
    hybrid.production_score=lambda raw:next(50-i*10 for i,h in enumerate(HORSES) if h==raw['name'])
    hybrid.challenger_proxy_score=lambda raw,condition:next(4-i for i,h in enumerate(HORSES) if h==raw['name'])
    monkeypatch.setitem(sys.modules,'stage2_9_3_hybrid',types.ModuleType('stage2_9_3_hybrid'))
    monkeypatch.setitem(sys.modules,'stage2_9_3_hybrid.shadow',hybrid)
    p224=types.ModuleType('stage295_p224.engine')
    p224.rank_target=lambda target,history,classes:{'eligible_previous_rows':len(history)}
    monkeypatch.setitem(sys.modules,'stage295_p224',types.ModuleType('stage295_p224'))
    monkeypatch.setitem(sys.modules,'stage295_p224.engine',p224)
    p256=types.ModuleType('stage295_p256.engine')
    def research_candidate(s,history,classes,state):
        rows=[]
        for i,x in enumerate(s['payload']['stage291']['ranking_entries']):
            k=x['horse_key']
            rows.append({'horse':x['horse'],'horse_key':k,'v2_rank':i+1,
             'v2_score':round((len(s['payload']['rankings'])-1-i)/2,4),
             'rating_index':float(1500+3*i),'opposition_evidence_confidence':.5})
        return {'status':'RESEARCH_FULL_FIELD','runners':rows}
    p256.research_candidate=research_candidate
    monkeypatch.setitem(sys.modules,'stage295_p256',types.ModuleType('stage295_p256'))
    monkeypatch.setitem(sys.modules,'stage295_p256.engine',p256)
    p3=types.ModuleType('stage295_p3.engine')
    p3.MAX_ADJUSTMENT=.2
    def features(snapshot):
        data=[]
        for i,x in enumerate(snapshot['payload']['rankings']):
            k=key(x['horse'])
            data.append({'horse':x['horse'],'horse_key':k,'suitability_signal':.1*i,
                         'suitability_evidence':.3,
                         'parts':{'distance':.1*i,'track':.1*i,'condition':.1*i,
                                  'weight_barrier':.1*i,'pace':.0}})
        return {'status':'FEATURES_ONLY','runners':data}
    p3.features=features
    monkeypatch.setitem(sys.modules,'stage295_p3',types.ModuleType('stage295_p3'))
    monkeypatch.setitem(sys.modules,'stage295_p3.engine',p3)


def test_key_normalisation():assert key('El Dudar!')=='eldudar'
def test_percentiles_ties_deterministic():
    assert pct_scores({'z':2,'a':2,'b':1})=={'a':1.,'z':.5,'b':0.}
def test_percentiles_invalid():assert pct_scores({'a':float('nan'),'b':1}) is None

def test_no_original_mutation(monkeypatch):
    fake_modules(monkeypatch)
    src=fixture();original=deepcopy(src)
    result=calculate(src,now=NOW,history_loader=lambda:[])
    assert src==original and result['status']=='PARTIAL_RESEARCH_ONLY'

def test_partial_challenger_only(monkeypatch):
    fake_modules(monkeypatch)
    r=calculate(fixture(),now=NOW)
    assert r['engines']['challenger']['top1']=='Moab'
    assert len(r['engines']['challenger']['rankings'])==3
    assert r['engines']['opposition']['status']=='NOT_COMPUTABLE'
    assert r['engines']['consolidated']['status']=='NOT_COMPUTABLE'

def test_all_engines_have_independently_calculated_partial(monkeypatch):
    fake_modules(monkeypatch)
    r=calculate(fixture(),now=NOW,history_loader=lambda:[])
    assert all(r['engines'][name]['status']=='PARTIAL_FIELD' for name in ('challenger','hybrid','opposition','suitability','consolidated'))
    assert r['engines']['opposition']['rankings'][0]['rating_index']==1500
    assert r['engines']['hybrid']['rankings'][0]['hybrid_score']==1
    assert len(r['engines']['consolidated']['rankings'])==3

def test_unranked_trial_badge_label(monkeypatch):
    fake_modules(monkeypatch)
    r=calculate(fixture(),now=NOW)
    assert r['unranked_horses']==[{'horse':'Pistolero Pete','horse_key':'pistoleropete',
          'reason':'NO_CAREER_AGGREGATES','trial_badge_available':True}]

def test_fullfield_is_reference_no_duplicate(monkeypatch):
    fake_modules(monkeypatch)
    r=calculate(fixture(incomplete=False),now=NOW)
    assert r['status']=='FULL_FIELD_ALREADY_CAPTURED'
    assert r['engines']['hybrid']['rankings']==[]

def test_after_schedule_refused(monkeypatch):
    fake_modules(monkeypatch)
    with pytest.raises(ValueError,match='P612B_INVALID_PRELOCK_TIMES'):
        calculate(fixture(),now=NOW+timedelta(hours=3))

def test_unspecified_timezone_refused(monkeypatch):
    fake_modules(monkeypatch)
    with pytest.raises(ValueError,match='NAIVE_TIME'):
        calculate(fixture(),now=datetime(2026,12,31,0,30))

def test_duplicate_id_refused(monkeypatch):
    fake_modules(monkeypatch)
    src=fixture();src['rankings'][1]['horse']='Moab'
    with pytest.raises(ValueError,match='P612B_INVALID_FIELD'):
        calculate(src,now=NOW)

def test_attach_is_additive(monkeypatch):
    fake_modules(monkeypatch)
    src=fixture();original=deepcopy(src)
    out=attach_nonblocking(src,clock=lambda:NOW,history_loader=lambda:[])
    assert src==original
    assert all(out[k]==v for k,v in original.items())
    assert out['stage295_p612b']['status']=='PARTIAL_RESEARCH_ONLY'

def test_attach_duplicate_refused(monkeypatch):
    fake_modules(monkeypatch)
    src=fixture();src['stage295_p612b']={}
    with pytest.raises(ValueError,match='P612B_ALREADY_ATTACHED'):
        attach_nonblocking(src,clock=lambda:NOW)

def test_attach_fail_safe(monkeypatch):
    fake_modules(monkeypatch)
    src=fixture();src.pop('stage291')
    x=attach_nonblocking(src,clock=lambda:NOW)
    assert x['stage295_p612b']['status']=='ABSTAIN_RESEARCH_ERROR'
    assert x['rankings']==src['rankings']

def test_attach_no_past_locks(monkeypatch):
    fake_modules(monkeypatch)
    with pytest.raises(ValueError,match='P612B_AFTER_SCHEDULE'):
        attach_nonblocking(fixture(),clock=lambda:NOW+timedelta(hours=3))

def test_summary_does_not_grade():
    rows=[{'race_date':'2026-12-31','track':'Warrnambool','race_number':1,'payload':{}}]
    r=summarise(rows)
    assert r['statuses']=={'NOT_CAPTURED':1}
    assert r['no_historical_recalculation'] and 'wins' not in r

def test_installer_idempotent():
    once,status=edit(ANCHOR,ANCHOR,ANCHOR+HOOK)
    assert status=='PENDING'
    twice,status=edit(once,ANCHOR,ANCHOR+HOOK)
    assert status=='INSTALLED' and twice==once

def test_installer_requires_anchor():
    with pytest.raises(ValueError):edit('some unrelated main file',ANCHOR,ANCHOR+HOOK)

def test_report_patch_idempotent():
    once,status=edit(CHOICE_ANCHOR,CHOICE_ANCHOR,CHOICE)
    assert status=='PENDING'
    assert edit(once,CHOICE_ANCHOR,CHOICE)[1]=='INSTALLED'
    once,_=edit(REPORT_ANCHOR,REPORT_ANCHOR,REPORT+REPORT_ANCHOR)
    assert edit(once,REPORT_ANCHOR,REPORT+REPORT_ANCHOR)[1]=='INSTALLED'
