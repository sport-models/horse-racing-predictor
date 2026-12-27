"""P4.10 trainer/jockey research candidate; offline, deterministic and odds-free.

Inputs: frozen target rankings and dated, pre-lock runner_results rows. Every
history row must have been imported AND last updated before the target lock;
missing or retrospectively edited histories are excluded. Frozen predictions
must not be modified. No probability or commercial betting recommendation.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from math import log1p
import re

VERSION = 'stage2.9.5-p4.10-sandbox-v1'
PRIOR_STARTS = 24.0
MIN_OBSERVATIONS = 8
MAX_ADJUSTMENT = 0.035


def stamp(v):
    if not v:
        return None
    try:
        d = v if isinstance(v, datetime) else datetime.fromisoformat(str(v).replace('Z', '+00:00'))
        return d.astimezone(timezone.utc) if d.tzinfo else None
    except (ValueError, TypeError):
        return None


def norm(v):
    return re.sub(r'[^a-z0-9]', '', str(v or '').casefold())


def _valid_history(row, lock, race_date):
    if str(row.get('race_date') or '')[:10] >= race_date:
        return False
    if not row.get('race_date'):
        return False
    if row.get('scratched') is not False or row.get('result_status') != 'final':
        return False
    pos = row.get('finishing_position')
    if type(pos) is not int or pos < 1:
        return False
    imported, updated = stamp(row.get('imported_at')), stamp(row.get('result_updated_at'))
    return imported is not None and updated is not None and imported <= lock and updated <= lock


def _posterior(wins, starts, prior_rate):
    return (wins + PRIOR_STARTS * prior_rate) / (starts + PRIOR_STARTS)


def evaluate(target, historical_rows):
    """Compute an additive read-only P4 research receipt; never mutate inputs.

    target={race_date,created_at,rankings:[{horse,rank,jockey,trainer},...]}
    historical_rows are factual runner_results with vintage timestamps.

    The candidate returns per-runner bounded relative overlays, NOT calibrated
    probabilities, and never replaces the authoritative engine ranking.
    """
    result = {'version': VERSION, 'mode': 'OFFLINE_SANDBOX_RESEARCH_ONLY',
              'status': 'ABSTAIN', 'reason': None, 'rankings': [],
              'research_only': True, 'promotion_approved': False,
              'official_model_unchanged': True, 'database_writes': 0,
              'bookmaker_odds_used': False, 'calibrated_probability': False}
    lock = stamp(target.get('created_at'))
    race_day = str(target.get('race_date') or '')[:10]
    rankings = target.get('rankings') or []
    if not lock or len(race_day) != 10 or len(rankings) < 2:
        result['reason'] = 'INCOMPLETE_TARGET'
        return result
    if not isinstance(historical_rows, list):
        result['reason'] = 'INVALID_HISTORY'
        return result
    keys = [norm(r.get('horse')) for r in rankings]
    if not all(keys) or len(keys) != len(set(keys)):
        result['reason'] = 'AMBIGUOUS_FIELD'
        return result
    eligible = [r for r in historical_rows if _valid_history(r, lock, race_day)]
    totals = {'jockey': defaultdict(lambda: [0, 0]), 'trainer': defaultdict(lambda: [0, 0])}
    for h in eligible:
        for role in ('jockey', 'trainer'):
            key = norm(h.get(role))
            if key:
                counts = totals[role][key]
                counts[0] += 1
                counts[1] += (h['finishing_position'] == 1)
    global_win_rate = (sum(h['finishing_position'] == 1 for h in eligible) / len(eligible)) if eligible else 0.1
    out = []
    for row in rankings:
        roles = {}
        adj = 0.0
        for role, weight in (('jockey', 0.55), ('trainer', 0.45)):
            rolekey = norm(row.get(role))
            n, w = totals[role].get(rolekey, [0, 0])
            reliability = min(1.0, n / PRIOR_STARTS)
            posterior = _posterior(w, n, global_win_rate)
            strength = (posterior - global_win_rate) * reliability
            roles[role] = {'prior_starts': n, 'prior_wins': w, 'shrunken_win_rate': round(posterior, 6),
                           'evidence': 'MIN_SAMPLE' if n >= MIN_OBSERVATIONS else 'LOW_SAMPLE'}
            adj += weight * strength
        adj = max(-MAX_ADJUSTMENT, min(MAX_ADJUSTMENT, adj))
        out.append({'horse': row.get('horse'), 'horse_key': norm(row.get('horse')),
                    'baseline_rank': row.get('rank'), 'jockey_trainer_signal': round(adj, 6),
                    'jockey': roles['jockey'], 'trainer': roles['trainer']})
    result.update(status='RESEARCH_PARTIAL_EVIDENCE', reason=None,
                  rankings=out, eligible_history_rows=len(eligible),
                  total_history_rows=len(historical_rows),
                  historical_win_base_rate=round(global_win_rate, 6),
                  adequate_jockey_evidence=sum(v['jockey']['prior_starts'] >= MIN_OBSERVATIONS for v in out),
                  adequate_trainer_evidence=sum(v['trainer']['prior_starts'] >= MIN_OBSERVATIONS for v in out),
                  next_step='Prospective lock capture and controlled outcome evaluation before rank changes')
    if not eligible:
        result['status'] = 'ABSTAIN'
        result['reason'] = 'NO_POINT_IN_TIME_HISTORY'
    return result

# P4.10 post-lock / pre-start research-capture API. Kept separate from the
# older, strict-vintage evaluate() receipt; no live production ranking changes.
import hashlib
import json
from datetime import date
from collections import Counter

SCENARIOS = ('baseline', 'trainer', 'jockey', 'combined')
P49_FACTOR = 2.0  # frozen research-scenario factor; NOT a calibrated probability


def parse_time(value):
    """Parse aware ISO timestamps only. Never assume a timezone for naive values."""
    return stamp(value)


def digest(receipt):
    """Hash a canonical, unmodified copy of a capture without its hash field."""
    content = {k: v for k, v in receipt.items() if k != 'capture_sha256'}
    encoded = json.dumps(content, ensure_ascii=False, sort_keys=True,
                         separators=(',', ':'), allow_nan=False).encode('utf-8')
    return hashlib.sha256(encoded).hexdigest()


def _history_key(row):
    return (str(row.get('race_date') or '')[:10], norm(row.get('track')),
            str(row.get('race_number')), norm(row.get('horse_key') or row.get('horse')))


def _eligible_capture_history(rows, lock, race_date):
    """Reject duplicate records and any known post-lock changes.

    NOTE: older archive rows can lack result_updated_at. Such rows are
    *import-vintage-only* research evidence, not independently certified
    strict provenance. They must not be promoted into production adjustments.
    """
    if not isinstance(rows, list) or not isinstance(lock, datetime) or lock.tzinfo is None:
        return []
    try:
        target_date = date.fromisoformat(str(race_date)[:10])
    except (ValueError, TypeError):
        return []
    frequency = Counter(_history_key(row) for row in rows if isinstance(row, dict))
    eligible = []
    for row in rows:
        if not isinstance(row, dict) or frequency[_history_key(row)] != 1:
            continue
        try:
            past = date.fromisoformat(str(row.get('race_date') or '')[:10])
        except (ValueError, TypeError):
            continue
        if past >= target_date or row.get('scratched') is not False or row.get('result_status') != 'final':
            continue
        position = row.get('finishing_position')
        if type(position) is not int or position < 1:
            continue
        imported = parse_time(row.get('imported_at'))
        updated = parse_time(row.get('result_updated_at')) if row.get('result_updated_at') is not None else None
        if imported is None or imported > lock:
            continue
        if row.get('result_updated_at') is not None and (updated is None or updated > lock):
            continue
        eligible.append(row)
    return eligible


def counts(history, role, name, lock, race_date):
    """(starts, wins, top-three finishes), using eligible pre-lock history."""
    if role not in ('trainer', 'jockey') or not norm(name):
        return (0, 0, 0)
    matching = [row for row in _eligible_capture_history(history, lock, race_date)
                if norm(row.get(role)) == norm(name)]
    return (len(matching), sum(row['finishing_position'] == 1 for row in matching),
            sum(row['finishing_position'] <= 3 for row in matching))


def _abstain(reason):
    return None, reason


def capture(snapshot, historical_rows, now=None):
    """Deterministic, odds-free post-lock research receipt; no external writes.

    The receipt is explicitly *not at lock*, and does not certify the original
    snapshot source hash or absent result_updated_at historical vintages.
    """
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get('payload'), dict):
        return _abstain('INVALID_FROZEN_SNAPSHOT')
    payload = snapshot['payload']
    lock = parse_time(snapshot.get('created_at'))
    start = parse_time(snapshot.get('scheduled_start_utc'))
    payload_start = parse_time(payload.get('scheduled_start_utc'))
    received = parse_time((payload.get('source_times') or {}).get('form_response_received_utc'))
    now = parse_time(now if now is not None else datetime.now(timezone.utc))
    if not all((lock, start, payload_start, received, now)) or start != payload_start:
        return _abstain('INVALID_CAPTURE_TIMESTAMPS')
    if not (received <= lock <= now < start):
        return _abstain('NOT_PROVABLY_POST_LOCK_PRE_START')
    target_day = str(snapshot.get('race_date') or '')[:10]
    try:
        date.fromisoformat(target_day)
    except ValueError:
        return _abstain('INVALID_RACE_DATE')
    stage = payload.get('stage291')
    if not isinstance(stage, dict) or stage.get('full_field_comparison_available') is not True:
        return _abstain('NO_FROZEN_COMPLETE_STAGE291')
    baseline = payload.get('rankings')
    challenger = stage.get('ranking_entries')
    if not isinstance(baseline, list) or not isinstance(challenger, list) or len(baseline) < 2 or len(baseline) != len(challenger):
        return _abstain('INCOMPLETE_FROZEN_FIELD')
    if any(not isinstance(x, dict) or not norm(x.get('horse')) or type(x.get('rank')) is not int for x in baseline):
        return _abstain('INCOMPLETE_FROZEN_FIELD')
    base_names = [norm(x['horse']) for x in baseline]
    chal_names = [norm(x.get('horse')) for x in challenger if isinstance(x, dict)]
    if len(set(base_names)) != len(base_names):
        return _abstain('DUPLICATE_FROZEN_RUNNER')
    if len(chal_names) != len(challenger) or len(set(chal_names)) != len(chal_names) or set(chal_names) != set(base_names):
        return _abstain('INCOMPLETE_FROZEN_FIELD')
    if any(type(x.get('challenger_rank')) is not int or type(x.get('challenger_points')) not in (int, float)
           for x in challenger):
        return _abstain('INCOMPLETE_FROZEN_FIELD')
    source = (payload.get('form_response_raw') or {}).get('runners')
    if not isinstance(source, list) or len(source) != len(baseline) or any(not isinstance(x, dict) for x in source):
        return _abstain('INCOMPLETE_SOURCE_RUNNERS')
    source_names = [norm(x.get('name')) for x in source]
    if any(not x for x in source_names) or len(set(source_names)) != len(source_names):
        return _abstain('DUPLICATE_SOURCE_RUNNER')
    if set(source_names) != set(base_names):
        return _abstain('SOURCE_RUNNER_FIELD_MISMATCH')
    if not isinstance(historical_rows, list):
        return _abstain('INVALID_HISTORY')
    eligible = _eligible_capture_history(historical_rows, lock, target_day)
    base_rate = (sum(x['finishing_position'] == 1 for x in eligible) / len(eligible)) if eligible else None
    source_by_name = {norm(x['name']): x for x in source}
    challenger_by_name = {norm(x['horse']): x for x in challenger}
    evidence = []
    prepared = []
    for runner in baseline:
        key = norm(runner['horse'])
        connection = source_by_name[key]
        role_signals = {}
        entry = {'horse': runner['horse'], 'horse_key': key,
                 'trainer': connection.get('trainer'), 'jockey': connection.get('jockey')}
        for role in ('trainer', 'jockey'):
            n, wins, places = counts(historical_rows, role, connection.get(role), lock, target_day)
            signal = None
            if n >= MIN_OBSERVATIONS and base_rate is not None:
                posterior = _posterior(wins, n, base_rate)
                signal = round(max(-MAX_ADJUSTMENT, min(MAX_ADJUSTMENT,
                                   (posterior - base_rate) * min(1.0, n / PRIOR_STARTS))), 8)
            entry[role + '_starts'] = n
            entry[role + '_wins'] = wins
            entry[role + '_places'] = places
            entry[role + '_signal'] = signal
            role_signals[role] = signal or 0.0
        evidence.append(entry)
        prepared.append((runner, challenger_by_name[key], role_signals))
    rankings = {}
    # Rank-only ordering for baseline: never manufacture a baseline score.
    rankings['baseline'] = [{'horse': r['horse'], 'horse_key': norm(r['horse']), 'rank': r['rank']}
                            for r, _, _ in sorted(prepared, key=lambda x: (x[0]['rank'], norm(x[0]['horse'])))]
    for mode in ('trainer', 'jockey', 'combined'):
        rows = []
        for r, ch, signals in prepared:
            overlay = ((signals['trainer'] if mode in ('trainer', 'combined') else 0)
                       + (signals['jockey'] if mode in ('jockey', 'combined') else 0))
            score = float(ch['challenger_points']) + P49_FACTOR * overlay
            rows.append({'horse': r['horse'], 'horse_key': norm(r['horse']),
                         'challenger_rank': ch['challenger_rank'],
                         'challenger_points': ch['challenger_points'],
                         'research_score': round(score, 8)})
        rows.sort(key=lambda x: (-x['research_score'], x['challenger_rank'], x['horse_key']))
        for rank, row in enumerate(rows, 1):
            row['rank'] = rank
        rankings[mode] = rows
    receipt = {'version': VERSION, 'capture_class': 'POST_LOCK_PRE_START_RESEARCH_NOT_AT_LOCK',
               'status': 'RESEARCH_ONLY', 'batch_id': str(snapshot.get('batch_id') or ''),
               'race_date': target_day, 'track': snapshot.get('track'),
               'race_number': snapshot.get('race_number'), 'lock_utc': lock.isoformat(),
               'capture_utc': now.isoformat(), 'scheduled_start_utc': start.isoformat(),
               'payload_sha256': snapshot.get('payload_sha256'),
               'source_hash_independently_verified': False,
               'results_vintage_independently_certified': False,
               'historical_vintage_policy': 'PRELOCK_IMPORTED; LAST_UPDATE_CHECKED_WHEN_AVAILABLE',
               'p49_factor': P49_FACTOR, 'p49_factor_validated': False,
               'rankings': rankings, 'connection_evidence': evidence,
               'eligible_history_rows': len(eligible),
               'odds_used_in_ranking': False, 'promotion_approved': False,
               'calibrated_probabilities': False, 'production_model_unchanged': True,
               'database_writes': 0}
    receipt['capture_sha256'] = digest(receipt)
    return receipt, None
