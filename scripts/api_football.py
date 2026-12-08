#!/usr/bin/env python3
"""Authenticated API-Football transport and a quota-bounded access check."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from pathlib import Path
import re
import time
import urllib.error
import urllib.parse
import urllib.request

API = 'https://v3.football.api-sports.io'
DAY_CAP = 100
MIN_CALL_INTERVAL = 6.5
FREE_PLAYER_PAGE_CAP = 3


class ApiError(Exception):
    def __init__(self, reason, http_status=None, seasons=None):
        super().__init__(reason)
        self.reason = reason
        self.http_status = http_status
        self.seasons = seasons


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ApiError('redirect_refused', code)


def integer(value):
    if isinstance(value, bool) or not re.fullmatch(r'\d+', str(value or '0')):
        return None
    return int(value) if value is not None and value != '' else None


def parse_error(errors):
    if isinstance(errors, dict):
        keys = {str(key).lower() for key in errors}
        messages = ' '.join(str(message) for message in errors.values()).lower()
    else:
        keys = set()
        messages = str(errors).lower()
    if 'plan' in keys and 'season' in messages:
        years = sorted({int(y) for y in re.findall(r'\b20\d{2}\b', messages)})
        return ApiError('season_restricted', seasons=years or None)
    if keys & {'requests', 'ratelimit', 'rate_limit', 'quota'} or 'limit reached' in messages:
        return ApiError('rate_limited')
    if keys & {'token', 'key', 'auth', 'authentication', 'api-key'}:
        return ApiError('credential_rejected')
    if 'subscription' in keys or 'plan' in keys:
        return ApiError('subscription_restricted')
    return ApiError('provider_error')


class ApiFootball:
    def __init__(self, key, budget, interval=MIN_CALL_INTERVAL):
        self.key = key
        self.budget = min(DAY_CAP, max(0, budget))
        self.interval = max(MIN_CALL_INTERVAL, interval)
        self.opener = urllib.request.build_opener(NoRedirect())
        self.attempts = 0
        self.before = None
        self.last = None
        self.provider_remaining = None
        self.last_call = None

    def request(self, path, params=None):
        charged = path != '/status'
        if charged:
            if self.before is None:
                raise ApiError('status_required')
            if self.attempts >= self.budget or self.remaining == 0:
                raise ApiError('budget_exhausted')
        if self.last_call is not None:
            pause = self.interval - (time.monotonic() - self.last_call)
            if pause > 0:
                time.sleep(pause)
        self.last_call = time.monotonic()
        if charged:
            self.attempts += 1
        uri = API + path + ('?' + urllib.parse.urlencode(params) if params else '')
        req = urllib.request.Request(uri, headers={'x-apisports-key': self.key,
                                                     'Accept': 'application/json'})
        try:
            with self.opener.open(req, timeout=25) as response:
                self.update_remaining(response.headers)
                payload = json.load(response)
        except urllib.error.HTTPError as error:
            self.update_remaining(error.headers)
            if error.code == 429:
                raise ApiError('rate_limited', error.code) from None
            if error.code in (401, 403):
                raise ApiError('credential_or_access_rejected', error.code) from None
            raise ApiError('http_error', error.code) from None
        except (OSError, ValueError):
            raise ApiError('network_or_invalid_response') from None
        if not isinstance(payload, dict):
            raise ApiError('invalid_response')
        if payload.get('errors'):
            raise parse_error(payload['errors'])
        expected = list if charged else dict
        if not isinstance(payload.get('response'), expected):
            raise ApiError('invalid_response')
        return payload

    def update_remaining(self, headers):
        remaining = integer(headers.get('x-ratelimit-requests-remaining'))
        if remaining is not None:
            self.provider_remaining = remaining

    def status(self):
        account = self.request('/status')['response']
        plan = account.get('subscription') or {}
        requests = account.get('requests') or {}
        used = integer(requests.get('current'))
        limit = integer(requests.get('limit_day'))
        if used is None or not limit or not isinstance(plan.get('active'), bool):
            raise ApiError('invalid_subscription_status')
        name = plan.get('plan')
        known = ('Free', 'Pro', 'Ultra', 'Mega', 'Custom')
        state = {'plan': name if name in known else 'Unspecified', 'active': plan['active'],
                 'requests_used': used, 'daily_limit': limit}
        if self.before is None:
            self.before = state
        self.last = state
        return state

    @property
    def remaining(self):
        snapshot = self.last
        if snapshot is None:
            return 0
        accounted = max(snapshot['requests_used'], self.before['requests_used'] + self.attempts)
        remaining = min(DAY_CAP, snapshot['daily_limit']) - accounted
        if self.provider_remaining is not None:
            remaining = min(remaining, self.provider_remaining)
        return max(0, remaining)


def year_tests(client, years, *, league=39):
    tested = {}
    for year in years:
        try:
            sample = client.request('/players', {'league': league, 'season': year, 'page': 1})
            tested[year] = {'result': 'available' if sample['response'] else 'empty',
                            'profiles_on_first_page': len(sample['response']),
                            'pages': integer((sample.get('paging') or {}).get('total'))}
        except ApiError as error:
            tested[year] = {'result': error.reason}
            if error.seasons:
                tested[year]['years_mentioned_by_provider'] = error.seasons
            if error.reason != 'season_restricted':
                break
    return tested


def check(key, path, year):
    report = {'as_of': dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds'),
              'access': 'secret_missing', 'season_tests': {}, 'league_coverage': {}}
    if key:
        client = ApiFootball(key, budget=6)
        try:
            status = client.status()
            report['account'] = status
            report['access'] = 'verified' if status['active'] else 'inactive_subscription'
            if status['active']:
                report['season_tests'] = year_tests(client, range(year, year-3, -1))
                available = [y for y, item in report['season_tests'].items()
                             if item['result'] == 'available']
                if available and client.remaining:
                    newest = max(available)
                    index = client.request('/leagues', {'season': newest})
                    ids = set()
                    for league in index['response']:
                        if any(s.get('year') == newest and
                               (s.get('coverage') or {}).get('players') is True
                               for s in league.get('seasons') or ()):
                            lid = integer((league.get('league') or {}).get('id'))
                            if lid:
                                ids.add(lid)
                    report['league_coverage'] = {'season': newest, 'player_statistics_count': len(ids),
                                                 'competition_ids': sorted(ids)}
                report['after'] = client.status()
        except ApiError as error:
            report['stopped'] = error.reason
            if report['access'] == 'secret_missing':
                report['access'] = error.reason
            if error.http_status:
                report['http_status'] = error.http_status
        report['billable_requests_attempted'] = client.attempts
        report['conservative_remaining'] = client.remaining
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    print(json.dumps({k: v for k, v in report.items() if k != 'league_coverage'}, ensure_ascii=False))
    if report['league_coverage']:
        print('Leagues with player statistics advertised:',
              report['league_coverage']['player_statistics_count'])


def selftest():
    err = parse_error({'plan': 'Free plans do not have access to this season, try from 2022 to 2024.'})
    assert err.reason == 'season_restricted' and err.seasons == [2022, 2024]
    assert parse_error({'requests': 'The day is full'}).reason == 'rate_limited'
    client = ApiFootball('self-test', budget=6, interval=.2)
    assert client.interval == MIN_CALL_INTERVAL
    assert client.remaining == 0
    client.before = client.last = {'requests_used': 97, 'daily_limit': 100}
    assert client.remaining == 3
    client.attempts = 2
    client.provider_remaining = 0
    assert client.remaining == 0
    print('API-Football authentication, season restrictions and quota checks PASS')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--year', type=int, default=dt.datetime.now(dt.timezone.utc).year)
    parser.add_argument('--report', type=Path)
    parser.add_argument('--self-test', action='store_true')
    args = parser.parse_args()
    if args.self_test:
        selftest()
    elif args.report:
        check(os.getenv('API_FOOTBALL_KEY', '').strip(), args.report, args.year)
    else:
        parser.error('--report is required')
