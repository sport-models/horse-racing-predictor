"""Explicit operator-only FormFav Premium access check.

Never called by lock path; use one intentionally requested HTTPS GET /v1/form
on a *future* race. No extra request is made during locking, no credentials
are printed, and this probe never archives a betting prediction.
"""
from __future__ import annotations
from datetime import datetime,timezone,date,timedelta
from urllib.parse import urlencode
import os
import json
from .readiness import inspect_form

FORM_URL='https://api.formfav.com/v1/form'


def request_form(*,api_key,race_date,track,race,now=None,request_get=None):
    if not isinstance(api_key,str) or len(api_key)<10:raise ValueError('MISSING_FORMFAV_API_KEY')
    now=now or datetime.now(timezone.utc)
    if now.tzinfo is None:raise ValueError('NAIVE_NOW')
    chosen=date.fromisoformat(race_date)
    # Only diagnostics on upcoming cards; a live historical fetch would imply
    # a false as-of provenance. No user data is modified by this routine.
    if chosen<now.date() or chosen>now.date()+timedelta(days=7):
        raise ValueError('NOT_CURRENT_OR_UPCOMING_RACE_DATE')
    if not isinstance(track,str) or not track.isascii() or not track or any(x not in 'abcdefghijklmnopqrstuvwxyz0123456789-' for x in track):
        raise ValueError('TRACK_MUST_BE_VERIFIED_PROVIDER_SLUG')
    if type(race)!=int or not 1<=race<=20:raise ValueError('INVALID_RACE_NUMBER')
    if request_get is None:
        import requests
        request_get=requests.get
    params={'date':race_date,'track':track,'race':race,'race_code':'gallops','country':'au'}
    response=request_get(FORM_URL,params=params,headers={'X-API-Key':api_key},timeout=15)
    response.raise_for_status()
    form=response.json()
    if not isinstance(form,dict):raise ValueError('INVALID_PROVIDER_RESPONSE')
    if str(form.get('date'))!=race_date or form.get('raceNumber')!=race:
        raise ValueError('PROVIDER_RACE_IDENTITY_MISMATCH')
    report=inspect_form(form,race_date=race_date)
    return {'type':'P616_EXPLICIT_OPERATOR_PROVIDER_PROBE',
            'date':race_date,'track_slug':track,'race':race,
            'requested_at_utc':now.astimezone(timezone.utc).isoformat(),
            'request_count':1,'read_only':True,'no_archival_side_effect':True,
            'rate_remaining_day':response.headers.get('X-RateLimit-Remaining-Day'),
            'provider_coverage':{k:v for k,v in report.items() if k!='coverage_by_runner'},
            'warning':'Does not establish bookmaker rights, measured splits for all venues, or a prior lock timestamp.'}


def main(argv=None):
    import argparse
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--date',required=True,help='upcoming local race date YYYY-MM-DD')
    p.add_argument('--track',required=True,help='verified FormFav meetings endpoint slug')
    p.add_argument('--race',type=int,required=True)
    args=p.parse_args(argv)
    key=os.getenv('FORMFAV_API_KEY') or os.getenv('FORMFAV_KEY')
    if not key:p.error('Set FORMFAV_API_KEY in secure environment; do not paste it into chat')
    print(json.dumps(request_form(api_key=key,race_date=args.date,track=args.track,race=args.race),indent=2))

if __name__=='__main__':main()
