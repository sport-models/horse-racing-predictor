"""Pure safety/regression tests for generated navigation and installer (no live DB)."""
import ast
import importlib.util
from pathlib import Path
import sys
import types

import pytest
HERE=Path(__file__).parent
spec=importlib.util.spec_from_file_location('v063_installer',HERE/'install.py')
installer=importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)

ORIGINAL="""import v061t_missing_data_ui
import v061s_feature_audit_ui
MODEL_VERSION = 'v0.2'
def score_runner(runner):pass
x = 1
t1, t2, t3, t4, t5, t6 = st.tabs([
    'Race Analysis','Bets','Results','Performance','Validation','API'])
with t1:
    analysis_tab()
with t2:
    bets_tab()
with t3:
    results_tab()
    v045_abandoned_bulk.render(db_rows,db)
with t4:
    performance_tab()
with t5:
    v061_prospective.render(secret)
    v061t_missing_data_ui.render_data_audit(secret)
    v060_validation_hub.render(db_rows)
with t6:
    puntersedge_tab()
    formfav_results_probe.render(db_rows,secret)
st.divider()
st.caption('Horse Racing Predictor | Model v0.2 | Odds')
"""

def test_rewrite_preserves_scoring_and_footer():
    changed,deferred=installer.rewrite(ORIGINAL)
    ast.parse(changed)
    assert "MODEL_VERSION = 'v0.2'" in changed
    assert 'def score_runner(runner)' in changed
    assert 'st.divider()' in changed
    assert "_v063_nav.render_app(" in changed
    assert 'st.tabs(' not in changed


def test_imports_deferred_only_when_unused():
    changed,deferred=installer.rewrite(ORIGINAL)
    assert 'v061t_missing_data_ui' in deferred
    assert 'import v061s_feature_audit_ui' not in changed
    protected=ORIGINAL.replace('x = 1','x=v061s_feature_audit_ui.somefunction()')
    changed,deferred=installer.rewrite(protected)
    assert 'import v061s_feature_audit_ui' in changed
    assert 'v061s_feature_audit_ui' not in deferred


def test_refuse_double_install():
    with pytest.raises(ValueError,match='already installed'):
        installer.rewrite(ORIGINAL.replace('x = 1','x = "v063_fast_navigation_v1"'))


def test_reject_missing_navigation():
    with pytest.raises(AssertionError):
        installer.rewrite(ORIGINAL.replace('t1, t2, t3, t4, t5, t6 = st.tabs([','t1, t2 = st.tabs(['))


def nav(monkeypatch):
    st=types.ModuleType('streamlit')
    monkeypatch.setitem(sys.modules,'streamlit',st)
    mod=importlib.util.spec_from_file_location('v063_nav_test', HERE/'v063_fast_navigation.py')
    nav=importlib.util.module_from_spec(mod);mod.loader.exec_module(nav)
    return nav,st


def test_all_legacy_reports_preserved(monkeypatch):
    m,_=nav(monkeypatch)
    assert len(m.REPORTS)==28
    assert len({r[0] for r in m.REPORTS})==28
    assert len(m.PAGES)==6


def test_single_page_dispatch(monkeypatch):
    m,st=nav(monkeypatch);called=[]
    class Sidebar:
        def __enter__(self):return self
        def __exit__(self,*a):pass
    st.sidebar=Sidebar()
    st.radio=lambda label,options,key=None:options[1]
    st.caption=lambda *a,**k:None
    handlers={key:(lambda k=key:called.append(k)) for key in ('race_analysis','bet_tracker','race_results','performance','model_validation','api_test')}
    m.render_app(**handlers)
    assert called==['bet_tracker']


def test_validation_overview_no_db(monkeypatch):
    m,st=nav(monkeypatch)
    st.header=lambda *x:None
    st.caption=lambda *x:None
    st.info=lambda *x:None
    st.selectbox=lambda *x,**kw:'Overview (fast)'
    m.validation_section(db_rows=lambda *x: (_ for _ in ()).throw(AssertionError('DB called')),secret=None,score_runner=None)


def test_results_only_one_workflow(monkeypatch):
    m,st=nav(monkeypatch);calls=[]
    st.header=lambda *x:None
    st.selectbox=lambda *x,**kw:'Bulk abandoned races (v0.4.5)'
    from types import SimpleNamespace
    invoked=lambda label:SimpleNamespace(render=lambda *args:calls.append(label))
    m.results_section(lambda:calls.append('settle'),invoked('r42'),invoked('manual'),invoked('bulk423'),invoked('bulk44'),invoked('abandoned'),lambda *x:[],lambda:None,lambda x:None)
    assert calls==['abandoned']


def test_syntax():
    ast.parse((HERE/'v063_fast_navigation.py').read_text())
