"""Read-only prospective Stage291 vs Production comparison from exported snapshots/results.

Never recomputes challenger for graded comparisons: challenger must already exist
inside immutable archive. Historical v0.2-only snapshots are recorded as missing,
not backfilled as pretend prospective challengers.
"""
import argparse, csv, json, re
from collections import defaultdict
from pathlib import Path


def norm(v):return re.sub(r'[^a-z0-9]','',str(v or '').casefold())
def load(p):
    with open(p,encoding='utf-8') as f:
        for l in f:
            if l.strip(): yield json.loads(l)
def key(r):return (str(r.get('race_date',''))[:10],norm(r.get('track')),str(r.get('race_number')))
def is_scratched(r):
    return r.get('scratched') in (True,'true','True',1,'1') or str(r.get('finish_code','')).upper() in ('SCR','LSCR')
def finish(r):
    try:return int(r.get('finishing_position'))
    except (ValueError,TypeError):return None

def assess(snapshots,results):
    result_map=defaultdict(list)
    for row in results:result_map[key(row)].append(row)
    rows=[]
    for archive in snapshots:
        p=archive.get('payload') or {}
        ranking=p.get('rankings') or []
        original=ranking[0]['horse'] if ranking else None
        shadow=p.get('stage291') or {}
        cand=shadow.get('challenger_top1')
        comparable=bool(shadow.get('full_field_comparison_available') and cand and original)
        rec={'race_date':archive.get('race_date'),'track':archive.get('track'), 'race_number':archive.get('race_number'),
             'batch_id':archive.get('batch_id'),'production_top1':original,
             'challenger_top1':cand,'challenger_archived_at_lock':bool(shadow),
             'full_field_comparison':comparable,'changed_selection':bool(comparable and norm(original)!=norm(cand)),
             'grade_status':'','production_won':'','challenger_won':'','winner':''}
        if not shadow: rec['grade_status']='NO_AT_LOCK_CHALLENGER'
        elif not comparable:rec['grade_status']='INCOMPLETE_CHALLENGER_FIELD'
        else:
            result_rows=result_map.get(key(archive),[])
            valid=[r for r in result_rows if not is_scratched(r) and finish(r) is not None]
            winners=[r for r in valid if finish(r)==1]
            starts={norm(r.get('horse')) for r in valid}
            if not result_rows:rec['grade_status']='RESULTS_NOT_AVAILABLE'
            elif not valid or len(winners)!=1:rec['grade_status']='NO_UNIQUE_RESULT_WINNER'
            elif len(starts)!=len(valid):rec['grade_status']='DUPLICATE_RESULT_IDENTITY'
            elif norm(original) not in starts or norm(cand) not in starts:rec['grade_status']='PICK_NON_STARTER_OR_UNMATCHED'
            elif set(norm(r.get('horse')) for r in ranking if norm(r.get('horse'))) != (starts | {norm(r.get('horse')) for r in result_rows if is_scratched(r)}):
                rec['grade_status']='FIELD_MISMATCH_REQUIRES_RECONCILIATION'
            else:
                rec['grade_status']='GRADED'
                winner=norm(winners[0].get('horse'))
                rec.update(winner=winners[0].get('horse'),production_won=norm(original)==winner,challenger_won=norm(cand)==winner)
        rows.append(rec)
    graded=[r for r in rows if r['grade_status']=='GRADED']
    report={'version':'Stage-2.9.1-release','mode':'IMMUTABLE_AT_LOCK_READ_ONLY_COMPARISON',
       'races':len(rows),'at_lock_challenger_races':sum(r['challenger_archived_at_lock'] for r in rows),
       'full_field_comparisons':sum(r['full_field_comparison'] for r in rows),
       'changed_selections':sum(r['changed_selection'] for r in rows),
       'graded_identical_race_field':len(graded),
       'production_top1_wins':sum(r['production_won'] is True for r in graded),
       'challenger_top1_wins':sum(r['challenger_won'] is True for r in graded),
       'both_won':sum(r['production_won'] is True and r['challenger_won'] is True for r in graded),
       'production_only_won':sum(r['production_won'] is True and r['challenger_won'] is False for r in graded),
       'challenger_only_won':sum(r['production_won'] is False and r['challenger_won'] is True for r in graded),
       'promotion_approved':False,'production_betting_changed':False,
       'caveats':['Only original archived challenger results are graded; no retrospective challenger fabrication.',
                  'Actual-off and provider source-vintage independently unverified.',
                  'Current challenger is primarily aggregate proxy; this does not validate opposition strength or distance.']}
    return report,rows

def main():
    p=argparse.ArgumentParser();p.add_argument('--snapshots',required=True);p.add_argument('--results',required=True);p.add_argument('--output',default='stage291_comparison');a=p.parse_args()
    report,rows=assess(load(a.snapshots),load(a.results))
    out=Path(a.output);out.mkdir(parents=True,exist_ok=True)
    (out/'comparison.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    with (out/'comparison.csv').open('w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=['race_date','track','race_number','batch_id','production_top1','challenger_top1','challenger_archived_at_lock','full_field_comparison','changed_selection','grade_status','production_won','challenger_won','winner']);w.writeheader();w.writerows(rows)
    print(json.dumps(report,indent=2))
if __name__=='__main__': main()
