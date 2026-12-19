#!/usr/bin/env python3
"""Import matched, attributed American Soccer Analysis observations for MLS."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from hashlib import sha256
import gzip
import json
from math import isfinite
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request

from audit_coverage import load_site
from probe_data_sources import OPENER
from research_11footy import match_people
from sync_pitchapi import team_norm
from refresh_observations import asa_confirmed_ids, asa_fixture_catalog, asa_season_changes

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT/'data'/'asa_mls.json'
API = 'https://app.americansocceranalysis.com/api/v1/mls'
SOURCE = {'name':'American Soccer Analysis', 'url':'https://www.americansocceranalysis.com/',
          'api':'https://app.americansocceranalysis.com/api/v1/__docs__/',
          'licence':'CC BY-SA 4.0', 'licence_url':'https://creativecommons.org/licenses/by-sa/4.0/',
          'changes':'Joined by exact name and date of birth. Aggregated observed MLS games by player and season.',
          'assists':'ASA primary assists'}
FIELDS = {'minutes_played':'minutes','goals':'goals','primary_assists':'assists',
          'xgoals':'xg','xassists':'xa','shots':'shots','shots_on_target':'shots_on_target',
          'key_passes':'key_passes'}
POSITIONS = {'GK':('Goalkeeper','GK'),'CB':('Defender','CB'),'FB':('Defender','LB/RB'),
             'DM':('Midfielder','DM'),'CM':('Midfielder','CM'),'AM':('Midfielder','AM'),
             'W':('Forward','LW/RW'),'ST':('Forward','ST')}


def day(value):
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def matches(rows, years, today):
    return {row['game_id']:row for row in rows if row.get('game_id')
            and row.get('status')=='FullTime' and str(row.get('season_name')) in years
            and (played:=day(row.get('date_time_utc'))) and played<=today
            and row.get('home_team_id') and row.get('away_team_id')
            and row['home_team_id']!=row['away_team_id']}


def match_windows(fixtures):
    """Bound payload size even in a congested run of fixtures."""
    counts = Counter(day(row['date_time_utc']) for row in fixtures.values())
    first = last = None
    size = 0
    for match_day, count in sorted(counts.items()):
        if first and (size + count > 90 or (match_day - first).days >= 28
                      or first.year != match_day.year):
            yield first.isoformat(), last.isoformat()
            first, size = None, 0
        first = first or match_day
        size += count
        last = match_day
    if first:
        yield first.isoformat(), last.isoformat()


def signatures(fixtures):
    groups=defaultdict(list)
    for gid,row in fixtures.items():
        groups[str(row['season_name'])].append((gid,row['date_time_utc'],row.get('last_updated_utc')))
    return {year:sha256(json.dumps(sorted(group),separators=(',',':')).encode()).hexdigest()
            for year,group in groups.items()}


def fixture_catalogs(fixtures):
    groups = defaultdict(dict)
    for gid, row in fixtures.items():
        groups[str(row['season_name'])][gid] = row
    return {year: asa_fixture_catalog(group) for year, group in groups.items()}


def fetch(path, params=None):
    url = API + path
    if params:
        url += '?' + urlencode(params)
    request = Request(url, headers={
        'Accept': 'application/json', 'Accept-Encoding': 'gzip',
        'User-Agent': 'TransferLab player statistics (github.com/gosha-tech/transferlab)',
    })
    for attempt in range(3):
        try:
            with OPENER.open(request, timeout=35) as response:
                if response.headers.get('X-Cache', '').strip().upper() == 'STALE':
                    raise RuntimeError(f'ASA returned a stale response for {path}')
                if response.headers.get('Content-Encoding') == 'gzip':
                    with gzip.GzipFile(fileobj=response) as stream:
                        rows = json.load(stream)
                else:
                    rows = json.load(response)
            if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
                raise RuntimeError(f'ASA returned no valid list for {path}')
            time.sleep(1)
            return rows
        except HTTPError as error:
            if error.code not in (500, 502, 503, 504) or error.headers.get('Retry-After') or attempt == 2:
                raise RuntimeError(f'ASA returned HTTP {error.code} for {path}') from error
        except (OSError, ValueError, EOFError) as error:
            if attempt == 2:
                raise RuntimeError(f'ASA response interrupted for {path}') from error
        time.sleep(2 ** (attempt + 1))


def offline(source, name):
    rows=json.loads((source/name).read_text(encoding='utf-8-sig'))
    if not isinstance(rows,list) or any(not isinstance(row,dict) for row in rows):
        raise ValueError('Expected ASA row list in '+name)
    return rows


def profile_observation(games):
    latest=max(game['day'] for game in games)
    detail={'last_match_date':latest.isoformat(),'fixture_ids':sorted(game['id'] for game in games)}
    fields=defaultdict(list)
    for game in games:
        for key,value in game['stats'].items():
            fields[key].append((value,game['stats']['minutes']))
    detail['stats']={'matches':len(games),**{key:round(sum(number for number,_ in values),4)
                                           for key,values in fields.items()}}
    detail['advanced_metric_minutes']={key:sum(minutes for _,minutes in values)
                                       for key,values in fields.items() if key in ('xg','xa','shots','shots_on_target','key_passes')}
    detail['advanced_metric_coverage']={key:len(fields[key]) for key in detail['advanced_metric_minutes']}
    newest_teams={game['team'] for game in games if game['day']==latest}
    if len(newest_teams)==1:
        club=next(iter(newest_teams))
        recent=[g for g in games if g['team']==club and 0<=(latest-g['day']).days<=60]
        if len({game['day'] for game in recent})>=2:
            detail['club_observation']={'club':club,'as_of':latest.isoformat(),'match_days':len({g['day'] for g in recent})}
        positions=Counter()
        for game in recent:
            if game['position'] in POSITIONS:
                positions[game['position']]+=game['stats']['minutes']
        if positions and len(recent)>=3 and sum(positions.values())>=270:
            position,minutes=positions.most_common(1)[0]
            if minutes/sum(positions.values())>=.65:
                detail['position_observation']={'position':position,'as_of':latest.isoformat(),
                                                 'minutes':minutes, 'minutes_observed':sum(positions.values())}
    return detail


def aggregate(fixtures, stats, identity, teams):
    groups=defaultdict(list)
    observed=defaultdict(set)
    appearances=Counter((row.get('game_id'),row.get('player_id')) for row in stats)
    for row in stats:
        gid,player=row.get('game_id'),row.get('player_id')
        fixture=fixtures.get(gid)
        team=row.get('team_id')
        mins=row.get('minutes_played')
        if (not fixture or team not in teams or team not in (fixture['home_team_id'],fixture['away_team_id'])
                or type(mins) not in (int,float) or not 0<mins<=130):
            continue
        year=str(fixture['season_name'])
        observed[year].add(gid)
        if player not in identity or appearances[gid,player]!=1:
            continue
        values={key:row[field] for field,key in FIELDS.items() if type(row.get(field)) in (int,float)
                and isfinite(row[field]) and row[field]>=0}
        groups[year,identity[player]].append({'id':gid,'day':day(fixture['date_time_utc']), 'team':teams[team],
                                               'position':row.get('general_position'),'stats':values})
    result={year:{'players':{},'fixtures':len(catalog),'fixture_catalog':catalog,
                  'fixtures_with_player_rows':len(observed[year]),'observed_fixture_ids':sorted(observed[year])}
            for year,catalog in sorted(fixture_catalogs(fixtures).items())}
    for (year,pid),games in sorted(groups.items()):
        result[year]['players'][pid]=profile_observation(games)
    return result


def attach_current_evidence(players, snapshot, today):
    """Use dated played matches as club and broad role evidence."""
    current=snapshot.get('seasons',{}).get(str(today.year),{}).get('players',{})
    counts=Counter(clubs=0,positions=0)
    for player in players:
        observation=current.get(str(player['id'])) or {}
        club=observation.get('club_observation') or {}
        played=day(club.get('as_of'))
        if not played or not 0<=(today-played).days<=45 or not club.get('club'):
            continue
        previous=day(player.get('clubSourceAsOf'))
        if previous is None or previous<played:
            if team_norm(player.get('team'))!=team_norm(club['club']) or not player.get('clubSource'):
                counts['clubs']+=1
            player.update(team=club['club'],league='MLS',clubSource=SOURCE['url'],
                          clubSourceAsOf=club['as_of'],clubEvidenceType='two_or_more_dated_league_matches')
        if player.get('league')!='MLS' or team_norm(player.get('team'))!=team_norm(club['club']):
            continue
        position=observation.get('position_observation') or {}
        position_day=day(position.get('as_of'))
        previous_position=day(player.get('positionAsOf'))
        role=POSITIONS.get(position.get('position'))
        if role and position_day and (previous_position is None or previous_position<position_day):
            player.update(pos=role[0],scoutRole=role[1],displayPosition=role[1],positionVerified=True,
                          position_source=SOURCE['url'],positionAsOf=position['as_of'])
            counts['positions']+=1
    return dict(counts)


def sync(site, output, source, years):
    today=datetime.now(timezone.utc).date()
    prior=json.loads(output.read_bytes()) if output.exists() else {}
    prior_years=dict(prior.get('seasons') or {})
    games=(offline(source,'games.json') if source else fetch('/games',{'season_name':','.join(years)}))
    fixtures=matches(games,years,today)
    catalogs=fixture_catalogs(fixtures)
    revisions=signatures(fixtures)
    refresh={year for year,sig in revisions.items()
             if source or sig!=prior_years.get(year,{}).get('fixture_revision')}
    for year in catalogs.keys()-refresh:
        previous=prior_years[year]
        if 'fixture_catalog' not in previous:
            # Backfill the ID ledger without asking for archived player rows.
            _, observed=asa_confirmed_ids(previous,catalogs[year])
            prior_years[year]={**previous,'fixture_catalog':catalogs[year],
                               'observed_fixture_ids':sorted(observed)}
    if not refresh:
        print('ASA MLS: no new completed fixture revision')
        if prior_years == (prior.get('seasons') or {}):
            return
        payload={**prior,'seasons':prior_years}
    else:
        payload=refresh_seasons(site,source,fixtures,refresh,revisions,prior_years,today)
    write_snapshot(output,payload)
    print('ASA MLS:',json.dumps({year:{'profiles':len(entry['players']),'fixtures':entry['fixtures'],
                                    'with_stats':entry['fixtures_with_player_rows']}
                                 for year,entry in sorted(payload['seasons'].items())}))


def write_snapshot(output, payload):
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='asa-mls-', dir=output.parent) as directory:
        candidate = Path(directory)/output.name
        candidate.write_text(json.dumps(payload, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
                             + '\n', encoding='utf-8')
        if json.loads(candidate.read_bytes()) != payload:
            raise ValueError('ASA snapshot failed its JSON round trip')
        candidate.replace(output)


def refresh_seasons(site,source,fixtures,refresh,revisions,prior_years,today):
    roster=load_site(site)['players']
    metadata=offline(source,'players.json') if source else fetch('/players')
    clubs=offline(source,'teams.json') if source else fetch('/teams')
    identity=match_people(roster,[
        {'player_id':row['player_id'],'name':row.get('player_name'),'short_name':None,
         'birth_date':birth.isoformat()} for row in metadata if row.get('player_id')
         and (birth:=day(row.get('birth_date')))])
    teams={row['team_id']:row['team_name'] for row in clubs if row.get('team_id') and row.get('team_name')}
    selected={key:row for key,row in fixtures.items() if str(row['season_name']) in refresh}
    stats=[]
    for start,end in match_windows(selected):
        sample=(offline(source,f'player-games-{start}_{end}.json') if source else
                fetch('/players/xgoals',{'split_by_games':'true','split_by_teams':'true','start_date':start,'end_date':end}))
        if len(sample)>=10000:
            raise RuntimeError('ASA match response reached the row cap. The existing season snapshot was retained.')
        stats.extend(sample)
    compiled=aggregate(selected,stats,identity,teams)
    for year,season in compiled.items():
        if not season['players'] or season['fixtures_with_player_rows']<.85*season['fixtures']:
            raise RuntimeError('ASA did not supply enough verified match rows for '+year)
        season['fixture_revision']=revisions[year]
        asa_season_changes(prior_years.get(year,{}),season,year)
    return {'schema_version':1,'provider':SOURCE,'updated_at':datetime.now(timezone.utc).isoformat(timespec='seconds'),
            'current_year':str(today.year),'seasons':{**prior_years,**compiled}}


def selftest():
    sample = {str(i): {'date_time_utc': f'2026-10-{i:02d} 00:00:00 UTC'}
              for i in range(1, 32)}
    assert list(match_windows(sample)) == [('2026-10-01', '2026-10-28'),
                                            ('2026-10-29', '2026-10-31')]
    crowded = {str(i): {'date_time_utc': f'2026-10-{1 + i // 50:02d} 00:00:00 UTC'}
               for i in range(101)}
    assert list(match_windows(crowded)) == [('2026-10-01', '2026-10-01'),
                                             ('2026-10-02', '2026-10-03')]
    print('ASA match windows are disjoint and bounded PASS')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--site',type=Path,default=ROOT/'_site'/'index.html')
    parser.add_argument('--source',type=Path)
    parser.add_argument('--output',type=Path,default=OUTPUT)
    parser.add_argument('--year',type=int,action='append')
    parser.add_argument('--self-test', action='store_true')
    args=parser.parse_args()
    if args.self_test:
        selftest()
        return
    years=sorted(str(year) for year in (args.year or [datetime.now(timezone.utc).year]))
    sync(args.site,args.output,args.source,years)


if __name__=='__main__':
    main()
