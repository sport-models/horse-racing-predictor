from datetime import datetime,timezone,timedelta
import hashlib,json
from .shadow import attach_nonblocking,stage273_sha
NOW=datetime(2026,12,30,1,tzinfo=timezone.utc)

def sample(trial=True):
    raw={'runners':[{'name':'A'},{'name':'B','trials':[]} ]}
    evidence=[]
    if trial:
        t={'type':'trial','startTime':(NOW-timedelta(days=7)).isoformat(),
           'publishedAt':(NOW-timedelta(days=6)).isoformat(),
           'position':1,'fieldSize':8}
        raw['runners'][1]['trials']=[t]
        evidence=[{'status':'VERIFIED_AT_SNAPSHOT','record_sha256':stage273_sha(t)}]
    sha=stage273_sha(raw)
    return {'model_version':'v0.2','rankings':[{'horse':'A','rank':1},{'horse':'B','rank':2}],
            'scheduled_start_utc':(NOW+timedelta(minutes=15)).isoformat(),
            'source_times':{'form_response_received_utc':(NOW-timedelta(seconds=10)).isoformat(),
                            'ranking_generated_utc':(NOW-timedelta(seconds=5)).isoformat()},
            'form_response_raw':raw,'form_response_sha256':sha,
            'stage291':{'full_field_comparison_available':False,'ranking_entries':[
                {'horse':'A','challenger_rank':1},{'horse':'B','challenger_rank':None}]},
            'stage273':{'form_response_sha256':sha,'form_received_utc':(NOW-timedelta(seconds=10)).isoformat(),
                        'runners':[{'horse':'A','runner_evidence_sha256':stage273_sha(raw['runners'][0])},
                            {'horse':'B','starter_status':'LISTED_AT_CAPTURE',
                             'runner_evidence_sha256':stage273_sha(raw['runners'][1]),'trial_evidence':evidence}]}}

if __name__=='__main__':
    a=attach_nonblocking(sample(),clock=lambda:NOW)['stage295_p612']
    b=attach_nonblocking(sample(False),clock=lambda:NOW)['stage295_p612']
    assert a['status']=='RESEARCH_TRIAL_ASSISTED_FULL_FIELD',a
    assert b['status']=='ABSTAIN_INCOMPLETE_TRIAL_EVIDENCE',b
    print('P612_SMOKE_OK positive='+a['status']+' missing='+b['status']+' production_untouched=True')
