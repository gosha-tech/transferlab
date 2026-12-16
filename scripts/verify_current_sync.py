#!/usr/bin/env python3
"""Classify a daily refresh using evidence retrieved by this Actions run."""
from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'
PLAYER_PROVIDERS = ('pitchapi', 'premier_league', 'api_football')
AUXILIARY_PROVIDERS = ('fixtures', 'photos', 'contracts', 'lineups')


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
    verified = []
    for name, ok in zip(PLAYER_PROVIDERS, (pitch_ok, pl_ok, live_ok)):
        rows[name]['step_outcome'] = outcomes.get(name, 'not_run')
        rows[name]['verified_current_retrieval'] = bool(ok and outcomes.get(name) == 'success')
        if rows[name]['verified_current_retrieval']:
            verified.append(name)
    auxiliary = {name: outcomes.get(name, 'not_run') for name in AUXILIARY_PROVIDERS}
    all_verified = (len(verified) == len(PLAYER_PROVIDERS) and live.get('status') == 'full' and
                    not pitch.get('backfill_incomplete') and
                    all(state == 'success' for state in auxiliary.values()) and
                    not any(row.get('reported_errors') for row in rows.values()))
    return {'schema_version': 1, 'as_of': now.isoformat(), 'season': season,
            'status': 'full' if all_verified else 'partial' if verified else 'failed',
            'verified_current_sources': verified, 'providers': rows, 'auxiliary_steps': auxiliary}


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
    print('Daily player-source freshness, fallback and cached-failure checks PASS')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--self-test', action='store_true')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--provider-reports', type=Path)
    args = parser.parse_args()
    if args.self_test:
        selftest()
        return
    start = instant(os.environ.get('REFRESH_STARTED_AT'))
    if start is None or args.output is None or args.provider_reports is None:
        parser.error('REFRESH_STARTED_AT, --output and --provider-reports are required')
    from snapshot_storage import read_snapshot
    snapshots = {}
    for name, filename in zip(PLAYER_PROVIDERS, ('pitchapi', 'pl_current', 'live')):
        path = DATA / (filename + '.json')
        try:
            snapshots[name] = read_snapshot(path)
        except FileNotFoundError:
            snapshots[name] = {}
    outcomes = {}
    for name, provider in zip(PLAYER_PROVIDERS + AUXILIARY_PROVIDERS,
                              ('pitch','pl','api','free','photos','contracts','lineups')):
        result = args.provider_reports / (provider + '.json')
        if result.is_file():
            reported = json.loads(result.read_bytes()).get('result')
            outcomes[name] = 'success' if reported in ('updated','unchanged') else 'failure'
    report = classify(snapshots, outcomes, start, datetime.now(timezone.utc))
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
