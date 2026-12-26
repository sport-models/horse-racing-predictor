import unittest
from stage295_p2.engine import extract,controlled_field_strength,gated_opposition_feature


def snapshot(runners):
    return {'race_date':'2026-12-24','track':'Wagga','race_number':7,
            'created_at':'2026-12-23T23:00:00Z','scheduled_start_utc':'2026-12-24T02:00:00Z',
            'payload':{'form_response_raw':{'runners':runners},'rankings':[{'horse':r['name'],'rank':i+1} for i,r in enumerate(runners)],
                       'source_times':{'form_response_received_utc':'2026-12-23T22:58:00Z'}}}

class AuditTest(unittest.TestCase):
    def test_realistic_aggregate_only_blocks_strength(self):
        a=extract([snapshot([{'name':'Alpha','runnerId':'a','stats':{'overall':{'starts':8,'wins':2,'places':3}},'form':'124','scratched':False}])])
        self.assertEqual(a['audit']['certified_opponent_strength_runners'],0)
        self.assertEqual(a['runner_evidence'][0]['opposition_status'],'NO_STRUCTURED_PRIOR_RUNS')
    def test_dated_run_without_opponents(self):
        r={'name':'Alpha','pastRuns':[{'prior_start_utc':'2026-11-02T00:00:00Z','position':1}]}
        a=extract([snapshot([r])]);self.assertEqual(a['audit']['dated_history_runners'],1)
        self.assertEqual(a['runner_evidence'][0]['opposition_status'],'DATED_PRIOR_RUNS_NO_OPPONENTS')
    def test_future_run_not_accepted(self):
        r={'name':'Alpha','pastRuns':[{'prior_start_utc':'2026-12-25T00:00:00Z','opponents':[{'horse':'B'}]}]}
        a=extract([snapshot([r])]);self.assertEqual(a['audit']['dated_history_runners'],0)
    def test_blank_field(self):
        a=extract([snapshot([])]);self.assertEqual(a['audit']['source_runners'],0)
    def test_duplicate_snapshot_flagged(self):
        a=extract([snapshot([]),snapshot([])]);self.assertEqual(a['audit']['issues'],1)
    def test_synthetic_counterfactual(self):
        a=controlled_field_strength(.7,[.1,.2,.3],[.8,.9,1.0]);self.assertEqual(a['weak_field_rank'],1)
        self.assertEqual(a['strong_field_rank'],4)
        self.assertGreater(a['weak_field_relative_probability'],a['strong_field_relative_probability'])
        self.assertFalse(a['calibrated_win_probability'])
    def test_invalid_counterfactual(self):
        with self.assertRaises(ValueError):controlled_field_strength(.7,[],[.5])
    def test_gate_rejects_missing_evidence(self):
        with self.assertRaisesRegex(ValueError,'BLOCK'):gated_opposition_feature([{'prior_start_utc':'2026-01-01T00:00:00Z'}],'2026-12-24T00:00:00Z')
    def test_gate_rejects_future_vintage(self):
        with self.assertRaisesRegex(ValueError,'BLOCK'):
            gated_opposition_feature([{'prior_start_utc':'2026-01-01T00:00:00Z','evidence_captured_at_utc':'2026-12-25T00:00:00Z','opponent_strength_certified':True,'pre_race_opponents_mean_ability':.5}],'2026-12-24T00:00:00Z')
    def test_gate_accepts_certified_historical_only(self):
        r={'prior_start_utc':'2026-01-01T00:00:00Z','evidence_captured_at_utc':'2026-10-01T00:00:00Z','opponent_strength_certified':True,'pre_race_opponents_mean_ability':.5}
        a=gated_opposition_feature([r],'2026-12-24T00:00:00Z');self.assertEqual(a['certified_prior_runs'],1)
        self.assertIsNone(a['prediction_probability'])
    def test_no_learnt_value_without_data(self):
        with self.assertRaisesRegex(ValueError,'BLOCK'):gated_opposition_feature([],'2026-12-24T00:00:00Z')
    def test_duplicate_runner_flagged(self):
        a=extract([snapshot([{'name':'A'}, {'name':'A'}])]);self.assertEqual(a['audit']['issues'],1)

if __name__=='__main__':unittest.main()
