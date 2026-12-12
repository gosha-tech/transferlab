#!/usr/bin/env python3
"""Import a bounded, local-use sample of Soccer Data RPL observations."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
import os
import re
import time

from audit_coverage import load_site
from probe_data_sources import SOCCER_BASE, SOCCER_COMPETITION, SOCCER_MATCH, data, request, rows, soccer_editions
from research_11footy import match_people
from scouting_export import encode, registry_fingerprint

SOURCE = 'soccer_data'
RPL_NAMES = {'premier liga', 'premier league', 'russian premier league'}
TEAM_ID = re.compile(r'team_[a-z0-9]{12}')
PLAYER_ID = re.compile(r'player_[a-z0-9]{12}')
REQUEST_LIMIT = 14
STATS = {
    'shooting': {'goals': 'goals', 'total_shots': 'shots', 'shots_on_target': 'shots_on_target',
                 'expected_goals': 'xg', 'np_expected_goals': 'npxg', 'expected_assists': 'xa'},
    'passing': {'assists': 'assists', 'key_passes': 'key_passes', 'total_passes': 'passes'},
    'defending': {'tackles': 'tackles', 'interceptions': 'interceptions', 'ball_recoveries': 'recoveries',
                  'clearances': 'clearances'},
    'general': {'yellow_cards': 'yellow_cards', 'red_cards': 'red_cards', 'touches': 'touches'},
}


def as_object(value):
    return value if isinstance(value, dict) else {}


def valid_date(value):
    try:
        parsed = date.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return parsed if value == parsed.isoformat() else None


def match_values(row):
    minutes = row.get('minutes_played')
    if row.get('played') is not True or type(minutes) is not int or not 0 < minutes <= 130:
        return None
    values = {'minutes': minutes}
    if type(row.get('started')) is bool:
        values['starts'] = int(row['started'])
    for group, fields in STATS.items():
        details = as_object(row.get(group))
        for field, target in fields.items():
            value = details.get(field)
            cap = 20 if target in {'xg', 'npxg', 'xa'} else 500
            if type(value) in (int, float) and 0 <= value <= cap:
                values[target] = value
    return values


class SoccerSample:
    def __init__(self, key):
        self.headers = {'X-Api-Key': key}
        self.requests = 0
        self.http = Counter()
        self.stopped = False

    def get(self, path, params=None):
        if self.stopped or self.requests >= REQUEST_LIMIT:
            return []
        if self.requests:
            time.sleep(6.2)
        self.requests += 1
        result, health = request(SOCCER_BASE, path, self.headers, params)
        status = health.get('http')
        self.http[str(status or 'unavailable')] += 1
        self.stopped = status in (401, 429)
        return rows(data(result)) if status == 200 and not health.get('stale') else []


def fixtures(client, today):
    catalog = client.get('/competitions', {'country_code':'RU', 'type':'league', 'per_page':20})
    candidates = {entry.get('id') for entry in catalog if isinstance(entry.get('id'), str)
                  and SOCCER_COMPETITION.fullmatch(entry['id'])
                  and str(entry.get('name') or '').strip().casefold() in RPL_NAMES}
    if len(candidates) != 1:
        return
    competition = next(iter(candidates))
    seasons = client.get(f'/competitions/{competition}/seasons')
    for season in soccer_editions(seasons, today, 3):
        start, end = season['start_year'], season.get('end_year')
        if end != start+1:
            continue
        matches = client.get('/matches', {'competition_id':competition,'season_id':season['id'],
                             'status':'finished','per_page':3})
        for row in matches:
            kickoff = valid_date(str(row.get('utc_date') or '')[:10])
            teams = {str(as_object(row.get(field)).get('id') or '') for field in ('home_team', 'away_team')}
            if (SOCCER_MATCH.fullmatch(str(row.get('id'))) and row.get('status') == 'finished' and
                    row.get('season_id') == season['id'] and row.get('competition_id') == competition and
                    kickoff and start <= kickoff.year <= end and kickoff <= today and len(teams) == 2 and
                    all(TEAM_ID.fullmatch(team) for team in teams)):
                yield row['id'], f'{start}/{end % 100:02d}', kickoff.isoformat(), teams
                break


def observations(client, players, today):
    matches = defaultdict(list)
    teams = set()
    sampled = Counter()
    for fixture, season, kickoff, participants in fixtures(client, today):
        teams.update(participants)
        candidate_rows = defaultdict(list)
        for row in client.get(f'/matches/{fixture}/player-stats'):
            player = str(row.get('player_id') or '')
            if PLAYER_ID.fullmatch(player) and row.get('team_id') in participants:
                candidate_rows[player].append(row)
        for player, records in candidate_rows.items():
            if len(records) != 1 or not (values := match_values(records[0])):
                continue
            row = records[0]
            matches[player].append({'fixture_id':fixture, 'season':season, 'played_on':kickoff,
                                    'team_id':row['team_id'], 'values':values})
            sampled[season] += 1

    squads = defaultdict(list)
    identities = []
    birth_dates = defaultdict(set)
    for team in sorted(teams):
        for row in client.get(f'/teams/{team}/players'):
            pid = str(row.get('id') or '')
            name = row.get('name')
            birth = valid_date(row.get('date_of_birth'))
            if not PLAYER_ID.fullmatch(pid) or not isinstance(name, str) or not birth or birth >= today:
                continue
            birth_dates[pid].add(birth)
            identities.append({'player_id':pid,'name':name,'short_name':row.get('short_name') or '',
                               'birth_date':birth.isoformat()})
            club = as_object(row.get('current_team'))
            if club.get('id') != team or not isinstance(club.get('name'), str):
                continue
            evidence = {'team_id':team,'club':club['name']}
            if row.get('position') in ('G', 'D', 'M', 'F'):
                evidence['position_group'] = row['position']
            contract = valid_date(row.get('contract_until'))
            if contract and contract >= today:
                evidence['provider_reported_contract_end'] = contract.isoformat()
            if evidence not in squads[pid]:
                squads[pid].append(evidence)

    mapping = match_people(players, (person for person in identities if len(birth_dates[person['player_id']]) == 1))
    records = {}
    for source, pid in sorted(mapping.items()):
        player = {'provider_player_id':source, 'appearances':matches.get(source, [])}
        if len(squads[source]) == 1:
            player['squad'] = squads[source][0]
        if player['appearances'] or player.get('squad'):
            records[pid] = player
    return records, sampled, len(teams)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--site', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    key = os.environ.get('SOCCER_DATA_API_KEY', '').strip()
    now = datetime.now(timezone.utc)
    report = {'as_of':now.isoformat(timespec='seconds'), 'source':SOURCE, 'status':'secret_missing'}
    if key:
        players = load_site(args.site)['players']
        client = SoccerSample(key)
        records, sampled, teams = observations(client, players, now.date())
        verified = Counter(row['season'] for p in records.values() for row in p['appearances'])
        report.update({'status':'matched' if records else 'no_verified_observations', 'requests':client.requests,
                       'http_statuses':dict(client.http), 'teams_sampled':teams, 'registry_players':len(players),
                       'valid_appearances_before_identity_join':dict(sampled), 'verified_appearances':dict(verified),
                       'matched_players':len(records), 'players_with_match_stats':sum(bool(p['appearances']) for p in records.values()),
                       'players_with_squad':sum('squad' in p for p in records.values()),
                       'players_with_contract_end':sum('provider_reported_contract_end' in p.get('squad', {}) for p in records.values())})
        if records:
            args.output.write_bytes(encode({'schema_version':1, 'source':SOURCE, 'as_of':report['as_of'],
                                            'scope':'sampled_rpl_fixtures_and_team_squads',
                                            'terms_url':'https://soccer-data.co/terms',
                                            'registry_sha256':registry_fingerprint(players), 'players':records}))
    args.report.write_bytes(encode(report))
    print('Soccer Data sample:', report['status'])


if __name__ == '__main__':
    main()
