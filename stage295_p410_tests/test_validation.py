"""Offline validation safety and settlement regression tests."""
import copy
import unittest
from datetime import datetime, timezone
from stage295_p410.engine import capture, digest
from stage295_p410.validation import evaluate_receipts

T=datetime(2026,12,27,2,tzinfo=timezone.utc)


def fixtures():
    start='2026-12-27T03:00:00+00:00'
    snapshot={'batch_id':'a0000000-0000-4000-8000-000000000001','race_date':'2026-12-27',
      'track':'Flemington','race_number':1,'created_at':'2026-12-27T01:55:00+00:00',
      'scheduled_start_utc':start,'payload_sha256':'fixture',
      'payload':{'scheduled_start_utc':start,'source_times':{'form_response_received_utc':'2026-12-27T01:53:00+00:00'},
       'rankings':[{'horse':'A','rank':1},{'horse':'B','rank':2},{'horse':'C','rank':3}],
       'form_response_raw':{'runners':[{'name':'A','trainer':'TA','jockey':'JA'},
             {'name':'B','trainer':'TB','jockey':'JB'},{'name':'C','trainer':'TC','jockey':'JC'}]},
       'stage291':{'full_field_comparison_available':True,'ranking_entries':[
         {'horse':'A','challenger_rank':2,'challenger_points':0.5},
         {'horse':'B','challenger_rank':1,'challenger_points':1.0},
         {'horse':'C','challenger_rank':3,'challenger_points':0.1}]}}}
    receipt,reason=capture(snapshot,[],now=T)
    assert reason is None,reason
    outcomes=[{'race_date':'2026-12-27','track':'Flemington','race_number':1,'horse':h,
               'finishing_position':p,'scratched':False,'result_status':'final'} for h,p in [('A',2),('B',1),('C',3)]]
    prices=[{'race_date':'2026-12-27','track':'Flemington','race_number':1,'horse':h,
             'captured_at_utc':'2026-12-27T01:54:00+00:00','verified':True,
             'win_decimal_odds':(3 if h=='B' else 5),'place_decimal_odds':2,
             'paid_places':2,'win_eligible':True,'place_eligible':True} for h in ('A','B','C')]
    return receipt,outcomes,prices


class ValidationTests(unittest.TestCase):
    def test_win_place_roi_and_challenger_separate(self):
        c,o,p=fixtures()
        result=evaluate_receipts([c],o,p)
        self.assertEqual(result['graded_races'],1)
        self.assertEqual(result['scenarios']['baseline']['top1_wins'],0)
        self.assertEqual(result['scenarios']['challenger']['top1_wins'],1)
        self.assertEqual(result['scenarios']['challenger']['win_profit_units'],'2')
        self.assertEqual(result['scenarios']['baseline']['place_profit_units'],'1')
        self.assertEqual(result['scenarios']['baseline']['win_roi'],-1)
        self.assertFalse(result['promotion_approved'])
    def test_no_odds_effect(self):
        c,o,p=fixtures()
        a=evaluate_receipts([c],o,p)
        p[0]['win_decimal_odds']=1000
        b=evaluate_receipts([c],o,p)
        for mode in a['scenarios']:
            self.assertEqual(a['scenarios'][mode]['top1_wins'], b['scenarios'][mode]['top1_wins'])
        self.assertEqual(a['race_receipts'][0]['scenarios']['baseline']['top1'],b['race_receipts'][0]['scenarios']['baseline']['top1'])
    def test_tampering_abstains(self):
        c,o,p=fixtures();c['rankings']['baseline'][0]['horse']='Altered'
        self.assertEqual(evaluate_receipts([c],o,p)['race_receipts'][0]['reason'],'CAPTURE_DIGEST_MISMATCH')
    def test_future_capture_abstains_even_if_rehashed(self):
        c,o,p=fixtures();c['capture_utc']='2026-12-27T03:01:00+00:00';c['capture_sha256']=digest(c)
        self.assertEqual(evaluate_receipts([c],o,p)['race_receipts'][0]['reason'],'CAPTURE_NOT_PRE_START')
    def test_duplicate_capture_abstains(self):
        c,o,p=fixtures()
        self.assertEqual(evaluate_receipts([c,c],o,p)['graded_races'],0)
    def test_duplicate_outcome_abstains(self):
        c,o,p=fixtures()
        self.assertEqual(evaluate_receipts([c],o+o[:1],p)['graded_races'],0)
    def test_unverified_and_late_prices_no_roi(self):
        c,o,p=fixtures();p[0]['verified']=False
        p[1]['captured_at_utc']='2026-12-27T02:05:00+00:00'
        output=evaluate_receipts([c],o,p)
        self.assertEqual(output['scenarios']['baseline']['verified_win_bets'],0)
        self.assertEqual(output['scenarios']['challenger']['verified_win_bets'],0)
    def test_missing_place_terms_no_roi(self):
        c,o,p=fixtures()
        for x in p:x.pop('paid_places')
        self.assertEqual(evaluate_receipts([c],o,p)['scenarios']['baseline']['place_roi'],None)
    def test_immutable(self):
        c,o,p=fixtures(); original=copy.deepcopy((c,o,p))
        evaluate_receipts([c],o,p)
        self.assertEqual((c,o,p),original)
    def test_unmatched_result_field_abstains(self):
        c,o,p=fixtures();o.pop()
        self.assertEqual(evaluate_receipts([c],o,p)['graded_races'],0)
    def test_no_prospective_receipt_no_data(self):
        result=evaluate_receipts([],[],[])
        self.assertEqual(result['graded_races'],0)
        self.assertIsNone(result['scenarios']['combined']['win_roi'])

if __name__=='__main__':unittest.main()
