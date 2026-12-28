"""v0.4.6B — date-bounded historical results triage, reusing v0.4.2.2/3.

Provider results are drafts. NEVER scrape Racing.com, infer LR from blank fields,
or modify existing runner results. Only existing v0423.save_approved_race may
insert user-attested new full-field results; existing prediction data unchanged.
"""
from __future__ import annotations
from collections import Counter, defaultdict
from datetime import date, timedelta
import json
import re

import v0422_manual_results as manual
import v0423_bulk_results as bulk

VERSION = 'v0.4.6B-prod-SCR-compatible'
CODES = frozenset(('LR','DNF','F','PU'))
from promotion_utils import normalize_review_for_save


def identity(r):
    return str(r.get('race_date') or '')[:10], manual.canonical(r.get('track_key') or r.get('track')), int(r.get('race_number') or 0)


def state(row):
    """Data-inventory classification, NOT a new official-result validation."""
    code = str(row.get('finish_code') or '').strip().upper()
    pos = row.get('finishing_position')
    empty = pos is None or str(pos).strip() in ('','None','nan','<NA>')
    if str(row.get('result_status') or '').lower() != 'final':
        return 'NON_FINAL'
    if row.get('scratched') is True:
        return 'SCRATCHED' if empty and code in ('','SCRATCHED','LSCR') else 'CONFLICT'
    if code in CODES:
        return 'CODED_NONFINISH' if empty else 'CONFLICT'
    if code not in ('','FINISHED'):
        return 'UNKNOWN_CODE'
    if empty:
        return 'NEEDS_FINISH_REASON'
    try:
        num = int(pos)
        return 'FINISHED' if num >= 1 and num <= 60 and float(pos)==num else 'CONFLICT'
    except (ValueError, TypeError, OverflowError):
        return 'CONFLICT'


def classify(predictions, results, abandoned):
    """Core pure inventory: validates names individually and accepts EXTRA scratches.

    The original locked ranking often excludes scratches. We do not automatically
    reject them, and do not equate original ranks with the final starter set.
    """
    preds=defaultdict(list); res=defaultdict(list); abs_keys=set()
    for row in predictions: preds[identity(row)].append(row)
    for row in results: res[identity(row)].append(row)
    for row in abandoned: abs_keys.add(identity(row))
    inventory=[]; unresolved=[]; pending=[]
    for key in sorted(set(preds)|set(res)|abs_keys):
        day, track_key, number=key
        if not day or not track_key or not number: continue
        rrows=res.get(key,[])
        prow=preds.get(key,[])
        track=next((r.get('track') for r in prow+rrows if r.get('track')),track_key)
        if key in abs_keys:
            inventory.append({'date':day,'track':track,'race':number,'status':'ABANDONED','reason':'Recorded abandoned; no results import','unresolved_horses':'','extra_starters':0,'extra_scratches':0,'results_count':len(rrows)})
            continue
        earliest=manual.earliest_batch(prow)[1] if prow else []
        pnames=[manual.canonical(r.get('horse')) for r in earliest]
        rnames=[manual.canonical(r.get('horse_key') or r.get('horse')) for r in rrows]
        duplicate=(not all(pnames) or len(set(pnames))!=len(pnames) or not all(rnames) or len(set(rnames))!=len(rnames))
        rmap={manual.canonical(r.get('horse_key') or r.get('horse')):r for r in rrows}
        missing=sorted(set(pnames)-set(rnames))
        extra=[rmap[k] for k in set(rnames)-set(pnames) if k in rmap]
        extra_starters=[r for r in extra if state(r)!='SCRATCHED']
        extra_scratches=[r for r in extra if state(r)=='SCRATCHED']
        bad=[r for r in rrows if state(r) not in ('FINISHED','SCRATCHED','CODED_NONFINISH')]
        for r in bad:
            unresolved.append({'date':day,'track':track,'race':number,'horse':r.get('horse'),'recorded_status':state(r),'finish_code':r.get('finish_code') or '', 'position':r.get('finishing_position'),'evidence_url':r.get('official_evidence_url') or '', 'action':'REVIEW_EXISTING_RECORD_NO_AUTO_OVERWRITE'})
        reasons=[]
        if duplicate: reasons.append('DUPLICATE_OR_MISSING_HORSE_KEY')
        if not earliest: reasons.append('NO_EARLIEST_LOCK')
        if missing: reasons.append('LOCKED_HORSES_ABSENT_FROM_FINAL_FIELD')
        if extra_starters: reasons.append('ADDITIONAL_UNRANKED_STARTERS')
        if bad: reasons.append('UNRESOLVED_RESULT_CODES_OR_POSITIONS')
        if rrows and sum(state(r)=='FINISHED' and int(r.get('finishing_position') or 0)==1 for r in rrows)<1:
            reasons.append('NO_FINISHING_WINNER')
        if not rrows:status='MISSING_IMPORT';reasons.append('NO_RESULTS')
        elif reasons:status='REVIEW_EXISTING'
        else:status='COMPLETE'
        inventory.append({'date':day,'track':track,'race':number,'status':status,'reason':';'.join(reasons),'unresolved_horses':';'.join(str(x.get('horse') or '') for x in bad),'extra_starters':len(extra_starters),'extra_scratches':len(extra_scratches),'results_count':len(rrows)})
        if status=='MISSING_IMPORT':pending.append((day,track,number))
    return inventory,unresolved,pending


def load_range(db,table,columns,start,end,limit_per_page=500):
    """Stable unique ID ordering, bounded query, fail on duplicate pages."""
    output=[]; seen=set(); offset=0
    while True:
        block=(db.table(table).select(columns).gte('race_date',start).lte('race_date',end)
               .order('id').range(offset,offset+limit_per_page-1).execute()).data or []
        for row in block:
            rid=row.get('id')
            if rid is None or rid in seen:raise RuntimeError(f'{table}: ambiguous pagination; stop')
            seen.add(rid);output.append(row)
        if len(block)<limit_per_page:break
        offset+=limit_per_page
    return output


def racing_com_link(race):
    """Manual navigation link ONLY. A destination's existence is not guaranteed."""
    d,track,num=race
    slug=re.sub(r'[^a-z0-9]+','-',str(track).casefold()).strip('-')
    return f'https://www.racing.com/form/{d}/{slug}/race/{int(num)}'


def read_inventory(db,start,end):
    p=load_range(db,'race_predictions','id,race_date,track,race_number,horse,predicted_at,prediction_batch_id',start,end)
    r=load_range(db,'runner_results','id,race_date,track,race_number,horse,horse_key,finishing_position,finish_code,scratched,result_status,official_evidence_url',start,end)
    a=load_range(db,'abandoned_races','id,race_date,track,track_key,race_number',start,end)
    return classify(p,r,a)


def prefill_races(db, races, api_key, max_races=12, source='FormFav'):
    """Use existing bulk prepare_preview and FormFav client, no writes."""
    if not api_key:raise ValueError(f'{source} API key is required')
    if not 1<=len(races)<=max_races:raise ValueError('Select 1–12 races')
    previews={}; errors={}
    for race in races:
        try:
            if source=='FormFav':
                previews[tuple(race)]=bulk.prepare_preview(db,tuple(race),api_key)
            elif source=='PuntersEdge':
                import v046b_puntersedge as pe
                if bulk.is_previously_imported(db,race) or bulk.is_abandoned(db,race):
                    raise ValueError('Race already imported or abandoned')
                batch,pred=bulk.select_original_batch(db,race)
                normalized=pe.fetch_race(api_key,race)
                if normalized['state'] not in ('DRAFT_FINAL_COMPLETE','DRAFT_WITH_UNRESOLVED'):
                    raise ValueError('PuntersEdge unavailable: '+normalized['state'])
                locked={manual.canonical(x['horse']) for x in pred}
                rows=normalized['rows']
                names={manual.canonical(x['Horse']) for x in rows}
                if not locked.issubset(names):raise ValueError('PuntersEdge final field missing locked horse(s)')
                # Internal annotation fields are display metadata, NOT saved to database.
                clean=[{k:r[k] for k in ('Horse','Status','Position','Margin (lengths)')} for r in rows]
                previews[tuple(race)]={'race':tuple(race),'batch':batch,'locked':[x['horse'] for x in pred],
                    'rows':clean,'status':normalized['state'],
                    'stats':{'matched':len(locked),'extra':len(names-locked),'unresolved':len(normalized.get('unresolved',[]))},
                    'warnings':[f'PuntersEdge field source: {normalized.get("field_source") or "unverified"}. '
                        'All non-finish codes are a DRAFT until independently checked; missing codes left UNSET.']}
            else:raise ValueError('Unknown provider')
        except Exception as exc:errors[tuple(race)]=str(exc)
    return previews,errors


def review_panel(db_rows,db_factory,secret):
    """Lazy Streamlit UI installed under existing Race Results navigation."""
    import streamlit as st
    import pandas as pd
    st.subheader('🔎 Historical results — consolidated triage (v0.4.6B + LSCR)')
    st.caption('Reuses v0.4.2.2 status validation and v0.4.2.3 verified full-field save. No Racing.com scraping. Existing imports are never overwritten.')
    today=date.today(); start_default=today-timedelta(days=45)
    mode=st.radio('Results date selection',('Calendar date','Date range'),horizontal=True,key='v046b_date_mode')
    if mode=='Calendar date':
        start=end=st.date_input('Select calendar date',today-timedelta(days=1),key='v046b_calendar_date')
    else:
        c1,c2=st.columns(2)
        start=c1.date_input('From',start_default,key='v046b_start')
        end=c2.date_input('To',today-timedelta(days=1),key='v046b_end')
    if start>end:st.error('Start must be no later than end.');return
    db=db_factory()
    key=(str(start),str(end))
    if st.button('Scan existing results (read-only)',key='v046b_scan'):
        try:
            inv,issues,pending=read_inventory(db,*key)
            st.session_state['v046b_inventory']={'key':key,'inventory':inv,'issues':issues,'pending':pending}
            st.session_state.pop('v046b_previews',None)
        except Exception as exc:st.error(f'Results scan blocked: {exc}');return
    cached=st.session_state.get('v046b_inventory')
    if not cached or cached['key']!=key:
        st.info('Choose a date range and select Scan. Only that date range is queried.');return
    inventory=cached['inventory'];issues=cached['issues'];pending=cached['pending']
    counts=Counter(x['status'] for x in inventory)
    st.write('**Race status:** '+ ' · '.join(f'{status}: {counts[status]}' for status in ('COMPLETE','MISSING_IMPORT','REVIEW_EXISTING','ABANDONED')))
    st.caption('Already verified LR/F/DNF/PU are complete even without numeric positions. Blank position alone is *not* evidence of a lost rider.')
    with st.expander('Review existing exceptional results (read-only)'):
        if issues:st.dataframe(pd.DataFrame(issues),hide_index=True,use_container_width=True)
        else:st.success('No unresolved individual statuses in existing rows for this period.')
        st.warning('Existing result corrections must use an authorised review workflow; this tool never overwrites them.')
    selection=st.radio('Display',('Missing results imports','Existing mismatches','All races'),horizontal=True,key='v046b_scope')
    status_filter={'Missing results imports':'MISSING_IMPORT','Existing mismatches':'REVIEW_EXISTING','All races':None}[selection]
    filtered=[r for r in inventory if status_filter is None or r['status']==status_filter]
    if filtered:st.dataframe(pd.DataFrame(filtered),hide_index=True,use_container_width=True)
    st.download_button('Download triage CSV',pd.DataFrame(inventory).to_csv(index=False).encode(),file_name='v046b_race_triage.csv',mime='text/csv',key='v046b_dl')
    from v046b_margin_backfill.ui import render as margin_audit_render
    margin_audit_render(db,start,end)
    if not pending:return
    st.divider();st.subheader('🧾 Process missing races — verified bulk workflow')
    st.caption('Select up to 12 missing races. FormFav supplies draft places; for any unknown non-finisher use the dropdown LR/F/DNF/PU only after checking an independent result.')
    provider=st.selectbox('Draft results provider',('PuntersEdge','FormFav'),key='v046b_provider')
    st.caption('PuntersEdge may return an explicit abnormal finishing reason; FormFav often only reports a blank position. Both require verification. Provider API calls may consume credits.')
    chosen=st.multiselect('Missing races to prefill',pending,format_func=lambda x:f'{x[0]} · {x[1]} R{x[2]}',key='v046b_select')
    if st.button('Fetch selected races from FormFav (draft)',key='v046b_prefill'):
        if len(chosen)>12:st.error('Maximum 12 at a time.')
        else:
            try:
                previews,errors=prefill_races(db,chosen,secret('PUNTERSEDGE_API_KEY' if provider=='PuntersEdge' else 'FORMFAV_API_KEY'),source=provider)
                st.session_state['v046b_previews']=previews
                st.session_state['v046b_errors']=errors
                st.session_state['v046b_nonce']=st.session_state.get('v046b_nonce',0)+1
            except Exception as exc:st.error(f'Provider prefill blocked: {exc}')
    for race,msg in st.session_state.get('v046b_errors',{}).items():st.warning(f'{race}: {msg}')
    previews=st.session_state.get('v046b_previews') or {}
    if not previews:return
    st.info('Provider data does not independently certify LR/F/DNF/PU. Open the race result link to check ambiguous runners. Approvals are explicit for every race.')
    reviewer=st.selectbox('Reviewer identifier (required)',('Admin',),key='v046b_reviewer')
    src=st.selectbox('Verification source',('Official racing authority','Other verified source','Sportsbet','Other bookmaker'),key='v046b_src')
    candidates=[]
    for race,preview in list(previews.items()):
        nonce=st.session_state.get('v046b_nonce',0)
        suffix=f'{race[0]}_{manual.canonical(race[1])}_{race[2]}_{nonce}'
        with st.expander(f'{race[0]} · {race[1]} R{race[2]} · {preview["stats"].get("unresolved",0)} unresolved',expanded=False):
            st.link_button('Open Racing.com result for manual verification',racing_com_link(race))
            st.caption('Link for manual viewing only; coverage and official status must be checked. No automated Racing.com requests.')
            st.caption('Provider draft status: '+str(preview.get('status')))
            for w in preview.get('warnings',[]):st.warning(w)
            frame=st.data_editor(pd.DataFrame(preview['rows']),key='v046b_editor_'+suffix,num_rows='dynamic',hide_index=True,use_container_width=True,
                column_config={'Horse':st.column_config.TextColumn('Horse',required=True),
                  'Status':st.column_config.SelectboxColumn('Finish code',options=list(manual.STATUSES)+(['LSCR'] if 'LSCR' not in manual.STATUSES else []),required=True),
                  'Position':st.column_config.NumberColumn('Position',min_value=1,max_value=60,step=1),
                  'Margin (lengths)':st.column_config.NumberColumn('Margin',min_value=0.0,max_value=500.,format='%.3f')})
            st.caption('FINISHED needs a position. LR/F/DNF/PU/SCRATCHED/LSCR require blank position and blank margin. Do not guess from FormFav blank places.')
            url=st.text_input('Evidence URL (optional)',value="",key='v046b_url_'+suffix)
            note_choice=st.selectbox(
                'Specific evidence note',
                ('Verified by admin', 'Other (custom note)'),
                key='v046b_note_'+suffix
            )
            note=(
                st.text_input(
                    'Enter custom evidence note',
                    key='v046b_custom_note_'+suffix
                )
                if note_choice == 'Other (custom note)'
                else note_choice
            )
            final=st.checkbox('I independently verified the FINAL result',key='v046b_final_'+suffix)
            complete=st.checkbox('I verified the FULL field including all scratches and exception codes',key='v046b_complete_'+suffix)
            dead=st.checkbox('Two-way dead heat for first independently confirmed (if applicable)',key='v046b_dead_'+suffix)
            approve=st.checkbox('Approve this race for saving',key='v046b_approve_'+suffix)
            if approve:candidates.append((race,preview,frame.to_dict('records'),url,note,final,complete,dead))
    if st.button('Validate and SAVE explicitly approved races',disabled=not candidates,key='v046b_save',type='primary'):
        for race,preview,rows,url,note,final,complete,dead in candidates:
            try:
                db_rows_to_save, evidence_note = normalize_review_for_save(rows, note)
                saved=bulk.save_approved_race(db,preview,db_rows_to_save,source=src,reviewer=reviewer,note=evidence_note,url=url,
                    final_verified=final,complete_verified=complete,dead_heat_verified=dead)
                st.success(f'{race}: saved {saved} verified runners; already locked predictions unchanged.')
                previews.pop(race,None)
            except Exception as exc:st.error(f'{race}: BLOCKED — {exc}')
        st.session_state['v046b_previews']=previews
        st.info('Select Scan again to refresh the remaining queue. Each approved race is independently checked against the current database before saving.')

render=review_panel
