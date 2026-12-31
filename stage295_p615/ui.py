"""P6.15 read-only archive UI. Never backfills or recomputes past locks."""
from __future__ import annotations
from datetime import date
import os
import streamlit as st


def render(secret):
    st.subheader('P6.15 — Historical measured sectionals & distance evidence')
    st.caption('Frozen pre-race evidence only. Sectional comparisons are descriptive; no invented splits, probabilities or wagering selections.')
    chosen=st.date_input('Race date',date.today(),key='p615_date')
    from supabase import create_client
    url=secret('SUPABASE_URL') or os.getenv('SUPABASE_URL')
    key=secret('SUPABASE_KEY') or os.getenv('SUPABASE_KEY')
    if not url or not key:
        st.error('Database credentials unavailable.');return
    try:
        rows=(create_client(url,key).table('v061_prospective_snapshots')
              .select('race_date,track,race_number,payload')
              .eq('race_date',chosen.isoformat()).order('track').order('race_number')
              .limit(250).execute().data or [])
    except Exception as exc:
        st.error('Database read failed: '+type(exc).__name__);return
    if not rows:
        st.info('No locked races for this date.');return
    track=st.selectbox('Meeting',sorted({r['track'] for r in rows}),key='p615_track')
    options=[r for r in rows if r['track']==track]
    race=st.selectbox('Race',sorted({int(r['race_number']) for r in options}),key='p615_race')
    row=next(r for r in options if int(r['race_number'])==race)
    p=row.get('payload') or {}
    receipt=p.get('stage295_p615')
    if receipt is None:
        st.warning('This race was locked before P6.15. No historical prediction or sectional research receipt has been backfilled.')
        return
    st.write('Status:',receipt.get('status'))
    st.json(receipt.get('coverage') or {})
    if receipt.get('status')=='ABSTAIN_NO_MEASURED_SECTIONALS':
        st.info('The frozen FormFav response contains no eligible measured historical splits. On FormFav, recentStarts and splits require Premium and are not available at every track.')
    for horse in receipt.get('horses') or []:
        with st.expander(f"{horse.get('horse')} — {horse.get('status')}"):
            st.caption(horse.get('distance_suitability_claim') or 'NOT_ESTABLISHED')
            if horse.get('samples'):
                st.dataframe(horse['samples'],hide_index=True,use_container_width=True)
            else:st.caption('No measured last-600 evidence in the frozen prior starts.')
