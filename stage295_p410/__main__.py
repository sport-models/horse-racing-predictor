"""Read-only capture and later immutable-capture evaluation CLI."""
from __future__ import annotations
import argparse,csv,json,os,re
from datetime import datetime,timezone,date
from pathlib import Path
from collections import defaultdict
from .engine import capture,parse_time,digest,VERSION,SCENARIOS,norm


def fetch(client,table,columns,filters=(),page_size=500):
    out=[];offset=0
    while True:
        q=client.table(table).select(columns)
        for key,op,value in filters:q=getattr(q,op)(key,value)
        chunk=q.order('race_date').range(offset,offset+page_size-1).execute().data or []
        out+=chunk
        if len(chunk)<page_size:return out
        offset+=len(chunk)

def load(path):
    v=json.loads(Path(path).read_text(encoding='utf8'))
    if not isinstance(v,list):raise ValueError('Expected JSON array')
    return v

def write_csv(path,rows):
    columns=sorted({key for row in rows for key in row}) or ['status']
    with path.open('w',encoding='utf8',newline='') as f:
        w=csv.DictWriter(f,columns,extrasaction='ignore');w.writeheader();w.writerows(rows)

def client():
    from supabase import create_client
    u=os.getenv('SUPABASE_URL');k=os.getenv('SUPABASE_SERVICE_ROLE_KEY')
    if not u or not k:raise RuntimeError('SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY required')
    return create_client(u,k)

def capture_command(args):
    dt=date.fromisoformat(args.date)
    if args.snapshots_json or args.history_json:
        if not args.snapshots_json or not args.history_json:raise ValueError('Both offline files required')
        snapshots=load(args.snapshots_json);history=load(args.history_json)
    else:
        db=client()
        snapshots=fetch(db,'v061_prospective_snapshots',
          'batch_id,race_date,track,race_number,created_at,scheduled_start_utc,payload_sha256,payload',
          (('race_date','eq',args.date),))
        # Do not fetch prior-day-only: even if result comes from older race, only
        # rows imported before *each snapshot lock* enter its connection estimate.
        history=fetch(db,'runner_results',
          'race_date,track,race_number,horse,horse_key,trainer,jockey,finishing_position,scratched,result_status,imported_at',
          (('race_date','lt',args.date),('race_date','gte',date.fromordinal(dt.toordinal()-args.lookback_days).isoformat())))
    out=Path(args.out);out.mkdir(parents=True,exist_ok=True)
    issues=[];saved=[];duplicate=set();seen=set()
    for s in snapshots:
        identity=(str(s.get('race_date')),norm(s.get('track')),str(s.get('race_number')))
        if identity in seen:
            duplicate.add(identity);issues.append({'race_date':identity[0],'track':s.get('track'),'race_number':identity[2],
                'status':'DUPLICATE_SNAPSHOT','reason':'Multiple archives for same race: fail closed'});continue
        seen.add(identity)
        if str(s.get('race_date'))[:10]!=args.date:continue
        r,reason=capture(s,history)
        if reason:
            issues.append({'race_date':args.date,'track':s.get('track'),'race_number':s.get('race_number'),
                           'status':'ABSTAIN','reason':reason});continue
        label=re.sub('[^a-z0-9]+','_',norm(s['track']))[:50]
        name=f"{args.date}_{label}_r{s['race_number']}_{r['batch_id'][:8] or 'unknown'}.json"
        target=out/name
        if target.exists():
            issues.append({'race_date':args.date,'track':s.get('track'),'race_number':s.get('race_number'),
                           'status':'EXISTS_UNCHANGED','reason':str(target)})
            continue
        # Exclusive creation. Once saved, a capture can never be overwritten.
        with target.open('x',encoding='utf8') as f:json.dump(r,f,indent=2,allow_nan=False)
        saved.append({'race_date':args.date,'track':s['track'],'race_number':s['race_number'],
            'capture_file':str(target),'capture_sha256':r['capture_sha256'],
            'baseline_top1':r['rankings']['baseline'][0]['horse'],
            'trainer_top1':r['rankings']['trainer'][0]['horse'],
            'jockey_top1':r['rankings']['jockey'][0]['horse'],
            'combined_top1':r['rankings']['combined'][0]['horse']})
    write_csv(out/'capture_diagnostics.csv',saved+issues)
    audit={'version':VERSION,'mode':'CAPTURE','snapshot_rows':len(snapshots),'historical_result_rows':len(history),
           'captures_saved':len(saved),'abstentions_or_existing':len(issues),'no_writes_to_db':True,
           'at_lock_claim':False,'actual_off_certified':False,'historical_tuned_factor':2.0,
           'live_scoring_modified':False}
    (out/'capture_run_audit.json').write_text(json.dumps(audit,indent=2)+'\n')
    print(json.dumps(audit,indent=2))

def grade_command(args):
    from stage295_p26c.engine import locked_quote,settle,STRATEGIES
    root=Path(args.captures);files=sorted(root.glob('*.json'))
    capture_rows=[];capture_issues=[]
    for file in files:
        record=json.loads(file.read_text(encoding='utf8'))
        proof=record.pop('capture_sha256',None)
        if not proof or digest(record)!=proof:
            capture_issues.append({'capture':str(file),'reason':'TAMPERED_OR_NO_HASH'});continue
        record['capture_sha256']=proof
        if record.get('capture_class')!='POST_LOCK_PRE_START_RESEARCH_NOT_AT_LOCK':continue
        if not parse_time(record.get('capture_utc')) or not parse_time(record.get('scheduled_start_utc')) or parse_time(record['capture_utc'])>=parse_time(record['scheduled_start_utc']):
            capture_issues.append({'capture':str(file),'reason':'INVALID_PRESTART_TIMING'});continue
        capture_rows.append(record)
    if not capture_rows:raise ValueError('No eligible immutable prospective research captures')
    db=client()
    dates=sorted(set(r['race_date'] for r in capture_rows))
    results=[];snaps=[]
    for dt in dates:
        results.extend(fetch(db,'runner_results','race_date,track,race_number,horse,horse_key,finishing_position,scratched,result_status',(('race_date','eq',dt),)))
        snaps.extend(fetch(db,'v061_prospective_snapshots',
          'batch_id,race_date,track,race_number,created_at,payload',(('race_date','eq',dt),)))
    def key(r):return (r.get('race_date'),norm(r.get('track')),str(r.get('race_number')))
    official=defaultdict(list);snapidx=defaultdict(list)
    for r in results:official[key(r)].append(r)
    for s in snaps:snapidx[key(s)].append(s)
    grades=[];tickets=[]
    for c in capture_rows:
        k=key(c);obs=official[k];sarr=snapidx[k]
        names=[norm(r['horse']) for r in c['rankings']['baseline']]
        position={};reason=''
        for r in obs:
            hk=norm(r.get('horse_key') or r.get('horse'))
            if hk in position:reason='DUPLICATE_RESULT';break
            if r.get('result_status')!='final' or r.get('scratched') is not False or type(r.get('finishing_position')) is not int or r['finishing_position']<1:
                reason='NONFINAL_OR_INVALID_RESULT';break
            position[hk]=r['finishing_position']
        if not reason and (set(position)!=set(names) or len(names)!=len(set(names)) or sum(p==1 for p in position.values())!=1):reason='FIELD_OR_WINNER_MISMATCH'
        for mode in SCENARIOS:
            row=c['rankings'][mode][0];selected=row['horse_key']
            base={'race_date':c['race_date'],'track':c['track'],'race_number':c['race_number'],
                 'capture_sha256':c['capture_sha256'],'mode':mode,'selected':row['horse'],'factor':0 if mode=='baseline' else 2.0}
            if reason:
                grades.append({**base,'status':'EXCLUDED','reason':reason});continue
            pos=position[selected]
            grades.append({**base,'status':'GRADED','top1_win':int(pos==1),'top1_place':int(pos<=3),'position':pos,
                'changed_top1':int(selected!=c['rankings']['baseline'][0]['horse_key'])})
            snap=next((s for s in sarr if str(s.get('batch_id'))==c['batch_id']),None)
            for strategy in STRATEGIES:
                ticket={**base,'strategy':strategy,'status':'UNSETTLED','reason':'NO_SAME_BATCH_SNAPSHOT'}
                if snap is not None:
                    price,error=locked_quote(snap,row['horse'],args.bookmaker)
                    if price is None:ticket['reason']=error
                    else:
                        settled,error=settle(price,pos,strategy,assumed_top3=False)
                        if settled:ticket.update(settled);ticket['status']='SETTLED';ticket['reason']=''
                        else:ticket['reason']=error
                tickets.append(ticket)
    # Equal-eligible-race pairing per scenario, bookmaker and strategy.
    baseidx={(key(t),t['capture_sha256'],t['strategy']):t for t in tickets if t['mode']=='baseline' and t['status']=='SETTLED'}
    pairs=[]
    for r in tickets:
        if r['mode']=='baseline' or r['status']!='SETTLED':continue
        base=baseidx.get((key(r),r['capture_sha256'],r['strategy']))
        if base:pairs.append({**r,'baseline_profit':base['profit'],'incremental_profit':r['profit']-base['profit']})
    groups=defaultdict(list)
    for r in grades:
        if r['status']=='GRADED':groups[r['mode']].append(r)
    summaries=[{'mode':mode,'graded_races':len(rs),'top1_winners':sum(r['top1_win'] for r in rs),
      'top1_places':sum(r['top1_place'] for r in rs),'changed_top1':sum(r['changed_top1'] for r in rs)}
      for mode,rs in sorted(groups.items())]
    profitgroups=defaultdict(list)
    for r in pairs:profitgroups[(r['mode'],r['strategy'])].append(r)
    roi=[]
    for (mode,strategy),rr in sorted(profitgroups.items()):
        stake=sum(x['stake'] for x in rr);prof=sum(x['profit'] for x in rr);bp=sum(x['baseline_profit'] for x in rr)
        roi.append({'mode':mode,'strategy':strategy,'matched_bets':len(rr),
          'variant_roi_pct':round(100*prof/stake,3) if stake else None,
          'baseline_roi_pct':round(100*bp/stake,3) if stake else None,
          'incremental_profit':round(prof-bp,2)})
    out=Path(args.out);out.mkdir(parents=True,exist_ok=True)
    for name,rows in (('race_grades',grades),('model_summary',summaries),('strict_ticket_ledger',tickets),('paired_ticket_ledger',pairs),('paired_roi_summary',roi),('capture_issues',capture_issues)):
        write_csv(out/(name+'.csv'),rows)
    audit={'version':VERSION,'mode':'GRADE_FROZEN_POSTLOCK_PRESTART_CAPTURES',
      'eligible_capture_records':len(capture_rows),'graded_model_rows':sum(r['status']=='GRADED' for r in grades),
      'paired_ticket_rows':len(pairs),'capture_integrity_issues':len(capture_issues),
      'not_at_lock':True,'results_used_only_for_grading':True,'database_writes':0,'promotion_approved':False}
    (out/'audit.json').write_text(json.dumps(audit,indent=2)+'\n')
    print(json.dumps(audit,indent=2))

def main():
    p=argparse.ArgumentParser(description='P4.10 immutable post-lock/pre-start research capture')
    sub=p.add_subparsers(dest='action',required=True)
    c=sub.add_parser('capture');c.add_argument('--date',required=True);c.add_argument('--out',default='stage295_p410_captures');c.add_argument('--lookback-days',type=int,default=120);c.add_argument('--snapshots-json');c.add_argument('--history-json')
    g=sub.add_parser('grade');g.add_argument('--captures',default='stage295_p410_captures');g.add_argument('--out',default='stage295_p410_grades');g.add_argument('--bookmaker',default='betright')
    args=p.parse_args()
    if args.action=='capture':
        if args.lookback_days<1 or args.lookback_days>365:raise ValueError('lookback-days must be between 1 and 365')
        capture_command(args)
    else:grade_command(args)
if __name__=='__main__':main()
