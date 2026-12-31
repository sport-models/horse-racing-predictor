"""Offline probe for a locally SAVED FormFav /v1/form response.

DO NOT fetch historical cards now and describe them as pre-lock captures. This
probe has no network connection and prints only aggregate availability.
"""
import argparse,json
from pathlib import Path

def inspect(form):
    if not isinstance(form,dict):raise ValueError('expected raw FormFav form JSON object')
    runners=form.get('runners') or []
    if not isinstance(runners,list):raise ValueError('expected runners list')
    eligible=[r for r in runners if isinstance(r,dict) and r.get('scratched') is not True]
    with_starts=[r for r in eligible if isinstance(r.get('recentStarts'),list)]
    with_splits=[];measured=0
    for r in with_starts:
        for x in r['recentStarts']:
            if isinstance(x,dict) and isinstance(x.get('splits'),list) and x['splits']:
                measured+=1
                with_splits.append(r.get('name'))
    return {'active_runners':len(eligible),'with_recentStarts_arrays':len(with_starts),
            'runners_with_splits':len(set(with_splits)), 'prior_starts_with_splits':measured,
            'probable_formfav_tier':'BELOW_PREMIUM_OR_NO_RECENTSTARTS' if len(with_starts)==0 else 'RECENTSTARTS_PRESENT',
            'note':'Availability does not certify split timing, provenance or pre-lock eligibility.'}

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--form-json',required=True)
    args=ap.parse_args()
    data=json.loads(Path(args.form_json).read_text(encoding='utf-8'))
    print(json.dumps(inspect(data),indent=2))
if __name__=='__main__':main()
