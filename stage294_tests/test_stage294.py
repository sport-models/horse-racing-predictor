import unittest
from stage294.engine import settle,process_rows,common_races,summary,prospective_hybrid_observations

class SettlementTests(unittest.TestCase):
    def test_ew_first(self):
        r=settle(1,8,2.6);self.assertEqual((r['stake'],r['win_return'],r['place_return'],r['profit']),(20,80,26,86))
    def test_ew_second(self):
        r=settle(2,8,2.6);self.assertEqual((r['win_return'],r['place_return'],r['profit']),(0,26,6))
    def test_ew_third(self):
        self.assertEqual(settle(3,8,2.6)['profit'],6)
    def test_ew_fourth_loss(self):
        self.assertEqual(settle(4,8,2.6)['profit'],-20)
    def test_win_only_third_loses(self):
        r=settle(3,8,1.99);self.assertEqual((r['stake'],r['place_return'],r['profit']),(10,0,-10))
    def test_boundary_place_two_is_ew(self):
        self.assertEqual(settle(2,4,2)['profit'],0)
    def test_win_only_first(self):
        self.assertEqual(settle(1,3,1.5)['profit'],20)
    def test_two_way_win_dead_heat(self):
        r=settle(1,8,2.6,2);self.assertEqual((r['win_return'],r['place_return'],r['profit']),(40,26,46))
    def test_place_only_top3_does_not_depend_on_top3_hit(self):
        row={'date':'2026-12-24','track':'Wagga','race_number':1,'candidate':'prod_original','selected_horse':'Horse A','performance_status':'VALID','bet_status':'EW_TERMS_NOT_ARCHIVED','win_odds':8,'place_odds':2.6,'top3_hit':0}
        results=[{'race_date':'2026-12-24','track':'Wagga','race_number':1,'horse':'Horse A','finishing_position':2,'result_status':'final','scratched':False},
                 {'race_date':'2026-12-24','track':'Wagga','race_number':1,'horse':'Horse B','finishing_position':1,'result_status':'final','scratched':False}]
        r=process_rows([row],results)[0];self.assertEqual((r['status'],r['place_return'],r['profit']),('SETTLED_ASSUMED_TOP3',26,6))
    def test_stale_quote_excluded(self):
        row={'date':'2026-12-24','track':'Wagga','race_number':1,'candidate':'prod_original','selected_horse':'A','performance_status':'VALID','bet_status':'SPORTSBET_PRICE_STALE','win_odds':8,'place_odds':2.6}
        self.assertEqual(process_rows([row],[])[0]['status'],'SPORTSBET_PRICE_STALE')
    def test_pending_not_counted(self):
        row={'date':'2026-12-24','track':'Wagga','race_number':1,'candidate':'prod_original','selected_horse':'A','performance_status':'VALID','bet_status':'EW_TERMS_NOT_ARCHIVED','win_odds':8,'place_odds':2.6}
        results=[{'race_date':'2026-12-24','track':'Wagga','race_number':1,'horse':'A','finishing_position':2,'result_status':'pending','scratched':False}]
        self.assertEqual(process_rows([row],results)[0]['status'],'RESULTS_NOT_FINAL')
    def test_summary_separates_place(self):
        base=dict(candidate='hybrid_50',status='SETTLED_ASSUMED_TOP3')
        rows=[dict(base,**settle(1,8,2.6)),dict(base,**settle(2,8,2.6))]
        x=summary(rows)[0];self.assertEqual((x['total_stake'],x['win_return'],x['place_return'],x['profit'],x['roi_pct']),(40,80,52,92,230))
    def test_common_race_all_three(self):
        rows=[]
        for race in (1,2):
            for model in ('prod_original','chal_original','hybrid_locked_293'):
                rows.append(dict(date='2026-12-24',track='Wagga',race_number=race,candidate=model,status='SETTLED_ASSUMED_TOP3' if race==1 or model!='chal_original' else 'SPORTSBET_PRICE_MISSING'))
        self.assertEqual(len(common_races(rows,('prod_original','chal_original','hybrid_locked_293'))),3)
    def test_locked_hybrid_uses_snapshot(self):
        q={'bookmaker':'sportsbet','stale':False,'win':5,'place':2.1}
        snap={'race_date':'2026-12-24','track':'Wagga','race_number':1,'payload':{'stage293':{'status':'FULL_FIELD','top1':'Horse A','rankings':[{'horse':'Horse A','rank':1}]},'odds_quotes':{'Horse A':[q]}}}
        row=prospective_hybrid_observations([snap])[0]
        self.assertEqual((row['candidate'],row['selected_horse'],row['bet_status']),('hybrid_locked_293','Horse A','EW_TERMS_NOT_ARCHIVED'))

if __name__=='__main__':unittest.main()
