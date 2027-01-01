"""Read-only diagnostics: no historical reconstruction of pre-race predictions."""
from __future__ import annotations
from datetime import date
import os
import streamlit as st


def render(secret):
    st.subheader('P6.16 — Historical sectional source integration')
    st.caption('Provider access and frozen FormFav coverage; no odds, rankings, or retroactive predictions.')
    selected=st.date_input('Race date',date.today(),key='p616_date')
    url=secret('SUPABASE_URL') or os.getenv('SUPABASE_URL')
    key=secret('SUPABASE_KEY') or os.getenv('SUPABASE_KEY')
    if not url or not key:st.error('Supabase credentials are not configured.');return
    from supabase import create_client
    try:
        records=(create_client(url,key).table('v061_prospective_snapshots')
                 .select('race_date,track,race_number,payload').eq('race_date',selected.isoformat())
                 .order('track').order('race_number').limit(250).execute().data or [])
    except Exception as exc:st.error('Unable to load archive: '+type(exc).__name__);return
    if not records:st.info('No archived race locks found for this date.');return
    tracks=sorted({str(x['track']) for x in records})
    track=st.selectbox('Meeting',tracks,key='p616_track')
    races=[r for r in records if r['track']==track]
    number=st.selectbox('Race',sorted({int(r['race_number']) for r in races}),key='p616_race')
    row=next(r for r in races if int(r['race_number'])==number)
    p=row.get('payload') or {}
    data=p.get('stage295_p616') or {}
    if not data:
        st.warning('This lock predates P6.16. No P6.16 capture has been backfilled.')
        st.caption('Original P6.15 status: '+str((p.get('stage295_p615') or {}).get('status','NOT_CAPTURED')))
        return
    st.markdown('**Source status:** '+str(data.get('status')))
    c=data.get('coverage') or {}
    for label,name in (('Active runners','active_runners'),('With Premium recentStarts','runners_with_recentStarts_arrays'),
                       ('With validated sectionals','runners_with_valid_prior_splits'),
                       ('Valid prior starts','prior_starts_with_valid_splits')):
        st.write(label+': '+str(c.get(name,'unknown')))
    st.caption('Access signal: '+str(c.get('provider_access_signal')))
    st.dataframe(data.get('coverage_by_runner') or [],hide_index=True,use_container_width=True)
    st.info('To enable measured sectionals, confirm Premium recentStarts are available from the existing FormFav account. Individual split coverage is geographically limited. Independent Punting Form integration requires separate licensed API credentials and a confirmed response schema.')
