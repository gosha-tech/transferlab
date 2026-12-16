#!/usr/bin/env python3
"""Collect a quota-bounded historical API-Football supplement for scouting."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import datetime as dt
from hashlib import sha256
import json
import os
from pathlib import Path

from api_football import FREE_PLAYER_PAGE_CAP, ApiError, ApiFootball, integer
from audit_coverage import load_site
from research_11footy import match_people
from scouting_export import BASIC, FIELDS, encode, observed_row, registry_fingerprint
from sync_api import COMPETITIONS, extract_record, season_key
from tournaments_build import archive_competition_id

LEAGUES = {cid: english for cid, _, english in COMPETITIONS if cid in (39, 140, 78, 135, 61, 94)}
IMPORT_CAP = len(LEAGUES) * FREE_PLAYER_PAGE_CAP
SOURCE = {
    'name': 'API-Football',
    'endpoint': 'https://v3.football.api-sports.io/players',
    'terms_url': 'https://www.api-football.com/terms',
    'use': 'local_historical_research',
}


def fetch(client, year):
    paging = {cid: {'competition': name, 'pages_read': 0, 'total_pages': None, 'rows_seen': 0}
              for cid, name in LEAGUES.items()}
    pending = list(LEAGUES)
    rows = {}
    conflicting = set()
    page = 1
    stopped = None
    while pending and page <= FREE_PLAYER_PAGE_CAP and client.remaining and client.attempts < client.budget:
        subsequent = []
        for cid in pending:
            entry = paging[cid]
            try:
                response = client.request('/players', {'league': cid, 'season': year, 'page': page})
            except ApiError as error:
                entry['stopped'] = error.reason
                if error.reason == 'provider_error':
                    continue
                stopped = error.reason
                break
            pages = response.get('paging') or {}
            total = integer(pages.get('total'))
            if integer(pages.get('current')) != page or total is None:
                entry['stopped'] = 'invalid_pagination'
                continue
            entry['pages_read'] += 1
            entry['total_pages'] = total
            items = response['response']
            entry['rows_seen'] += len(items)
            for item in items:
                for record in extract_record(item, cid, year):
                    key = (record['api_id'], cid, record['team_id'])
                    if key in rows and rows[key] != record:
                        conflicting.add(key)
                    rows.setdefault(key, record)
            if items and page < total:
                subsequent.append(cid)
        if stopped:
            break
        pending = subsequent
        page += 1
    for key in conflicting:
        rows.pop(key)
    return list(rows.values()), paging, len(conflicting), stopped


def join(rows, root, captured):
    identities = {(row['api_id'], row['name'], row['first'], row['last'], row['birth']) for row in rows}
    counts = Counter(row[0] for row in identities)
    matches = match_people(root['players'], (
        {'player_id': source_id, 'name': name, 'short_name': f'{first} {last}', 'birth_date': birth}
        for source_id, name, first, last, birth in identities if counts[source_id] == 1
    ))
    observations = defaultdict(list)
    for row in rows:
        pid = matches.get(row['api_id'])
        if not pid or not row['team_id'] or not row['team'] or not row['competition']:
            continue
        values = {key: value for key, value in row['games'].items()
                  if type(value) is int and value >= 0 and key in FIELDS}
        matches_count = values.get('matches')
        minutes = values.get('minutes')
        if not matches_count or not minutes or minutes > 130 * matches_count:
            continue
        if values.get('starts', 0) > matches_count:
            values.pop('starts')
        record = observed_row({'id': row['competition_id'], 'name': row['competition'],
                               'stats': values, 'source': 'api_football_authenticated',
                               'as_of': captured.isoformat(timespec='seconds')}, row['season'], captured)
        # API pagination captures season totals per club. Preserve the stints and
        # avoid mixing their minutes, positions or totals with another provider.
        record.update({'team': row['team'], 'provider_team_id': row['team_id'],
                       'position_reported': row['position']})
        observations[pid].append(record)
    for player_rows in observations.values():
        player_rows.sort(key=lambda row: (row['competition_id'], row['provider_team_id']))
    return dict(sorted(observations.items())), len(counts)


def coverage(root, observations, season):
    base = root['liveTournamentStats'].get(season, {})
    before = Counter(dict.fromkeys(FIELDS, 0))
    added = Counter(dict.fromkeys(FIELDS, 0))
    compared = Counter(dict.fromkeys(FIELDS, 0))
    new_competitions = set()
    enriched = 0
    for p in root['players']:
        pid = str(p['id'])
        known = defaultdict(set)
        for row in base.get(pid, ()):
            known[archive_competition_id(str(row['id']))].update(
                key for key in FIELDS if type((row.get('stats') or {}).get(key)) in (int, float)
                and row['stats'][key] >= 0)
        previous = set().union(*known.values())
        received = set()
        for row in observations.get(pid, ()):
            if row['values']:
                cid = archive_competition_id(row['competition_id'])
                if not known.get(cid):
                    new_competitions.add((pid, cid))
                received.update(row['values'])
        before.update(previous)
        added.update(received-previous)
        compared.update(received)
        enriched += bool(received-previous)
    return {
        'season': season, 'site_player_ids': len(root['players']),
        'players_with_api_observations': len(observations),
        'players_with_a_previously_missing_season_metric': enriched,
        'season_fields_before': dict(before), 'season_fields_added': dict(added),
        'season_fields_with_supplement': {key: before[key]+added[key] for key in FIELDS},
        'measured_api_fields': dict(compared),
        'new_player_competitions': len(new_competitions),
        'observed_player_competition_club_rows': sum(map(len, observations.values())),
        'rows_with_all_basic_fields': sum(all(k in row['values'] for k in BASIC)
                                       for rows in observations.values() for row in rows),
    }


def run(key, site, year, output, report_path):
    captured = dt.datetime.now(dt.timezone.utc)
    report = {'source': SOURCE, 'as_of': captured.isoformat(timespec='seconds'),
              'season': season_key(39, year), 'status': 'secret_missing'}
    if key:
        root = load_site(site)
        client = ApiFootball(key, budget=IMPORT_CAP)
        try:
            report['account'] = client.status()
            report['status'] = 'inactive_subscription'
            if report['account']['active']:
                rows, paging, conflicts, stopped = fetch(client, year)
                report['pagination'] = paging
                report['conflicting_rows_excluded'] = conflicts
                if stopped:
                    report['stopped'] = stopped
                observations, identities = join(rows, root, captured)
                report['provider_player_ids_seen'] = identities
                report['status'] = 'matched_observations' if observations else 'no_matched_observations'
                report['coverage'] = coverage(root, observations, report['season'])
                if observations:
                    proofs={str(p['id']):registry_fingerprint([p])
                            for p in root['players'] if str(p['id']) in observations}
                    output.write_bytes(encode({
                        'schema_version': 1, 'source': SOURCE, 'as_of': report['as_of'],
                        'season': report['season'], 'site_sha256': sha256(site.read_bytes()).hexdigest(),
                        'registry_sha256': registry_fingerprint(root['players']),
                        'player_identity_sha256': proofs,
                        'players': observations,
                    }))
                report['after'] = client.status()
        except ApiError as error:
            report['stopped'] = error.reason
            if 'account' not in report:
                report['status'] = error.reason
        report['billable_requests_attempted'] = client.attempts
        report['conservative_remaining'] = client.remaining
    report_path.write_bytes(encode(report))
    print(json.dumps(report, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--year', type=int, required=True)
    parser.add_argument('--site', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    if not 2000 <= args.year < dt.datetime.now(dt.timezone.utc).year:
        parser.error('Specify a historical season start year')
    if args.output.resolve() == args.report.resolve() or args.output.resolve().is_relative_to(args.site.resolve().parent):
        parser.error('The private observations must be separate from the public build and report')
    if args.output.exists():
        parser.error('Use a new output file for a new provider collection')
    run(os.getenv('API_FOOTBALL_KEY', '').strip(), args.site, args.year, args.output, args.report)


if __name__ == '__main__':
    main()
