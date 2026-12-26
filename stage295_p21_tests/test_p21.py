import unittest
from stage295_p21.linkage import audit, horse_key, unique_records


def snap():
    return {'race_date':'2026-12-24','track':'Wagga','race_number':1,'created_at':'2026-12-23T23:00:00Z',
            'payload':{'rankings':[{'horse':'Test-Horse','rank':1},{'horse':'Other Horse','rank':2}]}}


def result(date='2026-12-01',horse='Test Horse',imported='2026-12-02T00:00:00Z',updated='2026-12-02T00:00:00Z',pos=1,track='Wagga',race=2):
    return {'race_date':date,'track':track,'race_number':race,'horse':horse,'horse_key':horse_key(horse),
            'scratched':False,'finishing_position':pos,'imported_at':imported,'result_updated_at':updated}

class TestLinkage(unittest.TestCase):
    def test_normalize(self): self.assertEqual(horse_key("Test-Horse's"),'testhorses')
    def test_valid_prior(self):
        a,*_=audit([snap()],[result(),result(horse='Another',pos=2)])
        self.assertEqual(a['linked_prior_runner_results'],1)
    def test_no_future_race(self):
        a,*_=audit([snap()],[result(date='2026-12-25')])
        self.assertEqual(a['linked_prior_runner_results'],0)
    def test_no_same_day_race(self):
        a,*_=audit([snap()],[result(date='2026-12-24')])
        self.assertEqual(a['linked_prior_runner_results'],0)
    def test_late_import_not_certified(self):
        a,*_=audit([snap()],[result(imported='2026-12-25T00:00:00Z')])
        self.assertEqual(a['prior_rows_present_in_db_before_lock'],0)
    def test_late_update_not_stable(self):
        a,*_=audit([snap()],[result(updated='2026-12-25T00:00:00Z')])
        self.assertEqual(a['prior_rows_stable_in_db_before_lock'],0)
    def test_missing_import_not_assumed(self):
        a,*_=audit([snap()],[result(imported=None)])
        self.assertEqual(a['prior_rows_present_in_db_before_lock'],0)
    def test_scratched_not_linked(self):
        x=result();x['scratched']=True
        a,*_=audit([snap()],[x])
        self.assertEqual(a['linked_prior_runner_results'],0)
    def test_unfinished_not_linked(self):
        x=result();x['finishing_position']=None
        a,*_=audit([snap()],[x])
        self.assertEqual(a['linked_prior_runner_results'],0)
    def test_conflicting_duplicates_quarantined(self):
        x=result();y=result(pos=3)
        a,*_=audit([snap()],[x,y])
        self.assertEqual(a['duplicate_conflicts_quarantined'],1)
        self.assertEqual(a['linked_prior_runner_results'],0)
    def test_same_race_duplicate_exact_deduped(self):
        a,*_=audit([snap()],[result(),result()])
        self.assertEqual(a['linked_prior_runner_results'],1)
    def test_opponents_count(self):
        a,r,rows,prior,issues=audit([snap()],[result(),result(horse='Another',pos=2)])
        self.assertEqual(prior[0]['named_opponents'],1)
    def test_read_only(self):
        a,*_=audit([snap()],[result()]);self.assertFalse(a['production_modified']);self.assertFalse(a['promotion_approved'])
    def test_no_source_claim(self):
        a,*_=audit([snap()],[result()]);self.assertFalse(a['independently_certified_source_vintage'])

if __name__=='__main__':unittest.main()
