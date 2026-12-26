"""Pure, auditable race/runner historical linkage.

P2.1 is NOT an opposition-strength model. Historical result imported_at cannot certify
what the horse-form supplier knew at a historical prediction lock. Never infer
future performance as a historical feature. Keep that distinction in outputs.
"""
import re
from collections import defaultdict, Counter
from datetime import datetime, date, timezone


def horse_key(s):
    return re.sub(r'[^a-z0-9]', '', str(s or '').casefold())


def venue_key(s):
    return horse_key(s)


def as_utc(s):
    if s is None or not str(s).strip():
        return None
    if isinstance(s, datetime):
        dt = s
    else:
        try:
            dt = datetime.fromisoformat(str(s).replace('Z','+00:00'))
        except (ValueError, TypeError):
            return None
    return dt.astimezone(timezone.utc) if dt.tzinfo else None


def clean_date(s):
    try:
        return date.fromisoformat(str(s)[:10])
    except (ValueError, TypeError):
        return None


def race_id(r):
    try:
        return (str(r.get('race_date') or '')[:10], venue_key(r.get('track')), int(r.get('race_number')))
    except (TypeError, ValueError):
        return None


def unique_records(rows):
    """Deduplicate equal runner rows, quarantine conflicts; never select a winner by fiat."""
    records, conflicts = {}, set()
    for r in rows:
        rid, hk = race_id(r), horse_key(r.get('horse_key') or r.get('horse'))
        if rid is None or not hk:
            continue
        key = (*rid, hk)
        if key in records:
            if (records[key].get('finishing_position'),records[key].get('scratched')) != (r.get('finishing_position'),r.get('scratched')):
                conflicts.add(key)
        else:
            records[key] = r
    return [v for k,v in records.items() if k not in conflicts], conflicts


def audit(targets, historical):
    """targets: race-level locked snapshot dicts; historical: runner_results dicts.

    Uses strict prior date (< target date), never a same-day completed race.
    An import timestamp <= lock supports *database presence*, not independent
    verification of form-provider feature availability at lock.
    """
    historical, conflicts = unique_records(historical)
    by_horse, by_race = defaultdict(list), defaultdict(list)
    for r in historical:
        hk=horse_key(r.get('horse_key') or r.get('horse'))
        by_horse[hk].append(r)
        by_race[race_id(r)].append(r)
    runner_out, prior_out, race_out, issues = [], [], [], []
    for snap in targets:
        rid = race_id(snap)
        if not rid:
            issues.append({'reason':'INVALID_TARGET_RACE','target':str(snap.get('batch_id'))});continue
        lock=as_utc(snap.get('created_at'))
        if lock is None:
            issues.append({'reason':'MISSING_LOCK_TIME','track':rid[1],'race':rid[2]});continue
        payload=snap.get('payload') or {}
        ranks=payload.get('rankings') or []
        if not isinstance(ranks,list) or not ranks:
            issues.append({'reason':'NO_LOCKED_RANKINGS','track':rid[1],'race':rid[2]});continue
        field=[]
        seen=set()
        for row in ranks:
            hk=horse_key(row.get('horse'))
            if not hk or hk in seen:
                issues.append({'reason':'DUPLICATE_OR_BLANK_RUNNER','track':rid[1],'race':rid[2]});continue
            seen.add(hk)
            candidates=[]
            for prev in by_horse.get(hk,[]):
                when=clean_date(prev.get('race_date'))
                if when is None or when>=clean_date(snap.get('race_date')):
                    continue
                if prev.get('scratched') is True or prev.get('finishing_position') is None:
                    continue
                # A horse cannot provide an independent form signal from its present race.
                if race_id(prev)==rid:
                    continue
                imported=as_utc(prev.get('imported_at'))
                updated=as_utc(prev.get('result_updated_at'))
                present = imported is not None and imported<=lock
                # Conservatively tag edits after lock as provenance caveat.
                stable = present and updated is not None and updated<=lock
                field_rows=by_race[race_id(prev)]
                rivals=[x for x in field_rows if x.get('scratched') is False and x.get('finishing_position') is not None]
                result={'target_date':rid[0],'target_track':snap.get('track'),'target_race':rid[2],
                        'horse':row.get('horse'),'horse_key':hk,
                        'prior_date':str(prev.get('race_date'))[:10],'prior_track':prev.get('track'),
                        'prior_race':prev.get('race_number'),'prior_position':prev.get('finishing_position'),
                        'prior_field_size':len(rivals),'named_opponents':max(len(rivals)-1,0),
                        'prior_margin_lengths':prev.get('margin_lengths'),
                        'imported_at':prev.get('imported_at'),'result_updated_at':prev.get('result_updated_at'),
                        'db_present_before_lock':present,'result_not_updated_after_lock':stable,
                        'class_known':False,'source_vintage_certified':False,
                        'opponent_strength_certified':False}
                candidates.append(result)
            field.append({'horse':row.get('horse'),'horse_key':hk,'prior_races':len(candidates),
                          'db_prelock_prior_races':sum(z['db_present_before_lock'] for z in candidates),
                          'stable_db_prelock_prior_races':sum(z['result_not_updated_after_lock'] for z in candidates),
                          'linked_prior_opponent_rows':sum(z['named_opponents'] for z in candidates),
                          'ranking':row.get('rank'), 'historical_class_verified':False})
            prior_out.extend(candidates)
        runner_out.extend([{'target_date':rid[0],'target_track':snap.get('track'),'target_race':rid[2],**r} for r in field])
        race_out.append({'target_date':rid[0],'target_track':snap.get('track'),'target_race':rid[2],
                         'target_horses':len(field),'horses_with_prior_result':sum(x['prior_races']>0 for x in field),
                         'horses_with_db_prelock_result':sum(x['db_prelock_prior_races']>0 for x in field),
                         'horses_with_stable_prelock_result':sum(x['stable_db_prelock_prior_races']>0 for x in field),
                         'prior_result_rows':sum(x['prior_races'] for x in field),
                         'lock_utc':lock.isoformat()})
    totals = {'version':'stage2.9.5-P2.1','audit_only':True,'production_modified':False,
              'historic_rows_after_quarantine':len(historical),'duplicate_conflicts_quarantined':len(conflicts),
              'target_races':len(race_out),'target_runners':len(runner_out),
              'target_runners_with_prior_results':sum(x['prior_races']>0 for x in runner_out),
              'target_runners_with_db_prelock_results':sum(x['db_prelock_prior_races']>0 for x in runner_out),
              'target_runners_with_stable_db_prelock_results':sum(x['stable_db_prelock_prior_races']>0 for x in runner_out),
              'linked_prior_runner_results':len(prior_out),
              'prior_rows_present_in_db_before_lock':sum(x['db_present_before_lock'] for x in prior_out),
              'prior_rows_stable_in_db_before_lock':sum(x['result_not_updated_after_lock'] for x in prior_out),
              'historical_class_strength_calibrated':False,'independently_certified_source_vintage':False,
              'ability_ratings_trained':False,'promotion_approved':False,
              'critical_caveat':'Prior results and known opponents linked by normalized horse name and racing date; database presence is not proof FormFav had that information at lock. Cross-country homonyms and identity changes require verification. Historical class not calibrated.'}
    for c in sorted(conflicts):
        issues.append({'reason':'CONFLICTING_DUPLICATE_HORSE_RACE','race_key':str(c)})
    return totals,race_out,runner_out,prior_out,issues
