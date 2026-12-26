import unittest
from datetime import datetime, timezone
from stage295_p256.engine import research_candidate, grade, result_index, aggregate
from stage295_p256.__main__ import analyse

LOCK='2026-12-24T00:00:00+00:00'

def snapshot(date='2026-12-24',horse_names=('A','B','C'),ranks=(1,2,3),with_hybrid=True):
    return {'race_date':date,'track':'Sample','race_number':1,'created_at':date+'T00:00:00+00:00',
        'payload':{'rankings':[{'horse':h,'rank':i,'score':70-i} for i,h in enumerate(horse_names,1)],
            'stage291':{'full_field_comparison_available':True,
                'ranking_entries':[{'horse':h,'challenger_rank':r} for h,r in zip(horse_names,ranks)]},
            'stage293':{'rankings':[{'horse':h,'rank':i} for i,h in enumerate(horse_names,1)] if with_hybrid else []},
            'form_response_raw':{'raceClass':'BM58'}}}

def old_result(date,horse,pos,imported='2026-12-22T00:00:00+00:00',track='Old',race=1):
    return {'race_date':date,'track':track,'race_number':race,'horse':horse,'horse_key':horse.lower(),
        'finishing_position':pos,'result_status':'final','scratched':False,'imported_at':imported,
        'result_updated_at':imported}

def official(date='2026-12-24'):
    return [dict(old_result(date,h,p,imported='2026-12-26T00:00:00+00:00',track='Sample'),race_date=date)
            for h,p in [('A',2),('B',1),('C',3)]]

class P256(unittest.TestCase):
    def test_baseline_no_history_is_stable(self):
        got=research_candidate(snapshot(),[],[])
        self.assertEqual(got['status'],'RESEARCH_FULL_FIELD')
        self.assertEqual([x['horse'] for x in got['runners']],['A','B','C'])
        self.assertEqual(got['coverage']['with_prior_results'],0)
        self.assertFalse(got['coverage']['class_calibration_applied'])
    def test_unchanged_frozen_inputs(self):
        s=snapshot(); copied=repr(s);research_candidate(s,[],[]);self.assertEqual(repr(s),copied)
    def test_excludes_future_history(self):
        h=[old_result('2026-12-23','A',1,imported='2026-12-25T00:00:00+00:00'),
           old_result('2026-12-23','B',2,imported='2026-12-25T00:00:00+00:00')]
        res=research_candidate(snapshot(),h,[])
        self.assertEqual(res['coverage']['with_prior_results'],0)
    def test_excludes_same_day_history(self):
        h=[old_result('2026-12-24','A',1,imported='2026-12-23T00:00:00+00:00'),
           old_result('2026-12-24','B',2,imported='2026-12-23T00:00:00+00:00')]
        res=research_candidate(snapshot(),h,[])
        self.assertEqual(res['coverage']['with_prior_results'],0)
    def test_opp_score_is_bounded(self):
        h=[old_result('2026-12-21','A',1),old_result('2026-12-21','B',2),old_result('2026-12-21','C',3)]
        res=research_candidate(snapshot(),h,[])
        for x in res['runners']:
            self.assertLessEqual(abs(x['opposition_delta']),0.15)
    def test_incomplete_challenger_abstains(self):
        s=snapshot();s['payload']['stage291']['full_field_comparison_available']=False
        self.assertEqual(research_candidate(s,[],[])['reason'],'CHALLENGER_INCOMPLETE_FIELD')
    def test_duplicate_names_abstain(self):
        s=snapshot(horse_names=('A','A','C'))
        self.assertEqual(research_candidate(s,[],[])['reason'],'DUPLICATE_OR_EMPTY_TARGET_NAMES')
    def test_invalid_challenger_ranks_abstain(self):
        self.assertEqual(research_candidate(snapshot(ranks=(1,1,3)),[],[])['reason'],
            'INVALID_FROZEN_CHALLENGER_RANKS')
    def test_grade_counts_win_vs_place_and_winner_in_top3(self):
        s=snapshot();c=research_candidate(s,[],[])
        idx,amb=result_index(official())
        g=grade(s,c,idx,amb)
        self.assertEqual(g['status'],'GRADED')
        self.assertEqual(g['production_win'],0)
        self.assertEqual(g['production_placed'],1)
        self.assertEqual(g['challenger_winner_in_top3'],1)
        self.assertEqual(g['challenger_v2_win'],0)
    def test_missing_result_excludes_instead_of_loss(self):
        s=snapshot();c=research_candidate(s,[],[])
        idx,amb=result_index(official()[:2]);g=grade(s,c,idx,amb)
        self.assertEqual(g['status'],'EXCLUDED')
    def test_duplicate_result_excludes(self):
        s=snapshot();c=research_candidate(s,[],[])
        r=official();r.append(dict(r[0]));idx,amb=result_index(r)
        self.assertEqual(grade(s,c,idx,amb)['status'],'EXCLUDED')
    def test_abstention_does_not_grade_as_loss(self):
        s=snapshot();c={'status':'ABSTAIN','reason':'NO_EVIDENCE'}
        i,a=result_index(official());g=grade(s,c,i,a)
        self.assertEqual(g['status'],'ABSTAIN')
        self.assertEqual(aggregate([g])[3]['races'],0)
    def test_two_date_walkforward_freezes_before_day(self):
        s=snapshot(); results=official()
        older=[old_result('2026-12-21','A',1),old_result('2026-12-21','B',2)]
        grades,runners,coverage,summary,matched,audit=analyse([s],older,results,[])
        self.assertEqual(audit['graded_races'],1)
        self.assertEqual(audit['matched_all_four'],1)
        self.assertEqual(len(runners),3)
        self.assertEqual(sum(g['matched_races'] for g in matched),4)
        self.assertFalse(audit['production_modified'])
    def test_future_results_never_change_earlier_rankings(self):
        s=snapshot();older=[old_result('2026-12-21','A',1),old_result('2026-12-21','B',2)]
        future=[old_result('2026-12-25','B',1),old_result('2026-12-25','A',2)]
        x=research_candidate(s,older,[])['runners'];y=research_candidate(s,older+future,[])['runners']
        self.assertEqual(x,y)
    def test_unused_class_mapping_does_not_fake_calibration(self):
        s=snapshot();r=research_candidate(s,[],[])
        self.assertEqual(r['coverage']['class_calibration_applied'],False)
    def test_scratch_excludes_conservatively(self):
        s=snapshot();c=research_candidate(s,[],[]);r=official();r[2]['scratched']=True
        i,a=result_index(r)
        self.assertEqual(grade(s,c,i,a)['reason'],'SCRATCHED_IN_LOCKED_FIELD')

if __name__=='__main__':unittest.main()

class StakesTests(unittest.TestCase):
    def test_sportsbet_locked_quote_and_three_staking_modes(self):
        from stage295_p256.engine import _sportsbet_for,_simulated_stakes
        s=snapshot();s['payload']['odds_quotes']={'B':[{'bookmaker':'sportsbet','win':6,'place':2.2,'stale':False,'last_update':'2026-12-23T22:00:00Z'}]}
        q,issue=_sportsbet_for(s,'B');self.assertIsNone(issue)
        self.assertEqual(tuple(map(float,_simulated_stakes(q,2,'original'))),(20,22))
        self.assertEqual(tuple(map(float,_simulated_stakes(q,2,'five_ew'))),(10,11))
        self.assertEqual(tuple(map(float,_simulated_stakes(q,2,'mixed'))),(15,22))
    def test_missing_sportsbet_never_falls_back_to_other_book(self):
        from stage295_p256.engine import _sportsbet_for
        s=snapshot();s['payload']['odds_quotes']={'B':[{'bookmaker':'betright','win':6,'place':2.2,'stale':False}]}
        q,reason=_sportsbet_for(s,'B');self.assertIsNone(q);self.assertEqual(reason,'MISSING_OR_DUPLICATE_SPORTSBET')
    def test_quote_after_lock_rejected(self):
        from stage295_p256.engine import _sportsbet_for
        s=snapshot();s['payload']['odds_quotes']={'B':[{'bookmaker':'sportsbet','win':6,'place':2.2,'stale':False,'last_update':'2026-12-25T22:00:00Z'}]}
        q,reason=_sportsbet_for(s,'B');self.assertIsNone(q);self.assertEqual(reason,'INVALID_QUOTE_CUTOFF')
    def test_first_gets_win_and_place_payout(self):
        from stage295_p256.engine import _simulated_stakes
        from decimal import Decimal
        self.assertEqual(_simulated_stakes((Decimal('5.0'),Decimal('2.2')),1,'original'),(Decimal('20'),Decimal('72.0')))
