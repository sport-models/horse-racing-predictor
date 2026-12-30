"""Offline prelock sanity check; no database or provider calls."""
from datetime import datetime,timezone,timedelta
from stage295_p611.shadow import attach_nonblocking, FIELD


def main():
    now=datetime.now(timezone.utc)
    names=['Alpha','Bravo','Charlie']
    payload={
        'model_version':'v0.2',
        'scheduled_start_utc':(now+timedelta(hours=2)).isoformat(),
        'source_times':{'ranking_generated_utc':(now-timedelta(seconds=2)).isoformat()},
        'rankings':[{'horse':n,'rank':i,'score':10-i} for i,n in enumerate(names,1)],
        'stage291':{'full_field_comparison_available':True,
                    'ranking_entries':[{'horse':n,'challenger_rank':i} for i,n in enumerate(names,1)]},
        'stage295_p27':{'status':'FULL_FIELD','rankings':[
            {'horse':name,'rating_index':val} for name,val in zip(names,[1450.,1560.,1500.])]},
        'stage295_p37':{'status':'FULL_FIELD','rankings':[
            {'horse':name,'parts':{'distance':val,'track':0.,'condition':0.,'weight_barrier':0.,'pace':0.}}
            for name,val in zip(names,[-3.,3.,0.])]},
    }
    result=attach_nonblocking(payload)[FIELD]
    assert result['status']=='RESEARCH_SHADOW_READY',result
    assert len(result['full_field_rankings'])==3
    assert 'C4_OPPOSITION_SUITABILITY'==result['selected_configuration']
    print('P611_SMOKE_OK status='+result['status']+' candidate='+result['candidate_top1']
          +' baseline='+result['baseline_top1']+' field_size=3 production_untouched=True')

if __name__=='__main__':main()
