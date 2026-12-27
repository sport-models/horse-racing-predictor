import copy, os, subprocess, sys, tempfile, unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import patch
from stage295_p37.shadow import attach_suitability_nonblocking, FIELD
from stage295_p37.__main__ import inspect

NOW=datetime(2026,12,26,23,0,tzinfo=timezone.utc)

def sample():
    def horse(name,place,weight,barrier):
        return {'name':name,'stats':{'overall':{'starts':12,'wins':2,'places':5},
                'distance':{'starts':6,'wins':1,'places':place},
                'track':{'starts':4,'wins':1,'places':2},
                'conditions':{'soft':{'starts':5,'wins':1,'places':2}}},
                'weight':weight,'barrier':barrier,'speedMap':{'runningStyle':'P','earlySpeedIndex':5.5}}
    raw=[horse('Alpha',5,55,1),horse('Beta',1,59,8),horse('Gamma',3,57,5)]
    p={'race_date':'2026-12-27','track':'Wagga','race_number':2,
       'scheduled_start_utc':(NOW+timedelta(hours=3)).isoformat(),
       'source_times':{'form_response_received_utc':(NOW-timedelta(minutes=1)).isoformat()},
       'form_response_sha256':'SHA-example-not-real','model_version':'v0.2',
       'rankings':[{'horse':n,'rank':i+1,'score':50-i} for i,n in enumerate(('Alpha','Beta','Gamma'))],
       'form_response_raw':{'runners':raw,'distance':'1400m','condition':'Soft 6'},
       'scheduled_race_raw':{'distance':'1400m','condition':'Soft 6'},
       'stage291':{'full_field_comparison_available':True,'ranking_entries':[
           {'horse':n,'challenger_rank':i+1} for i,n in enumerate(('Alpha','Beta','Gamma'))]},
       'stage295_p27':{'status':'FULL_FIELD','rankings':[
           {'horse':n,'v2_rank':i+1,'v2_score':1-(i/2)} for i,n in enumerate(('Alpha','Beta','Gamma'))]}}
    return p

class CaptureTests(unittest.TestCase):
    def call(self,p,**kw):return attach_suitability_nonblocking(p,now=NOW,clock=lambda:NOW+timedelta(seconds=1),**kw)
    def test_full_v2(self):
        p=sample();before=copy.deepcopy(p);out=self.call(p)
        self.assertEqual(out[FIELD]['status'],'FULL_FIELD')
        self.assertEqual(out[FIELD]['baseline_cohort'],'FROZEN_V2')
        self.assertEqual(len(out[FIELD]['rankings']),3)
        self.assertEqual({k:v for k,v in out.items() if k!=FIELD},before)
        self.assertNotIn('odds_quotes',out[FIELD])
        self.assertEqual(out[FIELD]['database_reads'],0)
    def test_fallback_is_explicitly_challenger_only(self):
        p=sample();p['stage295_p27']={'status':'ABSTAIN','reason':'NO_HISTORY'}
        out=self.call(p)[FIELD]
        self.assertEqual(out['status'],'FULL_FIELD')
        self.assertEqual(out['baseline_cohort'],'FROZEN_CHALLENGER_ONLY')
        self.assertEqual(out['v2_receipt_status'],'ABSTAIN')
    def test_missing_challenger_abstains(self):
        p=sample();p.pop('stage291');r=self.call(p)[FIELD]
        self.assertEqual(r['status'],'ABSTAIN')
    def test_invalid_field_abstains(self):
        p=sample();p['form_response_raw']['runners'][0]['name']='Beta';r=self.call(p)[FIELD]
        self.assertEqual(r['status'],'ABSTAIN')
    def test_after_schedule_no_rankings(self):
        p=sample();p['scheduled_start_utc']=(NOW-timedelta(seconds=1)).isoformat()
        out=self.call(p)[FIELD];self.assertEqual(out['status'],'ABSTAIN');self.assertEqual(out['rankings'],[])
    def test_disabled(self):
        with patch.dict(os.environ,{'STAGE295_P37_ENABLED':'0'}):
            r=self.call(sample())[FIELD]
            self.assertEqual(r['reason'],'DISABLED_BY_OPERATOR')
    def test_computation_overrun_no_prelock_claim(self):
        p=sample();p['scheduled_start_utc']=(NOW+timedelta(milliseconds=100)).isoformat()
        r=self.call(p)[FIELD];self.assertEqual(r['status'],'ABSTAIN')
        self.assertEqual(r['reason'],'SUITABILITY_COMPLETED_AT_OR_AFTER_SCHEDULE')
        self.assertFalse(r['rankings'])
    def test_odds_independent(self):
        p=sample();a=self.call(p)[FIELD]
        p['odds_quotes']={'Alpha':[{'win':9999,'place':9999}]}
        b=self.call(p)[FIELD]
        self.assertEqual(a,b)
    def test_outcomes_independent(self):
        p=sample();a=self.call(p)[FIELD]
        p['race_results']=[{'horse':'Beta','position':1}]
        self.assertEqual(a,self.call(p)[FIELD])
    def test_idempotent(self):
        p=self.call(sample())
        self.assertEqual(self.call(p),p)
    def test_failure_nonblocking(self):
        p=sample()
        with patch('stage295_p37.shadow.candidate',side_effect=RuntimeError('secret details')):
            r=self.call(p)[FIELD]
            self.assertEqual(r['status'],'ERROR')
            self.assertEqual(r['reason'],'SUITABILITY_CAPTURE_FAILED_RuntimeError')
            self.assertNotIn('secret details',str(r))
    def test_inspector(self):
        p=self.call(sample())
        rows,audit=inspect([{'race_date':'2026-12-27','track':'Wagga','race_number':2,'payload':p}])
        self.assertEqual(audit['valid_full_fields'],1)
        self.assertEqual(audit['invalid_full_fields'],0)
    def test_inspector_detects_malformed_rank(self):
        p=self.call(sample());p[FIELD]['rankings'][0]['p3_rank']=99
        rows,audit=inspect([{'race_date':'2026-12-27','track':'Wagga','race_number':2,'payload':p}])
        self.assertEqual(audit['invalid_full_fields'],1)
    def test_missing_prior_lock_not_backfilled(self):
        rows,audit=inspect([{'race_date':'2026-12-26','track':'Wagga','race_number':2,'payload':sample() }])
        self.assertEqual(rows[0]['p37_status'],'MISSING')
        self.assertEqual(audit['valid_full_fields'],0)
    def test_frozen_p3_coefficients(self):
        r=self.call(sample())[FIELD]
        self.assertEqual(r['component_weights']['distance'],0.3)
        self.assertEqual(r['fixed_overlay_max_adjustment'],0.2)

class InstallTests(unittest.TestCase):
    def test_install_then_idempotent(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);(p/'stage295_p37').mkdir();(p/'stage295_p37/shadow.py').write_text('')
            (p/'v061_prospective.py').write_text('def f():\n'
                '    payload = attach_challenger_v2_nonblocking(payload, db_client)\n'
                '    if p27_datetime.now(p27_timezone.utc) >= p27_iso(payload["scheduled_start_utc"]):\n'
                '        raise ValueError("Prospective archive cut off: scheduled start elapsed during shadow calculation")\n')
            installer=Path(__file__).resolve().parents[1]/'install_p37.py'
            a=subprocess.run([sys.executable,str(installer)],cwd=d,capture_output=True,text=True)
            self.assertEqual(a.returncode,0,a.stdout+a.stderr)
            b=subprocess.run([sys.executable,str(installer)],cwd=d,capture_output=True,text=True)
            self.assertEqual(b.returncode,0,b.stdout+b.stderr)
            s=(p/'v061_prospective.py').read_text()
            self.assertEqual(s.count('payload = attach_suitability_nonblocking(payload)'),1)
            self.assertTrue((p/'v061_prospective.py.pre_p37.bak').exists())
    def test_missing_p27_refuses_to_edit(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);(p/'stage295_p37').mkdir();(p/'stage295_p37/shadow.py').write_text('')
            (p/'v061_prospective.py').write_text('def other(): pass\n')
            installer=Path(__file__).resolve().parents[1]/'install_p37.py'
            a=subprocess.run([sys.executable,str(installer)],cwd=d,capture_output=True,text=True)
            self.assertNotEqual(a.returncode,0)
            self.assertEqual((p/'v061_prospective.py').read_text(),'def other(): pass\n')
if __name__=='__main__':unittest.main()
