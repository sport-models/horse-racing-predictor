import os
import unittest
from datetime import datetime, timezone
from unittest.mock import patch
from stage295_p27.shadow import attach_challenger_v2_nonblocking as attach, FIELD

NOW=datetime(2026,12,26,2,0,tzinfo=timezone.utc)

def sample():
    return {'race_date':'2026-12-26','track':'Test','race_number':1,
      'scheduled_start_utc':'2026-12-26T04:00:00+00:00',
      'source_times':{'form_response_received_utc':'2026-12-26T01:30:00+00:00'},
      'form_response_sha256':'fake-valid-source-hash',
      'model_version':'prod-v0.2',
      'rankings':[{'horse':'Horse A','rank':1,'score':82.0},{'horse':'Horse B','rank':2,'score':80.0}],
      'stage291':{'full_field_comparison_available':True,'challenger_top1':'Horse A',
        'ranking_entries':[{'horse':'Horse A','challenger_rank':1},
          {'horse':'Horse B','challenger_rank':2}]}}

class Tests(unittest.TestCase):
 def test_no_db_call_on_missing_shadow(self):
    p=sample();del p['stage291']
    x=attach(p,None,now=NOW,clock=lambda:NOW,history_loader=lambda *a: self.fail('fetched'))
    self.assertEqual(x[FIELD]['status'],'ABSTAIN')
 def test_after_start_abstains(self):
    x=attach(sample(),None,now=datetime(2026,12,26,5,tzinfo=timezone.utc),history_loader=lambda *a:self.fail('fetched'))
    self.assertEqual(x[FIELD]['reason'],'NOT_PROVABLY_BEFORE_SCHEDULE')
 def test_unavailable_db_never_blocks(self):
    def fail(*a):raise ConnectionError('SECRET_KEY_MUST_NOT_APPEAR')
    x=attach(sample(),None,now=NOW,history_loader=fail,clock=lambda:NOW)
    self.assertEqual(x[FIELD]['status'],'ERROR')
    self.assertNotIn('SECRET_KEY',str(x[FIELD]))
 def test_disabled(self):
    with patch.dict(os.environ,{'STAGE295_P27_ENABLED':'0'}):
      x=attach(sample(),None,now=NOW,history_loader=lambda *a:self.fail('fetched'))
    self.assertEqual(x[FIELD]['reason'],'DISABLED_BY_OPERATOR')
 def test_idempotence(self):
    p=sample();p[FIELD]={'status':'PREVIOUS'}
    x=attach(p,None,now=NOW)
    self.assertIs(x,p)
 def test_original_payload_untouched(self):
    p=sample();x=attach(p,None,now=NOW,history_loader=lambda *a:[],clock=lambda:NOW)
    self.assertNotIn(FIELD,p)
    self.assertEqual(x['rankings'],p['rankings'])
 def test_valid_field_with_stub_candidate(self):
    fake={'status':'RESEARCH_FULL_FIELD','reason':None,'coverage':{'field_size':2},
      'runners':[
       {'horse':'Horse A','horse_key':'horsea','v2_rank':1,'v2_score':1.0,
        'challenger_rank':1,'production_rank':1,'rating_index':1500,'rating_gap_vs_field':0,
        'prior_observed_starts':0,'opponent_evidence_coverage':0,
        'opposition_evidence_confidence':0,'opposition_delta':0},
       {'horse':'Horse B','horse_key':'horseb','v2_rank':2,'v2_score':0.0,
        'challenger_rank':2,'production_rank':2,'rating_index':1500,'rating_gap_vs_field':0,
        'prior_observed_starts':0,'opponent_evidence_coverage':0,
        'opposition_evidence_confidence':0,'opposition_delta':0}]}
    with patch('stage295_p27.shadow.rank_target',return_value={'eligible_previous_rows':0,'eligible_previous_races':0}),\
         patch('stage295_p27.shadow.research_candidate',return_value=fake):
      x=attach(sample(),None,now=NOW,clock=lambda:NOW,history_loader=lambda *a:[])
    self.assertEqual(x[FIELD]['status'],'FULL_FIELD')
    self.assertEqual(x[FIELD]['top1'],'Horse A')
    self.assertEqual(len(x[FIELD]['rankings']),2)
 def test_no_publication_if_after_start(self):
    late=datetime(2026,12,26,4,1,tzinfo=timezone.utc)
    fake={'status':'RESEARCH_FULL_FIELD','coverage':{},'runners':[]}
    with patch('stage295_p27.shadow.rank_target',return_value={'eligible_previous_rows':0,'eligible_previous_races':0}),\
         patch('stage295_p27.shadow.research_candidate',return_value=fake):
      x=attach(sample(),None,now=NOW,clock=lambda:late,history_loader=lambda *a:[])
    self.assertNotEqual(x[FIELD]['status'],'FULL_FIELD')

if __name__=='__main__': unittest.main()
