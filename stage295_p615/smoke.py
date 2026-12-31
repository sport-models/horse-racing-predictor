from datetime import datetime,timezone
from .sectionals import validate_splits,extract,evaluate

def sample():
    return {'model_version':'v0.2','race_date':'2027-01-02',
     'scheduled_start_utc':'2027-01-02T06:00:00Z',
     'source_times':{'form_response_received_utc':'2027-01-02T01:00:00Z',
                     'ranking_generated_utc':'2027-01-02T01:01:00Z'},
     'form_response_sha256':'synthetic',
     'rankings':[{'rank':1,'horse':'Sample A'},{'rank':2,'horse':'Sample B'}],
     'form_response_raw':{'distance':'1700m','runners':[
       {'name':'Sample A','scratched':False,'recentStarts':[{
        'date':'2026-12-10','track':'Flemington','raceNumber':4,'distance':'1400m','runTime':84.0,
        'splits':[{'mark':'1200m','time':12.0},{'mark':'1000m','time':12.0},
           {'mark':'800m','time':12.0},{'mark':'600m','time':12.0},
           {'mark':'400m','time':12.0},{'mark':'200m','time':12.0},
           {'mark':'finish','time':12.0}]}]},
       {'name':'Sample B','scratched':False,'recentStarts':[]}]}}

def main():
    r=evaluate(sample(),clock=lambda:datetime(2027,1,2,2,tzinfo=timezone.utc))
    assert r['status']=='MEASURED_SECTIONALS_DESCRIPTIVE'
    assert r['coverage']['prior_runs_with_sectionals']==1
    assert r['predicted_winner'] is None
    print('P615_SMOKE_OK measured=1 rankings=0 distance_model_active=False')
if __name__=='__main__':main()
