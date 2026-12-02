#!/usr/bin/env python3
"""Measure source access and coverage without writing statistics or logging credentials."""
from __future__ import annotations

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from api_football import ApiError, NoRedirect
from sync_pitchapi import discover

OPENER = urllib.request.build_opener(NoRedirect())
CHECK_LEAGUES = {
    'Belgian Pro League', 'Danish Superliga', 'Greek Super League', 'Premier League',
    'Primeira Liga', 'Russian Premier League', 'Scottish Premiership', 'Ukrainian Premier League',
}


def request(base, path, headers, params=None):
    url = base + path
    if params:
        url += '?' + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={
        'Accept': 'application/json', 'User-Agent': 'TransferLab source check',
        **headers,
    })
    try:
        with OPENER.open(req, timeout=20) as response:
            result = json.load(response)
            rate_names = ('x-ratelimit-limit', 'x-ratelimit-remaining',
                          'x-ratelimit-daily-limit', 'x-ratelimit-daily-remaining')
            rates = {name: int(value) for name in rate_names
                     if (value := response.headers.get(name)) and re.fullmatch(r'[0-9]{1,9}', value)}
            return result, {'http': response.status, 'rate_limits': rates}
    except urllib.error.HTTPError as error:
        result = {'http': error.code}
        retry = error.headers.get('Retry-After') or ''
        if re.fullmatch(r'[0-9]{1,9}', retry):
            result['retry_after_seconds'] = int(retry)
        return None, result
    except (ApiError, OSError, ValueError):
        return None, {'status': 'unavailable_or_invalid_response'}


def data(result):
    return result.get('data') if isinstance(result, dict) else None


def check_pitch(key):
    if not key:
        return {'status': 'secret_missing'}
    base = 'https://api.pitchapi.dev/v1'
    headers = {'X-API-KEY': key}
    catalogue, status = request(base, '/leagues', headers)
    items = data(catalogue)
    if not isinstance(items, dict):
        return {'catalogue': status, 'status': 'unavailable'}
    tasks = discover(items)
    season_counts = Counter(season for _, _, season in tasks)
    report = {'catalogue': status, 'provider_competitions': len(items.get('leagues') or ()),
              'mapped_competition_seasons': dict(sorted(season_counts.items())),
              'unmapped_check_leagues': sorted(CHECK_LEAGUES-{name for name, _, _ in tasks}),
              'league_checks': [], 'status': 'available'}
    sample = None
    for name, league_id, season in tasks:
        if (name not in CHECK_LEAGUES or season not in ('2026/2027', '2025/2026')
                or not re.fullmatch(r'l_[A-Za-z0-9]{6}', league_id)):
            continue
        result, meta = request(base, f'/leagues/{league_id}/matches', headers,
                               {'season': season, 'status': 'played'})
        value = data(result)
        played = [m for m in (value.get('matches') or ()) if isinstance(m, dict)
                  and m.get('status') == 'finished'
                  and re.fullmatch(r'm_[A-Za-z0-9]{6}', str(m.get('id') or ''))] if isinstance(value, dict) else []
        report['league_checks'].append(
            {'name': name, 'league_id': league_id, 'season': season, 'finished': len(played), **meta})
        if sample is None and name == 'Premier League' and season == '2026/2027' and played:
            sample = max(played, key=lambda m: str(m.get('date') or ''))
        if meta.get('http') in (401, 429):
            return report
        time.sleep(.25)
    if sample:
        result, sample_status = request(base, '/matches/'+sample['id']+'/players', headers)
        players = data(result)
        if isinstance(players, list) and players:
            first = players[0].get('player') or {}
            if re.fullmatch(r'p_[A-Za-z0-9]{6}', str(first.get('id') or '')):
                details, details_meta = request(base, '/players/'+first['id'], headers)
                detail = data(details)
                report['player_detail'] = {
                    'fields': sorted(k for k in detail if re.fullmatch(r'[a-zA-Z0-9_]+', k))
                              if isinstance(detail, dict) else [],
                    **details_meta,
                }
        report['match_report'] = {'player_rows': len(players) if isinstance(players, list) else 0,
                                  **sample_status}
        team_id = str((sample.get('home_team') or {}).get('id') or '')
        if re.fullmatch(r't_[A-Za-z0-9]{6}', team_id):
            detail, team_status = request(base, '/teams/'+team_id, headers)
            fields = data(detail)
            report['team_detail'] = {
                'fields': sorted(k for k in fields if re.fullmatch(r'[a-zA-Z0-9_]+', k))
                          if isinstance(fields, dict) else [],
                **team_status,
            }
    return report


def check_optional(key, base, path, headers, params=None):
    if not key:
        return {'status': 'secret_missing'}
    response, status = request(base, path, headers, params)
    payload = data(response)
    if isinstance(response, dict):
        status['response_fields'] = sorted(
            k for k in response if re.fullmatch(r'[a-zA-Z0-9_]+', k))
    status['records'] = len(payload) if isinstance(payload, list) else None
    return status


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    soccer = os.getenv('SOCCER_DATA_API_KEY', '').strip()
    sportmonks = os.getenv('SPORTMONKS_API_TOKEN', '').strip()
    result = {
        'pitchapi': check_pitch(os.getenv('PITCHAPI_KEY', '').strip()),
        'soccer_data': check_optional(soccer, 'https://api.soccer-data.co/v1',
                                      '/competitions', {'Authorization': 'Bearer '+soccer},
                                      {'search': 'Premier League'}),
        'sportmonks': check_optional(sportmonks, 'https://api.sportmonks.com/v3/football',
                                     '/leagues', {'Authorization': sportmonks}),
    }
    body = json.dumps(result, ensure_ascii=False, sort_keys=True)
    args.output.write_text(body+'\n', encoding='utf-8')
    print(body)


if __name__ == '__main__':
    main()
