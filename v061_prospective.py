"""v0.6.1 — prospective race evidence capture and read-only validation.

No changes to production v0.2 ranking algorithm.  New archives are append-only,
using server-side creation time and the complete provider response supplied at
lock.  Schedule times are NOT actual race-off times; rankings remain provisional
until a separately verifiable actual-off and input-as-of audit is available.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timezone, timedelta
from hashlib import sha256
import inspect
import json
import math
import re
import uuid

import pandas as pd
import requests
import streamlit as st

from v042_results import canonical, normalize_track
from v046_venue_odds import capture_prelock_odds, odds_capture_inventory
from v057f_odds_integrity import bookmaker_id, iso_timestamp, valid_price

VERSION = 'v0.6.1-prospective-evidence'
TABLE = 'v061_prospective_snapshots'
FROZEN_MODEL = 'v0.2'
BOOK_PREFERENCE = ('sportsbet', 'ladbrokes_au', 'tabtouch', 'tab', 'bet365', 'unibet', 'neds')
DATE_ZONE = 'Australia/Melbourne'


def utc_now():
    return datetime.now(timezone.utc)


def utc_string(value):
    return value.astimezone(timezone.utc).isoformat() if isinstance(value, datetime) else None


def js(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def digest(value):
    return sha256(js(value).encode('utf-8')).hexdigest()


def started_before_schedule(source_time, scheduled):
    t = iso_timestamp(source_time)
    s = iso_timestamp(scheduled)
    return t is not None and s is not None and t < s


def safe_race_number(value):
    try:
        n = int(value)
        return n if 1 <= n <= 30 and float(value) == n else None
    except (ValueError, TypeError, OverflowError):
        return None


def _request_json(url, api_key, params):
    result = requests.get(url, headers={'X-API-Key': api_key}, params=params, timeout=30)
    result.raise_for_status()
    response = result.json()
    if not isinstance(response, (dict, list)):
        raise ValueError('FormFav returned an unsupported payload')
    return response


def _race_schedule(meetings_payload, track, number, *, get_items, get_value, meeting_name):
    """Match one AU race only; reject same-name unknown-country candidates.

    Provider may return overseas meetings despite country=au request.
    Never turn a missing country into a presumed Australian identity.
    """
    normalized_track = normalize_track(str(track).replace('-', ' ').replace('_', ' '))
    matches = []
    unknown_country = 0
    for meeting in get_items(meetings_payload, 'meetings'):
        if not isinstance(meeting, dict):
            continue
        venue = normalize_track(str(meeting_name(meeting)).replace('-', ' ').replace('_', ' '))
        if venue != normalized_track:
            continue
        same_number = [
            race for race in get_items(meeting, 'races')
            if isinstance(race, dict)
            and safe_race_number(get_value(race, 'raceNumber', 'number')) == number
        ]
        if not same_number:
            continue
        country = str(get_value(meeting, 'country', 'countryCode', default='') or '').strip().casefold()
        if country in ('au', 'aus', 'australia'):
            matches.extend(same_number)
        elif not country:
            unknown_country += len(same_number)
        # Explicit non-AU countries, including GB, are never candidates.
    if unknown_country:
        raise ValueError(
            f'Country missing for {unknown_country} same-named scheduled race(s); '
            'cannot certify Australian race identity; saving blocked')
    if len(matches) != 1:
        raise ValueError(
            f'Expected one matching AU live scheduled race, found {len(matches)}; saving blocked')
    schedule_raw = matches[0].get('startTime')
    schedule = iso_timestamp(schedule_raw)
    if schedule is None:
        raise ValueError('Live meeting did not provide a timezone-aware scheduled start; saving blocked')
    return matches[0], schedule


def _scorer_hash(*functions):
    code = []
    for fn in functions:
        code.append(inspect.getsource(fn))
    return sha256('\n'.join(code).encode('utf-8')).hexdigest()


def _locked_runner_metadata(form_response):
    """Read metadata only from the archived at-lock FormFav payload, never today's form."""
    candidates = []
    def visit(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if key == 'runners' and isinstance(value, list):
                    candidates.extend(x for x in value if isinstance(x, dict))
                elif isinstance(value, (dict, list)):
                    visit(value)
        elif isinstance(node, list):
            for value in node:
                visit(value)
    visit(form_response)
    indexed, duplicates = {}, set()
    for runner in candidates:
        name = runner.get('name') or runner.get('runnerName') or runner.get('horseName')
        key = canonical(name)
        if not key:
            continue
        if key in indexed:
            duplicates.add(key)
        else:
            indexed[key] = runner
    return indexed, duplicates


def _runner_scoring_status(score, runner):
    """NULL score is never silently equated to a confirmed debutant."""
    if score is not None:
        return 'SCORED'
    if not runner:
        return 'NULL_SCORE_FORM_RUNNER_NOT_FOUND'
    starts = runner.get('careerStarts')
    if starts is None:
        starts = runner.get('starts')
    if starts is not None:
        try:
            if float(starts) == 0:
                return 'NULL_SCORE_ZERO_CAREER_STARTS'
        except (TypeError, ValueError):
            pass
    # An explicitly empty provider form history explains the absence of recent-form
    # evidence, but does NOT establish that the horse has never raced.
    # Only use recognised, non-null form fields; do not infer from missing keys.
    for field in ('form', 'recentForm', 'recent_form'):
        if field not in runner:
            continue
        history = runner[field]
        if isinstance(history, (list, dict, str)) and not history:
            return 'NULL_SCORE_NO_RECORDED_RECENT_FORM'
    return 'NULL_SCORE_REASON_UNVERIFIED'


def prepare_live_snapshot(*, race_date, track, track_slug, race_number, formfav_key, puntersedge_key,
                          get_items, get_value, meeting_name, score_runner, recent_form_score,
                          win_rate, as_number, odds_find_race, odds_runner_quotes,
                          puntersedge_request):
    """Fresh uncached FormFav and PuntersEdge reads, recomputing unmodified v0.2 ranks.

    All data gathered at lock time, not cached analysis-time data.  If the form
    or schedule cannot be refreshed, the original save is BLOCKED (fail closed).
    Odds are optional but missing/uncertain price evidence remains explicitly flagged.
    """
    number = safe_race_number(race_number)
    if number is None:
        raise ValueError('Invalid race number')
    # Do not allow historical snapshots to be dressed up as prospective.
    from zoneinfo import ZoneInfo
    if date.fromisoformat(str(race_date)[:10]) < utc_now().astimezone(ZoneInfo(DATE_ZONE)).date():
        raise ValueError('Historical date: prospective capture is blocked')

    meeting_started = utc_now()
    meeting_payload = _request_json('https://api.formfav.com/v1/form/meetings', formfav_key,
                                    {'date': str(race_date)[:10], 'race_code': 'gallops', 'country': 'au'})
    meeting_completed = utc_now()
    live_race, scheduled = _race_schedule(meeting_payload, track, number, get_items=get_items,
                                         get_value=get_value, meeting_name=meeting_name)
    if meeting_completed >= scheduled:
        raise ValueError('Scheduled start time has passed. Prospective locking blocked.')

    form_started = utc_now()
    form_response = _request_json('https://api.formfav.com/v1/form', formfav_key,
                                  {'date': str(race_date)[:10], 'track': track_slug,
                                   'race': number, 'race_code': 'gallops', 'country': 'au'})
    form_completed = utc_now()
    if form_completed >= scheduled:
        raise ValueError('Form retrieval finished at/after scheduled start. Prospective locking blocked.')
    runners = get_items(form_response, 'runners')
    if not runners:
        raise ValueError('No runners returned by fresh FormFav response')
    rows = []
    for runner in runners:
        if not isinstance(runner, dict) or runner.get('scratched') is True:
            continue
        try:
            score = score_runner(runner)
        except (TypeError, ValueError, AttributeError):
            score = None
        rows.append({'Horse': get_value(runner, 'name', 'runnerName', 'horseName', default='Unknown'),
                     'Form Score': score, 'Recent Form': runner.get('form', ''),
                     'Barrier': runner.get('barrier'), 'Weight': runner.get('weight'),
                     'Jockey': runner.get('jockey'), 'Trainer': runner.get('trainer')})
    if not rows:
        raise ValueError('No active runners to rank')
    df = pd.DataFrame(rows).sort_values('Form Score', ascending=False, na_position='last').reset_index(drop=True)
    names = [canonical(x) for x in df['Horse']]
    if not all(names) or len(names) != len(set(names)):
        raise ValueError('Blank or duplicate runner names; prospective save blocked')
    df.insert(0, 'Rank', range(1, len(df) + 1))
    generated_at = utc_now()
    if generated_at >= scheduled:
        raise ValueError('Ranking generated at/after scheduled start. Prospective save blocked.')

    quotes, odds_completed, odds_status, odds_capture_diagnostic = capture_prelock_odds(
        race_date=str(race_date)[:10], track=track, race_number=number,
        scheduled=scheduled, runner_names=df['Horse'].tolist(),
        api_key=puntersedge_key, puntersedge_request=puntersedge_request,
        odds_runner_quotes=odds_runner_quotes, odds_find_race=odds_find_race,
        utc_now=utc_now)
    if utc_now() >= scheduled:
        raise ValueError('Scheduled start elapsed before snapshot could be saved; no lock permitted.')
    engine_hash = _scorer_hash(score_runner, recent_form_score, win_rate, as_number)
    rankings = [{'horse': str(r['Horse']), 'rank': int(r['Rank']),
                 'score': None if pd.isna(r['Form Score']) else float(r['Form Score']),
                 'jockey': r.get('Jockey'), 'trainer': r.get('Trainer'),
                 'barrier': r.get('Barrier'), 'weight': r.get('Weight'),
                 'scoring_status': _runner_scoring_status(
                     None if pd.isna(r['Form Score']) else float(r['Form Score']),
                     next((x for x in runners if isinstance(x, dict) and
                           canonical(x.get('name') or x.get('runnerName') or x.get('horseName'))
                           == canonical(r['Horse'])), None))}
                for r in df.to_dict('records')]
    # Provider data, not credentials, is archived to allow future replay checks.
    payload = {
        'version': VERSION, 'model_version': FROZEN_MODEL,
        'race_date': str(race_date)[:10], 'track': str(track), 'race_number': number,
        'scheduled_start_utc': utc_string(scheduled),
        'scheduled_start_source': 'FormFav /v1/form/meetings startTime (SCHEDULED ONLY)',
        'scheduled_race_raw': live_race,
        'form_request': {'source': 'FormFav', 'endpoint': '/v1/form',
                         'params': {'date': str(race_date)[:10], 'track': str(track_slug),
                                    'race': number, 'race_code': 'gallops', 'country': 'au'}},
        'meeting_request': {'source': 'FormFav', 'endpoint': '/v1/form/meetings',
                            'params': {'date': str(race_date)[:10], 'race_code': 'gallops',
                                       'country': 'au'}},
        'odds_request': {'source': 'PuntersEdge', 'endpoint': '/racing/next-to-go',
                         'params': {'country': 'AU', 'categories': 'horse', 'venue': str(track),
                                    'num_races': 20}},
        'form_response_raw': form_response,
        'form_response_sha256': digest(form_response), 'rankings': rankings,
        'odds_quotes': quotes,
        'odds_capture_diagnostic': odds_capture_diagnostic,
        'source_times': {'meeting_request_started_utc': utc_string(meeting_started),
                         'meeting_response_received_utc': utc_string(meeting_completed),
                         'form_request_started_utc': utc_string(form_started),
                         'form_response_received_utc': utc_string(form_completed),
                         'ranking_generated_utc': utc_string(generated_at),
                         'odds_response_received_utc': utc_string(odds_completed)},
        'bookmaker_capture_status': odds_status,
        'model_engine_source_sha256': engine_hash,
        'input_asof_provenance_verified': False,
        'official_actual_off_verified': False,
        'capture_class': 'PROSPECTIVE_SCHEDULE_ONLY_NOT_CERTIFIED',
    }
    js(payload)  # Validate JSON before ANY prediction snapshot writes.
    return {'rankings_df': df, 'bookmaker_quotes': quotes,
            'odds_snapshot_at': utc_string(odds_completed),
            'scheduled_start_utc': utc_string(scheduled), 'payload': payload}


def validate_saved_batch(saved, rankings):
    if len(saved) != len(rankings):
        raise ValueError('Legacy snapshot count does not match fresh locked rankings')
    left = {}
    for row in saved:
        key = canonical(row.get('horse'))
        if not key or key in left:
            raise ValueError('Duplicate/empty legacy saved horse key')
        left[key] = row
    for row in rankings:
        key = canonical(row['horse'])
        if key not in left or int(left[key]['model_rank']) != int(row['rank']):
            raise ValueError('Legacy snapshot rankings do not match archive')
        a, b = left[key].get('form_score'), row.get('score')
        if (a is None) != (b is None):
            raise ValueError('Legacy snapshot score missing')
        if a is not None and abs(float(a) - float(b)) > 1e-6:
            raise ValueError('Legacy snapshot score mismatch')
    return True


def ensure_new_race(db_client, race_date, track, race_number):
    """Fail BEFORE saving the legacy batch if schema is missing or race archived."""
    old = (db_client.table(TABLE).select('batch_id')
           .eq('race_date', str(race_date)[:10])
           .eq('track', str(track))
           .eq('race_number', safe_race_number(race_number))
           .limit(1).execute().data or [])
    if old:
        raise ValueError('This race already has an immutable prospective archive; no second lock allowed')
    return True


def _p5_b3_semantically_identical(a, b):
    # Compare typed JSON; equal numeric representations are allowed.
    from decimal import Decimal, InvalidOperation
    if a is None or b is None:
        return a is None and b is None
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is bool and type(b) is bool and a == b
    if type(a) in (int, float) and type(b) in (int, float):
        try:
            x, y = Decimal(str(a)), Decimal(str(b))
            return x.is_finite() and y.is_finite() and x == y
        except (InvalidOperation, ValueError):
            return False
    if isinstance(a, str) or isinstance(b, str):
        return type(a) is str and type(b) is str and a == b
    if isinstance(a, list) or isinstance(b, list):
        return (type(a) is list and type(b) is list and len(a) == len(b)
                and all(_p5_b3_semantically_identical(x, y) for x, y in zip(a, b)))
    if isinstance(a, dict) or isinstance(b, dict):
        return (type(a) is dict and type(b) is dict and a.keys() == b.keys()
                and all(_p5_b3_semantically_identical(a[k], b[k]) for k in a))
    return False


def _p5_b3_verified_insert_receipt(saved, record, original_payload):
    # Original digest must match pre-transport payload; DB values must agree.
    if not isinstance(saved, dict) or not isinstance(saved.get('payload'), dict):
        raise RuntimeError('Prospective INSERT did not return persisted payload')
    for field in ('batch_id', 'payload_sha256', 'model_version'):
        if str(saved.get(field)) != str(record[field]):
            raise RuntimeError('Prospective INSERT returned mismatched ' + field)
    if digest(original_payload) != record['payload_sha256']:
        raise RuntimeError('Original pre-transport archive SHA mismatch')
    if not _p5_b3_semantically_identical(saved['payload'], original_payload):
        raise RuntimeError('Prospective database payload differs from source values')
    # Only the in-process caller gets the original object. No database rewrite.
    return {**saved, 'payload': original_payload}


def archive_locked_batch(db_client, batch_id, prepared):
    """Single immutable Postgres INSERT for evidence; checks existing saved batch."""
    uuid.UUID(str(batch_id))
    payload = dict(prepared['payload'])
    from v061m_capture import attach_shadow
    payload = attach_shadow(payload)  # SAME immutable archive row/hash as v0.2 rankings
    from v061r_class_validation import attach_class_shadow
    payload = attach_class_shadow(payload)
    from stage2_7_3_prospective.stage273 import attach_stage273
    payload = attach_stage273(payload)  # Frozen at-lock class hypotheses, no score edits
    from stage2_9_1_challenger_shadow.shadow import build_shadow_nonblocking
    payload = build_shadow_nonblocking(payload)  # Independent research-only challenger; v0.2 unchanged
    from stage2_9_3_hybrid.shadow import attach_hybrid_nonblocking
    payload = attach_hybrid_nonblocking(payload)
    # P2.7: additive nonblocking pre-race opposition research receipt.
    from stage295_p27.shadow import attach_challenger_v2_nonblocking
    payload = attach_challenger_v2_nonblocking(payload, db_client)
    # If expensive research completed after the scheduled start, never archive it as pre-race.
    from stage295_p224.engine import iso as p27_iso
    from datetime import datetime as p27_datetime, timezone as p27_timezone
    if p27_datetime.now(p27_timezone.utc) >= p27_iso(payload["scheduled_start_utc"]):
        raise ValueError("Prospective archive cut off: scheduled start elapsed during shadow calculation")
    # P3.7: no additional provider/DB calls, odds-free suitability research.
    from stage295_p37.shadow import attach_suitability_nonblocking
    payload = attach_suitability_nonblocking(payload)
    # P6.11: same-INSERT, pre-schedule, non-promoted consolidated shadow.
    from stage295_p611.shadow import attach_nonblocking as attach_p611_shadow
    payload = attach_p611_shadow(payload)
    # Preserve scheduled-start guard after P3 as well as after P2.7.
    if p27_datetime.now(p27_timezone.utc) >= p27_iso(payload["scheduled_start_utc"]):
        raise ValueError("Prospective archive cut off: scheduled start elapsed during suitability research")
    # P4.10 trainer/jockey: read-only, nonblocking, research-only evidence receipt.
    from stage295_p410.shadow import attach_trainer_jockey_nonblocking
    payload = attach_trainer_jockey_nonblocking(payload, db_client)
    # Archive only genuinely pre-scheduled-start evidence.
    if p27_datetime.now(p27_timezone.utc) >= p27_iso(payload["scheduled_start_utc"]):
        raise ValueError("Prospective archive cut off: scheduled start elapsed during P4.10 research")
    if payload.get('model_version') != FROZEN_MODEL:
        raise ValueError('Incorrect model version')
    saved = db_client.table('race_predictions').select('horse,model_rank,form_score').eq(
        'prediction_batch_id', str(batch_id)).execute().data or []
    validate_saved_batch(saved, payload['rankings'])
    payload['original_prediction_batch_id'] = str(batch_id)
    payload['original_prediction_count_verified'] = len(saved)
    if not started_before_schedule(payload['source_times']['ranking_generated_utc'],
                                   payload['scheduled_start_utc']):
        raise ValueError('Rank generation is not before scheduled start')
    record = {
        'batch_id': str(batch_id), 'race_date': payload['race_date'],
        'track': payload['track'], 'race_number': payload['race_number'],
        'model_version': FROZEN_MODEL,
        'scheduled_start_utc': payload['scheduled_start_utc'],
        'form_response_received_utc': payload['source_times']['form_response_received_utc'],
        'ranking_generated_utc': payload['source_times']['ranking_generated_utc'],
        'payload_sha256': digest(payload), 'payload': payload,
    }
    response = db_client.table(TABLE).insert(record).execute()
    if not response.data or str(response.data[0].get('batch_id')) != str(batch_id):
        raise RuntimeError('Prospective evidence archive INSERT not confirmed')
    # Preserve the EXACT original Python JSON representation for the immediate
    # at-lock B3 hook. PostgreSQL JSONB may normalise numeric lexical forms on
    # INSERT/RETURNING, which changes the Python canonical SHA without changing
    # underlying values. A durable archive row is NEVER changed or backfilled.
    # This handoff is restricted to the same synchronous successful insert.
    return _p5_b3_verified_insert_receipt(response.data[0], record, payload)


def _canonical_market_quotes(payload, starters, cutoff):
    """One consistent bookmaker with a valid pre-schedule quote for every starter."""
    candidate = defaultdict(dict)
    for horse, quotes in (payload.get('odds_quotes') or {}).items():
        hkey = canonical(horse)
        if hkey not in starters:
            continue
        for quote in (quotes or []):
            if not isinstance(quote, dict) or quote.get('stale') is not False:
                continue
            book, error = bookmaker_id(quote)
            price = valid_price(quote.get('win'))
            update = iso_timestamp(quote.get('last_update'))
            if error or price is None or update is None or not cutoff or update > cutoff:
                continue
            if book in candidate and hkey in candidate[book]:
                candidate[book][hkey] = None  # Ambiguous duplicate quote, reject this book.
            else:
                candidate[book][hkey] = price
    books = [b for b, m in candidate.items() if len(m) == len(starters) and all(p is not None for p in m.values())]
    books.sort(key=lambda b: (BOOK_PREFERENCE.index(b) if b in BOOK_PREFERENCE else 99, b))
    if not books:
        return None, {}, 'NO_COMPLETE_VERIFIABLY_TIMESTAMPED_BOOKMAKER_FIELD'
    book = books[0]
    market = candidate[book]
    min_price = min(market.values())
    favorites = [key for key, price in market.items() if price == min_price]
    if len(favorites) > 1:
        return book, market, 'TIED_PRE_RACE_MARKET_FAVOURITE'
    return book, market, None


def race_key(row):
    return (str(row.get('race_date'))[:10], normalize_track(row.get('track')), safe_race_number(row.get('race_number')))


def _result_index(rows):
    by_race = defaultdict(list)
    for row in rows:
        key = race_key(row)
        if key[-1] is not None:
            by_race[key].append(row)
    return by_race


def evaluate_one(archive, results):
    """Evaluate an immutable archive without changing predictions or results.

    Status is provisional even if recorded before the scheduled start.  Cannot
    certify an independently verified actual-off or pre-race source provenance.
    """
    p = archive.get('payload') or {}
    source_times = p.get('source_times') or {}
    output = {'batch_id': archive.get('batch_id'), 'race_date': archive.get('race_date'),
              'track': archive.get('track'), 'race_number': archive.get('race_number'),
              'model_version': archive.get('model_version'),
              'server_archived_at': archive.get('created_at'),
              'scheduled_start_utc': archive.get('scheduled_start_utc'),
              'top1_won': None, 'top3_hit': None, 'joint_first_count': None,
              'winning_horses': None, 'is_dead_heat_first': None,
              'field_size': None, 'model_top1': None, 'market_favourite': None,
              'model_vs_market_same_horse': None, 'market_favourite_won': None,
              'market_bookmaker': None, 'random_top1_expected': None,
              'random_top3_expected': None, 'status': 'UNASSESSED',
              'timing': 'UNVERIFIED', 'market_issue': None,
              'official_actual_off_verified': False, 'input_asof_verified': False,
              'certified_point_in_time': False, 'research_only': True}
    issues = []
    if not isinstance(p, dict) or not p:
        return output | {'status': 'MISSING_ARCHIVE_PAYLOAD'}, ['MISSING_ARCHIVE_PAYLOAD'], []
    try:
        if digest(p) != str(archive.get('payload_sha256')):
            issues.append('PAYLOAD_HASH_MISMATCH')
        if p.get('model_version') != FROZEN_MODEL or archive.get('model_version') != FROZEN_MODEL:
            issues.append('MODEL_VERSION_MISMATCH')
        if digest(p.get('form_response_raw')) != p.get('form_response_sha256'):
            issues.append('FORM_HASH_MISMATCH')
    except (TypeError, ValueError, OverflowError):
        issues.append('NONCANONICAL_PAYLOAD')
    scheduled = iso_timestamp(archive.get('scheduled_start_utc'))
    received = iso_timestamp(archive.get('created_at'))
    form_received = iso_timestamp(source_times.get('form_response_received_utc'))
    ranking_time = iso_timestamp(source_times.get('ranking_generated_utc'))
    odds_received = iso_timestamp(source_times.get('odds_response_received_utc'))
    if scheduled and received and form_received and ranking_time and (
        form_received <= ranking_time <= received < scheduled
        and form_received < scheduled
    ):
        output['timing'] = 'BEFORE_SCHEDULE_UNVERIFIED_ACTUAL_OFF'
    else:
        output['timing'] = 'INCOMPLETE_OR_AFTER_SCHEDULE'
        issues.append('INCOMPLETE_OR_AFTER_SCHEDULE_TIMESTAMPS')
    ranks = p.get('rankings') or []
    valid_ranks = isinstance(ranks, list) and bool(ranks)
    if valid_ranks:
        try:
            keyed = {canonical(r['horse']): r for r in ranks}
            rank_numbers = [int(r['rank']) for r in ranks]
            valid_ranks = (len(keyed) == len(ranks) and all(keyed)
                           and sorted(rank_numbers) == list(range(1, len(ranks)+1)))
        except (ValueError, KeyError, TypeError):
            valid_ranks = False
    if not valid_ranks:
        issues.append('INVALID_OR_DUPLICATE_PREDICTION_RANKINGS')
    if not isinstance(results, list) or not results:
        issues.append('NO_FINAL_RESULTS')
    positions, scratched, incomplete = {}, set(), False
    if results:
        for r in results:
            if r.get('result_status') != 'final':
                incomplete = True
            h = canonical(r.get('horse_key') or r.get('horse'))
            if not h or h in positions or h in scratched:
                incomplete = True
                continue
            if r.get('scratched') is True:
                if r.get('finishing_position') is not None:
                    incomplete = True
                scratched.add(h)
            elif r.get('scratched') is False:
                try:
                    pos = int(r['finishing_position'])
                    if pos < 1 or float(r['finishing_position']) != pos:
                        incomplete = True
                    else:
                        positions[h] = pos
                except (TypeError, ValueError):
                    incomplete = True
            else:
                incomplete = True
    joint_winners = {horse for horse, pos in positions.items() if pos == 1}
    # Two winners in official final results is a legitimate two-way dead heat.
    # Zero winners or 3+ winners remain blocked for explicit source review.
    if results and (incomplete or len(joint_winners) not in (1, 2)):
        issues.append('INVALID_OR_INCOMPLETE_OFFICIAL_RESULTS')
    runner_rows = []
    if valid_ranks and results:
        if not set(positions).issubset(keyed.keys()):
            issues.append('ACTUAL_STARTER_MISSING_FROM_SNAPSHOT')
        if not positions:
            issues.append('NO_ACTUAL_STARTERS')
        if not issues:
            active = sorted((r for r in ranks if canonical(r['horse']) in positions), key=lambda r: int(r['rank']))
            top = active[0]
            topkey = canonical(top['horse'])
            winner_count = len(joint_winners)
            drawn = min(3, len(positions))
            # P(at least one joint winner in 3 random picks) without replacement.
            miss = (math.comb(len(positions) - winner_count, drawn) /
                    math.comb(len(positions), drawn)
                    if drawn <= len(positions) - winner_count else 0.0)
            output.update(field_size=len(positions), model_top1=top['horse'],
                          top1_won=topkey in joint_winners,
                          top3_hit=any(canonical(r['horse']) in joint_winners for r in ranks
                                       if int(r['rank']) <= 3),
                          joint_first_count=winner_count,
                          winning_horses=[r['horse'] for r in active
                                         if canonical(r['horse']) in joint_winners],
                          is_dead_heat_first=(winner_count == 2),
                          random_top1_expected=winner_count/len(positions),
                          random_top3_expected=1 - miss)
            # Capture original rank #1 scratch separately; do not claim replacement was a live bet.
            raw_top = min(ranks, key=lambda r: int(r['rank']))
            output['original_rank1_horse'] = raw_top['horse']
            output['original_rank1_scratched'] = canonical(raw_top['horse']) in scratched
            output['active_runner_selection_retrospective'] = bool(output['original_rank1_scratched'])
            if output['original_rank1_scratched']:
                issues.append('ORIGINAL_TOP1_SCRATCHED_RETROSPECTIVE_SUBSTITUTION')
            market_cutoff = min([d for d in (scheduled, received, odds_received) if d is not None], default=None)
            if p.get('bookmaker_capture_status') != 'CAPTURED' or odds_received is None:
                market_book, prices, m_issue = None, {}, 'NO_FRESH_PROVIDER_ODDS_CAPTURE'
            else:
                market_book, prices, m_issue = _canonical_market_quotes(p, set(positions), market_cutoff)
            output['market_bookmaker'] = market_book
            output['market_issue'] = m_issue
            if m_issue is None:
                fav_key = min(prices, key=prices.get)
                output['market_favourite'] = next(r['horse'] for r in active if canonical(r['horse']) == fav_key)
                output['market_favourite_won'] = fav_key in joint_winners
                output['model_vs_market_same_horse'] = topkey == fav_key
            for r in ranks:
                h = canonical(r['horse'])
                runner_rows.append({
                    'batch_id': archive.get('batch_id'), 'race_date': archive.get('race_date'),
                    'track': archive.get('track'), 'race_number': archive.get('race_number'),
                    'horse': r['horse'], 'saved_rank': int(r['rank']), 'saved_score': r.get('score'),
                    'scratched': h in scratched, 'finished_position': positions.get(h),
                    'won': positions.get(h) == 1, 'active': h in positions,
                    'joint_first_count': winner_count,
                    'selected_market_bookmaker': market_book,
                    'market_win_odds': prices.get(h) if prices else None,
                    'selection_is_retroactive_if_top1_scratched': output['original_rank1_scratched'],
                })
    output['status'] = 'EVALUABLE_PROVISIONAL' if not issues else '|'.join(sorted(set(issues)))
    return output, sorted(set(issues)), runner_rows


def simulated_win_profit_units(won, odds, joint_first_count):
    """One-unit hypothetical WIN bet, with standard fractional dead-heat settlement.

    A two-way dead heat pays on half the original stake if the selection
    is one of the joint winners; the other half loses. Never uses current
    or starting odds in place of the saved at-lock price. Actual settled
    bookmaker payouts remain separate.
    """
    try:
        count = int(joint_first_count)
        price = float(odds)
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError('Missing or invalid simulated win inputs') from exc
    if count not in (1, 2) or not math.isfinite(price) or price <= 1:
        raise ValueError('Invalid winner count or saved win odds')
    return float(price / count - 1) if won else -1.0


def evaluate_archives(archives, runner_results, abandoned_races=None):
    """Return race, runner, market, evidence, summary tables. Never modify DB.

    Abandoned status is recorded separately from runner placings: no false losses.
    """
    results = _result_index(runner_results)
    abandoned = {race_key(r):r for r in (abandoned_races or [])
                 if str(r.get('outcome')) == 'ABANDONED'}
    race_rows, runner_rows, evidence_rows = [], [], []
    seen = set()
    for archive in sorted(archives, key=lambda row: str(row.get('created_at') or '')):
        k = race_key(archive)
        if k in seen:
            evidence_rows.append({'batch_id': archive.get('batch_id'), 'reason': 'DUPLICATE_PROSPECTIVE_RACE_ARCHIVE'})
            continue
        seen.add(k)
        row, issues, runners = evaluate_one(archive, results.get(k, []))
        if k in abandoned:
            if results.get(k):
                # Never hide contradictory result records behind an abandoned marker.
                row['status'] = 'CONFLICT_ABANDONED_AND_RUNNER_RESULTS'
                row['top1_won'] = None
                row['top3_hit'] = None
                runners = []
                issues.append('CONFLICT_ABANDONED_AND_RUNNER_RESULTS')
            else:
                row['status'] = 'ABANDONED_OFFICIAL_MANUAL_VERIFICATION'
                row['abandonment_evidence_url'] = abandoned[k].get('official_evidence_url')
                row['top1_won'] = None
                row['top3_hit'] = None
                row['market_favourite_won'] = None
                row['joint_first_count'] = None
                issues = [issue for issue in issues if issue != 'NO_FINAL_RESULTS']
                issues.append('ABANDONED_EXCLUDED_FROM_WIN_AND_ROI_METRICS')
        race_rows.append(row)
        runner_rows.extend(runners)
        for issue in issues:
            evidence_rows.append({'batch_id': row['batch_id'], 'reason': issue})
        if row['timing'] != 'BEFORE_SCHEDULE_UNVERIFIED_ACTUAL_OFF':
            evidence_rows.append({'batch_id': row['batch_id'], 'reason': 'SCHEDULE_TIMING_NOT_PASSED'})
        evidence_rows.append({'batch_id': row['batch_id'], 'reason': 'OFFICIAL_ACTUAL_OFF_TIME_NOT_VERIFIED'})
        evidence_rows.append({'batch_id': row['batch_id'], 'reason': 'FORM_INPUT_AS_OF_NOT_INDEPENDENTLY_VERIFIED'})
        if row['market_issue']:
            evidence_rows.append({'batch_id': row['batch_id'], 'reason': row['market_issue']})
    races = pd.DataFrame(race_rows)
    runners = pd.DataFrame(runner_rows)
    gaps = pd.DataFrame(evidence_rows, columns=['batch_id', 'reason'])
    eligible = races[races['status'].eq('EVALUABLE_PROVISIONAL')] if not races.empty else races
    paired = eligible[eligible['market_issue'].isna() & eligible['market_favourite'].notna()].copy() if not eligible.empty else eligible.copy()
    summary = pd.DataFrame([{
        'version': VERSION, 'archived_races': len(races),
        'abandoned_races': int(races['status'].eq('ABANDONED_OFFICIAL_MANUAL_VERIFICATION').sum()) if not races.empty else 0,
        'abandoned_result_conflicts': int(races['status'].eq('CONFLICT_ABANDONED_AND_RUNNER_RESULTS').sum()) if not races.empty else 0,
        'result_complete_provisional': len(eligible),
        'paired_saved_market_races': len(paired),
        'model_top1_wins': int(eligible['top1_won'].sum()) if not eligible.empty else 0,
        'model_top1_rate': float(eligible['top1_won'].mean()) if not eligible.empty else None,
        'model_top3_hits': int(eligible['top3_hit'].sum()) if not eligible.empty else 0,
        'model_top3_rate': float(eligible['top3_hit'].mean()) if not eligible.empty else None,
        'random_top1_expected': float(eligible['random_top1_expected'].sum()) if not eligible.empty else None,
        'random_top3_expected': float(eligible['random_top3_expected'].sum()) if not eligible.empty else None,
        'market_favourite_wins_on_paired': int(paired['market_favourite_won'].sum()) if not paired.empty else 0,
        'model_wins_on_paired': int(paired['top1_won'].sum()) if not paired.empty else 0,
        'certified_point_in_time_races': 0, 'promotion_gate': 'CLOSED: actual off & input provenance not independently verified',
        'previous_18_races_included': False,
    }])
    return {'races': races, 'runner_audit': runners, 'market_paired': paired,
            'missing_evidence': gaps, 'summary': summary}


def archive_client(secret):
    """Server-side key only.  Do not place service-role credentials in client code."""
    from supabase import create_client
    url = secret('SUPABASE_URL')
    key = secret('SUPABASE_SERVICE_ROLE_KEY') or secret('SUPABASE_KEY')
    if not url or not key:
        raise RuntimeError('Supabase server-side credentials missing')
    return create_client(url, key)


def _read_all(client, table, order=None, descending=False):
    data, offset = [], 0
    while True:
        query = client.table(table).select('*')
        if order:
            query = query.order(order, desc=descending)
        rows = query.range(offset, offset+999).execute().data or []
        data.extend(rows)
        if len(rows) < 1000:
            return data
        offset += len(rows)



def audit_locked_prediction_rows(archives, legacy_rows):
    """Read-only archive inventory, including races with no results yet.

    No result data, fresh odds, or refreshed rankings are used.
    """
    legacy_by_batch = defaultdict(list)
    for row in legacy_rows:
        legacy_by_batch[str(row.get('prediction_batch_id'))].append(row)
    summary, detail = [], []
    seen_races = set()
    for archive in archives:
        batch = str(archive.get('batch_id') or '')
        payload = archive.get('payload') or {}
        rankings = payload.get('rankings') or []
        source = payload.get('source_times') or {}
        odds = payload.get('odds_quotes') or {}
        saved = legacy_by_batch.get(batch, [])
        issues = []
        key = (str(archive.get('race_date')), normalize_track(str(archive.get('track'))),
               str(archive.get('race_number')))
        if key in seen_races:
            issues.append('DUPLICATE_RACE_ARCHIVE')
        seen_races.add(key)
        if not rankings:
            issues.append('NO_ARCHIVED_RANKINGS')
        if payload.get('model_version') != FROZEN_MODEL or archive.get('model_version') != FROZEN_MODEL:
            issues.append('MODEL_VERSION_MISMATCH')
        if payload.get('original_prediction_batch_id') != batch:
            issues.append('BATCH_ID_MISMATCH')
        if payload.get('original_prediction_count_verified') != len(rankings):
            issues.append('ARCHIVED_COUNT_MISMATCH')
        if len(saved) != len(rankings):
            issues.append('LEGACY_COUNT_MISMATCH')
        else:
            try:
                validate_saved_batch(saved, rankings)
            except (ValueError, TypeError, KeyError) as exc:
                issues.append('LEGACY_RANK_OR_SCORE_MISMATCH')
        if archive.get('payload_sha256') != digest(payload):
            issues.append('PAYLOAD_HASH_MISMATCH')
        if not started_before_schedule(source.get('ranking_generated_utc'),
                                       archive.get('scheduled_start_utc')):
            issues.append('RANKING_NOT_BEFORE_SCHEDULE')
        if not started_before_schedule(archive.get('created_at'),
                                       archive.get('scheduled_start_utc')):
            issues.append('ARCHIVE_NOT_BEFORE_SCHEDULE')
        try:
            lead_seconds = (iso_timestamp(archive.get('scheduled_start_utc')) -
                            iso_timestamp(archive.get('created_at'))).total_seconds()
            if lead_seconds < 300:
                issues.append('ARCHIVE_LESS_THAN_5_MIN_BEFORE_SCHEDULE')
        except (TypeError, AttributeError):
            lead_seconds = None
            issues.append('MISSING_TIMING_EVIDENCE')
        rank_keys = [canonical(r.get('horse')) for r in rankings if isinstance(r, dict)]
        if len(rank_keys) != len(rankings) or not all(rank_keys) or len(rank_keys) != len(set(rank_keys)):
            issues.append('DUPLICATE_OR_BLANK_RUNNER')
        if sorted(r.get('rank') for r in rankings if isinstance(r, dict)) != list(range(1, len(rankings)+1)):
            issues.append('INVALID_RANK_SEQUENCE')
        summary.append({
            'batch_id': batch, 'race_date': archive.get('race_date'),
            'track': archive.get('track'), 'race_number': archive.get('race_number'),
            'archive_created_at_utc': archive.get('created_at'),
            'scheduled_start_utc': archive.get('scheduled_start_utc'),
            'lead_minutes': lead_seconds / 60 if lead_seconds is not None else None,
            'ranking_generated_utc': source.get('ranking_generated_utc'),
            'form_response_received_utc': source.get('form_response_received_utc'),
            'runner_count': len(rankings), 'legacy_runner_count': len(saved),
            'odds_capture_status': payload.get('bookmaker_capture_status'),
            'runner_with_any_quotes': sum(bool(odds.get(str(r.get('horse')))) for r in rankings if isinstance(r, dict)),
            'archive_status': 'PASS_SCHEDULE_ONLY' if not issues else '|'.join(sorted(set(issues))),
            'actual_off_certified': bool(payload.get('official_actual_off_verified')),
            'input_asof_certified': bool(payload.get('input_asof_provenance_verified')),
        })
        metadata, ambiguous = _locked_runner_metadata(payload.get('form_response_raw'))
        for r in rankings:
            if not isinstance(r, dict):
                continue
            horse = str(r.get('horse') or '')
            quotes = odds.get(horse) or []
            runner_key = canonical(horse)
            raw_runner = metadata.get(runner_key) if runner_key not in ambiguous else None
            source = 'RANKING_LOCKED' if 'jockey' in r or 'trainer' in r else (
                'FORM_RAW_AT_LOCK' if raw_runner is not None else 'NOT_FOUND_OR_AMBIGUOUS')
            raw_runner = raw_runner or {}
            jockey = r.get('jockey') if 'jockey' in r else raw_runner.get('jockey')
            trainer = r.get('trainer') if 'trainer' in r else raw_runner.get('trainer')
            score = r.get('score')
            detail.append({
                'batch_id': batch, 'race_date': archive.get('race_date'),
                'track': archive.get('track'), 'race_number': archive.get('race_number'),
                'horse': horse, 'locked_rank': r.get('rank'), 'locked_score': score,
                'scoring_status': r.get('scoring_status') or _runner_scoring_status(score, raw_runner),
                'jockey_at_lock': jockey, 'trainer_at_lock': trainer,
                'barrier_at_lock': r.get('barrier', raw_runner.get('barrier')),
                'weight_at_lock': r.get('weight', raw_runner.get('weight')),
                'runner_metadata_source': source,
                'jockey_status': 'CAPTURED' if jockey else 'NOT_SUPPLIED_AT_LOCK',
                'trainer_status': 'CAPTURED' if trainer else 'NOT_SUPPLIED_AT_LOCK',
                'archive_created_at_utc': archive.get('created_at'),
                'scheduled_start_utc': archive.get('scheduled_start_utc'),
                'odds_capture_status': payload.get('bookmaker_capture_status'),
                'bookmaker_quote_count': len(quotes) if isinstance(quotes, list) else 0,
                'bookmaker_quotes_at_lock_json': js(quotes),
            })
    return pd.DataFrame(summary), pd.DataFrame(detail)




def prospective_dashboard(report):
    """Read-only research dashboard; only archived quotes and saved final results."""
    races = report['races']
    evaluated = races[races['status'].eq('EVALUABLE_PROVISIONAL')].copy()
    st.subheader('📊 v0.6.1w — Prospective Performance Dashboard')
    st.caption('Provisional scheduled-start evidence only. No live betting advice, no model '
               'promotion, no retrospective selection substitutions.')
    total = len(races)
    paired = report['market_paired']
    cols = st.columns(4)
    cols[0].metric('Archived races', total)
    cols[1].metric('Evaluable results', len(evaluated))
    abandoned_count = int(races['status'].eq('ABANDONED_OFFICIAL_MANUAL_VERIFICATION').sum()) if not races.empty else 0
    if abandoned_count:
        st.info(f'{abandoned_count} officially verified abandoned race(s) excluded from win-rate and ROI denominators.')
    cols[2].metric('Top-ranked winners', f"{int(evaluated['top1_won'].sum())}/{len(evaluated)}" if len(evaluated) else '—')
    cols[3].metric('Paired market races', len(paired))
    st.progress(min(total / 200, 1.0), text=f'{total} / 200 archived races (collection target, not a promotion threshold)')
    if evaluated.empty:
        st.info('No complete, eligible results yet. Results are never inferred from odds.')
        return
    st.write('**Provisional model accuracy**')
    st.dataframe(pd.DataFrame([{
        'evaluated_races': len(evaluated),
        'top1_win_rate': float(evaluated['top1_won'].mean()),
        'top3_hit_rate': float(evaluated['top3_hit'].mean()),
        'random_top1_expected_wins': float(evaluated['random_top1_expected'].sum()),
        'actual_top1_wins': int(evaluated['top1_won'].sum()),
    }]), hide_index=True, use_container_width=True)
    by_track = (evaluated.groupby('track', dropna=False)
                .agg(races=('batch_id', 'count'), top1_wins=('top1_won', 'sum'),
                     top3_hits=('top3_hit', 'sum')).reset_index())
    by_track['top1_rate'] = by_track['top1_wins'] / by_track['races']
    st.write('**Performance by track (small samples may be misleading)**')
    st.dataframe(by_track.sort_values('races', ascending=False),
                 hide_index=True, use_container_width=True)
    if not paired.empty:
        st.write('**Model vs market favourite — same eligible paired races**')
        st.dataframe(pd.DataFrame([{
            'paired_races': len(paired),
            'model_top1_wins': int(paired['top1_won'].sum()),
            'market_favourite_wins': int(paired['market_favourite_won'].sum()),
            'same_selection_count': int(paired['model_vs_market_same_horse'].sum()),
        }]), hide_index=True, use_container_width=True)
    runners = report['runner_audit']
    if not runners.empty:
        # Original rank #1 only. Never replace a scratched pick after the fact.
        picks = runners[runners['saved_rank'].eq(1)].copy()
        picks = picks[picks['batch_id'].isin(set(paired['batch_id']))]
        picks = picks[~picks['selection_is_retroactive_if_top1_scratched'].eq(True)]
        odds = pd.to_numeric(picks['market_win_odds'], errors='coerce')
        picks = picks[odds.gt(1)].copy()
        if not picks.empty:
            picks['win_odds_at_lock'] = pd.to_numeric(picks['market_win_odds'])
            picks['hypothetical_profit_1u'] = picks['won'].astype(float) * picks['win_odds_at_lock'] - 1.0
            st.write('**Hypothetical flat-stake win-only return (1 unit per race)**')
            st.caption('Only original rank-1 selections from the SAME eligible paired-market races with archived odds. '
                       'No place bets, commissions, deductions or transaction costs included.')
            st.dataframe(pd.DataFrame([{
                'eligible_bets': len(picks),
                'staked_units': len(picks),
                'profit_units': float(picks['hypothetical_profit_1u'].sum()),
                'roi': float(picks['hypothetical_profit_1u'].mean()),
            }]), hide_index=True, use_container_width=True)
            track_roi = (picks.groupby('track', dropna=False)
                         .agg(bets=('batch_id', 'count'), wins=('won', 'sum'),
                              profit_units=('hypothetical_profit_1u', 'sum'))
                         .reset_index())
            track_roi['roi_pct'] = 100 * track_roi['profit_units'] / track_roi['bets']
            st.write('**Hypothetical ROI by track — matched market sample only**')
            st.dataframe(track_roi.sort_values('bets', ascending=False),
                         hide_index=True, use_container_width=True)
            st.download_button('Download provisional track ROI CSV',
                               track_roi.to_csv(index=False).encode('utf-8'),
                               file_name='v061w_track_roi.csv', mime='text/csv',
                               key='v061w_track_roi_csv')
            st.download_button('Download provisional flat-stake simulation',
                               picks.to_csv(index=False).encode('utf-8'),
                               file_name='v061w_flat_stake_simulation.csv',
                               mime='text/csv', key='v061w_sim_csv')
    st.write('**Data quality and unresolved evidence**')
    counts = (report['missing_evidence'].groupby('reason').size()
              .reset_index(name='race_flags').sort_values('race_flags', ascending=False))
    st.dataframe(counts, hide_index=True, use_container_width=True)
    st.warning('PROMOTION GATE CLOSED: independent actual-off time and form input-as-of '
               'provenance are not certified. Results remain research-only.')




def historical_saved_prediction_track_metrics(predictions, result_rows, prospective_race_keys,
                                              in_window, selected_track):
    """Legacy earliest saved batches only; exclude prospective races, never backfill archives."""
    from v045_result_lookup import result_index
    from v042_results import earliest_batch
    grouped = defaultdict(list)
    for p in predictions:
        try:
            key = (str(p['race_date'])[:10], str(p['track']), int(p['race_number']))
        except (KeyError, ValueError, TypeError):
            continue
        if in_window(key[0]) and (selected_track == 'All tracks' or key[1] == selected_track):
            grouped[key].append(p)
    index = result_index(result_rows)
    rows, skipped = [], defaultdict(int)
    for key, records in grouped.items():
        normalized_key = (key[0], normalize_track(key[1]), key[2])
        if normalized_key in prospective_race_keys:
            skipped['already_in_prospective'] += 1
            continue
        try:
            batch_id, selected = earliest_batch(records, key)
            selected = sorted(selected, key=lambda x: int(x['model_rank']))
            ranks = [int(x['model_rank']) for x in selected]
            if ranks != list(range(1, len(selected)+1)):
                skipped['invalid_rank_sequence'] += 1
                continue
            result_matches = [r for (day, track, race, horse), vals in index.items()
                              if (day, track, race) == normalized_key for r in vals]
            if not result_matches or any(r.get('result_status') != 'final' for r in result_matches):
                skipped['missing_final_results'] += 1
                continue
            result_horses = [canonical(x.get('horse_key') or x.get('horse')) for x in result_matches]
            if len(result_horses) != len(set(result_horses)):
                skipped['duplicate_result_horse'] += 1
                continue
            winners = [x for x in result_matches
                       if not x.get('scratched') and str(x.get('finishing_position')) == '1']
            if len(winners) not in (1, 2):
                skipped['invalid_winner'] += 1
                continue
            starters = {canonical(x.get('horse_key') or x.get('horse')) for x in result_matches
                        if not x.get('scratched')}
            predicted = {canonical(x['horse']) for x in selected}
            if not starters.issubset(predicted):
                skipped['incomplete_field'] += 1
                continue
            joint_winners = {canonical(w.get('horse_key') or w.get('horse')) for w in winners}
            rank_by_horse = {canonical(x['horse']): int(x['model_rank']) for x in selected}
            rows.append({'track': key[1], 'race_date': key[0], 'race_number': key[2],
                         'batch_id': batch_id, 'field_size': len(starters),
                         'joint_first_count': len(joint_winners),
                         'top1_won': int(any(rank_by_horse.get(w) == 1 for w in joint_winners)),
                         'top3_hit': int(any(rank_by_horse.get(w, 999) <= 3 for w in joint_winners))})
        except (KeyError, ValueError, TypeError):
            skipped['invalid_saved_batch'] += 1
    return pd.DataFrame(rows), dict(skipped)


def render_track_performance(secret, bets=None, predictions=None):
    """Read-only production track view: actual settled bets vs model simulation."""
    from zoneinfo import ZoneInfo
    st.subheader('🏇 Performance by track — actual vs simulated')
    st.caption('ACTUAL = your settled bet ledger. SIMULATED = hypothetical 1-unit '
               'win bets on original rank #1 using saved bookmaker odds. '
               'Two-way dead heats use half-stake win settlement in the simulation. '
               'They are different populations and must not be compared as identical stakes.')
    # v061w_query_optimised_yesterday_v1
    from datetime import timedelta
    from v061w_track_query import earliest_archive_date, load_window, selected_window
    today = utc_now().astimezone(ZoneInfo(DATE_ZONE)).date()
    choice = st.radio('Meeting dates', ['Yesterday', 'Today', 'Date range', 'All dates'],
                      horizontal=True, key='v061w_track_date_mode')
    selected_range = None
    if choice == 'Date range':
        selected_range = st.date_input(
            'Choose start and end dates',
            value=(today - timedelta(days=7), today),
            key='v061w_track_date_range')
        if not isinstance(selected_range, (tuple, list)) or len(selected_range) != 2:
            st.info('Select both the start and end date to display results.')
            return
    try:
        client = archive_client(secret)
        start_date, end_date = selected_window(choice, today, selected_range)
        query_start, query_end = start_date, end_date
        if choice == 'All dates':
            # Keep display filters unbounded for earlier (legacy) predictions,
            # while choosing the earliest relevant date for bounded DB reads.
            earliest = earliest_archive_date(client)
            legacy_dates = [str(x.get('race_date'))[:10] for x in (predictions or [])
                            if x.get('race_date')]
            query_start = min(([earliest] if earliest else []) + legacy_dates,
                              default=None)
            query_end = today.isoformat()
        if query_start is None:
            archives, results, abandoned = [], [], []
        else:
            archives = load_window(client, TABLE, query_start, query_end)
            results = load_window(client, 'runner_results', query_start, query_end)
            abandoned = load_window(client, 'abandoned_races', query_start, query_end)
        report = evaluate_archives(archives, results, abandoned)
    except Exception as exc:
        st.warning('Prospective track metrics unavailable: ' + str(exc))
        return
    races = report['races']
    if races.empty and not any(
            (start_date is None or start_date <= str(b.get('race_date') or '')[:10]) and
            (end_date is None or str(b.get('race_date') or '')[:10] <= end_date)
            for b in (bets or [])):
        st.info('No archived races or recorded bets for this selection.')
        return
    def in_window(value):
        day = str(value or '')[:10]
        return bool(day) and (start_date is None or start_date <= day <= end_date)
    if start_date is not None:
        races = races[races['race_date'].map(in_window)].copy()
    tracks = sorted(set(races['track'].dropna().astype(str)))
    if bets:
        tracks = sorted(set(tracks) | set(str(x.get('track')) for x in bets
                                          if x.get('track') and
                                          in_window(x.get('race_date'))))
    selected_track = st.selectbox('Racecourse', ['All tracks'] + tracks,
                                  key='v061w_track_filter')
    if selected_track != 'All tracks':
        races = races[races['track'].eq(selected_track)].copy()
    eligible = races[races['status'].eq('EVALUABLE_PROVISIONAL')].copy()
    paired = report['market_paired']
    paired = paired[paired['batch_id'].isin(set(eligible['batch_id']))].copy()
    columns = ['track', 'evaluated_races', 'top1_winners', 'top1_win_pct',
               'top3_hit_pct', 'paired_races', 'model_wins_paired',
               'favourite_wins_paired', 'simulated_bets', 'simulated_profit_units',
               'simulated_roi_pct']
    if not eligible.empty:
        grouped = (eligible.groupby('track', dropna=False)
                   .agg(evaluated_races=('batch_id', 'count'),
                        top1_winners=('top1_won', 'sum'),
                        top3_hits=('top3_hit', 'sum')).reset_index())
        grouped['top1_win_pct'] = 100 * grouped['top1_winners'] / grouped['evaluated_races']
        grouped['top3_hit_pct'] = 100 * grouped['top3_hits'] / grouped['evaluated_races']
        if not paired.empty:
            comparison = (paired.groupby('track', dropna=False)
                          .agg(paired_races=('batch_id', 'count'),
                               model_wins_paired=('top1_won', 'sum'),
                               favourite_wins_paired=('market_favourite_won', 'sum'))
                          .reset_index())
            grouped = grouped.merge(comparison, on='track', how='left')
            runners = report['runner_audit']
            picks = runners[runners['saved_rank'].eq(1) &
                            runners['batch_id'].isin(set(paired['batch_id']))].copy()
            picks = picks[~picks['selection_is_retroactive_if_top1_scratched'].eq(True)]
            picks['odds'] = pd.to_numeric(picks['market_win_odds'], errors='coerce')
            picks = picks[picks['odds'].gt(1)].copy()
            if not picks.empty:
                # Two-way dead heat: half the original stake wins at captured
                # odds, half loses; net hypothetical 1u P/L = odds/2 - 1.
                # Real settled bets remain a separate ledger.
                picks['profit_units'] = [simulated_win_profit_units(won, price, count)
                                         for won, price, count in zip(
                                             picks['won'], picks['odds'],
                                             picks['joint_first_count'])]
                sim = (picks.groupby('track', dropna=False)
                       .agg(simulated_bets=('batch_id', 'count'),
                            simulated_profit_units=('profit_units', 'sum')).reset_index())
                sim['simulated_roi_pct'] = 100 * sim['simulated_profit_units'] / sim['simulated_bets']
                grouped = grouped.merge(sim, on='track', how='left')
        grouped = grouped.reindex(columns=columns)
    else:
        grouped = pd.DataFrame(columns=columns)
    if eligible.empty:
        st.info('No evaluable v0.6.1 prospective archives in this date range. '
                'Earlier saved predictions (including possible Flemington meetings) '
                'are not automatically part of the v0.6.1 prospective archive. '
                'Your actual settled bets, if any, are shown separately below.')
    st.markdown('**MODEL — prospective predictions (not actual bets)**')
    st.dataframe(grouped, hide_index=True, use_container_width=True)
    st.download_button('Download filtered model track CSV',
                       grouped.to_csv(index=False).encode('utf-8'),
                       file_name='v061w_model_track_filtered.csv',
                       mime='text/csv', key='v061w_prod_track_csv')

    st.markdown('**EARLIER SAVED PREDICTIONS — separate legacy evidence**')
    st.caption('Earliest saved prediction batch per race, matched to complete final runner results. '
               'Not independently certified prospective snapshots. No simulated ROI is inferred.')
    prospective_keys = {(str(x.get('race_date'))[:10],
                         normalize_track(str(x.get('track'))),
                         int(x.get('race_number')))
                        for x in archives if x.get('race_number') is not None}
    try:
        legacy_rows, skipped = historical_saved_prediction_track_metrics(
            predictions or [], results, prospective_keys, in_window, selected_track)
        if legacy_rows.empty:
            st.info('No eligible earlier saved predictions with complete final results for this selection.')
        else:
            legacy_group = (legacy_rows.groupby('track')
                            .agg(evaluated_races=('batch_id', 'count'),
                                 top1_winners=('top1_won', 'sum'),
                                 top3_hits=('top3_hit', 'sum')).reset_index())
            legacy_group['top1_win_pct'] = 100 * legacy_group['top1_winners'] / legacy_group['evaluated_races']
            legacy_group['top3_hit_pct'] = 100 * legacy_group['top3_hits'] / legacy_group['evaluated_races']
            st.dataframe(legacy_group, hide_index=True, use_container_width=True)
            st.download_button('Download earlier saved prediction metrics',
                               legacy_group.to_csv(index=False).encode('utf-8'),
                               file_name='v061w_legacy_track_metrics.csv', mime='text/csv',
                               key='v061w_legacy_track_csv')
        if skipped:
            st.caption('Legacy races excluded from metrics: ' +
                       ', '.join(f'{k}: {v}' for k, v in sorted(skipped.items())))
    except Exception as exc:
        st.warning('Earlier saved prediction evaluation unavailable: ' + str(exc))
    st.markdown('**ACTUAL — your settled bets by track**')
    from v058_promotions import cash_stake, cash_profit
    settled = [x for x in (bets or []) if x.get('status') == 'Settled'
               and in_window(x.get('race_date'))
               and (selected_track == 'All tracks' or str(x.get('track')) == selected_track)]
    actual_rows = []
    for bet in settled:
        actual_rows.append({'track': str(bet.get('track') or 'Unknown'),
                            'cash_stake': cash_stake(bet),
                            'cash_profit': cash_profit(bet),
                            'total_return': float(bet.get('total_return') or 0)})
    if actual_rows:
        actual = (pd.DataFrame(actual_rows).groupby('track')
                  .agg(settled_bets=('cash_stake', 'count'),
                       cash_staked=('cash_stake', 'sum'),
                       actual_returns=('total_return', 'sum'),
                       actual_profit=('cash_profit', 'sum')).reset_index())
        actual['actual_roi_pct'] = actual['actual_profit'] / actual['cash_staked'].where(
            actual['cash_staked'].ne(0)) * 100
        st.dataframe(actual, hide_index=True, use_container_width=True)
        st.download_button('Download filtered actual bet track CSV',
                           actual.to_csv(index=False).encode('utf-8'),
                           file_name='v061w_actual_bets_by_track.csv',
                           mime='text/csv', key='v061w_actual_track_csv')
    else:
        st.info('No settled actual bets for the selected date and track.')
    st.caption('Only settled bets count toward actual ROI; pending and void bets excluded. '
               'Model simulation uses only archived paired-market odds and eligible final results. '
               'Race-off times and provider input-as-of provenance remain uncertified.')

def render(secret):
    st.subheader('🔐 v0.6.1 — Prospective Prediction Validation')
    st.caption('New immutable, at-lock source captures only. Historical 1,040 and old 18 races are NOT backfilled. '
               'These are prospective snapshots but NOT certified actual-off times or certified input-as-of data.')
    try:
        client = archive_client(secret)
        archives = _read_all(client, TABLE, order='created_at', descending=False)
    except Exception as exc:
        st.error('v0.6.1 archive table missing or inaccessible. Run migrate_v061.sql and use a server-side '
                 'service-role Supabase secret; then reload. Database message: '+str(exc))
        return
    st.metric('Prospective archive rows', len(archives))
    if not archives:
        st.info('No prospective snapshots yet. For an upcoming race, Analyse Race and click '
                'Save & Lock All Race Predictions. A fresh at-lock archive will be captured.')
        return
    if st.button('Audit & export ALL locked predictions (read-only)', key='v061_inventory'):
        try:
            legacy = _read_all(client, 'race_predictions')
            inventory, details = audit_locked_prediction_rows(archives, legacy)
        except Exception as exc:
            st.error('Read-only locked prediction audit failed: '+str(exc))
        else:
            st.caption('Scheduled-start checks only; actual-off and input-as-of remain uncertified. '
                       'Exports contain only stored at-lock evidence, never refreshed predictions.')
            st.dataframe(inventory, hide_index=True, use_container_width=True)
            st.download_button('Download locked race inventory CSV',
                               inventory.to_csv(index=False).encode('utf-8'),
                               file_name='v061_locked_race_inventory.csv', mime='text/csv',
                               key='v061_inventory_csv')
            st.download_button('Download ALL locked runner predictions CSV',
                               details.to_csv(index=False).encode('utf-8'),
                               file_name='v061_locked_runner_predictions.csv', mime='text/csv',
                               key='v061_detail_csv')
    if st.button('Run v0.6.1 forward evidence audit', key='v061_run'):
        try:
            results = _read_all(client, 'runner_results', order=None)
            abandoned = _read_all(client, 'abandoned_races', order=None)
            report = evaluate_archives(archives, results, abandoned)
        except Exception as exc:
            st.error('Read-only evaluation failed: '+str(exc))
            return
        st.dataframe(report['summary'], hide_index=True, use_container_width=True)
        prospective_dashboard(report)
        st.warning('PROMOTION GATE: CLOSED until independent actual-off time AND input point-in-time evidence '
                   'are verified. A scheduled start alone is not official actual-off verification.')
        st.dataframe(report['races'], hide_index=True, use_container_width=True)
        st.markdown('**Immutable bookmaker-capture diagnostics (original archives only)**')
        capture_diagnostics = odds_capture_inventory(archives)
        failed_captures = capture_diagnostics[
            capture_diagnostics['original_bookmaker_capture_status'].ne('CAPTURED')]
        if not failed_captures.empty:
            st.dataframe(failed_captures, hide_index=True, use_container_width=True)
        st.download_button('Download stored bookmaker-capture diagnostics CSV',
            capture_diagnostics.to_csv(index=False).encode('utf-8'),
            file_name='v061_odds_capture_diagnostics.csv', mime='text/csv',
            key='v061_odds_capture_diagnostics_csv')
        for name, frame in report.items():
            st.download_button('Download v0.6.1 '+name+' CSV',
                               frame.to_csv(index=False).encode('utf-8'),
                               file_name='v061_'+name+'.csv', mime='text/csv',
                               key='v061_csv_'+name)
