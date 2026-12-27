import unittest
from datetime import datetime,timedelta,timezone
from copy import deepcopy
from stage295_p410.engine import capture,counts,digest,parse_time

T=datetime(2026,12,27,2,tzinfo=timezone.utc)

def fake():
    start=T+timedelta(hours=1)
    return {'batch_id':'a0000000-0000-4000-8000-000000000001','race_date':'2026-12-27',
      'track':'Flemington','race_number':1,'created_at':(T-timedelta(minutes=5)).isoformat(),
      'scheduled_start_utc':start.isoformat(),'payload_sha256':'fixture',
      'payload':{'scheduled_start_utc':start.isoformat(),
       'source_times':{'form_response_received_utc':(T-timedelta(minutes=7)).isoformat()},
       'rankings':[{'horse':'A','rank':1},{'horse':'B','rank':2},{'horse':'C','rank':3}],
       'form_response_raw':{'runners':[{'name':'A','trainer':'Coach Alpha','jockey':'Rider Alpha'},
                                      {'name':'B','trainer':'Coach Beta','jockey':'Rider Beta'},
                                      {'name':'C','trainer':'Coach Gamma','jockey':'Rider Gamma'}]},
       'stage291':{'full_field_comparison_available':True,'ranking_entries':[
           {'horse':'A','challenger_rank':1,'challenger_points':1.0},
           {'horse':'B','challenger_rank':2,'challenger_points':0.5},
           {'horse':'C','challenger_rank':3,'challenger_points':0.1}]}}}

def result(name,pos,day='2026-12-25',imported=None,trainer='Coach Alpha',jockey='Rider Alpha'):
    return {'race_date':day,'track':'Moe','race_number':2,'horse':name,
      'horse_key':name,'trainer':trainer,'jockey':jockey,'finishing_position':pos,
      'result_status':'final','scratched':False,
      'imported_at':imported or (T-timedelta(days=1)).isoformat()}

class TestCapture(unittest.TestCase):
    def test_success(self):
        r,reason=capture(fake(),[],now=T)
        self.assertIsNone(reason);self.assertEqual(set(r['rankings']),{'baseline','trainer','jockey','combined'})
        self.assertEqual(len(r['rankings']['jockey']),3);self.assertFalse(r['odds_used_in_ranking'])
    def test_immutability(self):
        snap=fake();prior=deepcopy(snap);capture(snap,[],now=T);self.assertEqual(snap,prior)
    def test_after_start_abstains(self):self.assertIsNotNone(capture(fake(),[],now=T+timedelta(hours=2))[1])
    def test_before_lock_abstains(self):self.assertIsNotNone(capture(fake(),[],now=T-timedelta(hours=10))[1])
    def test_missing_shadow_abstains(self):
        s=fake();del s['payload']['stage291'];self.assertEqual(capture(s,[],now=T)[1],'NO_FROZEN_COMPLETE_STAGE291')
    def test_incomplete_field_abstains(self):
        s=fake();s['payload']['stage291']['ranking_entries'].pop()
        self.assertEqual(capture(s,[],now=T)[1],'INCOMPLETE_FROZEN_FIELD')
    def test_no_prerace_score_fabrication(self):
        r,_=capture(fake(),[],now=T)
        self.assertTrue(all(x['jockey_signal'] is None for x in r['connection_evidence']))
    def test_imported_after_lock_excluded(self):
        h=[result('old',1,imported=(T-timedelta(minutes=2)).isoformat())]
        self.assertEqual(counts(h,'trainer','Coach Alpha',T-timedelta(minutes=5),'2026-12-27'),(0,0,0))
    def test_future_result_excluded(self):
        h=[result('old',1,day='2026-12-27')]
        self.assertEqual(counts(h,'trainer','Coach Alpha',T,'2026-12-27'),(0,0,0))
    def test_prelock_result_allowed(self):
        h=[result('old',1)];self.assertEqual(counts(h,'trainer','Coach Alpha',T,'2026-12-27'),(1,1,1))
    def test_duplicate_result_excluded(self):
        h=[result('old',1),result('old',1)];self.assertEqual(counts(h,'trainer','Coach Alpha',T,'2026-12-27'),(0,0,0))
    def test_nonfinal_excluded(self):
        h=[result('old',1)];h[0]['result_status']='pending'
        self.assertEqual(counts(h,'trainer','Coach Alpha',T,'2026-12-27'),(0,0,0))
    def test_scratched_excluded(self):
        h=[result('old',1)];h[0]['scratched']=True
        self.assertEqual(counts(h,'trainer','Coach Alpha',T,'2026-12-27'),(0,0,0))
    def test_missing_import_timestamp_excluded(self):
        h=[result('old',1)];h[0]['imported_at']=None
        self.assertEqual(counts(h,'trainer','Coach Alpha',T,'2026-12-27'),(0,0,0))
    def test_invalid_timestamp(self):self.assertIsNone(parse_time('garbage'))
    def test_tamper_hash(self):
        r,_=capture(fake(),[],now=T);proof=r.pop('capture_sha256');self.assertEqual(proof,digest(r))
        r['rankings']['baseline'][0]['horse']='SNEAK';self.assertNotEqual(proof,digest(r))
    def test_invalid_duplicate_runners(self):
        s=fake();s['payload']['form_response_raw']['runners'][1]['name']='A'
        self.assertEqual(capture(s,[],now=T)[1],'DUPLICATE_SOURCE_RUNNER')
    def test_no_odds_effect(self):
        s=fake();one,_=capture(s,[],now=T)
        s['payload']['odds_quotes']={'A':[{'win':1000}]}
        two,_=capture(s,[],now=T)
        self.assertEqual(one['rankings'],two['rankings'])
    def test_rate_signal_frozen(self):
        h=[result('h'+str(i),1 if i<10 else 2) for i in range(50)]
        r,_=capture(fake(),h,now=T)
        self.assertEqual(r['p49_factor'],2.0)
        self.assertTrue(any(x['jockey_signal'] is not None for x in r['connection_evidence']))

if __name__=='__main__':unittest.main()
