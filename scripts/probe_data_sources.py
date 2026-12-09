#!/usr/bin/env python3
"""Measure source access and coverage without writing statistics or logging credentials."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from api_football import ApiError, ApiFootball, NoRedirect, year_tests
from sync_pitchapi import discover, provider_competition

OPENER = urllib.request.build_opener(NoRedirect())
CHECK_LEAGUES = {
    'Belgian Pro League', 'Danish Superliga', 'Greek Super League', 'Premier League',
    'Primeira Liga', 'Russian Premier League', 'Scottish Premiership', 'Ukrainian Premier League',
}
SOCCER_BASE = 'https://api.soccer-data.co/v1'
SPORTMONKS_BASE = 'https://api.sportmonks.com/v3/football'
SOCCER_COMPETITION = re.compile(r'competition_[a-z0-9]{12}')
SOCCER_SEASON = re.compile(r'season_[a-z0-9]{12}')
SOCCER_MATCH = re.compile(r'match_[a-z0-9]{12}')
STOP_HTTP = {401, 403, 429}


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
            health = {'http': response.status, 'rate_limits': rates}
            if response.headers.get('X-Cache', '').strip().upper() == 'STALE':
                health['stale'] = True
            return result, health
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


def pitch_catalogue_evidence(catalogue):
    """Retain only public competition identity fields from the authenticated catalogue."""
    def label(value):
        return value[:100] if isinstance(value, str) else None

    evidence = []
    for league in catalogue.get('leagues') or ():
        if not isinstance(league, dict) or not re.fullmatch(r'l_[A-Za-z0-9]{6}', str(league.get('id') or '')):
            continue
        country = league.get('country')
        if isinstance(country, dict):
            country = {field: label(country.get(field))
                       for field in ('name', 'code', 'alpha2', 'alpha3', 'iso_code')}
        else:
            country = label(country)
        evidence.append({
            'league_id': league['id'], 'name': label(league.get('name')),
            'country': country, 'country_code': label(league.get('country_code')),
            'current_season': label(league.get('current_season')),
            'seasons': [item for item in league.get('seasons') or ()
                        if isinstance(item, str) and re.fullmatch(r'20\d{2}(?:/20\d{2})?', item)],
            'site_competition': provider_competition(league),
        })
    return evidence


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
              'catalogue_identity': pitch_catalogue_evidence(items),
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


def rows(payload):
    return [row for row in payload if isinstance(row, dict)] if isinstance(payload, list) else []


def source_shape(payload, depth=3):
    """Return container sizes and field names. Never print returned values."""
    if not depth:
        return type(payload).__name__
    if isinstance(payload, list):
        return {'count': len(payload), 'sample': source_shape(next(iter(payload), None), depth-1)}
    if isinstance(payload, dict):
        keys = [key for key in sorted(payload) if re.fullmatch(r'[a-zA-Z0-9_]{1,48}', key)]
        return {key: source_shape(payload[key], depth-1) for key in keys[:70]}
    return type(payload).__name__


def soccer_editions(payload, as_of, depth):
    candidates = [row for row in rows(payload)
                  if SOCCER_SEASON.fullmatch(str(row.get('id'))) and
                  type(row.get('start_year')) is int and row['start_year'] <= as_of.year]
    ordered = sorted(candidates, key=lambda row: row['start_year'], reverse=True)
    current = next((row for row in ordered if row.get('is_current') is True), None)
    if current is None:
        return []
    previous = (row for row in ordered if row['start_year'] < current['start_year'])
    return [current, *list(previous)[:depth - 1]]


def soccer_checks(key, today):
    if not key:
        return {'status': 'secret_missing'}

    def call(path, params=None):
        result, health = request(SOCCER_BASE, path, {'X-Api-Key': key}, params)
        # The smallest documented minute budget is respected, including failed requests.
        time.sleep(6.2)
        return data(result), health

    catalog, health = call('/competitions', {'country_code':'RU', 'type':'league', 'per_page':20})
    if health.get('http') != 200:
        return {'status':'catalogue_unavailable', 'catalogue':health}
    report = {'status':'authenticated', 'catalogue':health, 'leagues':{}}
    targets = {
        'RU': ('premier liga', 'premier league', 'russian premier league'),
        'UA': ('premier league', 'ukrainian premier league', 'premier liha'),
        'BE': ('pro league', 'jupiler pro league', 'first division a'),
        'GR': ('super league', 'super league 1', 'super league greece'),
    }
    for country, aliases in targets.items():
        if country != 'RU':
            catalog, health = call('/competitions', {'country_code':country,'type':'league','per_page':20})
        item = next((r for r in rows(catalog)
                     if str(r.get('name') or '').strip().casefold() in aliases), None)
        entry = {'catalogue':health, 'leagues_listed':len(rows(catalog)),
                 'matched': bool(item)}
        report['leagues'][country] = entry
        if health.get('http') in STOP_HTTP:
            break
        if not item:
            continue
        competition = item.get('id')
        if not SOCCER_COMPETITION.fullmatch(str(competition)):
            entry['competition_id_status'] = 'unrecognized'
            continue
        # Search results identify the league. The seasons endpoint identifies its actual editions.
        seasons, health = call('/competitions/'+competition+'/seasons')
        entry.update({'competition_id':competition, 'seasons':{'health':health,'count':len(rows(seasons))},
                      'editions':{}})
        if health.get('http') in (401,429):
            break
        for season in soccer_editions(seasons, today, 3 if country == 'RU' else 1):
            current = season.get('is_current') is True
            params = {'competition_id':competition, 'season_id':season['id'], 'status':'finished', 'per_page':3}
            if current:
                params['date_from'] = (today-timedelta(days=32)).isoformat()
            recent, health = call('/matches', params)
            fixtures = rows(recent)
            edition = {'season_id':season['id'], 'current':current,
                       'matches':{'health':health, 'fixtures':len(fixtures)}}
            entry['editions'][str(season['start_year'])] = edition
            if health.get('http') in (401,429):
                return report
            match = next((row for row in fixtures if SOCCER_MATCH.fullmatch(str(row.get('id')))), None)
            if match:
                sample, health = call('/matches/'+match['id']+'/player-stats')
                edition['player_stats'] = {'health':health, 'shape':source_shape(sample)}
                if health.get('http') in (401,429):
                    return report
    return report


def sportmonks_checks(key, today):
    if not key:
        return {'status':'secret_missing'}

    def call(path, params=None):
        result, health = request(SPORTMONKS_BASE, path, {'Authorization':key}, params)
        if isinstance(result, dict) and isinstance(result.get('rate_limit'), dict):
            rate = result['rate_limit']
            health['rate_limit'] = {k:rate[k] for k in ('remaining','resets_in_seconds')
                                    if type(rate.get(k)) is int}
        time.sleep(.3)
        return data(result), health

    catalogue, health = call('/leagues', {'include':'seasons'})
    if health.get('http') != 200:
        return {'status':'catalogue_unavailable','catalogue':health}
    report = {'status':'authenticated','catalogue':health,'covered_leagues':len(rows(catalogue)),
              'leagues':{}}
    expected = {271:'Danish Superliga',501:'Scottish Premiership'}
    for league in rows(catalogue):
        lid = league.get('id')
        if type(lid) is not int or lid not in expected:
            continue
        entry = {'provider_league_id':lid,'season_count':len(rows(league.get('seasons'))),'editions':{}}
        report['leagues'][expected[lid]] = entry
        for year in (2026,2025,2024):
            anchor = date(year,today.month,min(today.day,28))
            start = anchor-timedelta(days=36)
            samples, health = call(f'/fixtures/between/{start.isoformat()}/{anchor.isoformat()}',
                                   {'filters':f'fixtureLeagues:{lid}','per_page':20,
                                    'include':'participants;lineups.details.type'})
            fixtures = [row for row in rows(samples) if row.get('state_id') in (5,7,8)
                        and row.get('league_id') == lid]
            played = max(fixtures, key=lambda row:str(row.get('starting_at') or ''), default={})
            lineups = rows(played.get('lineups'))
            detail_types = sorted({item['type']['developer_name'] for row in lineups
                                   for item in rows(row.get('details')) if isinstance(item.get('type'),dict)
                                   and re.fullmatch(r'[A-Z0-9_ -]{1,60}',str(item['type'].get('developer_name') or ''))})
            edition = {'health':health,'fixtures':len(fixtures),'lineup_players':len(lineups),
                       'lineups_with_details':sum(bool(row.get('details')) for row in lineups),
                       'metric_types':detail_types,'lineup_shape':source_shape(lineups,3)}
            if type(played.get('season_id')) is int:
                edition['provider_season_id'] = played['season_id']
            entry['editions'][str(year)] = edition
            if health.get('http') in (401,429):
                return report
    return report


def football_checks(key, today):
    if not key:
        return {'status':'secret_missing'}
    client = ApiFootball(key,budget=4)
    report = {}
    try:
        report['account'] = client.status()
        if not report['account']['active']:
            return {**report,'status':'inactive_subscription'}
        # Reproduce the production workflow's first query. A working account
        # and access to an older Russian season do not establish this access.
        scheduled = year_tests(client, (today.year,), league=39)[today.year]
        report['scheduled_query'] = {'competition_id':39,'season':today.year,**scheduled}
        report.update({'status':'authenticated','league':'Russian Premier League'})
        if scheduled['result'] in ('available','empty','season_restricted'):
            report['season_tests'] = year_tests(client, range(today.year,today.year-3,-1), league=235)
    except ApiError as error:
        report.update({'status':error.reason,'http':error.http_status})
    report['billable_attempts'] = client.attempts
    report['remaining'] = client.remaining
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--partners-only', action='store_true')
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    soccer = os.getenv('SOCCER_DATA_API_KEY', '').strip()
    sportmonks = os.getenv('SPORTMONKS_API_TOKEN', '').strip()
    result = {
        'as_of':now.isoformat(timespec='seconds'),
        'soccer_data': soccer_checks(soccer, now.date()),
        'sportmonks': sportmonks_checks(sportmonks, now.date()),
        'api_football': football_checks(os.getenv('API_FOOTBALL_KEY','').strip(), now.date()),
    }
    if not args.partners_only:
        result['pitchapi'] = check_pitch(os.getenv('PITCHAPI_KEY','').strip())
    body = json.dumps(result, ensure_ascii=False, sort_keys=True)
    args.output.write_text(body+'\n', encoding='utf-8')
    print(body)


if __name__ == '__main__':
    main()
