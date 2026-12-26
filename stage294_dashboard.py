"""Standalone read-only Stage 2.9.4 Streamlit research dashboard."""
from pathlib import Path
import pandas as pd
import streamlit as st

st.set_page_config(page_title='Stage 2.9.4 Sportsbet ROI',layout='wide')
st.title('Stage 2.9.4 — Sportsbet Win / Place ROI')
st.warning('Hypothetical settlement: ALL 1st, 2nd and 3rd finishes assumed paid at captured Sportsbet place odds. NOT verified bookmaker returns.')
base=Path(st.text_input('Research output directory','stage294_outputs'))
required=['assumed_top3_settlements.csv','assumed_top3_model_summary.csv','assumed_top3_common_summary.csv','assumed_top3_by_meeting.csv']
if not (base/required[0]).exists():
    st.info('Run python -m stage294 first to generate the local reports.')
    st.stop()
settlements=pd.read_csv(base/required[0])
summary=pd.read_csv(base/required[1])
st.subheader('All eligible Sportsbet research bets')
st.caption('Different engines may have different eligible races; do not interpret as a matched head-to-head.')
st.dataframe(summary, use_container_width=True)
st.subheader('Strict matched-race comparison (Production, Challenger, at-lock Hybrid)')
p=base/required[2]
if p.exists():
    st.dataframe(pd.read_csv(p),use_container_width=True)
else:
    st.info('No common fully settleable races for all three engines yet.')
st.subheader('Historical matched-race comparison (reconstructed Hybrid)')
historical=base/'assumed_top3_historical_matched_summary.csv'
if historical.exists():
    st.dataframe(pd.read_csv(historical),use_container_width=True)
else:
    st.info('No complete historical matched cohort generated.')
st.subheader('Meeting and race details')
models=sorted(set(settlements['candidate'].dropna()))
selected=st.multiselect('Models',models,default=models)
dates=sorted(set(settlements['date'].dropna()))
selected_dates=st.multiselect('Dates',dates,default=dates[-7:])
subset=settlements[settlements['candidate'].isin(selected)&settlements['date'].isin(selected_dates)]
met=base/required[3]
if met.exists():
    bymeeting=pd.read_csv(met)
    st.dataframe(bymeeting[bymeeting['candidate'].isin(selected)&bymeeting['date'].isin(selected_dates)],use_container_width=True)
st.dataframe(subset,use_container_width=True)
st.download_button('Download filtered settlement rows',subset.to_csv(index=False).encode(), 'stage294_filtered_settlements.csv','text/csv')
