import unittest
from stage2_9_1_challenger_shadow.install_release import patched
from stage2_9_1_challenger_shadow.comparison import assess
SAMPLE='''def archive_locked_batch(db_client, batch_id, prepared):
    from v061r_class_validation import attach_class_shadow
    payload = attach_class_shadow(payload)
    from stage2_7_3_prospective.stage273 import attach_stage273
    payload = attach_stage273(payload)  # comment may vary
    if payload.get('model_version') != FROZEN_MODEL:
        raise ValueError('bad')
'''
class Tests(unittest.TestCase):
 def test_release_patch(self):
  new,changed=patched(SAMPLE);self.assertTrue(changed)
  self.assertIn('payload = build_shadow_nonblocking(payload)',new)
  self.assertEqual(new.count('payload = attach_stage273(payload)'),1)
  self.assertFalse(patched(new)[1])
 def test_fail_closed_without_prod_hook(self):
  with self.assertRaises(ValueError): patched(SAMPLE.replace('payload = attach_stage273(payload)','payload = missing(payload)'))
 def test_no_backfill(self):
  r,rows=assess([{'race_date':'2026-12-22','track':'A','race_number':1,'payload':{'rankings':[{'horse':'A'}]}}],[])
  self.assertEqual(r['at_lock_challenger_races'],0);self.assertEqual(rows[0]['grade_status'],'NO_AT_LOCK_CHALLENGER')
 def test_grade_equal_field(self):
  s={'race_date':'2026-12-22','track':'A','race_number':1,'payload':{'rankings':[{'horse':'A'},{'horse':'B'}],
  'stage291':{'challenger_top1':'B','full_field_comparison_available':True}}}
  rr=[{'race_date':'2026-12-22','track':'A','race_number':1,'horse':'A','finishing_position':2,'scratched':False},
      {'race_date':'2026-12-22','track':'A','race_number':1,'horse':'B','finishing_position':1,'scratched':False}]
  r,_=assess([s],rr)
  self.assertEqual(r['graded_identical_race_field'],1);self.assertEqual(r['challenger_only_won'],1)
 def test_scratched_pick_not_graded(self):
  s={'race_date':'2026-12-22','track':'A','race_number':1,'payload':{'rankings':[{'horse':'A'},{'horse':'B'}],
  'stage291':{'challenger_top1':'B','full_field_comparison_available':True}}}
  rr=[{'race_date':'2026-12-22','track':'A','race_number':1,'horse':'A','finishing_position':None,'scratched':True},
      {'race_date':'2026-12-22','track':'A','race_number':1,'horse':'B','finishing_position':1,'scratched':False}]
  r,_=assess([s],rr)
  self.assertEqual(r['graded_identical_race_field'],0)
if __name__=='__main__':unittest.main()
