import unittest
from stage295_p26a.engine import key,classify_races,sensitivity,analyse

class DiagnosticsTest(unittest.TestCase):
    def test_key_normalization(self):self.assertEqual(key({'race_date':'2026-12-24','track':' Wagga ','race_number':4}),('2026-12-24','wagga','4'))
    def test_classifies(self):
        rows=[{'race_date':'2026-12-24','track':'Wagga','race_number':1,'status':'ABSTAIN','reason':'CHALLENGER_INCOMPLETE_FIELD'},
            {'race_date':'2026-12-24','track':'Wagga','race_number':2,'status':'EXCLUDED','reason':'SCRATCHED_IN_LOCKED_FIELD'}]
        a=classify_races(rows,[])
        self.assertEqual(a[0]['diagnostic_bucket'],'SOURCE_SCORE_MISSING_OR_INCOMPLETE')
        self.assertEqual(a[1]['diagnostic_bucket'],'POST_LOCK_SCRATCH_MISMATCH')
    def test_sensitivity_no_overwrite(self):
        rows=[{'race_date':'2026-12-24','track':'X','race_number':1,'horse':'A','horse_key':'a','challenger_rank':1,'base_challenger_pct':1,'opposition_delta':-0.04},
              {'race_date':'2026-12-24','track':'X','race_number':1,'horse':'B','horse_key':'b','challenger_rank':2,'base_challenger_pct':0,'opposition_delta':0.04}]
        grades=[{'race_date':'2026-12-24','track':'X','race_number':1,'winner':'B','status':'GRADED'}]
        a,_=sensitivity(rows,grades)
        self.assertEqual(len(a),5)
        self.assertTrue(all(x['changes_top1']==0 for x in a))
        self.assertEqual(rows[0]['opposition_delta'],-0.04)
    def test_ungraded_not_counted_as_win(self):
        rows=[{'race_date':'2026-12-24','track':'X','race_number':1,'horse':'A','horse_key':'a','challenger_rank':1,'base_challenger_pct':1,'opposition_delta':0},
              {'race_date':'2026-12-24','track':'X','race_number':1,'horse':'B','horse_key':'b','challenger_rank':2,'base_challenger_pct':0,'opposition_delta':0}]
        a,_=sensitivity(rows,[])
        self.assertEqual(a[0]['top1_won_if_graded'],'')
    def test_empty_data(self):
        a=analyse([],[],[])
        self.assertEqual(a['audit']['source_races'],0)
        self.assertFalse(a['audit']['promotion_approved'])
    def test_sensitivity_can_change_top1(self):
        rows=[{'race_date':'2026-12-24','track':'X','race_number':1,'horse':'A','horse_key':'a','challenger_rank':1,'base_challenger_pct':1,'opposition_delta':-0.15},
              {'race_date':'2026-12-24','track':'X','race_number':1,'horse':'B','horse_key':'b','challenger_rank':2,'base_challenger_pct':0,'opposition_delta':0.15}]
        a,_=sensitivity(rows,[])
        self.assertEqual(a[0]['top1_horse'],'A')
        self.assertEqual(a[-1]['top1_horse'],'B')
if __name__=='__main__':unittest.main()
