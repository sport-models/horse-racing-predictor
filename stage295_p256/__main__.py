"""Read-only CLI for frozen Challenger V2 & strict chronological holdout.

Sample: python -m stage295_p256 --from-date 2026-12-18 --to-date 2026-12-24 --out stage295_p256_outputs
No INSERT/UPDATE/DDL. Default single calendar week to limit provider traffic.
"""
from __future__ import annotations
import argparse, csv, json, os
from collections import defaultdict, Counter
from datetime import date
from pathlib import Path
from .engine import VERSION, research_candidate, result_index, grade, aggregate, field_from_snapshot
from stage295_p224.engine import rank_target, iso


def fetch_all(client,table,fields,filters=(),page_size=500):
    acc=[]; start=0
    while True:
        q=client.table(table).select(fields)
        for key,op,v in filters:
            q=getattr(q,op)(key,v)
        rows=q.order('race_date').range(start,start+page_size-1).execute().data or []
        acc.extend(rows)
        if len(rows)<page_size:return acc
        start+=len(rows)


def fetch_data(client,start,end):
    targ=fetch_all(client,'v061_prospective_snapshots',
        'race_date,track,race_number,created_at,scheduled_start_utc,payload',
        (('race_date','gte',start),('race_date','lte',end)))
    if not targ:raise RuntimeError('No archived locks in requested holdout')
    previous=fetch_all(client,'runner_results',
        'race_date,track,race_number,horse,horse_key,finishing_position,scratched,result_status,imported_at,result_updated_at,source',
        (('race_date','lt',end),))
    results=fetch_all(client,'runner_results',
        'race_date,track,race_number,horse,horse_key,finishing_position,scratched,result_status',
        (('race_date','gte',start),('race_date','lte',end)))
    classes=[];issues=[]
    for table,ref in (('v061_prospective_snapshots','payload->form_response_raw->>raceClass'),
                      ('v061b_hist_races','source_form_payload->>raceClass')):
        try:
            classes.extend(fetch_all(client,table,
                f'race_date,track,race_number,created_at,race_class:{ref}',
                (('race_date','lt',end),)))
        except Exception as exc:
            issues.append({'source':table,'issue':'CLASS_FETCH_FAILED','type':type(exc).__name__})
    return targ,previous,results,classes,issues


def save(path,rows):
    keys=sorted({k for row in rows for k in row}) or ['status']
    with open(path,'w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=keys,extrasaction='ignore');w.writeheader()
        for row in rows:
            w.writerow({k:json.dumps(v,ensure_ascii=False) if isinstance(v,(dict,list,tuple)) else v
                        for k,v in row.items()})


def analyse(snapshots,prior,results,classes):
    idx,duplicate=result_index(results)
    by_date=defaultdict(list)
    for s in snapshots:by_date[str(s['race_date'])[:10]].append(s)
    grade_rows=[];runner_rows=[];coverage_rows=[]
    day_states={}
    for dt in sorted(by_date):
        targets=by_date[dt]
        stamps=[iso(x.get('created_at')) for x in targets]
        if not all(stamps):
            for s in targets:grade_rows.append({'status':'ABSTAIN','reason':'BAD_LOCK_TIME',
                'race_date':s['race_date'],'track':s['track'],'race_number':s['race_number']})
            continue
        # Freezes one common training cutoff for the entire racing date.
        # Conservative even where races are locked at different times.
        cutoff=min(stamps)
        anchor={'race_date':dt,'created_at':cutoff.isoformat()}
        state=rank_target(anchor,prior,classes)
        day_states[dt]={'cutoff_utc':cutoff.isoformat(),
                        'previous_result_rows':state['eligible_previous_rows'],
                        'previous_result_races':state['eligible_previous_races']}
        for s in sorted(targets,key=lambda z:(z['track'],z['race_number'])):
            result=research_candidate(s,prior,classes,state=state)
            fields={'race_date':s['race_date'],'track':s['track'],'race_number':s['race_number']}
            coverage_rows.append({**fields,'candidate_status':result['status'],
                 'candidate_reason':result['reason'],**result.get('coverage',{})})
            runner_rows.extend({**fields,**r} for r in result['runners'])
            scored=grade(s,result,idx,duplicate)
            grade_rows.append({**fields,**scored})
    summaries=aggregate(grade_rows)
    # Honest matched-cohort comparisons only; do not claim performance where
    # candidate/missing data/ambiguity caused an abstention.
    common=[g for g in grade_rows if g.get('status')=='GRADED' and
            all(g.get(model+'_eligible') for model in ('production','challenger','hybrid','challenger_v2'))]
    paired_price=[g for g in common if all(g.get(m+'_sportsbet_eligible')
                    for m in ('production','challenger','hybrid','challenger_v2'))]
    matched=[]
    for model in ('production','challenger','hybrid','challenger_v2'):
        row={'model':model,'matched_races':len(common),
          'wins':sum(g[model+'_win'] for g in common),
          'places':sum(g[model+'_placed'] for g in common),
          'winner_in_top3':sum(g[model+'_winner_in_top3'] for g in common),
          'common_sportsbet_priced_races':len(paired_price)}
        for strategy in ('original','five_ew','mixed'):
            wager=sum(g[model+'_'+strategy+'_stake'] for g in paired_price)
            returned=sum(g[model+'_'+strategy+'_return'] for g in paired_price)
            row[strategy+'_staked']=round(wager,2)
            row[strategy+'_returned']=round(returned,2)
            row[strategy+'_profit']=round(returned-wager,2)
            row[strategy+'_roi_pct']=round(100*(returned-wager)/wager,2) if wager else None
        matched.append(row)
    audit={'stage':VERSION,'research_only':True,'supabase_writes':0,'odds_used_for_ranking':False,
       'production_modified':False,'promotion_approved':False,'weights_fitted_on_test':False,
       'class_calibration_applied_to_predictions':False,'rating_uncertainty_shrinkage':True,
       'historical_race_dates':sorted(day_states),
       'date_cutoffs':day_states,'requested_races':len(snapshots),
       'candidate_full_field_races':sum(g['candidate_status']=='RESEARCH_FULL_FIELD' for g in coverage_rows),
       'graded_races':sum(g['status']=='GRADED' for g in grade_rows),
       'matched_all_four':len(common),
       'matched_all_four_with_sportsbet':len(paired_price),
       'excluded_or_abstained':dict(Counter(g['reason'] for g in grade_rows if g['status']!='GRADED')),
       'limitations':['Dates are from actual prior locks but input as-of vintage is not independently source-certified',
         'Horse identity matching by normalized name risks homonyms',
         'Nov-Dec 2026 short rating warmup',
         'Class proxy descriptive only; not applied to predictions until empirically validated',
         'No calibrated probability and no true Sportsbet ROI unless locked odds are present',
         'Strict retrospective result join may exclude legitimate scratched changes; do not impute',
         'Actual race-off time not independently verified']}
    return grade_rows,runner_rows,coverage_rows,summaries,matched,audit


def main():
    p=argparse.ArgumentParser(description='Stage 2.9.5 P2.5 Challenger V2 + P2.6 holdout research')
    p.add_argument('--from-date',default='2026-12-18')
    p.add_argument('--to-date',default='2026-12-24')
    p.add_argument('--out',default='stage295_p256_outputs')
    a=p.parse_args(); start=date.fromisoformat(a.from_date);end=date.fromisoformat(a.to_date)
    if end<start or (end-start).days>30:
        p.error('Date window must be 0–30 days in chronological order')
    url=os.getenv('SUPABASE_URL');key=os.getenv('SUPABASE_SERVICE_ROLE_KEY') or os.getenv('SUPABASE_KEY')
    if not url or not key:raise RuntimeError('Configure Codespaces SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY')
    from supabase import create_client
    c=create_client(url,key)
    targets,prior,results,classes,issues=fetch_data(c,a.from_date,a.to_date)
    if issues:
        raise RuntimeError('Class-source query failures: '+json.dumps(issues))
    grades,runners,coverage,summaries,matched,audit=analyse(targets,prior,results,classes)
    out=Path(a.out);out.mkdir(parents=True,exist_ok=True)
    save(out/'race_grades.csv',grades)
    save(out/'challenger_v2_rankings.csv',runners)
    save(out/'race_coverage.csv',coverage)
    save(out/'model_summary.csv',summaries)
    save(out/'matched_four_model_summary.csv',matched)
    (out/'audit.json').write_text(json.dumps(audit,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'stage':VERSION,'requested_races':audit['requested_races'],
         'candidate_full_field_races':audit['candidate_full_field_races'],
         'graded_races':audit['graded_races'],'matched_all_four':audit['matched_all_four'],
         'matched_models':matched,'issues':audit['excluded_or_abstained'],
         'outputs':str(out)},indent=2))

if __name__=='__main__':main()
