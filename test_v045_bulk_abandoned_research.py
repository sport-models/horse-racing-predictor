"""Pure validation and query contract tests; no Streamlit/Supabase calls in tests."""
import ast
from pathlib import Path
import pytest

MODULE=Path(__file__).with_name('v045_abandoned_bulk.py')
SRC=MODULE.read_text()
AST=ast.parse(SRC)

class DummyStreamlit:
    def __getattr__(self,name):
        if name=='session_state': return {}
        raise AssertionError(f'Unexpected st.{name}')

def env():
    import sys,types
    fake_st=types.ModuleType('streamlit')
    fake_res=types.ModuleType('v042_results')
    fake_res.normalize_track=lambda x:' '.join(str(x).lower().split())
    prev1,prev2=sys.modules.get('streamlit'),sys.modules.get('v042_results')
    sys.modules['streamlit']=fake_st;sys.modules['v042_results']=fake_res
    try:
        import importlib.util
        spec=importlib.util.spec_from_file_location('_test_v045bulk',MODULE)
        obj=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(obj)
        return obj
    finally:
        if prev1 is None: sys.modules.pop('streamlit',None)
        else: sys.modules['streamlit']=prev1
        if prev2 is None: sys.modules.pop('v042_results',None)
        else: sys.modules['v042_results']=prev2

K=('2026-11-28','Ascot',2)

@pytest.mark.parametrize('argument', ['duplicate','result','prior','no_lock','future','empty'])
def test_rejects_bad_batch(argument):
    b=env();sel=[K];pred={b.key_of(dict(race_date=K[0],track=K[1],race_number=K[2]))};finished=set();prior=set()
    today=__import__('datetime').date(2026,11,29)
    if argument=='duplicate':sel=[K,K]
    if argument=='result':finished=pred.copy()
    if argument=='prior':prior=pred.copy()
    if argument=='no_lock':pred=set()
    if argument=='future':sel=[('2026-12-01','Ascot',2)];pred={('2026-12-01','ascot',2)}
    if argument=='empty':sel=[]
    with pytest.raises(ValueError):b.build_records(sel,pred,finished,prior,today)

def test_valid_record_keeps_stable_contract():
    b=env();record=b.build_records([K],{('2026-11-28','ascot',2)},set(),set(),__import__('datetime').date(2026,11,29))[0]
    assert record['outcome']=='ABANDONED' and record['race_number']==2
    assert record['official_evidence_url'] is None
    assert 'verified_at' not in record

def test_server_filters_race_date_and_columns():
    b=env()
    class Q:
        def __init__(self):self.called=[]
        def select(self,*v):self.called.append(('select',v));return self
        def gte(self,*v):self.called.append(('gte',v));return self
        def lte(self,*v):self.called.append(('lte',v));return self
        def order(self,*v):return self
        def range(self,*v):return self
        def execute(self):return type('R',(),{'data':[{'race_date':'2026-11-28','track':'Ascot','race_number':1}]})()
    q=Q();class_client=type('C',(),{'table':lambda self,t:q})()
    b._fetch(class_client,'race_predictions','race_date,track,race_number','2026-11-01','2026-11-29')
    assert ('gte',('race_date','2026-11-01')) in q.called
    assert ('lte',('race_date','2026-11-29')) in q.called
    assert ('select',('race_date,track,race_number',)) in q.called

def test_no_bets_predictions_or_results_writes():
    assert "table('abandoned_races').insert(records)" in SRC
    for t in ['race_predictions','runner_results','bets']:
        assert f"table('{t}').insert" not in SRC
        assert f"table('{t}').update" not in SRC
        assert f"table('{t}').delete" not in SRC
