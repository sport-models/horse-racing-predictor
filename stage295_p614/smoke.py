"""Offline P6.14 smoke: only fake race, no database and no network."""
from datetime import datetime,timedelta,timezone
from .shadow import attach_nonblocking

def main():
    now=datetime(2027,1,1,0,0,tzinfo=timezone.utc)
    p={'model_version':'v0.2',
       'source_times':{'form_response_received_utc':(now-timedelta(minutes=2)).isoformat(),
           'ranking_generated_utc':(now-timedelta(minutes=1)).isoformat()},
       'scheduled_start_utc':(now+timedelta(hours=1)).isoformat(),
       'form_response_sha256':'artificial-fixture',
       'form_response_raw':{'distance':'1400m','runners':[
           {'name':'A','scratched':False,'speedMap':{'runningStyle':'L','earlySpeedIndex':8,'settlingPosition':1}},
           {'name':'B','scratched':False,'speedMap':{'runningStyle':'P','earlySpeedIndex':5,'settlingPosition':4}},
           {'name':'C','scratched':False}]},
       'rankings':[{'rank':1,'horse':'A'},{'rank':2,'horse':'B'},{'rank':3,'horse':'C'}],
       'stage291':{'ranking_entries':[{'horse':'A','challenger_rank':1},
             {'horse':'B','challenger_rank':2}, {'horse':'C','challenger_rank':None}]}}
    out=attach_nonblocking(p,clock=lambda:now)
    assert out['stage295_p614']['status']=='RESEARCH_SPEEDMAP_READY'
    assert len(out['stage295_p614']['rankings'])==2
    assert out['stage295_p614']['sectional_records_accepted']==0
    assert out['stage295_p614']['distance_extension_ratings_generated']==0
    assert 'stage295_p614' not in p
    print('P614_SMOKE_OK: research speed map yes, invented sectional/distance ratings no, Production unchanged')
if __name__=='__main__':main()
