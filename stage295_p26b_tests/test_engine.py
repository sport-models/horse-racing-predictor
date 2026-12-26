import unittest
from copy import deepcopy
from datetime import datetime,timezone
from stage295_p26b.engine import inspect_snapshot,recover_snapshot,grade_recovered,official_index,analyse,archive_provenance

NOW='2026-12-17T23:30:00+00:00'; LOCK='2026-12-17T23:31:00+00:00'; START='2026-12-18T04:00:00+00:00'
def fixture(shadow=None):
    payload={'rankings':[{'horse':'Alpha','rank':1},{'horse':'Beta','rank':2}],
             'form_response_raw':{'runners':[{'name':'Alpha'},{'name':'Beta'}]},
             'source_times':{'form_response_received_utc':NOW},'scheduled_start_utc':START}
    if shadow is not None:payload['stage291']=shadow
    return {'race_date':'2026-12-18','track':'Canterbury','race_number':1,'created_at':LOCK,
            'scheduled_start_utc':START,'payload':payload}
def challenger(payload):
    d=deepcopy(payload);d['stage291']={'full_field_comparison_available':True,
      'scored_runners':2,'challenger_top1':'Beta','ranking_entries':[{'horse':'Alpha','challenger_rank':2},
      {'horse':'Beta','challenger_rank':1}]};return d
def official():
    return [{'race_date':'2026-12-18','track':'Canterbury','race_number':1,'horse':'Alpha',
             'finishing_position':2,'scratched':False,'result_status':'final'},
            {'race_date':'2026-12-18','track':'Canterbury','race_number':1,'horse':'Beta',
             'finishing_position':1,'scratched':False,'result_status':'final'}]

class TestRecovery(unittest.TestCase):
    def test_missing_shadow_is_not_original(self):
        d,s=recover_snapshot(fixture(),challenger)
        self.assertEqual(d['comparison_cohort'],'RETROSPECTIVE_ARCHIVED_INPUT')
        self.assertEqual(d['recovery_status'],'RETROSPECTIVE_COMPLETE')
    def test_never_mutates_snapshot(self):
        s=fixture();old=deepcopy(s);recover_snapshot(s,challenger);self.assertEqual(s,old)
    def test_frozen_complete_not_recomputed(self):
        orig=challenger(fixture()['payload'])['stage291'];s=fixture(orig)
        def fail(_):raise AssertionError('must not replay')
        d,sh=recover_snapshot(s,fail)
        self.assertEqual(sh,orig);self.assertEqual(d['comparison_cohort'],'ORIGINAL_AT_LOCK')
    def test_frozen_incomplete_never_replaced(self):
        s=fixture({'full_field_comparison_available':False})
        d,sh=recover_snapshot(s,challenger)
        self.assertIsNone(sh);self.assertEqual(d['recovery_status'],'FROZEN_INCOMPLETE')
    def test_no_future_form(self):
        s=fixture();s['payload']['source_times']['form_response_received_utc']=START
        d,sh=recover_snapshot(s,challenger)
        self.assertIsNone(sh);self.assertEqual(d['recovery_status'],'ABSTAIN')
    def test_no_missing_lock_timestamp(self):
        s=fixture();s['created_at']=None
        d,sh=recover_snapshot(s,challenger);self.assertIsNone(sh)
    def test_duplicate_form_identity(self):
        s=fixture();s['payload']['form_response_raw']['runners'][1]['name']='Alpha'
        d,sh=recover_snapshot(s,challenger);self.assertIsNone(sh)
    def test_prod_not_subset_of_form(self):
        s=fixture();s['payload']['rankings'][1]['horse']='Gamma'
        d,sh=recover_snapshot(s,challenger);self.assertIsNone(sh)
    def test_incomplete_score_not_regraded(self):
        def incomplete(p):
            p['stage291']={'full_field_comparison_available':False,'ranking_entries':[]};return p
        d,sh=recover_snapshot(fixture(),incomplete)
        self.assertIsNone(sh);self.assertEqual(d['comparison_cohort'],'NONE')
    def test_matched_grading(self):
        s=fixture();d,sh=recover_snapshot(s,challenger);idx,dup=official_index(official())
        g=grade_recovered(s,d,sh,idx,dup)
        self.assertEqual(g['grade_status'],'RESEARCH_GRADED')
        self.assertEqual(g['challenger_win'],1);self.assertEqual(g['production_win'],0)
    def test_late_scratched_is_excluded_without_rerank(self):
        s=fixture();d,sh=recover_snapshot(s,challenger)
        results=official();results[1]['scratched']=True;idx,dup=official_index(results)
        g=grade_recovered(s,d,sh,idx,dup)
        self.assertEqual(g['reason'],'POST_LOCK_SCRATCH_MISMATCH')
    def test_missing_result_abstains(self):
        s=fixture();d,sh=recover_snapshot(s,challenger)
        idx,dup=official_index(official()[:1]);g=grade_recovered(s,d,sh,idx,dup)
        self.assertEqual(g['reason'],'OFFICIAL_RUNNER_MISSING_OR_AMBIGUOUS')
    def test_duplicate_official_abstains(self):
        s=fixture();d,sh=recover_snapshot(s,challenger)
        idx,dup=official_index(official()+official()[:1]);g=grade_recovered(s,d,sh,idx,dup)
        self.assertEqual(g['reason'],'OFFICIAL_RUNNER_MISSING_OR_AMBIGUOUS')
    def test_invalid_finish_excluded(self):
        s=fixture();d,sh=recover_snapshot(s,challenger)
        rows=official();rows[0]['finishing_position']=None;idx,dup=official_index(rows)
        g=grade_recovered(s,d,sh,idx,dup);self.assertEqual(g['reason'],'INVALID_OFFICIAL_POSITION')
    def test_prospective_and_retro_separate(self):
        a=fixture();b=fixture(challenger(a['payload'])['stage291']);b['race_number']=2
        r=official()+[{**x,'race_number':2} for x in official()]
        out=analyse([a,b],r,challenger)
        self.assertEqual(out['audit']['original_at_lock_graded'],1)
        self.assertEqual(out['audit']['retrospective_recovered_graded'],1)
    def test_duplicate_snapshot_prevented(self):
        a=fixture();out=analyse([a,a],official(),challenger)
        self.assertEqual(out['audit']['retrospective_recovered_graded'],1)
        self.assertEqual(out['audit']['grading_reason_counts']['NOT_ELIGIBLE:DUPLICATE_SNAPSHOT_RACE'],1)
    def test_shadow_exceptions_abstain(self):
        def err(p):raise KeyError('broken')
        d,s=recover_snapshot(fixture(),err);self.assertIsNone(s)
    def test_nonfinal_result_excluded(self):
        s=fixture();d,sh=recover_snapshot(s,challenger)
        rows=official();rows[0]['result_status']='pending';idx,dup=official_index(rows)
        self.assertEqual(grade_recovered(s,d,sh,idx,dup)['reason'],'NONFINAL_RESULT')
    def test_no_odds_or_roi_fabrication(self):
        out=analyse([fixture()],official(),challenger)
        self.assertTrue(out['audit']['not_prospective'])
        self.assertEqual(out['cohort_summary'][0]['win_place_roi'],'NOT_CALCULATED_NO_ARCHIVED_SPORTSBET_SETTLEMENT_VERIFICATION')

if __name__=='__main__':unittest.main()
