"""Stage 2.7.3 prospective evidence shadow for an EXISTING v061 lock archive.

No network calls, model score changes or database migrations. Attached within the
same archive BEFORE its immutable payload checksum is calculated.
"""
from __future__ import annotations
import argparse
import csv
from datetime import datetime, timezone
from hashlib import sha256
import json
import re
from pathlib import Path

VERSION = 'Stage-2.7.3'


def canonical(value):
    return re.sub(r'[^a-z0-9]', '', str(value or '').casefold())


def sha(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str, separators=(',', ':')).encode()).hexdigest()


def timestamp(v):
    if not isinstance(v, str) or not v.strip(): return None
    try:
        t = datetime.fromisoformat(v.strip().replace('Z', '+00:00'))
        return t.astimezone(timezone.utc) if t.tzinfo else None
    except ValueError:
        return None


def safe_text(obj, keys):
    return [str(obj[k]).strip() for k in keys if k in obj and isinstance(obj[k], str) and obj[k].strip()]


def race_type(race):
    """Only explicitly named race-condition evidence; ambiguous is UNKNOWN."""
    if not isinstance(race, dict): return 'UNKNOWN', 'NO_RACE_METADATA'
    values = safe_text(race, ('raceName', 'name', 'raceClass', 'class', 'conditions', 'raceType', 'type'))
    vals = ' '.join(values).casefold()
    if not vals: return 'UNKNOWN', 'NO_EXPLICIT_CLASS_LABEL'
    if re.search(r'\bmaiden\b', vals): return 'MAIDEN', 'EXPLICIT_MAIDEN_LABEL'
    if re.search(r'\bbenchmark\b|\bbm\s*\d{2,3}\b|\bclass\s*[1-6]\b|\bopen\s+handicap\b', vals):
        return 'NON_MAIDEN', 'EXPLICIT_NON_MAIDEN_LABEL'
    return 'UNKNOWN', 'UNRECOGNISED_CLASS_LABEL'


def get_runners(form):
    if not isinstance(form, dict): return []
    data = form.get('data')
    for node in (form, data):
        if isinstance(node, dict) and isinstance(node.get('runners'), list): return node['runners']
    return []


def debutant(runner):
    for key in ('isFirstStarter','firstStarter','isDebutant','debutant'):
        if key in runner and type(runner[key]) is bool:
            return ('FIRST_STARTER' if runner[key] else 'PREVIOUS_STARTER'), key
    return 'UNKNOWN', 'NO_EXPLICIT_FIRST_STARTER_INDICATOR'


def career_hint(runner):
    stats=runner.get('stats')
    overall=stats.get('overall') if isinstance(stats,dict) else None
    values=[runner.get('careerStarts'),runner.get('starts')]
    if isinstance(overall,dict): values.append(overall.get('starts'))
    for x in values:
        try:
            if x is not None and not isinstance(x,bool):
                if float(x) == 0: return 'ZERO_RECORDED_STARTS_UNVERIFIED'
                if float(x) > 0: return 'POSITIVE_RECORDED_STARTS_UNVERIFIED'
        except (ValueError,TypeError,OverflowError): pass
    return 'STARTS_UNAVAILABLE'


def trials(runner, cutoff):
    out=[]
    for key in ('trials','trialResults','officialTrials'):
        values=runner.get(key)
        if not isinstance(values,list): continue
        for trial in values:
            if not isinstance(trial,dict): continue
            event=timestamp(trial.get('trial_start_utc') or trial.get('trialStartUtc') or trial.get('startTime'))
            published=timestamp(trial.get('published_at_utc') or trial.get('publishedAt') or trial.get('resultAvailableAt'))
            explicit_trial=(str(trial.get('eventType') or trial.get('type') or '').casefold() in ('trial','jumpout','jump-out'))
            verdict='VERIFIED_AT_SNAPSHOT' if explicit_trial and event and published and event <= published <= cutoff else 'UNVERIFIED'
            out.append({'source_field':key,'event_utc':event.isoformat() if event else None,
                        'published_utc':published.isoformat() if published else None,
                        'status':verdict,'record_sha256':sha(trial)})
    return out


def attach_stage273(payload):
    """Attach evidence to existing lock payload, fail closed on history/timestamps.

    Only explicitly observed data is captured. Capture evidence is prospective to
    the SCHEDULED start, not independently certified actual-off or provider vintage.
    """
    if not isinstance(payload,dict): raise ValueError('payload must be dict')
    if payload.get('stage273'):
        return payload  # do not alter an existing immutable capture
    result=dict(payload)
    when=result.get('source_times') or {}
    scheduled=timestamp(result.get('scheduled_start_utc'))
    received=timestamp(when.get('form_response_received_utc'))
    generated=timestamp(when.get('ranking_generated_utc'))
    if not all((scheduled, received, generated)) or not received <= generated < scheduled:
        raise ValueError('No valid point-in-time snapshot before scheduled start; stage273 attachment blocked')
    raw_race=result.get('scheduled_race_raw')
    raw_form=result.get('form_response_raw')
    if not isinstance(raw_race,dict) or not isinstance(raw_form,dict):
        raise ValueError('Original meeting race and form response required; stage273 attachment blocked')
    race_no=raw_race.get('raceNumber',raw_race.get('number'))
    if race_no is not None and str(race_no)!=str(result.get('race_number')):
        raise ValueError('Race number identity disagreement')
    if result.get('form_response_sha256') and result.get('form_response_sha256') != sha(raw_form):
        raise ValueError('Form response checksum mismatch')
    kind,kind_reason=race_type(raw_race)
    rows=[]; names=set()
    for runner in get_runners(raw_form):
        if not isinstance(runner,dict): raise ValueError('Invalid form runner')
        name=str(runner.get('name') or runner.get('runnerName') or runner.get('horseName') or '').strip()
        key=canonical(name)
        if not key or key in names: raise ValueError('Blank or duplicate runner identity')
        names.add(key)
        first,first_source=debutant(runner)
        tv=trials(runner,received)
        rows.append({'horse':name,'horse_key':key,'starter_status': 'SCRATCHED_AT_CAPTURE' if runner.get('scratched') is True else 'LISTED_AT_CAPTURE',
                     'first_starter':first,'first_starter_source_field':first_source,
                     'career_starts_hint':career_hint(runner),'trial_count':len(tv),
                     'prelock_trial_count':sum(t['status']=='VERIFIED_AT_SNAPSHOT' for t in tv),
                     'trial_evidence':tv,'runner_evidence_sha256':sha(runner)})
    if not rows: raise ValueError('No form runners')
    result['stage273']={
        'version':VERSION,'capture_mode':'SAME_IMMUTABLE_SNAPSHOT_PRE_ARCHIVE',
        'race_type':kind,'race_type_reason':kind_reason,
        'race_type_certification':'PRE_SCHEDULE_REPORTED_NOT_ACTUAL_OFF_CERTIFIED' if kind!='UNKNOWN' else 'UNKNOWN',
        'official_first_starter_certified':False,
        'provider_race_vintage_certified':False,'official_actual_off_certified':False,
        'form_received_utc':received.isoformat(),'ranking_generated_utc':generated.isoformat(),
        'scheduled_start_utc':scheduled.isoformat(),
        'meeting_race_sha256':sha(raw_race),'form_response_sha256':sha(raw_form),
        'runner_count':len(rows),'runners':rows,
        'notes':'Explicit first-starter flags are at-lock provider claims, not independent official career certification. Trial timestamps are provider claims; no separate audit.',
    }
    return result


def parse_archives(path):
    p=Path(path)
    if p.suffix=='.jsonl':
        for line in p.read_text(encoding='utf8').splitlines():
            if line.strip(): yield json.loads(line)
    else:
        value=json.loads(p.read_text(encoding='utf8'))
        if isinstance(value,list): yield from value
        else: yield value


def inspect(path,output):
    out=Path(output);out.mkdir(parents=True,exist_ok=True)
    rows=[]; runner_rows=[]; issues=[]
    for record in parse_archives(path):
        p=record.get('payload',record)
        batch=record.get('batch_id') or p.get('original_prediction_batch_id')
        s=p.get('stage273')
        if not s:
            try: s=attach_stage273(p)['stage273']
            except (ValueError,TypeError,KeyError) as e:
                issues.append({'batch_id':batch,'issue':str(e)});continue
        rows.append({'batch_id':batch,'race_date':p.get('race_date'),'track':p.get('track'),
                     'race_number':p.get('race_number'),'race_type':s['race_type'],
                     'race_type_certification':s['race_type_certification'],
                     'form_received_utc':s['form_received_utc'],'runner_count':len(s['runners'])})
        for rr in s['runners']:
            runner_rows.append({'batch_id':batch,'horse':rr['horse'],'first_starter':rr['first_starter'],
                                'career_starts_hint':rr['career_starts_hint'],'trial_count':rr['trial_count'],
                                'prelock_trial_count':rr['prelock_trial_count']})
    def write_csv(name, data, header):
        with (out/name).open('w',newline='',encoding='utf-8') as f:
            w=csv.DictWriter(f,fieldnames=header);w.writeheader();w.writerows(data)
    write_csv('race_evidence.csv',rows,['batch_id','race_date','track','race_number','race_type','race_type_certification','form_received_utc','runner_count'])
    write_csv('runner_evidence.csv',runner_rows,['batch_id','horse','first_starter','career_starts_hint','trial_count','prelock_trial_count'])
    write_csv('issues.csv',issues,['batch_id','issue'])
    report={'version':VERSION,'mode':'READ_ONLY','races':len(rows),'maiden_reported_at_capture':sum(x['race_type']=='MAIDEN' for x in rows),
            'non_maiden_reported_at_capture':sum(x['race_type']=='NON_MAIDEN' for x in rows),
            'unknown_race_type':sum(x['race_type']=='UNKNOWN' for x in rows),
            'explicit_first_starter_flags':sum(x['first_starter']=='FIRST_STARTER' for x in runner_rows),
            'unverified_first_starter_flags':sum(x['first_starter']=='UNKNOWN' for x in runner_rows),
            'provider_timestamped_trials':sum(x['prelock_trial_count'] for x in runner_rows),
            'issues':len(issues),'promote_model':False,'production_changed':False,
            'caveat':'No independent actual-off, official debutant, or source vintage certification; no candidate model compared.'}
    (out/'stage273_decision.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    return report


def main():
    ap=argparse.ArgumentParser();ap.add_argument('command',choices=['inspect']);ap.add_argument('--archive',required=True)
    ap.add_argument('--output',default='stage273_outputs');args=ap.parse_args()
    print(json.dumps(inspect(args.archive,args.output),indent=2))
if __name__=='__main__': main()
