"""v0.6.3 — on-demand navigation for Streamlit production and read-only research.

Only the selected primary page runs, unlike eager st.tabs. Each model validation
report is selected before importing/starting its original implementation.
No changes to scoring, locking, settlement, archived evidence, or database writes.
"""
from __future__ import annotations
import importlib
from time import perf_counter
import streamlit as st

PAGES = (
    '🏇 Race Analysis','💰 Bet Tracker','🏁 Race Results',
    '📊 Performance','🧪 Model Validation','🔌 API Test',
)

# Maintain the original report list and argument types. The module import is deferred
# until the user selects the specific research report; none are computed on page load.
REPORTS = (
    ('Full-field validation', 'v043_full_field','render','rows_secret'),
    ('Prospective prediction validation','v061_prospective','render','secret'),
    ('Historical backtesting archive','v061b_historical','render','secret_scorer'),
    ('Historical data readiness','v061h_readiness','render','secret'),
    ('Strategy research','v061h_strategy','render','secret'),
    ('Integrity analysis I','v061i_analysis','render','secret'),
    ('Integrity analysis J','v061j_integrity','render','secret'),
    ('Integrity analysis K','v061k_integrity','render','secret'),
    ('Stage 2 research','v061k_stage2','render','secret'),
    ('Confidence research','v061l_confidence','render','secret'),
    ('Research capture','v061m_capture','render','secret'),
    ('Relative calibration','v062a_relative_calibration','render','secret'),
    ('Relative lab','v061n_relative_lab','render','secret'),
    ('Weight lab','v061o_weight_lab','render','secret'),
    ('Race type lab','v061p_race_type_lab','render','secret'),
    ('Stayer validation','v061q_stayer_validation','render','secret'),
    ('Feature audit','v061s_feature_audit_ui','render_feature_audit','secret'),
    ('Missing-data mechanics','v061t_missing_data_ui','render_data_audit','secret'),
    ('Class validation','v061r_class_validation','render','secret'),
    ('Consolidated validation','v060_validation_hub','render','rows'),
    ('Score separation','v059_score_separation','render','rows'),
    ('Field size research','v058_field_size','render','rows'),
    ('Corrected benchmark','v057c_corrected_benchmark','render','rows'),
    ('Strategy benchmark','v057e_strategy_benchmark','render','rows'),
    ('Repaired benchmark','v057f_repaired_benchmark','render','rows'),
    ('Each-way benchmark','v057g_each_way_benchmark','render','rows'),
    ('Market benchmark','v057a_market_benchmark','render','rows'),
    ('Coverage diagnostics','v057b_coverage_diagnostics','render','rows'),
)


def _call_report(record, db_rows, secret, score_runner):
    _,module,func,kind=record
    method=getattr(importlib.import_module(module),func)
    if kind=='secret':return method(secret)
    if kind=='rows':return method(db_rows)
    if kind=='rows_secret':return method(db_rows,secret)
    if kind=='secret_scorer':return method(secret,score_runner)
    raise ValueError('Invalid research report dispatch type')


def validation_section(*,db_rows,secret,score_runner):
    st.header('🧪 Model Validation')
    st.caption('Research reports are now loaded only when selected. Original validations and historical data remain available.')
    names=['Overview (fast)','Partial-field research (P6.12B)','Measured sectionals (P6.15)','Sectional source readiness (P6.16)','Speed maps and sectionals (P6.14)']+[r[0] for r in REPORTS]
    selected=st.selectbox('Choose research report', names, key='v063_report_choice')
    if selected==names[0]:
        st.info('Select a specific report to load its data. No historical tables are loaded for this overview.')
        return
    if selected=='Sectional source readiness (P6.16)':
        from stage295_p616.ui import render as render_p616
        return render_p616(secret)
    if selected=='Measured sectionals (P6.15)':
        from stage295_p615.ui import render as render_p615
        return render_p615(secret)
    if selected=='Partial-field research (P6.12B)':
        from stage295_p612b.ui import render as render_p612b
        return render_p612b(secret)
    if selected=='Speed maps and sectionals (P6.14)':
        from stage295_p614.ui import render as render_p614
        return render_p614(secret)
    record=next(r for r in REPORTS if r[0]==selected)
    _call_report(record,db_rows,secret,score_runner)


def results_section(results_tab, results42, manual, bulk423, bulk44, abandoned, db_rows, db, secret):
    st.header('🏁 Race Results')
    # Selecting just one results workflow prevents legacy importers from scanning
    # the full prediction and result tables whenever the user opens another tool.
    choices=(
        'Bet settlement','Scratch-aware results (v0.4.2.1)',
        'Manual results (v0.4.2.2)', 'Bulk verification (v0.4.2.3)',
        'Bulk results import (v0.4.4)', 'Bulk abandoned races (v0.4.5)',
        'Historical results triage (v0.4.6B)',
    )
    chosen=st.selectbox('Choose results workflow',choices,key='v063_results_choice')
    if chosen==choices[0]:return results_tab()
    if chosen==choices[1]:return results42.render(db_rows,db,secret)
    if chosen==choices[2]:return manual.render(db,db_rows,secret)
    if chosen==choices[3]:return bulk423.render(db(),db_rows,secret)
    if chosen==choices[4]:return bulk44.render(db_rows,db,secret)
    if chosen==choices[5]:return abandoned.render(db_rows,db)
    if chosen==choices[6]:return importlib.import_module("v046b_results_hub").render(db_rows,db,secret)


def api_section(puntersedge_tab,formfav_results_probe,db_rows,secret):
    choice=st.selectbox('API diagnostics',('PuntersEdge','FormFav results probe'),key='v063_api_choice')
    if choice=='PuntersEdge':return puntersedge_tab()
    return formfav_results_probe.render(db_rows,secret)


def render_app(*,race_analysis,bet_tracker,race_results,performance,model_validation,api_test):
    handlers=dict(zip(PAGES,(race_analysis,bet_tracker,race_results,performance,model_validation,api_test)))
    with st.sidebar:
        choice=st.radio('Navigate',PAGES,key='v063_active_page')
        st.caption('v0.6.3 — selected page only')
    start=perf_counter()
    handlers[choice]()
    elapsed=perf_counter()-start
    with st.sidebar:
        st.caption(f'Page rendering: {elapsed:.2f}s (server-side; excludes network transfer).')
