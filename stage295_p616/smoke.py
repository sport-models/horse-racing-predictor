from datetime import datetime,timezone
from .readiness import inspect_form

def main():
    form={'runners':[{'name':'Horse A','scratched':False,'recentStarts':[]},{'name':'Horse B','scratched':False}]}
    result=inspect_form(form)
    assert result['active_runners']==2
    assert result['runners_with_recentStarts_arrays']==1
    assert result['prior_starts_with_valid_splits']==0
    print('P616_SMOKE_OK provider_status='+result['provider_access_signal'])
if __name__=='__main__':main()
