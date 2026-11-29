"""v0.4.5 bulk abandonment UI. Immutable race-level records, no score/bet updates.

Only call from the server-side Streamlit app with its existing db() helper.
Database check plus multi-row insert are subject to ordinary READ COMMITTED races;
the existing unique constraint protects duplicate records. Existing code did not
have an exclusion constraint across runner_results and abandoned_races, either.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import streamlit as st
from v042_results import normalize_track

WINDOW_DAYS = 30
PAGE_SIZE = 1000


def key_of(row):
    return (str(row['race_date'])[:10], normalize_track(row['track']), int(row['race_number']))


def _fetch(client, table, columns, start, end):
    """Filter and project on server before paging, unlike legacy all-history db_rows."""
    data, start_row = [], 0
    while True:
        result = (client.table(table).select(columns)
                  .gte('race_date', start).lte('race_date', end)
                  .order('race_date').order('race_number')
                  .range(start_row, start_row + PAGE_SIZE - 1).execute())
        batch = result.data or []
        data.extend(batch)
        if len(batch) < PAGE_SIZE:
            return data
        start_row += PAGE_SIZE


def collect_eligible(client, start, end):
    """Read only race ID columns, not historic full runner or prediction payloads."""
    # Existing v0.4.5 requires a persisted pre-race prediction before abandonment.
    predicted = {key_of(r) for r in _fetch(client, 'race_predictions',
                                           'race_date,track,race_number',start,end)}
    finished = {key_of(r) for r in _fetch(client, 'runner_results',
                                          'race_date,track,race_number',start,end)}
    prior = {key_of(r) for r in _fetch(client, 'abandoned_races',
                                       'race_date,track,race_number',start,end)}
    return sorted(predicted - finished - prior), predicted, finished, prior


def build_records(selected, predicted, finished, prior, today):
    """All-or-nothing validation before insertion; no fabricated official evidence."""
    if not selected:
        raise ValueError('Select at least one race')
    if len(selected) != len(set(selected)):
        raise ValueError('Duplicate race in selection')
    records = []
    for race in selected:
        day, track, num = race
        d = date.fromisoformat(str(day)[:10])
        k = key_of({'race_date':d,'track':track,'race_number':num})
        if d > today:
            raise ValueError(f'{race}: future races cannot be declared abandoned')
        if k not in predicted:
            raise ValueError(f'{race}: no saved locked prediction')
        if k in finished:
            raise ValueError(f'{race}: runner results exist; reconcile first')
        if k in prior:
            raise ValueError(f'{race}: abandonment already recorded')
        records.append({'race_date':d.isoformat(),'track':track,'track_key':k[1],
                        'race_number':int(num),'outcome':'ABANDONED',
                        'reviewed_by':'USER_CONFIRMED_OFFICIAL_ABANDONMENT',
                        'official_evidence_url':None,'evidence_note':None})
    return records


def _current_conflicts(client, records):
    """Refresh only the touched dates, before saving; never trust an earlier UI list."""
    dates = sorted({r['race_date'] for r in records})
    results, abandoned = set(), set()
    for day in dates:
        for tbl, dest in [('runner_results',results),('abandoned_races',abandoned)]:
            # A date-scoped read avoids scanning all historical runner rows.
            for row in _fetch(client,tbl,'race_date,track,race_number',day,day):
                dest.add(key_of(row))
    for r in records:
        k=key_of(r)
        if k in results:
            raise ValueError(f'{r["race_date"]} {r["track"]} R{r["race_number"]}: results now exist')
        if k in abandoned:
            raise ValueError(f'{r["race_date"]} {r["track"]} R{r["race_number"]}: already abandoned')


def save_batch(client, selected, predicted, finished, prior, today):
    """Single multi-row PostgreSQL INSERT; if one row fails, none are inserted."""
    records = build_records(selected,predicted,finished,prior,today)
    _current_conflicts(client,records)
    response = client.table('abandoned_races').insert(records).execute()
    if len(response.data or []) != len(records):
        raise RuntimeError('Bulk insert did not confirm every row; check registry before retrying')
    return len(records)



# v045_history_restore_v1
def _render_history(client, today):
    """Lazy, date-bounded read-only registry viewer; never part of save workflow."""
    st.divider()
    st.subheader('Previously recorded abandoned races (read-only)')
    if not st.toggle('Show previously recorded abandoned races',
                     value=False, key='v045bulk_history_show'):
        return
    default_start = today - timedelta(days=WINDOW_DAYS)
    dates = st.date_input(
        'Recorded race date range', value=(default_start, today),
        max_value=today, key='v045bulk_history_dates')
    if not isinstance(dates, (tuple, list)) or len(dates) != 2:
        st.info('Choose both a start and end date.')
        return
    start, end = dates
    if start > end:
        st.warning('The start date must not be after the end date.')
        return
    try:
        # Only read these columns and dates, never all historical predictions/results.
        rows = _fetch(client, 'abandoned_races',
                      'race_date,track,race_number,outcome,reviewed_by,verified_at,created_at',
                      start.isoformat(), end.isoformat())
    except Exception as exc:
        st.error('Could not retrieve recorded abandoned races: ' + str(exc))
        return
    tracks = sorted({str(r['track']) for r in rows})
    track = st.selectbox('Previously recorded: track', ['All tracks'] + tracks,
                         key='v045bulk_history_track')
    if track != 'All tracks':
        rows = [r for r in rows if str(r['track']) == track]
    rows.sort(key=lambda r: (str(r['race_date']), str(r['track']), int(r['race_number'])),
              reverse=True)
    st.metric('Previously recorded abandoned races in selection', len(rows))
    if rows:
        import pandas as pd
        st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)
    else:
        st.info('No previously recorded abandoned races in the selected range.')

def render(db_rows, db):
    st.subheader('🚫 v0.4.5 — Record Officially Abandoned Races (Bulk)')
    flash = st.session_state.pop('v045bulk_flash',None)
    if flash:
        st.success(flash)
    st.caption('Select multiple races from one meeting or date. Only officially abandoned races. '
               'Locked predictions, results and bets are never modified.')
    today = datetime.now(ZoneInfo('Australia/Melbourne')).date()
    start = today - timedelta(days=WINDOW_DAYS)
    try:
        client = db()
        eligible, predicted, finished, prior = collect_eligible(client,start.isoformat(),today.isoformat())
    except Exception as exc:
        st.error('Cannot read race registry. No changes made: '+str(exc))
        return
    st.metric('Races eligible for review (last 30 days)',len(eligible))
    if not eligible:
        st.info('No eligible locked races without results or abandonment records.')
        _render_history(client, today)
        return
    days = sorted({r[0] for r in eligible},reverse=True)
    day = st.selectbox('Meeting date',days,key='v045bulk_day')
    tracks = sorted({r[1] for r in eligible if r[0]==day})
    track = st.selectbox('Track',tracks,key='v045bulk_track')
    options = [r for r in eligible if r[0]==day and r[1]==track]
    selected = st.multiselect('Officially abandoned races (choose all applicable races)',
                              options,format_func=lambda r:f'{r[1]} — Race {r[2]}',
                              key='v045bulk_selected')
    # Explicit confirmation per exact selection set; a prior tick never approves another batch.
    fingerprint = tuple(selected)
    if st.session_state.get('v045bulk_last_fingerprint') != fingerprint:
        st.session_state['v045bulk_confirm'] = False
        st.session_state['v045bulk_last_fingerprint'] = fingerprint
    if selected:
        st.warning('Confirm the following have been OFFICIALLY declared abandoned, not merely '
                   'delayed, postponed or awaiting results: '+', '.join(f'{r[1]} R{r[2]}' for r in selected))
    confirm = st.checkbox(f'I individually verified official abandonment of all {len(selected)} selected race(s)',
                          key='v045bulk_confirm',disabled=not bool(selected))
    if st.button(f'Save {len(selected)} abandoned race(s)',type='primary',
                 disabled=not selected or not confirm,key='v045bulk_save'):
        try:
            count=save_batch(client,selected,predicted,finished,prior,today)
        except Exception as exc:
            st.error('Batch not confirmed; no retry without checking registry: '+str(exc))
            return
        st.session_state.pop('v044_preview',None)
        st.session_state['v045bulk_flash']=(f'{count} abandoned race(s) recorded. '
                                            'No bet settlements or predictions changed.')
        st.rerun()
    _render_history(client, today)
