"""Read-only, authenticated Model Validation report for frozen P6.12B snapshots."""
from __future__ import annotations

from datetime import date
import streamlit as st
from .partial import key

LABELS=(('Production','rankings'),('Challenger','challenger'),('Hybrid','hybrid'),
        ('Opposition P2.7','opposition'),('Suitability P3.7','suitability'),
        ('Consolidated C4','consolidated'),('Trial P6.12A','trial_assisted'))


def _legacy_challenger(payload):
    entries=((payload.get('stage291') or {}).get('ranking_entries') or [])
    ranks=[{'rank':x['challenger_rank'],'horse':x.get('horse'),
            'horse_key':key(x.get('horse'))} for x in entries
           if isinstance(x,dict) and type(x.get('challenger_rank')) is int]
    return sorted(ranks,key=lambda x:x['rank'])


def display_payload(payload):
    """Pure read-only presentation data, never post-race recalculates candidates."""
    p=payload or {}
    receipt=p.get('stage295_p612b') or {}
    prod=sorted((p.get('rankings') or []),key=lambda x:x.get('rank',9999))
    output={}
    for label,field in LABELS:
        if label=='Production':
            output[label]={'status':'FROZEN_PRODUCTION','rows':[{'rank':x.get('rank'),'horse':x.get('horse')} for x in prod], 'reason':None}
        elif field=='trial_assisted':
            trial=p.get('stage295_p612') or {}
            output[label]={'status':trial.get('status','NOT_CAPTURED'),
                           'rows':[{'rank':x.get('rank'),'horse':x.get('horse_key')} for x in trial.get('rankings') or []],
                           'reason':trial.get('reason')}
        else:
            existing_key={'challenger':'stage291','hybrid':'stage293',
                           'opposition':'stage295_p27','suitability':'stage295_p37',
                           'consolidated':'stage295_p611'}[field]
            orig=p.get(existing_key) or {}
            section=(receipt.get('engines') or {}).get(field) or {}
            if field=='challenger':
                rows=_legacy_challenger(p)
                complete=orig.get('full_field_comparison_available') is True
                if not receipt and rows:
                    output[label]={'status':'ARCHIVED_PARTIAL_CHALLENGER' if not complete else 'FULL_FIELD',
                                   'rows':rows,'reason':'NO_P612B_RECEIPT_ARCHIVED'}
                    continue
            elif field=='consolidated':
                rows=[{'rank':x.get('rank'),'horse':x.get('horse_key')} for x in orig.get('full_field_rankings') or []]
            else:
                rows=[{'rank':x.get('rank',x.get('v2_rank',x.get('p3_rank'))),
                       'horse':x.get('horse')} for x in orig.get('rankings') or []]
            if section.get('status')=='PARTIAL_FIELD':
                output[label]={'status':'PARTIAL_FIELD_RESEARCH_ONLY',
                               'rows':section.get('rankings') or [],'reason':section.get('reason')}
            elif section.get('status')=='ORIGINAL_FULL_FIELD_RECEIPT' or (
                    field=='challenger' and orig.get('full_field_comparison_available') is True) or (
                    field!='challenger' and orig.get('status') in ('FULL_FIELD','RESEARCH_SHADOW_READY')):
                output[label]={'status':'FULL_FIELD_ORIGINAL_RECEIPT','rows':rows,'reason':None}
            else:
                output[label]={'status':section.get('status') or orig.get('status') or 'NOT_CAPTURED',
                               'rows':rows if section.get('status')=='PARTIAL_FIELD' else [],
                               'reason':section.get('reason') or orig.get('reason') or 'NOT_CAPTURED'}
    output['unranked']=receipt.get('unranked_horses') or [
        {'horse':x.get('horse'),'reason':(x.get('source_detail') or {}).get('reason') or 'NO_CHALLENGER_RANK'}
        for x in (p.get('stage291') or {}).get('ranking_entries') or []
        if isinstance(x,dict) and x.get('challenger_rank') is None]
    output['lock_status']='P612B_PROSPECTIVELY_CAPTURED' if receipt else 'NO_P612B_RECEIPT_IN_HISTORICAL_LOCK'
    return output


def render(secret):
    st.subheader('P6.12B — Full and partial-field research rankings')
    st.caption('Read-only frozen at-lock evidence. Partial rankings do NOT include all opponents, are not promotion candidates, and are excluded from standard Win/Place ROI.')
    d=st.date_input('Race date',date.today(),key='p612b_report_date')
    from supabase import create_client
    import os
    url=secret('SUPABASE_URL') or os.getenv('SUPABASE_URL')
    token=secret('SUPABASE_KEY') or os.getenv('SUPABASE_KEY')
    if not url or not token:
        st.error('Supabase connection is not configured.')
        return
    client=create_client(url,token)
    try:
        rows=(client.table('v061_prospective_snapshots')
              .select('race_date,track,race_number,created_at,payload')
              .eq('race_date',d.isoformat()).order('track').order('race_number').limit(250).execute().data or [])
    except Exception as exc:
        st.error('Could not read archived race locks: '+type(exc).__name__)
        return
    if not rows:
        st.info('No locked races recorded on this date.')
        return
    tracks=sorted({x['track'] for x in rows})
    track=st.selectbox('Meeting',tracks,key='p612b_report_track')
    options=[x for x in rows if x['track']==track]
    number=st.selectbox('Race',sorted({int(x['race_number']) for x in options}),key='p612b_report_race')
    row=next(x for x in options if int(x['race_number'])==number)
    report=display_payload(row.get('payload'))
    if report['lock_status']!='P612B_PROSPECTIVELY_CAPTURED':
        st.warning('This race was locked before P6.12B: existing archived selections are shown, but missing downstream partial selections have NOT been reconstructed.')
    for label,_ in LABELS:
        section=report[label]
        st.markdown('**'+label+'** — '+section['status'])
        if section['rows']:
            st.dataframe(section['rows'],hide_index=True,use_container_width=True)
            p612b=(row.get('payload') or {}).get('stage295_p612b') or {}
            original_name=dict(LABELS).get(label)
            extra=((p612b.get('engines') or {}).get(original_name) or {}).get('excluded')
            if extra:st.caption('Additional runners excluded from this engine: '+str(extra))
        else:
            st.caption('No calculated ranking saved'+(' — '+str(section['reason']) if section['reason'] else ''))
    if report['unranked']:
        st.markdown('**Unranked horses — still in the field**')
        st.dataframe(report['unranked'],hide_index=True,use_container_width=True)
