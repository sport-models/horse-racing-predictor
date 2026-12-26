import unittest
from copy import deepcopy
from unittest.mock import patch
from stage295_p26c.engine import locked_quote,settle,evaluate,ranks_by_model,STRATEGIES

DATE='2026-12-24'
LOCK='2026-12-23T23:00:00+00:00'

def snap(shadow=False):
    q=lambda w,p,t='2026-12-23T22:00:00Z',places=3:{'bookmaker':'betright','win':w,'place':p,'stale':False,
        'last_update':t,'places_paid':places,'places_paid_source':'bookmaker_quote'}
    p={'rankings':[{'horse':'A','rank':1},{'horse':'B','rank':2},{'horse':'C','rank':3}],
       'form_response_raw':{'runners':[{'name':'A'},{'name':'B'},{'name':'C'}]},
       'source_times':{'form_response_received_utc':'2026-12-23T22:00:00Z'},
       'scheduled_start_utc':'2026-12-24T05:00:00Z',
       'odds_quotes':{'A':[q(3,5)],'B':[q(4,2)],'C':[q(10,5)]}}
    if shadow:p['stage291']={'full_field_comparison_available':True,'challenger_top1':'B',
        'ranking_entries':[{'horse':'A','challenger_rank':2},{'horse':'B','challenger_rank':1},{'horse':'C','challenger_rank':3}]}
    return {'race_date':DATE,'track':'Track','race_number':1,'created_at':LOCK,
            'scheduled_start_utc':'2026-12-24T05:00:00Z','payload':p}

def build_shadow(payload):
    d=deepcopy(payload)
    d['stage291']={'full_field_comparison_available':True,'challenger_top1':'B',
        'scored_runners':3,'ranking_entries':[{'horse':'A','challenger_rank':2},{'horse':'B','challenger_rank':1},{'horse':'C','challenger_rank':3}]}
    return d

def result(h,pos):
    return {'race_date':DATE,'track':'Track','race_number':1,'horse':h,'horse_key':h.lower(),
            'finishing_position':pos,'scratched':False,'result_status':'final'}

def rating(s,p,c,state=None):
    return {'status':'RESEARCH_FULL_FIELD','reason':None,'coverage':{'evidence_ratio':0.3},
            'runners':[{'horse':'C','horse_key':'c','production_rank':3,'challenger_rank':3,'v2_rank':1,
                        'opposition_delta':0.2,'opposition_evidence_confidence':0.3,'prior_observed_starts':2},
                       {'horse':'B','horse_key':'b','production_rank':2,'challenger_rank':1,'v2_rank':2,
                        'opposition_delta':0.1,'opposition_evidence_confidence':0.2,'prior_observed_starts':1},
                       {'horse':'A','horse_key':'a','production_rank':1,'challenger_rank':2,'v2_rank':3,
                        'opposition_delta':-0.3,'opposition_evidence_confidence':0.5,'prior_observed_starts':3}]}

class TestP26C(unittest.TestCase):
    def test_bookmaker_recorded_terms(self):
        q,err=locked_quote(snap(),'A','betright')
        self.assertIsNone(err);self.assertEqual(q['places_paid'],3)
    def test_no_fabricated_sportsbet(self):
        q,err=locked_quote(snap(),'A','sportsbet')
        self.assertIsNone(q);self.assertEqual(err,'MISSING_OR_DUPLICATE_BOOKMAKER')
    def test_no_future_quote(self):
        s=snap();s['payload']['odds_quotes']['A'][0]['last_update']='2026-12-24T02:00:00Z'
        q,err=locked_quote(s,'A','betright');self.assertEqual(err,'QUOTE_NOT_VERIFIED_PRELOCK')
    def test_stale_quote_rejected(self):
        s=snap();s['payload']['odds_quotes']['A'][0]['stale']=True
        self.assertEqual(locked_quote(s,'A','betright')[1],'STALE_QUOTE')
    def test_unknown_place_terms_excluded(self):
        s=snap();s['payload']['odds_quotes']['A'][0]['places_paid']=None
        quote,_=locked_quote(s,'A','betright')
        self.assertEqual(settle(quote,2,'place10')[1],'UNVERIFIED_PLACE_TERMS')
    def test_win_only_no_place_terms_needed(self):
        s=snap();s['payload']['odds_quotes']['A'][0]['places_paid']=None
        quote,_=locked_quote(s,'A','betright')
        self.assertEqual(settle(quote,1,'win10')[0]['returned'],30)
    def test_place5_beats_win3_on_matched_hits(self):
        quote,_=locked_quote(snap(),'A','betright')
        self.assertEqual(settle(quote,2,'place10')[0]['returned'],50)
        self.assertEqual(settle(quote,1,'win10')[0]['returned'],30)
    def test_place_loss_no_false_profit(self):
        quote,_=locked_quote(snap(),'A','betright')
        self.assertEqual(settle(quote,4,'place10')[0]['profit'],-10)
    def test_two_leg_stake(self):
        quote,_=locked_quote(snap(),'A','betright')
        p,_=settle(quote,1,'five_win_ten_place')
        self.assertEqual(p['stake'],15);self.assertEqual(p['returned'],65)
    def test_assumed_terms_labeled(self):
        s=snap();s['payload']['odds_quotes']['A'][0]['places_paid']=None
        quote,_=locked_quote(s,'A','betright')
        self.assertEqual(settle(quote,2,'place10',True)[0]['terms'],'ASSUMED_TOP3_RESEARCH')
    def test_frozen_missing_hybrid_abstains(self):
        maps=ranks_by_model(snap(True),build_shadow(snap()['payload'])['stage291'],rating(None,None,None))
        self.assertIsNone(maps['hybrid50'])
    def test_cohorts_distinct_and_snapshot_unchanged(self):
        samples=[snap(False),snap(True)]
        samples[1]['race_number']=2
        results=[result('A',2),result('B',1),result('C',3)]
        results += [{**r,'race_number':2} for r in results]
        before=deepcopy(samples)
        with patch('stage295_p26c.engine.rank_target',return_value={}),patch('stage295_p26c.engine.research_candidate',side_effect=rating):
            out=evaluate(samples,[],results,[],build_shadow,bookmaker='betright')
        self.assertEqual(samples,before)
        self.assertEqual(out['audit']['retrospective_graded_races'],1)
        self.assertEqual(out['audit']['original_at_lock_races'],1)
        self.assertEqual(out['audit']['matched_three_races'],2)
        self.assertEqual(out['audit']['v2_top1_changes'],2)
        v2=[r for r in out['value_ticket_ledger'] if r['model']=='challenger_v2' and r['strategy']=='place10']
        self.assertTrue(all(x['status']=='SETTLED' for x in v2))
    def test_missing_odds_results_not_fabricated(self):
        s=snap(True)
        with patch('stage295_p26c.engine.rank_target',return_value={}),patch('stage295_p26c.engine.research_candidate',side_effect=rating):
            out=evaluate([s],[],[result('A',2),result('B',1),result('C',3)],[],build_shadow,bookmaker='sportsbet')
        self.assertEqual(out['audit']['settled_bet_rows'],0)
        self.assertIsNone(next(x['roi_pct'] for x in out['roi_summary'] if x['model']=='challenger_v2' and x['strategy']=='place10' and x['cohort']=='ORIGINAL_AT_LOCK'))
    def test_past_scratch_not_reranked(self):
        official=[result('A',2),result('B',1),result('C',3)];official[0]['scratched']=True
        with patch('stage295_p26c.engine.rank_target',return_value={}),patch('stage295_p26c.engine.research_candidate',side_effect=rating):
            out=evaluate([snap(True)],[],official,[],build_shadow,bookmaker='betright')
        self.assertEqual(out['audit']['original_at_lock_races'],0)
