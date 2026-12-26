"""P2.6A: diagnostic-only coverage and sensitivity from frozen P2.6 outputs.

No DB connection, writing to historical sources, re-ranking live bets, or training on outcomes.
Sensitivity is counterfactual diagnostic; never claim prospective uplift.
"""
from __future__ import annotations
import csv
import json
from collections import Counter,defaultdict
from pathlib import Path
from statistics import median

VERSION='stage2.9.5-p2.6a-r1'

def key(row):
    return (str(row.get('race_date',''))[:10],str(row.get('track','')).strip().casefold(),str(row.get('race_number','')))

def num(value):
    try:return float(value) if value not in (None,'','nan') else None
    except (TypeError,ValueError):return None

def integer(value):
    x=num(value)
    return int(x) if x is not None and x.is_integer() else None

def read_csv(path):
    with open(path,encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))

def save_csv(path,rows):
    cols=sorted({k for row in rows for k in row}) or ['status']
    with open(path,'w',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=cols,extrasaction='ignore');w.writeheader();w.writerows(rows)

def classify_races(grades,coverage):
    c={key(r):r for r in coverage}
    out=[]
    for g in grades:
        z=c.get(key(g),{})
        status=g.get('status')
        reason=g.get('reason') or z.get('candidate_reason') or ''
        if status=='GRADED':bucket='GRADED'
        elif reason=='CHALLENGER_INCOMPLETE_FIELD':bucket='SOURCE_SCORE_MISSING_OR_INCOMPLETE'
        elif reason=='SCRATCHED_IN_LOCKED_FIELD':bucket='POST_LOCK_SCRATCH_MISMATCH'
        else:bucket='OTHER_UNGRADED'
        out.append({**{k:g.get(k,'') for k in ('race_date','track','race_number')},
                    'status':status,'reason':reason,'diagnostic_bucket':bucket,
                    'candidate_status':z.get('candidate_status',''),
                    'field_size':z.get('field_size',''),
                    'evidence_ratio':z.get('evidence_ratio',''),
                    'note':('Do not silently regrade scratched fields; requires pre-lock runner evidence.'
                         if bucket=='POST_LOCK_SCRATCH_MISMATCH' else '')})
    return out

def sensitivity(runner_rows, grades, factors=(0.0,0.15,0.30,0.60,1.0)):
    """Replay a *fixed* frozen candidate's components at alternative factors.

    v2_score = base_challenger_pct + opposition_delta, where opposition_delta
    was computed at factor .15. No future result enters hypothetical ranking.
    Top1 selected horse can be compared post hoc with known winner in GRADED races.
    Because candidate was built on a strict subset, results are NOT model validation.
    """
    by=defaultdict(list)
    for r in runner_rows:by[key(r)].append(r)
    graded={key(r):r for r in grades if r.get('status')=='GRADED'}
    outputs=[]; cases=[]
    for race,rows in sorted(by.items()):
        if len(rows)<2:continue
        valid=[]
        for r in rows:
            base=num(r.get('base_challenger_pct')); delta=num(r.get('opposition_delta'))
            rank=integer(r.get('challenger_rank'))
            if None in (base,delta,rank):break
            valid.append((r,base,delta,rank))
        if len(valid)!=len(rows):continue
        base_top=min(valid,key=lambda a:a[3])[0]['horse']; g=graded.get(race)
        for factor in factors:
            ordered=sorted(valid,key=lambda a:(-(a[1]+a[2]*(factor/0.15)),str(a[0].get('horse_key',''))))
            top=ordered[0][0]; winner=g.get('winner') if g else ''
            record={'race_date':race[0],'track':rows[0].get('track'),
                 'race_number':race[2],'opposition_factor':factor,
                 'top1_horse':top.get('horse'),'baseline_challenger_top1':base_top,
                 'changes_top1':int(top.get('horse')!=base_top),
                 'field_size':len(rows),'official_grade_available':int(bool(g)),
                 'winner':winner,'top1_won_if_graded':int(str(top.get('horse')).casefold()==str(winner).casefold()) if g else '',
                 'top3_contains_winner_if_graded':int(any(str(x[0].get('horse')).casefold()==str(winner).casefold() for x in ordered[:3])) if g else '',
                 'unvalidated_counterfactual':True}
            outputs.append(record)
            if factor in (0.0,0.15,0.30):cases.append(record)
    return outputs,cases

def analyse(grades,coverage,runner_rows):
    buckets=classify_races(grades,coverage)
    sens,cases=sensitivity(runner_rows,grades)
    original=Counter(row['diagnostic_bucket'] for row in buckets)
    changes=defaultdict(list)
    for r in sens:changes[r['opposition_factor']].append(r)
    factor_summary=[]
    for factor,rows in sorted(changes.items()):
        validated=[r for r in rows if r['official_grade_available']]
        factor_summary.append({'opposition_factor':factor,'candidate_races':len(rows),
            'changed_top1_races':sum(r['changes_top1'] for r in rows),
            'graded_candidate_races':len(validated),
            'wins_on_grades':sum(r['top1_won_if_graded'] for r in validated),
            'winner_in_top3_on_grades':sum(r['top3_contains_winner_if_graded'] for r in validated),
            'interpretation':'IN_SAMPLE_DIAGNOSTIC_ONLY_NOT_PROMOTION_EVIDENCE'})
    deltas=[abs(num(x.get('opposition_delta'))) for x in runner_rows if num(x.get('opposition_delta')) is not None]
    conf=[num(x.get('opposition_evidence_confidence')) for x in runner_rows if num(x.get('opposition_evidence_confidence')) is not None]
    issues=[{'priority':'HIGH','issue':'PRE_LOCK_SCRATCH_STATE_VS_FINAL','count':original.get('POST_LOCK_SCRATCH_MISMATCH',0),'action':'Classify outcomes without re-ranking; preserve original lock; assess scratch-aware policy prospectively.'},
    {'priority':'HIGH','issue':'INCOMPLETE_CHALLENGER_FIELD','count':original.get('SOURCE_SCORE_MISSING_OR_INCOMPLETE',0),'action':'Investigate missing/zero-start form, incomplete stats and scoring. No fabricated points; run frozen cohort vs coverage-aware candidate separately.'},
    {'priority':'HIGH','issue':'NONCAUSAL_IN_SAMPLE_WEIGHT_SWEEP','count':len(sens),'action':'Use sensitivity for diagnosis only. Do not select factor by winner hit on this sample; reserve future chronological holdout.'},
    {'priority':'MEDIUM','issue':'HISTORICAL_DATA_WARMUP','count':len(runner_rows),'action':'Verify dated source vintage and identity; extend history before promoting opposition adjustment.'}]
    audit={'version':VERSION,'read_only':True,'database_writes':0,'production_modified':False,
      'source_races':len(grades),'race_buckets':dict(original),'candidate_runner_rows':len(runner_rows),
      'candidate_fields':len({key(r) for r in runner_rows}),
      'median_abs_opposition_delta':median(deltas) if deltas else None,
      'median_evidence_confidence':median(conf) if conf else None,
      'candidate_sensitivity_factors':[v['opposition_factor'] for v in factor_summary],
      'disclaimer':'Weights in sensitivity report are not trained, calibrated or evidence of out-of-sample gains; excluded races remain excluded.',
      'promotion_approved':False}
    return {'audit':audit,'race_diagnostics':buckets,'factor_summary':factor_summary,
            'sensitivity_by_race':sens,'issues':issues}

def run(input_dir,out_dir):
    inp=Path(input_dir);out=Path(out_dir)
    required={'race_grades.csv':'grades','race_coverage.csv':'coverage','challenger_v2_rankings.csv':'runners'}
    data={}
    for filename,role in required.items():
        p=inp/filename
        if not p.exists():raise FileNotFoundError(f'Missing {p}; run Stage P2.6 first, or copy its CSV reports to --input.')
        data[role]=read_csv(p)
    result=analyse(data['grades'],data['coverage'],data['runners'])
    out.mkdir(parents=True,exist_ok=True)
    for k,v in result.items():
        if k=='audit':(out/'audit.json').write_text(json.dumps(v,indent=2)+'\n',encoding='utf-8')
        else:save_csv(out/(k+'.csv'),v)
    return result
