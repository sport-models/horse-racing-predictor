"""Optional authorised PuntersEdge result adapter (research/review draft only).

Provider schema: GET /v1/racing/results?date=...&venue=...&categories=horse&country=AU
Use documented `runners` only when `status=final` and `field_status=complete`.
No credentials logged, no Racing.com access, no database changes.
"""
from __future__ import annotations
import re
from datetime import date


def _canon(s):
    import v0422_manual_results as m
    return m.canonical(s)


def abnormal_code(value):
    """Conservative mapping only, never guess an exact incident from vague text."""
    s=re.sub(r'[^a-z0-9]+',' ',str(value or '').casefold()).strip()
    if s in ('lr','lost rider','lost his rider','lost her rider','unseated rider','unseated','ur'):
        return 'LR'
    if s in ('f','fell','fall','fallen'):
        return 'F'
    if s in ('pu','pulled up','p u'):
        return 'PU'
    if s in ('dnf','did not finish','didnt finish'):
        return 'DNF'
    return None


def prepare_race_payload(payloads,race):
    """Return normalized prefill evidence; reject ambiguous/partial official fields."""
    if not isinstance(payloads,list):return {'state':'INVALID_PROVIDER_RESPONSE','rows':[]}
    day,venue,number=race
    candidates=[]
    for p in payloads:
        if not isinstance(p,dict):continue
        if _canon(p.get('venue'))!=_canon(venue):continue
        try:
            if int(p.get('race_number'))!=int(number):continue
        except (ValueError,TypeError):continue
        # Date is constrained on API request; cross-check Sydney meeting date where available.
        reported=p.get('meeting_date_aet') or p.get('meeting_date') or p.get('date')
        if reported and str(reported)[:10]!=str(day):continue
        if str(p.get('country') or 'AU').upper()!='AU':continue
        if p.get('category') not in (None,'horse'):continue
        candidates.append(p)
    if len(candidates)!=1:return {'state':'MISSING_OR_DUPLICATE_RACE','rows':[]}
    p=candidates[0]
    if p.get('status')!='final' or p.get('field_status')!='complete' or not isinstance(p.get('runners'),list):
        return {'state':'NOT_COMPLETE_FINAL_FIELD','rows':[]}
    rows=[];seen=set();unresolved=[]
    for rr in p['runners']:
        if not isinstance(rr,dict):return {'state':'INVALID_RUNNER','rows':[]}
        name=str(rr.get('name') or '').strip();hkey=_canon(name)
        if not hkey or hkey in seen:return {'state':'DUPLICATE_OR_MISSING_HORSE','rows':[]}
        seen.add(hkey)
        status=str(rr.get('status') or '').casefold()
        pos=rr.get('position')
        abnormal=rr.get('abnormal')
        if status in ('scratched','late_scratching','late scratched','late_scratch','lscr','reserve'):
            if pos is not None:return {'state':'INVALID_SCRATCHED_POSITION','rows':[]}
            # Keep late scratching only when explicitly supplied by the provider.
            # Never infer LSCR from an ordinary scratching or the timing of the result.
            raw_abnormal=re.sub(r'[^a-z0-9]+',' ',str(abnormal or '').casefold()).strip()
            code='LSCR' if status in ('late_scratching','late scratched','late_scratch','lscr') or raw_abnormal in ('lscr','late scratching','late scratched','late scratch') else 'SCRATCHED'
        elif status=='ran':
            if pos is not None:
                try:
                    n=int(pos)
                    if float(pos)!=n or not 1<=n<=60:return {'state':'INVALID_POSITION','rows':[]}
                except (ValueError,TypeError):return {'state':'INVALID_POSITION','rows':[]}
                code='FINISHED'
            else:
                code=abnormal_code(abnormal) or 'UNSET'
                if code=='UNSET':unresolved.append(name)
        else:
            code='UNSET';unresolved.append(name)
        rows.append({'Horse':name,'Status':code,'Position':int(pos) if code=='FINISHED' else None,'Margin (lengths)':None,
                     '_raw_abnormal':abnormal or '', '_provider_status':status})
    return {'state':'DRAFT_FINAL_COMPLETE' if not unresolved else 'DRAFT_WITH_UNRESOLVED',
            'rows':rows,'unresolved':unresolved,'source':'PuntersEdge','field_source':p.get('field_source'),
            'race_id':p.get('race_id')}


def fetch_race(api_key,race,request_get=None):
    if not api_key:raise ValueError('PUNTERSEDGE_API_KEY is required for optional lookup')
    if request_get is None:
        import requests
        request_get=requests.get
    response=request_get('https://api.puntersedge.online/v1/racing/results',
        headers={'X-API-Key':str(api_key)},
        params={'date':race[0],'venue':race[1],'categories':'horse','country':'AU','limit':200,'offset':0},timeout=30)
    response.raise_for_status()
    payload=response.json()
    # Provider promises paginated races. With a venue filter, an unusually large
    # response at the cap is ambiguous: do not assume all race numbers returned.
    if isinstance(payload,list) and len(payload)>=200:
        return {'state':'PAGINATION_UNVERIFIED','rows':[]}
    return prepare_race_payload(payload,race)
