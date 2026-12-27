"""CLI: python -m stage295_p224 --date 2026-12-24 --out stage295_p224_outputs.

Requires SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY or SUPABASE_KEY in environment.
All database accesses are SELECTs. No modification to original predictions.
"""
import argparse
import csv
from datetime import date
import json
import os
from pathlib import Path
from .engine import rank_target, compare_field, class_baselines, norm, class_key, iso


def fetch_all(client, table, select, filters=(), page_size=500):
    rows=[]; offset=0
    while True:
        query=client.table(table).select(select)
        for fld,op,val in filters:
            query=getattr(query,op)(fld,val)
        batch=query.range(offset,offset+page_size-1).execute().data or []
        rows.extend(batch)
        if len(batch)<page_size:
            return rows
        offset+=page_size


def get_client():
    from supabase import create_client
    url=os.getenv('SUPABASE_URL')
    key=os.getenv('SUPABASE_SERVICE_ROLE_KEY') or os.getenv('SUPABASE_KEY')
    if not url or not key:
        raise RuntimeError('Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY (Codespaces Secrets)')
    return create_client(url,key)


def load_data(client,target_date):
    targets=fetch_all(client,'v061_prospective_snapshots',
                      'race_date,track,race_number,created_at,payload',
                      (('race_date','eq',target_date),))
    if not targets:
        raise RuntimeError('No locked races found for '+target_date)
    # Prior results range is *strictly* before the earliest target day.
    # Archived results first known after a target lock are rejected by engine.
    prior=fetch_all(client,'runner_results',
      'race_date,track,race_number,horse,horse_key,finishing_position,scratched,result_status,imported_at,result_updated_at,source',
      (('race_date','lt',target_date),))
    classes=[];class_errors=[]
    sources=(('v061_prospective_snapshots','payload->form_response_raw->>raceClass'),
             ('v061b_hist_races','source_form_payload->>raceClass'))
    for table,path in sources:
        select=f'race_date,track,race_number,created_at,race_class:{path}'
        try:
            classes.extend(fetch_all(client,table,select,(('race_date','lt',target_date),)))
        except Exception as exc:
            # No substitution from results, and never pretend class coverage.
            class_errors.append({'table':table,'reason':'CLASS_COLUMN_QUERY_FAILED',
                                 'error_type':type(exc).__name__,
                                 'detail':str(exc)[:180]})
    return targets,prior,classes,class_errors


def make_targets(snapshot):
    p=snapshot.get('payload') or {}
    arr=p.get('rankings') or []
    by_name={norm(r.get('horse')):r for r in arr if isinstance(r,dict)}
    chal={norm(x.get('horse')):x.get('challenger_rank') for x in
          ((p.get('stage291') or {}).get('ranking_entries') or []) if isinstance(x,dict)}
    hyb={norm(x.get('horse')):x.get('rank') for x in
         ((p.get('stage293') or {}).get('rankings') or []) if isinstance(x,dict)}
    field=[]
    for x in arr:
        if not isinstance(x,dict):continue
        h=x.get('horse')
        if not h:continue
        field.append({'horse':h,'production_rank':x.get('rank'),
                      'challenger_rank':chal.get(norm(h)),
                      'hybrid_rank':hyb.get(norm(h)),
                      'scratched':False})
    return {'race_date':snapshot['race_date'],'track':snapshot['track'],
            'race_number':snapshot['race_number'],'created_at':snapshot['created_at'],
            'runners':field,'race_class':(p.get('form_response_raw') or {}).get('raceClass') or
            (p.get('scheduled_race_raw') or {}).get('raceClass')}


def save_csv(path, rows, headers):
    with path.open('w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=headers,extrasaction='ignore');w.writeheader();w.writerows(rows)


def main():
    parser=argparse.ArgumentParser(description='P2.2–P2.4 read-only class + Elo opposition research')
    parser.add_argument('--date',required=True,help='Locked race date, YYYY-MM-DD')
    parser.add_argument('--out',default='stage295_p224_outputs')
    args=parser.parse_args()
    date.fromisoformat(args.date)
    client=get_client()
    snapshots,history,classes,class_errors=load_data(client,args.date)
    out=Path(args.out);out.mkdir(parents=True,exist_ok=True)
    field_rows=[];class_rows=[];race_rows=[];hist_rows=[];issue_rows=list(class_errors)
    unique_prev_ids=set();stable=[]
    for row in sorted(snapshots,key=lambda x:(x['race_date'],x['track'],x['race_number'])):
        target=make_targets(row)
        state=rank_target(target,history,classes)
        scores,status=compare_field(target,state,classes)
        baseline,global_mean=class_baselines(state['class_samples'])
        prefix={'race_date':target['race_date'],'track':target['track'],'race_number':target['race_number']}
        for r in scores:
            field_rows.append({**prefix,**r,'status':status,'target_race_class':target['race_class'] or '',
                               'target_class_family':class_key(target['race_class']) or ''})
        for klass,v in baseline.items():
            class_rows.append({**prefix,**v,'global_pre_rating':global_mean})
        count_history=sum(x['prior_observed_starts']>0 for x in scores)
        race_rows.append({**prefix,'status':status,'field_size':len(scores),
                          'with_previous_results':count_history,
                          'historical_rows_visible_asof_lock':state['eligible_previous_rows'],
                          'historical_races_visible_asof_lock':state['eligible_previous_races'],
                          'empirical_class_groups':len(baseline),
                          'target_race_class':target['race_class'] or '',
                          'target_class_family':class_key(target['race_class']) or '',
                          'source_vintage_certified':False,'probabilities_calibrated':False,
                          'opposition_model_promotion_approved':False})
        for h,records in state['history'].items():
            # Only store previous runs belonging to horses in today's field.
            if h in {norm(x['horse']) for x in target['runners']}:
                for x in records:
                    hist_rows.append({**prefix,'horse_key':h,**x})
        for ky,reason in state['excluded_races']:
            issue_rows.append({**prefix,'source_race_key':'|'.join(map(str,ky)),'reason':reason})
    field_headers=['race_date','track','race_number','horse','horse_key','status','rating_index',
        'rating_vs_other_starters','reference_other_starters_median','opposition_research_rank',
        'prior_observed_starts','last_prior_race_date','prior_opponents_mean_pre_rating',
        'opponent_evidence_coverage','production_rank','challenger_rank','hybrid_rank',
        'target_race_class','target_class_family']
    class_headers=['race_date','track','race_number','class','races','raw_mean_pre_rating',
                   'shrunken_mean_pre_rating','global_pre_rating','evidence']
    race_headers=['race_date','track','race_number','status','field_size',
      'with_previous_results','historical_rows_visible_asof_lock',
      'historical_races_visible_asof_lock','empirical_class_groups',
      'target_race_class','target_class_family','source_vintage_certified',
      'probabilities_calibrated','opposition_model_promotion_approved']
    hist_headers=['race_date','track','race_number','horse_key','date','race_key','position',
                  'field_size','opponents_mean_pre_rating','opponents_known_pre','race_class','own_pre_rating']
    save_csv(out/'field_relative_ratings.csv',field_rows,field_headers)
    save_csv(out/'empirical_class_baselines.csv',class_rows,class_headers)
    save_csv(out/'race_coverage.csv',race_rows,race_headers)
    save_csv(out/'historic_opposition_context.csv',hist_rows,hist_headers)
    save_csv(out/'issues.csv',issue_rows,['race_date','track','race_number','source_race_key','reason','table','error_type','detail'])
    audit={'stage':'2.9.5-P2.2-P2.4','date':args.date,'research_only':True,
           'production_modified':False,'supabase_writes':0,'odds_used':False,
           'rating_method':'pairwise_Elo_K20_frozen_by_day_base1500',
           'class_method':'empirical_before_race_field_mean_shrunk_to_global_not_class_conversion',
           'locked_races':len(snapshots),'previous_result_rows_retrieved':len(history),
           'class_rows_retrieved':len(classes),'class_source_query_errors':class_errors,
           'field_runner_rows':len(field_rows),'class_baseline_rows':len(class_rows),
           'historical_context_rows':len(hist_rows),'issues':len(issue_rows),
           'source_vintage_independently_certified':False,
           'historical_db_asof_constraint':'imported_at and result_updated_at <= lock; prior race_date only',
           'limitations':['Only short Nov–Dec 2026 historical coverage: warmup bias',
                          'Name-based horse identity may collide; runner identity requires verification',
                          'Database-visible earlier results do not certify source availability in FormFav',
                          'No calibrated probabilities or evidence of real-world performance improvement',
                          'Historical race class proxy is an observed input, not absolute quality',
                          'Actual race-off timestamps not independently verified',
                          'No promotion until separate chronological holdout evaluation']}
    (out/'audit.json').write_text(json.dumps(audit,indent=2,default=str)+'\n')
    print(json.dumps(audit,indent=2,default=str))

if __name__=='__main__':main()
