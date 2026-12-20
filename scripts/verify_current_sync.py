#!/usr/bin/env python3
"""Classify a daily refresh using evidence retrieved by this Actions run."""
from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
from urllib.request import Request, build_opener, urlopen

from api_football import NoRedirect
from refresh_release import (MANIFEST, RECEIPT, json_bytes, positive_int, read_json, recovery_receipt,
                             release_binding, snapshot_digests)

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'
PUBLIC_RECEIPT = 'https://gosha-tech.github.io/transferlab/data/refresh_status.json'
ACTIONS_API = 'https://api.github.com/repos/gosha-tech/transferlab/actions'
MOSCOW = timezone(timedelta(hours=3))
PLAYER_PROVIDERS = ('pitchapi', 'premier_league', 'api_football')
AUXILIARY_PROVIDERS = ('fixtures', 'photos', 'contracts', 'lineups')
FALLBACK_PROVIDERS = ('asa_mls',)
PLAYER_SNAPSHOTS = ('pitchapi', 'pl_current', 'live', 'asa_mls')
PROVIDER_RECEIPTS = {
    'pitchapi': 'pitch', 'premier_league': 'pl', 'api_football': 'api',
    'asa_mls': 'asa', 'fixtures': 'free', 'photos': 'photos',
    'contracts': 'contracts', 'lineups': 'lineups',
}


SNAPSHOT_FOR = {
    'pitchapi': 'pitchapi.json.gz', 'lineups': 'pitchapi.json.gz', 'premier_league': 'pl_current.json',
    'api_football': 'live.json', 'asa_mls': 'asa_mls.json', 'photos': 'commons_photos.json',
    'contracts': 'contract_enrichment.json', 'fixtures': 'free_sources.json',
}


def instant(value):
    try:
        parsed = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def in_run(value, start, now):
    stamp = instant(value)
    return stamp is not None and start <= stamp <= now + timedelta(minutes=5)


def current_match(value, now):
    try:
        played = date.fromisoformat(str(value))
    except ValueError:
        return False
    return now.date() - timedelta(days=28) <= played <= now.date()


def asa_evidence(snapshot, start, now):
    season = (snapshot.get('seasons') or {}).get(str(now.year)) or {}
    fixtures = season.get('fixtures') or 0
    observed = season.get('fixtures_with_player_rows') or 0
    recent = [player['last_match_date'] for player in (season.get('players') or {}).values()
              if current_match(player.get('last_match_date'), now)
              and all(player.get('stats', {}).get(key) is not None
                      for key in ('matches', 'minutes', 'goals', 'assists'))
              and player['stats']['matches'] > 0 and player['stats']['minutes'] > 0]
    complete = (fixtures > 0 and .85 * fixtures <= observed <= fixtures and bool(recent))
    return {'snapshot_as_of': snapshot.get('updated_at'), 'fixtures': fixtures,
            'fixtures_with_player_rows': observed, 'recent_match_as_of': max(recent, default=None),
            'current_profiles': len(recent)}, (
                complete and snapshot.get('current_year') == str(now.year)
                and in_run(snapshot.get('updated_at'), start, now))


def read_receipts(directory, start, now, current_hashes):
    outcomes, accepted = {}, {}
    for name, filename in PROVIDER_RECEIPTS.items():
        try:
            data = read_json(directory / (filename + '.json'))
        except (OSError, ValueError):
            outcomes[name] = 'invalid_receipt'
            continue
        if data is None:
            continue
        if not isinstance(data, dict) or data.get('provider') != filename:
            outcomes[name] = 'invalid_receipt'
            continue
        if not in_run(data.get('attempted_at'), start, now):
            outcomes[name] = 'stale_receipt'
            continue
        accepted[name] = data

    for name, data in accepted.items():
        result = data.get('result')
        if result not in ('updated', 'unchanged'):
            outcomes[name] = 'failure'
            continue
        proof = data['snapshot'] if isinstance(data.get('snapshot'), dict) else {}
        expected = SNAPSHOT_FOR[name]
        actual = current_hashes.get(expected)
        bound = bool(actual and proof.get('file') == expected and proof.get('sha256') == actual)
        if name == 'pitchapi' and not bound:
            # Lineups may extend the same file after PitchAPI. Its own guard
            # revalidated the replacement, so require the exact chained hashes.
            lineup = accepted.get('lineups') or {}
            after = lineup['snapshot'] if isinstance(lineup.get('snapshot'), dict) else {}
            bound = bool(actual and proof.get('file') == after.get('file') == expected
                         and proof.get('sha256') and proof['sha256'] == after.get('previous_sha256')
                         and after.get('sha256') == actual
                         and lineup.get('result') in ('updated', 'unchanged')
                         and instant(data['attempted_at']) <= instant(lineup['attempted_at']))
        if not bound:
            outcomes[name] = 'snapshot_mismatch'
        elif name in AUXILIARY_PROVIDERS:
            outcomes[name] = 'success'
        else:
            changes = data.get('validated_changes')
            current = changes.get('changed_current_player_records') if isinstance(changes, dict) else None
            outcomes[name] = 'updated' if result == 'updated' and type(current) is int and current > 0 else 'unchanged'
    return outcomes, {name: data.get('result') for name, data in accepted.items()}


def classify(snapshots, outcomes, start, now):
    pitch = snapshots['pitchapi']
    pl = snapshots['premier_league']
    live = snapshots['api_football']
    published = instant(pl.get('published_at'))
    year = now.year - (now.month < 7)
    season = f'{year}/{(year + 1) % 100:02d}'
    pitch_ok = (in_run(pitch.get('current_retrieval_at'), start, now) and
                current_match(pitch.get('latest_current_match'), now) and
                bool(pitch.get('current_reports_verified')))
    pl_ok = (in_run(pl.get('retrieved_at'), start, now) and published is not None and
             -timedelta(minutes=5) <= now - published <= timedelta(days=7) and
             pl.get('season') == season and pl.get('matched_players', 0) >= 200 and
             any(row.get('season') == season and row.get('as_of') and
                 instant(row['as_of']) == published and (row['stats'].get('minutes') or 0) > 0
                 for row in (pl.get('players') or {}).values()))
    live_ok = in_run(live.get('updated_at'), start, now) and live.get('season_year') == year
    rows = {
        'pitchapi': {'snapshot_as_of': pitch.get('updated_at'),
                     'retrieved_at': pitch.get('current_retrieval_at'),
                     'recent_match_as_of': pitch.get('latest_current_match'),
                     'verified_match_reports': pitch.get('current_reports_verified'),
                     'changed_match_reports': pitch.get('current_reports_changed'),
                     'current_competitions': pitch.get('current_competitions_verified'),
                     'reported_errors': len(pitch.get('errors') or ()),
                     'backfill_incomplete': pitch.get('backfill_incomplete')},
        'premier_league': {'snapshot_as_of': pl.get('published_at'),
                          'retrieved_at': pl.get('retrieved_at'),
                          'matched_players': pl.get('matched_players'),
                          'source_export_advanced': pl.get('export_advanced')},
        'api_football': {'snapshot_as_of': live.get('updated_at'),
                         'updated_competitions': live.get('updated_competitions'),
                         'coverage': live.get('status'),
                         'reported_errors': len(live.get('errors') or ())},
    }
    rows['asa_mls'], asa_ok = asa_evidence(snapshots.get('asa_mls') or {}, start, now)
    verified = []
    updated = []
    for name, ok in zip(PLAYER_PROVIDERS + FALLBACK_PROVIDERS, (pitch_ok, pl_ok, live_ok, asa_ok)):
        state = outcomes.get(name, 'not_run')
        rows[name]['step_outcome'] = state
        rows[name]['verified_current_retrieval'] = bool(ok and state in ('updated', 'unchanged'))
        rows[name]['validated_statistics_changed'] = bool(ok and state == 'updated')
        if rows[name]['verified_current_retrieval']:
            verified.append(name)
        if rows[name]['validated_statistics_changed']:
            updated.append(name)
    auxiliary = {name: outcomes.get(name, 'not_run') for name in AUXILIARY_PROVIDERS}
    all_verified = (all(name in verified for name in PLAYER_PROVIDERS) and live.get('status') == 'full' and
                    not pitch.get('backfill_incomplete') and
                    all(state == 'success' for state in auxiliary.values()) and
                    not any(row.get('reported_errors') for row in rows.values()))
    status = 'full' if updated and all_verified else 'partial' if updated else 'unchanged' if verified else 'failed'
    return {'schema_version': 2, 'as_of': now.isoformat(), 'season': season,
            'status': status, 'updated_current_sources': updated,
            'verified_current_sources': verified, 'providers': rows, 'auxiliary_steps': auxiliary}


def github_actions_json(path):
    request = Request(f'{ACTIONS_API}/{path}', headers={
        'Accept': 'application/vnd.github+json', 'User-Agent': 'TransferLab scheduled refresh',
        'X-GitHub-Api-Version': '2022-11-28',
    })
    if token := os.environ.get('GITHUB_TOKEN'):
        request.add_unredirected_header('Authorization', 'Bearer ' + token)
    with build_opener(NoRedirect()).open(request, timeout=18) as response:
        body = response.read(2_000_001)
    if len(body) > 2_000_000:
        raise ValueError('Workflow evidence exceeds the maximum response size')
    result = json.loads(body)
    if not isinstance(result, dict):
        raise ValueError('Invalid workflow evidence')
    return result


def workflow_jobs(run_id, attempt, lookup):
    if type(run_id) is not int or run_id <= 0 or type(attempt) is not int or attempt <= 0:
        return ()
    run_path = f'runs/{run_id}/attempts/{attempt}'
    run = lookup(run_path)
    if (run.get('id') != run_id or run.get('run_attempt') != attempt or run.get('head_branch') != 'main'
            or run.get('path') != '.github/workflows/pages.yml'):
        return ()
    jobs = lookup(run_path + '/jobs?per_page=100').get('jobs')
    return tuple(job for job in jobs if isinstance(job, dict) and job.get('run_id') == run_id) if isinstance(jobs, list) else ()


def step_completed(job, name, earliest, latest):
    for step in job.get('steps') or ():
        if step.get('name') != name or step.get('conclusion') != 'success':
            continue
        completed = instant(step.get('completed_at'))
        if completed is None:
            continue
        # GitHub Actions can report whole seconds for a step that completed after a subsecond receipt.
        earliest_at_step_precision = earliest if completed.microsecond else earliest.replace(microsecond=0)
        if earliest_at_step_precision <= completed <= latest:
            return completed
    return None


def validated_receipt_stamp(report, now):
    if not isinstance(report, dict) or report.get('status') not in ('full', 'partial') or not release_binding(report):
        return None
    stamp = instant(report.get('as_of'))
    if (stamp is None or stamp.astimezone(MOSCOW).date() != now.astimezone(MOSCOW).date()
            or stamp > now + timedelta(minutes=5)):
        return None
    updated = report.get('updated_current_sources')
    providers = report.get('providers')
    if not isinstance(updated, list) or not isinstance(providers, dict):
        return None
    profiles = report.get('updated_profile_sources')
    if isinstance(profiles, dict) and any(type(profiles.get(name)) is int and profiles[name] > 0
                                          for name in ('photos', 'contracts')):
        return stamp
    if any(name in updated and isinstance(providers.get(name), dict)
           and providers[name].get('verified_current_retrieval') is True
           and providers[name].get('validated_statistics_changed') is True
           for name in PLAYER_PROVIDERS + FALLBACK_PROVIDERS):
        return stamp
    return None


def published_release(report, expected, manifest_digest, now, lookup):
    """Return the time of the authenticated deployment of this exact payload."""
    if not isinstance(report, dict) or not isinstance(expected, dict):
        return None
    binding = release_binding(expected)
    stamp = instant(expected.get('as_of'))
    if not binding or stamp is None or manifest_digest != binding['payload_sha256']:
        return None
    run_id, attempt = report.get('run_id'), report.get('run_attempt')
    try:
        if report == expected:
            job_name, step = 'build', 'Seal the validated Pages payload'
        elif (report == recovery_receipt(expected, run_id, attempt)
              and (run_id, attempt) != (expected.get('run_id'), expected.get('run_attempt'))):
            job_name, step = 'restore', 'Verify the saved Pages artifact'
        else:
            return None
        jobs = workflow_jobs(run_id, attempt, lookup)
        latest = now + timedelta(minutes=5)
        if any(job.get('name') == job_name and job.get('conclusion') == 'success'
               and step_completed(job, step, stamp, latest) for job in jobs):
            for job in jobs:
                if job.get('name') == 'deploy' and job.get('conclusion') == 'success':
                    return step_completed(job, 'Publish site', stamp, latest)
    except (OSError, ValueError, TypeError, AttributeError, KeyError):
        pass
    return None


def published_today(report, now, lookup=github_actions_json, *, expected=None, manifest_digest=None):
    if not validated_receipt_stamp(expected, now):
        return False
    completed = published_release(report, expected, manifest_digest, now, lookup)
    return bool(completed and completed.astimezone(MOSCOW).date() == now.astimezone(MOSCOW).date())


def recoverable_publication(previous, now, lookup=github_actions_json):
    """Identify an immutable Pages artifact left by a failed deployment."""
    if (not isinstance(previous, dict) or not release_binding(previous)
            or previous.get('status') not in ('build', 'full', 'partial')
            or previous.get('publication_recovery') is not None):
        return None
    stamp = instant(previous.get('as_of'))
    if stamp is None or not timedelta(0) <= now-stamp < timedelta(days=7):
        return None
    origin = previous.get('run_id'), previous.get('run_attempt')
    if not all(positive_int(part) for part in origin):
        return None
    try:
        jobs = workflow_jobs(*origin, lookup)
        stored = any(job.get('name') == 'build' and job.get('conclusion') == 'success'
                     and step_completed(job, 'Seal the validated Pages payload', stamp, now)
                     and step_completed(job, 'Persist the complete verified data update', stamp, now)
                     for job in jobs)
        failed = any(job.get('name') == 'deploy' and
                     job.get('conclusion') in ('failure', 'cancelled', 'timed_out') for job in jobs)
        if stored and failed:
            return origin
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return None


def scheduled_plan(expected, report, manifest_digest, now, lookup=github_actions_json, *, can_skip=True):
    completed = published_release(report, expected, manifest_digest, now, lookup)
    if completed:
        if (can_skip and validated_receipt_stamp(expected, now)
                and completed.astimezone(MOSCOW).date() == now.astimezone(MOSCOW).date()):
            return 'skip', None
        return 'import', None
    origin = recoverable_publication(expected, now, lookup)
    return ('restore', origin) if origin else ('import', None)


def check_scheduled_run():
    now = datetime.now(timezone.utc)

    def public_file(url):
        request = Request(f'{url}?scheduled_check={int(now.timestamp())}', headers={
            'Accept': 'application/json', 'Cache-Control': 'no-cache', 'User-Agent': 'TransferLab scheduled refresh',
        })
        with urlopen(request, timeout=18) as response:
            payload = response.read(262145)
        if len(payload) > 262144:
            raise ValueError('Public refresh evidence too large')
        return payload

    try:
        expected = read_json(ROOT/RECEIPT)
    except (OSError, ValueError):
        expected = None
    receipt = manifest = None
    if isinstance(expected, dict) and release_binding(expected):
        try:
            receipt = json.loads(public_file(PUBLIC_RECEIPT))
            manifest = sha256(public_file(PUBLIC_RECEIPT.removesuffix(RECEIPT) + MANIFEST)).hexdigest()
        except (OSError, ValueError):
            pass
    mode, origin = scheduled_plan(
        expected, receipt, manifest, now, can_skip=os.environ.get('GITHUB_EVENT_NAME') == 'schedule')
    if output := os.environ.get('GITHUB_OUTPUT'):
        with Path(output).open('a', encoding='utf-8') as stream:
            print(f'mode={mode}', file=stream)
            if origin:
                print(f'origin_run={origin[0]}\norigin_attempt={origin[1]}', file=stream)
    print({'skip': 'A verified refresh is already published today',
           'import': 'No eligible pending Pages artifact; normal import validation required',
           'restore': 'A validated Pages artifact is pending; recover it before importing'}[mode])


def selftest():
    now = datetime(2026, 12, 8, 20, 20, tzinfo=timezone.utc)
    start = now - timedelta(hours=1)
    today = now.isoformat()
    pitch = {'updated_at': today, 'current_retrieval_at': today, 'current_reports_verified': 3,
             'latest_current_match': '2026-12-07'}
    pl = {'retrieved_at': today, 'published_at': '2026-12-06T10:00:00',
          'season': '2026/27', 'matched_players': 250,
          'players': {'p': {'season': '2026/27', 'as_of':'2026-12-06T10:00:00',
                            'stats': {'minutes': 200}}}}
    live = {'updated_at': today, 'season_year': 2026, 'updated_competitions': [39], 'status': 'full'}
    outcomes = {**dict.fromkeys(PLAYER_PROVIDERS, 'updated'), **dict.fromkeys(AUXILIARY_PROVIDERS, 'success')}
    data = {'pitchapi': pitch, 'premier_league': pl, 'api_football': live}
    assert classify(data, outcomes, start, now)['status'] == 'full'
    unchanged = classify(data, dict.fromkeys(PLAYER_PROVIDERS, 'unchanged'), start, now)
    assert unchanged['status'] == 'unchanged' and not unchanged['updated_current_sources']
    denied = {**outcomes, 'api_football': 'failure'}
    assert classify(data, denied, start, now)['status'] == 'partial'
    pl_only = classify(data, {**denied, 'pitchapi': 'failure'}, start, now)
    assert pl_only['verified_current_sources'] == ['premier_league']
    data['pitchapi']['latest_current_match'] = '2026-10-01'
    data['premier_league']['published_at'] = '2026-11-30T10:00:00'
    assert classify(data, denied, start, now)['status'] == 'failed'
    assert classify(data, outcomes, now + timedelta(seconds=1), now)['status'] == 'failed'
    data['asa_mls'] = {'updated_at': today, 'current_year': '2026', 'seasons': {
        '2026': {'fixtures': 10, 'fixtures_with_player_rows': 10, 'players': {
            'p': {'last_match_date': '2026-12-05', 'stats': {
                'matches': 2, 'minutes': 81, 'goals': 0, 'assists': 0}}}}}}
    fallback = classify(data, {**denied, 'asa_mls': 'updated'}, start, now)
    assert fallback['status'] == 'partial' and fallback['verified_current_sources'] == ['asa_mls']
    data['asa_mls']['updated_at'] = (start - timedelta(days=1)).isoformat()
    assert classify(data, {**denied, 'asa_mls': 'updated'}, start, now)['status'] == 'failed'
    from tempfile import TemporaryDirectory
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        current_hashes = {'pitchapi.json.gz': 'p2', 'asa_mls.json': 'a1', 'pl_current.json': 'l1'}
        for provider, attempted, changed, file, digest in (
            ('pitch', today, 0, 'pitchapi.json.gz', 'p1'),
            ('pl', (start - timedelta(days=1)).isoformat(), 9, 'pl_current.json', 'l1'),
            ('asa', today, 2, 'asa_mls.json', 'a1'),
            ('lineups', today, 0, 'pitchapi.json.gz', 'p2'),
        ):
            (root / (provider + '.json')).write_text(json.dumps({
                'provider': provider, 'attempted_at': attempted, 'result': 'updated',
                'validated_changes': {'changed_current_player_records': changed},
                'snapshot': {'file':file,'sha256':digest,'previous_sha256':'p1' if provider=='lineups' else None},
            }), encoding='utf-8')
        (root / 'api.json').write_text('invalid', encoding='utf-8')
        states, results = read_receipts(root, start, now, current_hashes)
        assert states == {'pitchapi': 'unchanged', 'premier_league': 'stale_receipt',
                          'api_football': 'invalid_receipt', 'asa_mls': 'updated', 'lineups':'success'}
        assert results == {'pitchapi': 'updated', 'asa_mls': 'updated', 'lineups':'updated'}
        tampered = {**current_hashes, 'asa_mls.json': 'bogus', 'pitchapi.json.gz': 'p3'}
        states, _ = read_receipts(root, start, now, tampered)
        assert states['asa_mls'] == states['pitchapi'] == states['lineups'] == 'snapshot_mismatch'
    snapshots = {'pitchapi.json.gz': 'snapshot-a'}
    payload = 'b'*64
    receipt = {'schema_version':3, 'status': 'partial', 'as_of': today, 'run_id': 123, 'run_attempt': 2,
               'snapshot_sha256': snapshots, 'publication': {
                   'snapshot_sha256':sha256(json_bytes(snapshots)).hexdigest(), 'payload_sha256':payload},
               'updated_current_sources': ['pitchapi'],
               'providers': {'pitchapi': {'verified_current_retrieval': True, 'validated_statistics_changed': True}}}
    attempt = {'id': 123, 'run_attempt': 2, 'path': '.github/workflows/pages.yml', 'head_branch': 'main'}
    deployment = {'name': 'deploy', 'run_id': 123, 'conclusion': 'success', 'steps': [
        {'name': 'Publish site', 'conclusion': 'success', 'completed_at': today},
    ]}
    sealed = {'name': 'Seal the validated Pages payload', 'conclusion': 'success', 'completed_at': today}
    saved = {'name': 'build', 'run_id': 123, 'conclusion': 'success', 'steps': [sealed]}

    def lookup(path):
        if path == 'runs/123/attempts/2':
            return attempt
        assert path == 'runs/123/attempts/2/jobs?per_page=100'
        return {'jobs': [saved, deployment]}

    def is_published(report, digest=payload, expected=receipt):
        return published_today(report, now, lookup, expected=expected, manifest_digest=digest)

    assert is_published(receipt)
    assert not is_published(receipt, digest='other payload')
    assert not is_published(receipt, expected=None)
    assert not is_published(dict(receipt, status='unchanged'))
    assert not is_published(dict(receipt, updated_current_sources=[]))
    assert not is_published(dict(receipt, run_id=None))
    assert not is_published(dict(receipt, as_of=(now - timedelta(days=1)).isoformat()))
    assert not is_published(dict(receipt, as_of=(now + timedelta(minutes=10)).isoformat()))
    assert not is_published(dict(receipt, providers={}))
    assert not is_published(None)
    deployment['conclusion'] = 'skipped'
    assert not is_published(receipt)
    deployment['conclusion'] = 'success'
    deployment['steps'][0]['conclusion'] = 'failure'
    assert not is_published(receipt)
    deployment['steps'][0]['conclusion'] = 'success'
    attempt['head_branch'] = 'pilot'
    assert not is_published(receipt)

    def unavailable(_):
        raise OSError('GitHub unavailable')

    assert not published_today(receipt, now, unavailable, expected=receipt, manifest_digest=payload)
    earlier = now - timedelta(hours=2)
    previous = dict(receipt, as_of=earlier.replace(microsecond=532257).isoformat())
    saved['steps'].append({'name': 'Persist the complete verified data update', 'conclusion': 'success',
                           'completed_at': earlier.isoformat()})
    sealed['completed_at'] = earlier.isoformat()
    attempt['head_branch'] = 'main'
    deployment['steps'][0]['completed_at'] = earlier.isoformat()
    assert not recoverable_publication(previous, now, lookup)
    deployment['conclusion'] = 'failure'
    deployment['steps'][0]['conclusion'] = 'failure'
    assert recoverable_publication(previous, now, lookup) == (123, 2)
    assert scheduled_plan(previous, None, None, now, lookup) == ('restore', (123, 2))
    sealed['completed_at'] = (earlier - timedelta(seconds=1)).isoformat()
    assert not recoverable_publication(previous, now, lookup)
    sealed['completed_at'] = earlier.replace(microsecond=500000).isoformat()
    assert not recoverable_publication(previous, now, lookup)
    sealed['completed_at'] = earlier.isoformat()
    assert not recoverable_publication(previous, now, unavailable)
    assert not recoverable_publication(previous, now+timedelta(days=7), lookup)
    assert not recoverable_publication({**previous, 'publication': {}}, now, lookup)
    sealed['conclusion'] = 'failure'
    assert not recoverable_publication(previous, now, lookup)
    print('Dates, substantive evidence, scheduled deduplication and recovery of unpublished data PASS')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--self-test', action='store_true')
    parser.add_argument('--check-scheduled-run', action='store_true')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--provider-reports', type=Path)
    parser.add_argument('--capture-baseline', type=Path)
    parser.add_argument('--baseline-snapshot', type=Path)
    args = parser.parse_args()
    if args.self_test:
        selftest()
        return
    if args.check_scheduled_run:
        check_scheduled_run()
        return
    if args.capture_baseline:
        args.capture_baseline.write_text(json.dumps(snapshot_digests(), sort_keys=True) + '\n', encoding='utf-8')
        return
    start = instant(os.environ.get('REFRESH_STARTED_AT'))
    if start is None or args.output is None or args.provider_reports is None:
        parser.error('REFRESH_STARTED_AT, --output and --provider-reports are required')
    from snapshot_storage import read_snapshot
    snapshots = {}
    snapshot_errors = {}
    for name, filename in zip(PLAYER_PROVIDERS + FALLBACK_PROVIDERS,
                              PLAYER_SNAPSHOTS):
        path = DATA / (filename + '.json')
        try:
            snapshots[name] = read_snapshot(path)
        except FileNotFoundError:
            snapshots[name] = {}
        except (OSError, EOFError, ValueError) as error:
            snapshots[name] = {}
            snapshot_errors[name] = type(error).__name__
    now = datetime.now(timezone.utc)
    hashes = snapshot_digests()
    outcomes, receipts = read_receipts(args.provider_reports, start, now, hashes)
    baseline = read_json(args.baseline_snapshot, {}) if args.baseline_snapshot else {}
    checked = {SNAPSHOT_FOR[name] for name, state in outcomes.items() if state in ('updated', 'unchanged', 'success')}
    unaccounted = {file for file in SNAPSHOT_FOR.values() if args.baseline_snapshot
                   and baseline.get(file) != hashes.get(file) and file not in checked}
    if 'snapshot_mismatch' in outcomes.values() or unaccounted:
        parser.exit(2, 'An imported snapshot changed after verification. Rerun the refresh.\n')
    report = classify(snapshots, outcomes, start, now)
    report['snapshot_sha256'] = hashes
    report['verified_snapshot_sources'] = [name for name, state in outcomes.items()
                                           if state in ('updated', 'unchanged', 'success')]
    for variable, key in (('GITHUB_RUN_ID', 'run_id'), ('GITHUB_RUN_ATTEMPT', 'run_attempt')):
        raw = os.environ.get(variable, '')
        report[key] = int(raw) if raw.isascii() and raw.isdigit() else None
    report['provider_results'] = receipts
    report['snapshot_errors'] = snapshot_errors
    report['refresh_started_at'] = start.isoformat()
    body = json.dumps(report, ensure_ascii=False, indent=2) + '\n'
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(body, encoding='utf-8')
    if summary := os.environ.get('GITHUB_STEP_SUMMARY'):
        with Path(summary).open('a', encoding='utf-8') as stream:
            stream.write('### TransferLab data refresh\n\n```json\n' + body + '```\n')
    print(body)
    if report['status'] == 'failed':
        print('No current player data verified. Evaluating any separately verified profile changes.')
    if report['status'] == 'unchanged':
        print('Current data was checked. No verified change in player statistics.')
    if report['status'] == 'partial':
        print('::warning::Some sources could not refresh. The last verified data from those sources is retained.')


if __name__ == '__main__':
    main()
