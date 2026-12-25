"""Run P1 from Supabase via read-only SELECT or from exported JSONL.

Usage: python -m stage295_p1 --date 2026-12-24 --out stage295_outputs
Supply SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY / SUPABASE_KEY as already
configured for the existing app. Credentials are never written to reports.
"""
import argparse
import csv
import json
import os
from pathlib import Path
from .engine import analyse


def _secrets():
    url = os.getenv('SUPABASE_URL')
    key = os.getenv('SUPABASE_SERVICE_ROLE_KEY') or os.getenv('SUPABASE_KEY')
    if not url or not key:
        try:
            import streamlit as st
            url = url or st.secrets.get('SUPABASE_URL')
            key = key or st.secrets.get('SUPABASE_SERVICE_ROLE_KEY') or st.secrets.get('SUPABASE_KEY')
        except Exception:
            pass
    if not url or not key:
        raise RuntimeError('SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY/SUPABASE_KEY required for read-only SELECTs')
    return url, key


def _fetch(table, date):
    from supabase import create_client
    url, key = _secrets()
    client = create_client(url, key)
    fields = 'race_date,track,race_number,created_at,scheduled_start_utc,payload' if table == 'v061_prospective_snapshots' else 'race_date,track,race_number,horse,finishing_position,scratched,result_status'
    items, pos = [], 0
    while True:
        page = (client.table(table).select(fields).eq('race_date',date)
                .order('track').order('race_number').range(pos,pos+999).execute().data or [])
        items.extend(page)
        if len(page)<1000:
            return items
        pos += len(page)


def _jsonl(path):
    with open(path,encoding='utf-8') as f:
        for line in f:
            if line.strip():
                yield json.loads(line)


def _write_csv(path, rows):
    if not rows:
        path.write_text('',encoding='utf-8')
        return
    with open(path,'w',newline='',encoding='utf-8') as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    p=argparse.ArgumentParser(description='Stage 2.9.5 P1 read-only ranking-error attribution')
    p.add_argument('--date',required=True,help='YYYY-MM-DD')
    p.add_argument('--out',default='stage295_outputs')
    p.add_argument('--snapshots-jsonl',help='Optional archived Supabase row-shaped JSONL (offline)')
    p.add_argument('--results-jsonl',help='Optional official result row-shaped JSONL (offline)')
    args=p.parse_args()
    if bool(args.snapshots_jsonl) != bool(args.results_jsonl):
        p.error('Provide both JSONL inputs or neither')
    snapshots=list(_jsonl(args.snapshots_jsonl)) if args.snapshots_jsonl else _fetch('v061_prospective_snapshots',args.date)
    results=list(_jsonl(args.results_jsonl)) if args.results_jsonl else _fetch('runner_results',args.date)
    snapshots=[x for x in snapshots if str(x.get('race_date'))[:10]==args.date]
    results=[x for x in results if str(x.get('race_date'))[:10]==args.date]
    engine,races,summary,exceptions=analyse(snapshots,results)
    eligible_ids={x['race_id'] for x in engine if x['engine']=='production' and x['result_state']=='FINAL' and x['full_field'] and x['top1_win'] is not None}
    for model in ('challenger','hybrid'):
        eligible_ids.intersection_update(x['race_id'] for x in engine if x['engine']==model and x['result_state']=='FINAL' and x['full_field'] and x['top1_win'] is not None)
    matched=[]
    for model in ('production','challenger','hybrid'):
        sample=[x for x in engine if x['engine']==model and x['race_id'] in eligible_ids]
        matched.append({'engine':model,'common_races':len(sample),'top1_wins':sum(x['top1_win'] for x in sample),
                        'top1_top3_finishes':sum(x['top1_place_top3'] for x in sample),
                        'winner_in_top3':sum(x['winner_in_top3'] for x in sample)})
    out=Path(args.out)
    out.mkdir(parents=True,exist_ok=True)
    for filename, rows in [('ranking_errors.csv',engine),('races.csv',races),('summary.csv',summary),('matched_comparison.csv',matched),('exceptions.csv',exceptions)]:
        _write_csv(out/filename,rows)
    inventory={'stage':'2.9.5-P1','date':args.date,'locked_races':len(snapshots),'official_runner_rows':len(results),
               'common_complete_final_races':len(eligible_ids),'read_only':True,
               'not_independently_verified_actual_off':True,'promotion_approved':False,
               'definition':'winner_in_top3 means whether eventual winner appears in ranking top three; top1_top3_finishes means whether top selected runner placed 1-3',
               'limitations':['rank gap attribution is descriptive, not causal','no bookmaker odds used','requires confirmed pre-race lock and final results','no reranking and no retrospective feature additions']}
    (out/'audit.json').write_text(json.dumps(inventory,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'audit':inventory,'summary':summary,'common':matched,'exceptions':len(exceptions)},indent=2))


if __name__=='__main__':
    main()
