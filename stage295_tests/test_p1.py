import unittest
from stage295_p1.engine import analyse, normalise


def sample(winner='B', missing=False, scratched=False):
    payload={
      'rankings':[{'rank':1,'horse':'A','score':30},{'rank':2,'horse':'B','score':25},{'rank':3,'horse':'C','score':20}],
      'stage291':{'full_field_comparison_available':not missing,'ranking_entries':[{'horse':'B','challenger_rank':1,'challenger_points':2},{'horse':'A','challenger_rank':2,'challenger_points':1.5},{'horse':'C','challenger_rank':3,'challenger_points':1}]},
      'stage293':{'status':'ABSTAIN' if missing else 'FULL_FIELD','rankings':[] if missing else [{'horse':'C','rank':1,'hybrid_score':1},{'horse':'B','rank':2,'hybrid_score':0.5},{'horse':'A','rank':3,'hybrid_score':0}]},
    }
    snap={'race_date':'2026-12-24','track':'Wagga','race_number':7,'created_at':'2026-12-24T01:00:00Z','scheduled_start_utc':'2026-12-24T03:00:00Z','payload':payload}
    results=[{'race_date':'2026-12-24','track':'Wagga','race_number':7,'horse':horse,'finishing_position':i,'scratched':False,'result_status':'final'} for i,horse in enumerate([winner]+[x for x in ('A','B','C') if x!=winner],1)]
    return snap,results

class TestP1(unittest.TestCase):
    def test_identity(self):
        self.assertEqual(normalise("She's Our Vega"),'shesourvega')

    def test_winner_rank_is_distinct_from_selected_place(self):
        s,r=sample()
        detail,_,summary,_=analyse([s],r)
        prod=next(x for x in detail if x['engine']=='production')
        chal=next(x for x in detail if x['engine']=='challenger')
        hyb=next(x for x in detail if x['engine']=='hybrid')
        self.assertEqual((prod['winner_rank'],prod['winner_in_top3'],prod['top1_win']), (2,1,0))
        self.assertEqual((chal['winner_rank'],chal['top1_win']),(1,1))
        self.assertEqual((hyb['winner_rank'],hyb['top1_win']),(2,0))
        self.assertEqual(summary[0]['top1_wins'],0)

    def test_abstentions_not_fictitious_bets(self):
        s,r=sample(missing=True)
        rows,_,summ,_=analyse([s],r)
        self.assertIsNone(rows[1]['top1_horse'])
        self.assertFalse(rows[2]['full_field'])
        self.assertEqual(summ[1]['complete_field_final_races'],0)
        self.assertEqual(summ[1]['abstentions'],1)

    def test_missing_results_not_counted_as_losses(self):
        s,r=sample()
        rows,_,summ,_=analyse([s],[])
        self.assertEqual(summ[0]['complete_field_final_races'],0)
        self.assertIsNone(rows[0]['top1_win'])

    def test_lock_not_overwritten(self):
        import copy
        s,r=sample();orig=copy.deepcopy(s)
        analyse([s],r)
        self.assertEqual(s,orig)

    def test_disagreement(self):
        s,r=sample()
        _,races,_,_=analyse([s],r)
        self.assertEqual(races[0]['engine_agreement'],'ALL_DIFFER')

    def test_duplicate_lock_flag(self):
        s,r=sample()
        _,_,_,issues=analyse([s,s],r)
        self.assertIn('DUPLICATE_LOCK',[x['type'] for x in issues])

    def test_timing_failure_excluded(self):
        s,r=sample();s['created_at']='2026-12-24T04:00:00Z'
        rows,_,summ,_=analyse([s],r)
        self.assertEqual(rows[0]['result_state'],'LOCK_TIMING_NOT_VALIDATED')
        self.assertEqual(summ[0]['complete_field_final_races'],0)

if __name__=='__main__': unittest.main()

class TestObservedDecember24Patterns(unittest.TestCase):
    def test_wagga_r7_rank_disagreement(self):
        snap,res=sample('B')
        rows,_,_,_=analyse([snap],res)
        self.assertEqual([r['winner_rank'] for r in rows],[2,1,2])

    def test_werribee_r1_production_first_other_engines_miss(self):
        snap,res=sample('A')
        rows,_,_,_=analyse([snap],res)
        self.assertEqual([r['top1_win'] for r in rows],[1,0,0])
