"""Read-only P2 source audit: same Supabase variables as P1; optional JSONL input."""
import argparse,csv,json,os
from pathlib import Path
from .engine import extract,controlled_field_strength


def fetch(date):
    from supabase import create_client
    url=os.getenv('SUPABASE_URL')
    key=os.getenv('SUPABASE_SERVICE_ROLE_KEY') or os.getenv('SUPABASE_KEY')
    if not url or not key:
        try:
            import streamlit as st
            url=url or st.secrets.get('SUPABASE_URL')
            key=key or st.secrets.get('SUPABASE_SERVICE_ROLE_KEY') or st.secrets.get('SUPABASE_KEY')
        except Exception:pass
    if not url or not key:
        raise RuntimeError('SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY/SUPABASE_KEY required; same terminal as P1')
    client=create_client(url,key)
    rows=[];offset=0
    while True:
        batch=(client.table('v061_prospective_snapshots')
               .select('race_date,track,race_number,created_at,scheduled_start_utc,payload')
               .eq('race_date',date).order('track').order('race_number')
               .range(offset,offset+499).execute().data or [])
        rows.extend(batch)
        if len(batch)<500:break
        offset+=len(batch)
    return rows


def main():
    p=argparse.ArgumentParser(description='Stage 2.9.5 P2 independently gated opposition-source audit (READ ONLY)')
    p.add_argument('--date',required=True)
    p.add_argument('--out',default='stage295_p2_outputs')
    p.add_argument('--snapshots-jsonl',help='Offline saved v061_prospective_snapshots JSONL')
    args=p.parse_args()
    if args.snapshots_jsonl:
        with open(args.snapshots_jsonl,encoding='utf8') as f:
            rows=[json.loads(line) for line in f if line.strip()]
    else:
        rows=fetch(args.date)
    rows=[x for x in rows if str(x.get('race_date'))[:10]==args.date]
    if not rows:raise SystemExit(f'No locked snapshot rows for {args.date}; audit not generated')
    report=extract(rows)
    out=Path(args.out);out.mkdir(parents=True,exist_ok=True)
    for field,file in [('race_inventory','races.csv'),('runner_evidence','runner_evidence.csv'),
                       ('prior_run_evidence','prior_run_evidence.csv'),('issues','issues.csv')]:
        data=report[field]
        with (out/file).open('w',encoding='utf8',newline='') as f:
            if data:
                w=csv.DictWriter(f,fieldnames=data[0].keys());w.writeheader();w.writerows(data)
    report['audit']['controlled_weak_vs_strong_field']=controlled_field_strength(0.7,[0.1,0.2,0.3],[0.8,0.9,1.0])
    (out/'audit.json').write_text(json.dumps(report['audit'],indent=2)+'\n')
    print(json.dumps(report['audit'],indent=2))

if __name__=='__main__':main()
