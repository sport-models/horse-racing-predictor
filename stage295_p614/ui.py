"""Read-only P6.14 selected-race snapshot viewer. No post-race replay."""
from __future__ import annotations
from datetime import date
import os
import streamlit as st

def render(secret):
    st.subheader('P6.14 — Speed maps, race shape & sectional evidence')
    st.caption('Frozen pre-race research only; projected speed maps are NOT measured splits. Missing sectional data never becomes a score.')
    day=st.date_input('Race date',date.today(),key='p614_date')
    url=secret('SUPABASE_URL') or os.environ.get('SUPABASE_URL')
    key=secret('SUPABASE_KEY') or os.environ.get('SUPABASE_KEY')
    if not url or not key:st.error('Missing Supabase credentials');return
    from supabase import create_client
    client=create_client(url,key)
    try:
        rows=(client.table('v061_prospective_snapshots')
              .select('race_date,track,race_number,created_at,payload')
              .eq('race_date',day.isoformat()).order('track').order('race_number').limit(250).execute().data or [])
    except Exception as exc:
        st.error('Could not load read-only archive: '+type(exc).__name__);return
    if not rows:st.info('No frozen race locks for this date.');return
    track=st.selectbox('Meeting',sorted({x['track'] for x in rows}),key='p614_track')
    choices=[x for x in rows if x['track']==track]
    nr=st.selectbox('Race',sorted({x['race_number'] for x in choices}),key='p614_race')
    row=next(x for x in choices if x['race_number']==nr)
    p=(row.get('payload') or {}).get('stage295_p614') or {}
    if not p:
        st.warning('This race was locked before P6.14. No P6.14 prediction is being backfilled.')
        return
    st.write('Research status:',p.get('status'),'—',p.get('ranking_status'))
    st.write('Provider projected speed map coverage:',p.get('speedmap_runner_count'),'/',p.get('full_field_size'))
    st.write('Race shape:',(p.get('race_shape') or {}).get('race_shape'))
    st.write('Measured sectional evidence:',p.get('sectional_status'),'; accepted records:',p.get('sectional_records_accepted'))
    st.write('Distance extension:',p.get('distance_extension_status'))
    if p.get('rankings'):
        st.markdown('**Experimental speed-map-adjusted Challenger rankings (NOT a Production selection)**')
        st.dataframe(p['rankings'],hide_index=True,use_container_width=True)
    else:st.info('No eligible research ranking calculated: '+str(p.get('reason')))
    if p.get('unranked_horses'):st.write('Excluded/unranked horses:',', '.join(p['unranked_horses']))
