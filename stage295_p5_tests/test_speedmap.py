import copy
import unittest
from datetime import datetime,timedelta,timezone
from stage295_p5.engine import audit, verify, timestamp

T=datetime(2026,12,28,0,tzinfo=timezone.utc)
def ts(hours=0):return (T+timedelta(hours=hours)).isoformat()
def snapshot():
    return {'race_date':'2026-12-28','track':'Moe','race_number':1,'created_at':ts(-1),
      'scheduled_start_utc':ts(2), 'rankings':[{'horse':x,'rank':i+1} for i,x in enumerate(['A','B','C','D'])]}
def evidence():
    return [{'horse':x,'source':'recorded-race-sectionals','early_speed_index':speed,
      'observed_at_utc':ts(-5),'imported_at_utc':ts(-4),'updated_at_utc':ts(-3)}
      for x,speed in [('A',96),('B',90),('C',84),('D',20)]]

class TestSpeedMap(unittest.TestCase):
    def test_success(self):
        r=audit(snapshot(),evidence(),now=ts());self.assertEqual(r['status'],'RESEARCH_ONLY');self.assertEqual(r['tempo_scenario'],'HIGH');self.assertTrue(verify(r))
    def test_immutability(self):
        s=snapshot();e=evidence();s0=copy.deepcopy(s);e0=copy.deepcopy(e);audit(s,e,now=ts());self.assertEqual((s,e),(s0,e0))
    def test_deterministic(self):self.assertEqual(audit(snapshot(),evidence(),now=ts()),audit(snapshot(),evidence(),now=ts()))
    def test_late_updated_excluded(self):
        e=evidence();e[0]['updated_at_utc']=ts();r=audit(snapshot(),e,now=ts());self.assertEqual(r['reason'],'INCOMPLETE_VERIFIED_SPEED_COVERAGE')
    def test_missing_import_excluded(self):
        e=evidence();del e[0]['imported_at_utc'];self.assertEqual(audit(snapshot(),e,now=ts())['status'],'ABSTAIN')
    def test_duplicate_excluded(self):
        e=evidence();e.append(copy.deepcopy(e[0]));self.assertEqual(audit(snapshot(),e,now=ts())['status'],'ABSTAIN')
    def test_missing_source_excluded(self):
        e=evidence();e[0]['source']='';self.assertEqual(audit(snapshot(),e,now=ts())['status'],'ABSTAIN')
    def test_missing_speed_excluded(self):
        e=evidence();del e[0]['early_speed_index'];self.assertEqual(audit(snapshot(),e,now=ts())['status'],'ABSTAIN')
    def test_invalid_speed_excluded(self):
        e=evidence();e[0]['early_speed_index']=101;self.assertEqual(audit(snapshot(),e,now=ts())['status'],'ABSTAIN')
    def test_no_future_snapshot(self):self.assertEqual(audit(snapshot(),evidence(),now=ts(-2))['status'],'ABSTAIN')
    def test_no_post_start(self):self.assertEqual(audit(snapshot(),evidence(),now=ts(3))['status'],'ABSTAIN')
    def test_no_naive_time(self):self.assertIsNone(timestamp('2026-12-28T00:00:00'))
    def test_tamper(self):
        r=audit(snapshot(),evidence(),now=ts());r['speed_map'][0]['horse']='SNEAK';self.assertFalse(verify(r))
    def test_odds_independence(self):
        s=snapshot();one=audit(s,evidence(),now=ts());s['payload']={'odds_quotes':{'A':1000},'rankings':s['rankings']};two=audit(s,evidence(),now=ts());self.assertEqual(one['research_rankings'],two['research_rankings'])
    def test_no_source_data_no_guess(self):self.assertEqual(audit(snapshot(),[],now=ts())['reason'],'INCOMPLETE_VERIFIED_SPEED_COVERAGE')
    def test_bad_rank_abstains(self):
        s=snapshot();s['rankings'][1]['rank']=1;self.assertEqual(audit(s,evidence(),now=ts())['status'],'ABSTAIN')
    def test_unknown_horse_ignored(self):
        e=evidence();e[0]['horse']='X';self.assertEqual(audit(snapshot(),e,now=ts())['status'],'ABSTAIN')

if __name__=='__main__':unittest.main()
