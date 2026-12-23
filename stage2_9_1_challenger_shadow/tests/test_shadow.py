import copy, unittest
from stage2_9_1_challenger_shadow.shadow import build_shadow
from stage2_9_1_challenger_shadow.install_release import patched
ANCHOR = "    payload = attach_stage273(payload)  # production class hook\n"

TEMPLATE={'rankings':[{'horse':'Alpha','rank':1,'score':44},{'horse':'Bravo','rank':2,'score':30}],
    'model_version':'v0.2', 'track':'Test Park',
    'scheduled_start_utc':'2026-12-22T05:00:00+00:00',
    'source_times':{'form_response_received_utc':'2026-12-22T01:00:00+00:00'},
    'scheduled_race_raw':{'distance':'1400m','condition':'Good 4'},
    'form_response_sha256':'testhash',
    'form_response_raw':{'runners':[
      {'name':'Alpha','stats':{'overall':{'starts':4,'wins':0,'places':1}, 'conditions':{'good':{'starts':3,'wins':0}}}},
      {'name':'Bravo','stats':{'overall':{'starts':6,'wins':2,'places':4}, 'conditions':{'good':{'starts':3,'wins':2}}}}]}}

class TestShadow(unittest.TestCase):
    def test_independent_selection_can_change(self):
        p=build_shadow(copy.deepcopy(TEMPLATE));s=p['stage291']
        self.assertTrue(s['candidate_differs_from_production']);self.assertEqual(s['challenger_top1'],'Bravo')
        self.assertEqual(p['rankings'],TEMPLATE['rankings']);self.assertFalse(s['promotion_approved'])
    def test_idempotent(self):
        a=build_shadow(copy.deepcopy(TEMPLATE));self.assertEqual(build_shadow(a),a)
    def test_no_history_aggregate_label(self):
        s=build_shadow(copy.deepcopy(TEMPLATE))['stage291']
        self.assertEqual(s['detailed_history_runners'],0)
        self.assertEqual(s['aggregate_proxy_runners'],2)
        self.assertFalse(s['full_field_detailed_history_available'])
        self.assertTrue(s['full_field_comparison_available'])
    def test_no_scores_abstain(self):
        p=copy.deepcopy(TEMPLATE)
        for r in p['form_response_raw']['runners']:r['stats']={'overall':{'starts':0,'wins':0,'places':0}}
        s=build_shadow(p)['stage291'];self.assertIsNone(s['challenger_top1']);self.assertFalse(s['full_field_comparison_available'])
    def test_scratching_keeps_locked_field_only(self):
        p=copy.deepcopy(TEMPLATE)
        p['form_response_raw']['runners'].append({'name':'Scratched','scratched':True})
        s=build_shadow(p)['stage291'];self.assertEqual(s['field_size'],2)
    def test_bad_timestamp_rejected(self):
        p=copy.deepcopy(TEMPLATE);p['source_times']['form_response_received_utc']='2026-12-23T01:00:00Z'
        with self.assertRaises(ValueError): build_shadow(p)
    def test_unknown_horse_rejected(self):
        p=copy.deepcopy(TEMPLATE);p['rankings'][1]['horse']='Unknown'
        with self.assertRaises(ValueError): build_shadow(p)
    def test_original_payload_immutable(self):
        p=copy.deepcopy(TEMPLATE);original=copy.deepcopy(p);build_shadow(p)
        self.assertEqual(p,original)
    def test_installer_idempotent(self):
        source='def archive_locked_batch(db, batch, prepared):\n'+ANCHOR
        out,changed=patched(source);self.assertTrue(changed)
        out2,changed=patched(out);self.assertFalse(changed);self.assertEqual(out,out2)
    def test_install_missing_hook(self):
        with self.assertRaises(ValueError):patched('def f(): pass\n')

if __name__=='__main__':unittest.main()
