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


def read_receipts(directory, start, now):
    outcomes = {}
    receipts = {}
    for name, filename in PROVIDER_RECEIPTS.items():
        path = directory / (filename + '.json')
        try:
            data = json.loads(path.read_bytes())
        except FileNotFoundError:
            continue
        except (OSError, ValueError):
            outcomes[name] = 'invalid_receipt'
            continue
        if not isinstance(data, dict) or data.get('provider') != filename:
            outcomes[name] = 'invalid_receipt'
            continue
        if not in_run(data.get('attempted_at'), start, now):
            outcomes[name] = 'stale_receipt'
            continue
        result = data.get('result')
        receipts[name] = result
        if result not in ('updated', 'unchanged'):
            outcomes[name] = 'failure'
        elif name in AUXILIARY_PROVIDERS:
            outcomes[name] = 'success'
        else:
            changes = data.get('validated_changes')
            current = changes.get('changed_current_player_records') if isinstance(changes, dict) else None
            outcomes[name] = 'updated' if result == 'updated' and type(current) is int and current > 0 else 'unchanged'
    return outcomes, receipts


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
        completed = instant(step.get('completed_at'))
        if (step.get('name') == name and step.get('conclusion') == 'success'
                and completed is not None and earliest <= completed <= latest):
            return completed
    return None


def validated_receipt_stamp(report, now):
    if not isinstance(report, dict) or report.get('status') not in ('full', 'partial'):
        return None
    stamp = instant(report.get('as_of'))
    if (stamp is None or stamp.astimezone(MOSCOW).date() != now.astimezone(MOSCOW).date()
            or stamp > now + timedelta(minutes=5)):
        return None
    updated = report.get('updated_current_sources')
    providers = report.get('providers')
    if not isinstance(updated, list) or not isinstance(providers, dict):
        return None
    if any(name in updated and isinstance(providers.get(name), dict)
           and providers[name].get('verified_current_retrieval') is True
           and providers[name].get('validated_statistics_changed') is True
           for name in PLAYER_PROVIDERS + FALLBACK_PROVIDERS):
        return stamp
    return None


def published_today(report, now, lookup=github_actions_json):
    stamp = validated_receipt_stamp(report, now)
    if stamp is None:
        return False
    try:
        jobs = workflow_jobs(report.get('run_id'), report.get('run_attempt'), lookup)
        for job in jobs:
            if job.get('name') != 'deploy' or job.get('conclusion') != 'success':
                continue
            completed = step_completed(job, 'Publish site', stamp, now + timedelta(minutes=5))
            if completed and completed.astimezone(MOSCOW).date() == now.astimezone(MOSCOW).date():
                return True
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return False


def snapshot_digests():
    paths = [DATA / (name + suffix) for name in PLAYER_SNAPSHOTS for suffix in ('.json', '.json.gz')]
    return {path.name: sha256(path.read_bytes()).hexdigest() for path in paths if path.is_file()}


def recoverable_publication(previous, baseline_digests, start, now, lookup=github_actions_json):
    """Reuse a validated, already persisted update if its Pages deployment failed."""
    stamp = validated_receipt_stamp(previous, now)
    if (stamp is None or stamp >= start or not baseline_digests
            or previous.get('snapshot_sha256') != baseline_digests):
        return False
    try:
        jobs = workflow_jobs(previous.get('run_id'), previous.get('run_attempt'), lookup)
        if any(job.get('name') == 'deploy' and (
                job.get('conclusion') is None
                or step_completed(job, 'Publish site', stamp, start)) for job in jobs):
            return False
        return any(job.get('name') == 'build'
                   and step_completed(job, 'Persist the complete verified data update', stamp, start)
                   for job in jobs)
    except (OSError, ValueError, TypeError, AttributeError):
        return False


def check_scheduled_run():
    now = datetime.now(timezone.utc)
    receipt = None
    request = Request(f'{PUBLIC_RECEIPT}?scheduled_check={int(now.timestamp())}', headers={
        'Accept': 'application/json', 'Cache-Control': 'no-cache', 'User-Agent': 'TransferLab scheduled refresh',
    })
    try:
        with urlopen(request, timeout=18) as response:
            payload = response.read(65537)
        if len(payload) <= 65536:
            receipt = json.loads(payload)
    except (OSError, ValueError):
        # Unavailable and invalid receipts both leave the scheduled run due.
        pass
    due = not published_today(receipt, now)
    if output := os.environ.get('GITHUB_OUTPUT'):
        with Path(output).open('a', encoding='utf-8') as stream:
            stream.write(f"refresh_due={'true' if due else 'false'}\n")
    print('Scheduled refresh due' if due else 'A verified refresh is already published today')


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
        for provider, attempted, changed in (
            ('pitch', today, 0), ('pl', (start - timedelta(days=1)).isoformat(), 9), ('asa', today, 2),
        ):
            (root / (provider + '.json')).write_text(json.dumps({
                'provider': provider, 'attempted_at': attempted, 'result': 'updated',
                'validated_changes': {'changed_current_player_records': changed},
            }), encoding='utf-8')
        (root / 'api.json').write_text('invalid', encoding='utf-8')
        states, results = read_receipts(root, start, now)
        assert states == {'pitchapi': 'unchanged', 'premier_league': 'stale_receipt',
                          'api_football': 'invalid_receipt', 'asa_mls': 'updated'}
        assert results == {'pitchapi': 'updated', 'asa_mls': 'updated'}
    receipt = {'status': 'partial', 'as_of': today, 'run_id': 123, 'run_attempt': 2,
               'updated_current_sources': ['pitchapi'],
               'providers': {'pitchapi': {'verified_current_retrieval': True, 'validated_statistics_changed': True}}}
    attempt = {'id': 123, 'run_attempt': 2, 'path': '.github/workflows/pages.yml', 'head_branch': 'main'}
    deployment = {'name': 'deploy', 'run_id': 123, 'conclusion': 'success', 'steps': [
        {'name': 'Publish site', 'conclusion': 'success', 'completed_at': today},
    ]}

    def lookup(path):
        if path == 'runs/123/attempts/2':
            return attempt
        assert path == 'runs/123/attempts/2/jobs?per_page=100'
        return {'jobs': [deployment]}

    assert published_today(receipt, now, lookup)
    assert not published_today(dict(receipt, status='unchanged'), now, lookup)
    assert not published_today(dict(receipt, updated_current_sources=[]), now, lookup)
    assert not published_today(dict(receipt, run_id=None), now, lookup)
    assert not published_today(dict(receipt, as_of=(now - timedelta(days=1)).isoformat()), now, lookup)
    assert not published_today(dict(receipt, as_of=(now + timedelta(minutes=10)).isoformat()), now, lookup)
    assert not published_today(dict(receipt, providers={}), now, lookup)
    assert not published_today(None, now, lookup)
    deployment['conclusion'] = 'skipped'
    assert not published_today(receipt, now, lookup)
    deployment['conclusion'] = 'success'
    deployment['steps'][0]['conclusion'] = 'failure'
    assert not published_today(receipt, now, lookup)
    deployment['steps'][0]['conclusion'] = 'success'
    attempt['head_branch'] = 'pilot'
    assert not published_today(receipt, now, lookup)

    def unavailable(_):
        raise OSError('GitHub unavailable')

    assert not published_today(receipt, now, unavailable)
    earlier = now - timedelta(hours=2)
    previous = dict(receipt, as_of=earlier.isoformat(), snapshot_sha256={'pitchapi.json.gz': 'snapshot-a'})
    before = {'pitchapi.json.gz': 'snapshot-a'}
    saved = {'name': 'build', 'run_id': 123, 'conclusion': 'success', 'steps': [{
        'name': 'Persist the complete verified data update', 'conclusion': 'success', 'completed_at': earlier.isoformat(),
    }]}
    attempt['head_branch'] = 'main'
    deployment['steps'][0]['completed_at'] = earlier.isoformat()

    def recovery_lookup(path):
        return attempt if path == 'runs/123/attempts/2' else {'jobs': [saved, deployment]}

    assert not recoverable_publication(previous, before, start, now, recovery_lookup)
    deployment['conclusion'] = 'failure'
    deployment['steps'][0]['conclusion'] = 'failure'
    assert recoverable_publication(previous, before, start, now, recovery_lookup)
    assert not recoverable_publication(previous, {'pitchapi.json.gz': 'different'}, start, now, recovery_lookup)
    assert not recoverable_publication(dict(previous, updated_current_sources=[]), before, start, now, recovery_lookup)
    assert not recoverable_publication(previous, before, start, now, unavailable)
    saved['steps'][0]['conclusion'] = 'failure'
    assert not recoverable_publication(previous, before, start, now, recovery_lookup)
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
    outcomes, receipts = read_receipts(args.provider_reports, start, now)
    report = classify(snapshots, outcomes, start, now)
    if not report['updated_current_sources'] and not snapshot_errors and args.baseline_snapshot:
        try:
            previous = json.loads((DATA / 'refresh_status.json').read_bytes())
            baseline = json.loads(args.baseline_snapshot.read_bytes())
        except (OSError, ValueError):
            previous, baseline = None, None
        if recoverable_publication(previous, baseline, start, now):
            report = dict(previous, publication_recovery={
                'run_id': previous['run_id'], 'run_attempt': previous['run_attempt'],
            })
    report['snapshot_sha256'] = snapshot_digests()
    for variable, key in (('GITHUB_RUN_ID', 'run_id'), ('GITHUB_RUN_ATTEMPT', 'run_attempt')):
        raw = os.environ.get(variable, '')
        report[key] = int(raw) if raw.isascii() and raw.isdigit() else None
    report['provider_results'] = receipts
    report['snapshot_errors'] = snapshot_errors
    report['refresh_started_at'] = start.isoformat()
    body = json.dumps(report, ensure_ascii=False, indent=2) + '\n'
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(body, encoding='utf-8')
    if output := os.environ.get('GITHUB_OUTPUT'):
        with Path(output).open('a', encoding='utf-8') as stream:
            changed = bool(report['updated_current_sources'])
            stream.write(f"statistics_changed={'true' if changed else 'false'}\n")
    if summary := os.environ.get('GITHUB_STEP_SUMMARY'):
        with Path(summary).open('a', encoding='utf-8') as stream:
            stream.write('### TransferLab data refresh\n\n```json\n' + body + '```\n')
    print(body)
    if report['status'] == 'failed':
        parser.exit(2, 'No current player data verified. Retaining the last published site.\n')
    if report['status'] == 'unchanged':
        print('Current data was checked. No verified change in player statistics.')
    if report['status'] == 'partial':
        print('::warning::Some sources could not refresh. The last verified data from those sources is retained.')


if __name__ == '__main__':
    main()
