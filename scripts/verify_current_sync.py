#!/usr/bin/env python3
"""Classify a daily refresh using evidence retrieved by this Actions run."""
from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'
PUBLIC_RECEIPT = 'https://gosha-tech.github.io/transferlab/data/refresh_status.json'
PLAYER_PROVIDERS = ('pitchapi', 'premier_league', 'api_football')
AUXILIARY_PROVIDERS = ('fixtures', 'photos', 'contracts', 'lineups')
FALLBACK_PROVIDERS = ('asa_mls',)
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
        outcomes[name] = 'success' if result in ('updated', 'unchanged') else 'failure'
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
    live_ok = (in_run(live.get('updated_at'), start, now) and
               live.get('season_year') == year and bool(live.get('updated_competitions')))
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
    for name, ok in zip(PLAYER_PROVIDERS + FALLBACK_PROVIDERS, (pitch_ok, pl_ok, live_ok, asa_ok)):
        rows[name]['step_outcome'] = outcomes.get(name, 'not_run')
        rows[name]['verified_current_retrieval'] = bool(ok and outcomes.get(name) == 'success')
        if rows[name]['verified_current_retrieval']:
            verified.append(name)
    auxiliary = {name: outcomes.get(name, 'not_run') for name in AUXILIARY_PROVIDERS}
    all_verified = (all(name in verified for name in PLAYER_PROVIDERS) and live.get('status') == 'full' and
                    not pitch.get('backfill_incomplete') and
                    all(state == 'success' for state in auxiliary.values()) and
                    not any(row.get('reported_errors') for row in rows.values()))
    return {'schema_version': 1, 'as_of': now.isoformat(), 'season': season,
            'status': 'full' if all_verified else 'partial' if verified else 'failed',
            'verified_current_sources': verified, 'providers': rows, 'auxiliary_steps': auxiliary}


def published_today(report, now):
    if not isinstance(report, dict) or report.get('status') not in ('full', 'partial'):
        return False
    stamp = instant(report.get('as_of'))
    if stamp is None:
        return False
    if stamp.astimezone(timezone.utc).date() != now.date() or stamp > now + timedelta(minutes=5):
        return False
    verified = report.get('verified_current_sources')
    providers = report.get('providers')
    if not isinstance(verified, list) or not isinstance(providers, dict):
        return False
    return any(name in verified and isinstance(providers.get(name), dict)
               and providers[name].get('verified_current_retrieval') is True
               for name in PLAYER_PROVIDERS + FALLBACK_PROVIDERS)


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
    outcomes = dict.fromkeys(PLAYER_PROVIDERS + AUXILIARY_PROVIDERS, 'success')
    data = {'pitchapi': pitch, 'premier_league': pl, 'api_football': live}
    assert classify(data, outcomes, start, now)['status'] == 'full'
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
    fallback = classify(data, {**denied, 'asa_mls': 'success'}, start, now)
    assert fallback['status'] == 'partial' and fallback['verified_current_sources'] == ['asa_mls']
    data['asa_mls']['updated_at'] = (start - timedelta(days=1)).isoformat()
    assert classify(data, {**denied, 'asa_mls': 'success'}, start, now)['status'] == 'failed'
    from tempfile import TemporaryDirectory
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        for provider, attempted in (('pitch', today), ('pl', (start - timedelta(days=1)).isoformat())):
            (root / (provider + '.json')).write_text(json.dumps({
                'provider': provider, 'attempted_at': attempted, 'result': 'unchanged'}), encoding='utf-8')
        (root / 'api.json').write_text('invalid', encoding='utf-8')
        states, results = read_receipts(root, start, now)
        assert states == {'pitchapi': 'success', 'premier_league': 'stale_receipt',
                          'api_football': 'invalid_receipt'}
        assert results == {'pitchapi': 'unchanged'}
    receipt = {'status': 'partial', 'as_of': today,
               'verified_current_sources': ['pitchapi'],
               'providers': {'pitchapi': {'verified_current_retrieval': True}}}
    assert published_today(receipt, now)
    assert not published_today(dict(receipt, as_of=(now - timedelta(days=1)).isoformat()), now)
    assert not published_today(dict(receipt, as_of=(now + timedelta(minutes=10)).isoformat()), now)
    assert not published_today(dict(receipt, status='failed'), now)
    assert not published_today(dict(receipt, providers={}), now)
    assert not published_today(None, now)
    print('Daily freshness, dated receipts, scheduled deduplication and rollback checks PASS')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--self-test', action='store_true')
    parser.add_argument('--check-scheduled-run', action='store_true')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--provider-reports', type=Path)
    args = parser.parse_args()
    if args.self_test:
        selftest()
        return
    if args.check_scheduled_run:
        check_scheduled_run()
        return
    start = instant(os.environ.get('REFRESH_STARTED_AT'))
    if start is None or args.output is None or args.provider_reports is None:
        parser.error('REFRESH_STARTED_AT, --output and --provider-reports are required')
    from snapshot_storage import read_snapshot
    snapshots = {}
    snapshot_errors = {}
    for name, filename in zip(PLAYER_PROVIDERS + FALLBACK_PROVIDERS,
                              ('pitchapi', 'pl_current', 'live', 'asa_mls')):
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
        parser.exit(2, 'No current player data verified. Retaining the last published site.\n')
    if report['status'] == 'partial':
        print('::warning::Some sources could not refresh. The last verified data from those sources is retained.')


if __name__ == '__main__':
    main()
