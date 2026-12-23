import copy
import unittest
from stage2_9_3_hybrid.shadow import calculate_hybrid,attach_hybrid_nonblocking,production_score


def r(name,form='12345',wins=2,places=4, starts=8):
    return {'name':name,'form':form,'barrier':5,'weight':56,'scratched':False,
            'stats':{'overall':{'starts':starts,'wins':wins,'places':places},
                     'track':{'starts':3,'wins':1},'distance':{'starts':3,'wins':1},
                     'trackDistance':{'starts':2,'wins':1},
                     'conditions':{'good':{'starts':3,'wins':1}}}}


def payload(runners):
    from pandas import DataFrame
    eligible=[x for x in runners if x.get('scratched') is not True]
    df=DataFrame([{'horse':x['name'],'score':production_score(x)} for x in eligible])
    df=df.sort_values('score',ascending=False,na_position='last').reset_index(drop=True)
    rows=[{'horse':x['horse'],'score':x['score'] if x['score']==x['score'] else None,'rank':i+1} for i,x in df.iterrows()]
    return {'model_version':'v0.2','form_response_raw':{'runners':runners,'condition':'Good 4'},
            'scheduled_race_raw':{'condition':'Good 4'},'rankings':rows,
            'form_response_sha256':'abc','stage291':{'status':'FULL_FIELD'}}

class Stage293Tests(unittest.TestCase):
    def test_full_field(self):
        p=payload([r('Alpha'),r('Beta','11112',4,6),r('Gamma','54321',1,3)])
        a=calculate_hybrid(p)
        self.assertEqual(a['status'],'FULL_FIELD')
        self.assertEqual(len(a['rankings']),3)
        self.assertEqual([x['rank'] for x in a['rankings']],[1,2,3])
    def test_exact_stage292_hybrid50_parity(self):
        from stage293_tests.reference_stage292_models import model_ranking
        runners=[r('Alpha'),r('Beta','11112',4,6),r('Gamma','54321',1,3)]
        a=calculate_hybrid(payload(runners))
        self.assertEqual([x['horse'] for x in a['rankings']],model_ranking(runners,'Good 4','hybrid_50'))
    def test_parity_with_null_scores_abstains(self):
        a=calculate_hybrid(payload([r('Alpha'),r('No form','')]))
        self.assertEqual(a['status'],'ABSTAIN')
        self.assertEqual(a['reason'],'PRODUCTION_SCORE_MISSING')
    def test_raw_score_mismatch_abstains(self):
        p=payload([r('A'),r('B','11111')]);p['rankings'][0]['score']+=2
        self.assertEqual(calculate_hybrid(p)['reason'],'PRODUCTION_SCORE_PARITY_FAILURE')
    def test_scratched_excluded(self):
        runners=[r('A'),r('B'),{**r('Scratched'),'scratched':True}]
        self.assertEqual(len(calculate_hybrid(payload(runners))['rankings']),2)
    def test_nonblocking_and_no_changes(self):
        p=payload([r('A'),r('B','11111')]);before=copy.deepcopy(p)
        after=attach_hybrid_nonblocking(p)
        self.assertEqual(before,p)
        self.assertEqual(after['rankings'],p['rankings'])
        self.assertEqual(after['stage291'],p['stage291'])
        self.assertEqual(after['stage293']['status'],'FULL_FIELD')
        self.assertEqual(attach_hybrid_nonblocking(after)['stage293'],after['stage293'])
    def test_all_null_abstain(self):
        p=payload([r('A',''),r('B','')]);self.assertEqual(calculate_hybrid(p)['status'],'ABSTAIN')
    def test_corrupt_input_nonblocking(self):
        p=payload([r('A')]);p['form_response_raw']=None
        self.assertEqual(attach_hybrid_nonblocking(p)['stage293']['status'],'ABSTAIN')

if __name__=='__main__':unittest.main()
