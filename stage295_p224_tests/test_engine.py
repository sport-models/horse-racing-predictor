import unittest
from datetime import timedelta,datetime,timezone
from stage295_p224.engine import (
    norm,iso,class_key,valid_past,pairs_update,rank_target,
    compare_field,class_baselines,BASE
)

TARGET={'race_date':'2026-12-24','track':'Wagga','race_number':4,
        'created_at':'2026-12-24T00:10:00Z',
        'runners':[{'horse':'A'},{'horse':'B'},{'horse':'C'}]}

def run(h,p,dt='2026-12-20',track='Wagga',race=1,updated='2026-12-20T08:00:00Z'):
    return {'horse':h,'horse_key':h.lower(),'finishing_position':p,
            'race_date':dt,'track':track,'race_number':race,
            'scratched':False,'result_status':'final',
            'imported_at':updated,'result_updated_at':updated}

class TestEngine(unittest.TestCase):
    def test_names_canonical(self):self.assertEqual(norm("A's Horse"),'ashorse')
    def test_utc_rejects_naive(self):self.assertIsNone(iso('2026-12-23 12:00:00'))
    def test_class_benchmark(self):self.assertEqual(class_key('3YO+ BM0-58 CG'),'BM58')
    def test_class_group(self):self.assertEqual(class_key('3YO+ G1'),'G1')
    def test_class_maiden(self):self.assertEqual(class_key('3YO MDN'),'MAIDEN')
    def test_class_no_guess(self):self.assertIsNone(class_key('class 42 race'))
    def test_past_result_accepted(self):self.assertTrue(valid_past(run('A',1),TARGET))
    def test_same_day_not_allowed(self):self.assertFalse(valid_past(run('A',1,'2026-12-24'),TARGET))
    def test_late_import_excluded(self):self.assertFalse(valid_past(run('A',1,updated='2026-12-25T00:00:00Z'),TARGET))
    def test_update_later_excluded(self):
        r=run('A',1);r['result_updated_at']='2026-12-25T00:00:00Z'
        self.assertFalse(valid_past(r,TARGET))
    def test_unstamped_result_excluded(self):
        r=run('A',1);r['imported_at']=None
        self.assertFalse(valid_past(r,TARGET))
    def test_scratches_excluded(self):
        r=run('A',1);r['scratched']=True
        self.assertFalse(valid_past(r,TARGET))
    def test_no_future_results(self):
        x=rank_target(TARGET,[run('A',1,'2026-12-25'),run('B',2,'2026-12-25')],[])
        self.assertEqual(x['eligible_previous_rows'],0)
    def test_pairwise_ratings_zero_sum(self):
        d=pairs_update([run('A',1),run('B',2),run('C',3)],{})
        self.assertAlmostEqual(sum(d.values()),0)
        self.assertGreater(d['a'],0)
        self.assertLess(d['c'],0)
    def test_elo_stronger_opponent_more_credit(self):
        pair=[run('A',1),run('B',2)]
        weak=pairs_update(pair,{'a':1500,'b':1300})['a']
        strong=pairs_update(pair,{'a':1500,'b':1700})['a']
        self.assertGreater(strong,weak)
    def test_walkforward_opp_history(self):
        rows=[run('A',1),run('B',2),run('A',2,'2026-12-21',race=2),run('C',1,'2026-12-21',race=2)]
        x=rank_target(TARGET,rows,[])
        self.assertEqual(len(x['history']['a']),2)
        self.assertEqual(x['history']['a'][0]['opponents_known_pre'],0)
        self.assertEqual(x['history']['a'][1]['opponents_known_pre'],0)
        self.assertGreater(x['ratings']['c'],1500)
    def test_same_day_no_leakage(self):
        rows=[run('A',1),run('B',2),run('B',1,track='Other',race=2),run('C',2,track='Other',race=2)]
        x=rank_target(TARGET,rows,[])
        h=x['history']['b']
        self.assertEqual(len(h),2)
        self.assertTrue(all(r['own_pre_rating']==1500 for r in h))
    def test_field_reacts_to_history(self):
        rows=[run('A',1),run('B',2),run('C',3)]
        x=rank_target(TARGET,rows,[])
        ranked,status=compare_field(TARGET,x,[])
        self.assertEqual(ranked[0]['horse'],'A')
        self.assertEqual(ranked[-1]['horse'],'C')
        self.assertIn('RESEARCH_',status)
    def test_relative_strength_depends_on_field(self):
        base={'ratings':{'a':1500,'b':1700,'c':1300,'d':1200},
              'history':{'a':[{'date':'2026-12-20','opponents_mean_pre_rating':1500,'opponents_known_pre':1,'field_size':2}], 'b':[{'date':'2026-12-20','opponents_mean_pre_rating':1500,'opponents_known_pre':1,'field_size':2}], 'c':[{'date':'2026-12-20','opponents_mean_pre_rating':1500,'opponents_known_pre':1,'field_size':2}], 'd':[{'date':'2026-12-20','opponents_mean_pre_rating':1500,'opponents_known_pre':1,'field_size':2}]}}
        strong={**TARGET,'runners':[{'horse':'A'},{'horse':'B'}]}
        weak={**TARGET,'runners':[{'horse':'A'},{'horse':'D'}]}
        s,_=compare_field(strong,base,[])
        w,_=compare_field(weak,base,[])
        self.assertEqual(next(i for i in s if i['horse']=='A')['opposition_research_rank'],2)
        self.assertEqual(next(i for i in w if i['horse']=='A')['opposition_research_rank'],1)
        self.assertGreater(next(i for i in w if i['horse']=='A')['rating_vs_other_starters'],0)
    def test_class_shrinkage(self):
        samples={'BM58':[('2026-12-20',1500,4,7)]*2,'G1':[('2026-12-20',1650,4,7)]*5}
        o,g=class_baselines(samples,min_races=8)
        self.assertEqual(o['G1']['evidence'],'LOW_SAMPLE_EXPLORATORY')
        self.assertGreater(o['G1']['shrunken_mean_pre_rating'],g)
        self.assertLess(o['G1']['shrunken_mean_pre_rating'],1650)
    def test_classmap_cannot_use_future_timestamp(self):
        rows=[run('A',1),run('B',2)]
        classes=[{'race_date':'2026-12-20','race_number':1,'track':'Wagga',
                  'race_class':'BM58','created_at':'2026-12-25T00:00:00Z'}]
        x=rank_target(TARGET,rows,classes)
        self.assertEqual(len(x['class_samples']),0)
    def test_no_false_probability(self):
        a,_=compare_field(TARGET,rank_target(TARGET,[],[]),[])
        self.assertNotIn('win_probability',a[0])
    def test_incomplete_field_abstains(self):
        rows,_=compare_field(TARGET,rank_target(TARGET,[],[]),[])
        self.assertEqual(len(rows),3)
        self.assertTrue(all(r['prior_observed_starts']==0 for r in rows))

if __name__=='__main__':unittest.main()
