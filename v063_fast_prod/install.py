"""Install isolated v0.6.3 navigation patch into a checked-out racing repository.

Run only from repo root. The release branch must start at production main.
"""
from pathlib import Path
import ast
import re
import shutil
import sys

MODULES = (
    'v061t_missing_data_ui','v061s_feature_audit_ui','v061r_class_validation',
    'v061q_stayer_validation','v061p_race_type_lab','v061o_weight_lab',
    'v062a_relative_calibration','v061n_relative_lab','v061m_capture',
    'v061l_confidence','v061i_analysis','v061j_integrity','v061k_integrity',
    'v061k_stage2','v061h_readiness','v061h_strategy','v057g_each_way_benchmark',
    'v061b_historical','v060_validation_hub','v059_score_separation',
    'v058_field_size','v057f_repaired_benchmark','v057e_strategy_benchmark',
    'v057c_corrected_benchmark','v057b_coverage_diagnostics','v057a_market_benchmark',
)

# The primary page handlers remain in app.py. Each research page imports only on selection.
NAV = '''# v063_fast_navigation_v1 — perform exactly one page's work per Streamlit rerun.
import v063_fast_navigation as _v063_nav

_v063_nav.render_app(
    race_analysis=analysis_tab,
    bet_tracker=bets_tab,
    race_results=lambda: _v063_nav.results_section(
        results_tab, v042_results, v0422_manual_results, v0423_bulk_results,
        v044_bulk_results, v045_abandoned_bulk, db_rows, db, secret),
    performance=performance_tab,
    model_validation=lambda: _v063_nav.validation_section(
        db_rows=db_rows, secret=secret, score_runner=score_runner),
    api_test=lambda: _v063_nav.api_section(
        puntersedge_tab, formfav_results_probe, db_rows, secret),
)
'''


def rewrite(source):
    if 'v063_fast_navigation_v1' in source:
        raise ValueError('v0.6.3 is already installed. No changes made.')
    # Root-level sidebar and business logic must remain untouched.
    start_marker = "t1, t2, t3, t4, t5, t6 = st.tabs(["
    end_marker = "st.divider()\nst.caption('Horse Racing Predictor | Model v0.2"
    assert source.count(start_marker) == 1, 'Production main navigation anchor missing/changed'
    assert source.count(end_marker) == 1, 'Production footer anchor missing/changed'
    beginning = source.index(start_marker)
    end = source.index(end_marker, beginning)
    removed = source[beginning:end]
    # Assert all existing content was recognized; keep every original report available.
    expected = ('analysis_tab()', 'bets_tab()', 'results_tab()', 'performance_tab()',
                'v045_abandoned_bulk.render', 'v061_prospective.render',
                'v061t_missing_data_ui.render_data_audit', 'v060_validation_hub.render',
                'puntersedge_tab()', 'formfav_results_probe.render')
    for token in expected:
        assert token in removed, f'Expected production navigation entry missing: {token}'
    output = source[:beginning] + NAV + '\n' + source[end:]
    # Research-only modules are imported on demand by the new navigation library.
    # Remove imports ONLY when the module has no other reference anywhere in app.py.
    deferred = []
    for module in MODULES:
        ref_count = len(re.findall(r'\b' + re.escape(module) + r'\.', output))
        if ref_count == 0 and re.search(r'^import '+module+r'\s*$', output, re.M):
            output, count = re.subn(r'^import '+module+r'\s*\n', '', output, count=1, flags=re.M)
            if count:
                deferred.append(module)
    ast.parse(output)
    assert 'def score_runner(' in output
    assert "MODEL_VERSION = 'v0.2'" in output
    assert 'v045_abandoned_bulk' in output
    return output, deferred


def main():
    path=Path('app.py')
    if not path.is_file():
        raise SystemExit('Run from racing repository root (app.py must exist).')
    original=path.read_text(encoding='utf-8')
    updated, deferred = rewrite(original)
    module=Path(__file__).resolve().parent/'v063_fast_navigation.py'
    assert module.exists()
    # Check before touching user files.
    ast.parse(module.read_text(encoding='utf-8'))
    dest=Path('v063_fast_navigation.py')
    if dest.exists() and dest.read_bytes()!=module.read_bytes():
        raise SystemExit('Existing v063_fast_navigation.py differs; refusing overwrite.')
    backup=Path('app.py.pre_v063_fast_nav.bak')
    if not backup.exists():
        backup.write_text(original,encoding='utf-8')
    dest.write_bytes(module.read_bytes())
    path.write_text(updated,encoding='utf-8')
    print('Installed v0.6.3 navigation. Deferred imports:',len(deferred))
    print('Original app backup:',backup)
    print('Run tests before any deployment. No database writes made.')

if __name__=='__main__':main()
