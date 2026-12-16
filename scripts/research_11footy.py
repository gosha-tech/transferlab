#!/usr/bin/env python3
"""Import a verified 11footy release into local, non-commercial scouting research."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from contextlib import closing, contextmanager
from datetime import date
from hashlib import file_digest
import json
import lzma
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory

from audit_coverage import load_site
from beta_readiness import priority_coverage, read_priority_cohort
from player_competitions import norm
from source_health import parse_day

ROOT = Path(__file__).resolve().parents[1]
RELEASE = '11footy-2026-11-10'
SOURCE = 'https://github.com/fm-devlab/11footy-dataset/releases/tag/' + RELEASE
BUILT_AT = '2026-11-10T12:21:18Z'
LICENCE = 'CC BY-NC 4.0'
TERMS = 'https://creativecommons.org/licenses/by-nc/4.0/'
# GitHub's SHA-256 values for the compressed release assets.
ASSETS = {
    'players': ('players', 'a0ad11b9f7bb8f845c6f62bc2cacc27639ea7a7f2f9ce861485297bc6db0d0c2'),
    'england.premier-league': ('england/premier-league', 'a74e735c01a0f6da9b871ade0031573e212ba7f8be0698b29d240921aea0485f'),
    'spain.la-liga': ('spain/la-liga', '37337e1195a178c6732775551eefa9ef9f875ceb7fd8fa91ac31174655501d49'),
    'germany.bundesliga': ('germany/bundesliga', '0ad4307cf2e143ac47347fd3544f6b1384d7db78f4ad725828b6e4e4c7f037f0'),
    'italy.serie-a': ('italy/serie-a', 'bf9179e4ecb44afeea7c434c938730cf5aa714d17286996bafb4ddbe2fcfb09a'),
    'france.ligue-1': ('france/ligue-1', 'd468fb2366677bf48fbbb7e223d84eb7efb0608cb68a6676b641459befb0027a'),
    'england.championship': ('england/championship', '8ef2cf842565246861ff39fb27e99e7a44af3031250848a9c2de745744ba32c5'),
    'spain.segunda': ('spain/segunda', '5651b9a5acfdc4aab5babb366a95ff2a696af77e946eb8871e93d2fde2afdf4a'),
    'germany.2-bundesliga': ('germany/2-bundesliga', '3d319460c78050cc384f20750c36cedb44317976e810a5fb4499229a608667e5'),
    'italy.serie-b': ('italy/serie-b', '5c6922d380d395953c860182210ab5b210cad857d568612e64892d6d64695002'),
    'france.ligue-2': ('france/ligue-2', '0afd1d3602b2dba4aa2f397f395404f226444019527b7f6f02d0c4e3fcde9697'),
    'european-cups.champions-league': ('european-cups/champions-league', '6656b60db1548730a751eb9aa21de7950ed2d8822b6b1d0efb2c223e85b044d3'),
    'european-cups.europa-league': ('european-cups/europa-league', '5f7cd8dd5e2b6da919b9b0bdecd25b523851a84ad0850f5c3ca02daa4aeea9c0'),
    'european-cups.conference-league': ('european-cups/conference-league', 'f257f590b9e954104b9dfec0af637213f92c46de1cbd90dd8e72b96d508ecc70'),
    'european-cups.super-cup': ('european-cups/super-cup', '16a0da0a15a102d944fcfb1830ab0316dc8538a300127cc8a277bf5b5788a333'),
}
DEFAULT_ASSETS = tuple(ASSETS)[1:6]
BASIC = ('minutes', 'goals', 'assists')
ADVANCED = ('shots', 'shots_on_target', 'key_passes', 'xg', 'npxg')
FIELDS = (*BASIC, 'yellow_cards', 'red_cards', 'saves', *ADVANCED)
CURRENT = '2026/27'


@contextmanager
def open_asset(directory, name, work):
    part, expected = ASSETS[name]
    compressed = directory/(name+'.db.xz')
    with compressed.open('rb') as stream:
        if file_digest(stream, 'sha256').hexdigest() != expected:
            raise ValueError(f'{compressed.name} does not match the published SHA-256')
    with TemporaryDirectory(dir=work) as scratch:
        database = Path(scratch).resolve()/'asset.db'
        with lzma.open(compressed,'rb') as source, database.open('wb') as output:
            shutil.copyfileobj(source,output,1024*1024)
        with closing(sqlite3.connect(database.as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA trusted_schema=OFF')
            versions = [tuple(row) for row in db.execute(
                'SELECT version, dataset, part, built_at, licence FROM format_version')]
            if versions != [('VDF 1','11footy',part,BUILT_AT,LICENCE)]:
                raise ValueError(f'Inconsistent version, edition or licence in {compressed.name}')
            yield db


def match_people(players, incoming):
    registry = defaultdict(set)
    for p in players:
        if p.get('birth'):
            registry[norm(p['name']),str(p['birth'])[:10]].add(str(p['id']))
    choices = defaultdict(set)
    for row in incoming:
        if not row['birth_date']:
            continue
        candidates = set()
        for name in (row['name'],row['short_name']):
            if norm(name):
                candidates.update(registry[norm(name),row['birth_date']])
        choices[row['player_id']].update(candidates)
    # A stable join is one-to-one in both registries. Do not choose between
    # duplicate people or short names referring to a different exact match.
    sources = defaultdict(set)
    for source_id,pids in choices.items():
        for pid in pids:
            sources[pid].add(source_id)
    return {source_id:next(iter(pids)) for source_id,pids in choices.items()
            if len(pids)==1 and len(sources[next(iter(pids))])==1}


def metric_summary(games):
    values = {'matches':len(games)}
    matches_measured = {}
    per90 = {}
    counts_minutes = {}
    for metric in FIELDS:
        observations = [g for g in games if g.get(metric) is not None]
        if not observations:
            continue
        values[metric] = round(sum(g[metric] for g in observations),4)
        matches_measured[metric] = len(observations)
        if metric in ADVANCED:
            valid = all(g['minutes'] is not None for g in observations)
            minutes = sum(g['minutes'] for g in observations) if valid else None
            counts_minutes[metric] = minutes
            per90[metric] = round(90*values[metric]/minutes,4) if minutes else None
    return {
        'values':values,'matches_measured':matches_measured,
        'advanced_minutes_measured':counts_minutes,'per90':per90,
        'basics_complete_for_observed_appearances':all(matches_measured.get(k)==len(games)
                                                      for k in BASIC),
    }


def competition_rows(db, identity, as_of):
    parameters = (2024,2026,as_of.isoformat())
    fixture_filter = "s.season BETWEEN ? AND ? AND m.status='played' AND m.local_date<=?"
    query = " FROM matches m JOIN seasons s USING(season_id)"
    tracked = defaultdict(list)
    for row in db.execute('SELECT m.match_id, p.player_id, p.is_penalty, p.xg'+query+
                           " JOIN shots p USING(match_id) WHERE "+fixture_filter+
                           " AND p.layer='tracked' AND p.result<>'own_goal'",parameters):
        tracked[row['match_id']].append(row)
    valid_fixtures = set()
    modelled = defaultdict(list)
    for match,shots in tracked.items():
        if all(x['xg'] is not None and 0<=x['xg']<=1 for x in shots):
            valid_fixtures.add(match)
            for shot in shots:
                modelled[match,shot['player_id']].append(shot)
    appearances = {}
    duplicates = set()
    for row in db.execute('''SELECT m.match_id, s.season, m.competition_code,
            m.competition_name, m.local_date, p.player_id, p.minutes_played AS minutes,
            p.goals, p.assists, p.yellow_cards, p.red_cards, p.saves,
            p.shots, p.shots_on_target, p.key_passes'''+query+
            " JOIN player_match_statistics p USING(match_id) WHERE "+fixture_filter+
            " AND p.appeared=1",parameters):
        source_id = row['player_id']
        if source_id not in identity:
            continue
        match = row['match_id']
        key = (match,source_id)
        if key in appearances:
            duplicates.add(key)
            continue
        game = dict(row)
        if match in valid_fixtures:
            shots = modelled.get(key,())
            if shots or game['shots']==0:
                game['xg'] = sum(s['xg'] for s in shots)
                if all(s['is_penalty'] in (0,1) for s in shots):
                    game['npxg'] = sum(s['xg'] for s in shots if not s['is_penalty'])
        appearances[key] = game
    groups = defaultdict(list)
    for key,game in appearances.items():
        if key in duplicates:
            continue
        groups[identity[game['player_id']],game['season'],game['competition_code']].append(game)
    for (pid,year,code),games in sorted(groups.items()):
        yield pid,f'{year}/{(year+1)%100:02d}',{
            'competition_code':code,'competition':games[0]['competition_name'],
            'last_match_date':max(g['local_date'] for g in games),
            **metric_summary(games),
        }


def coverage(observations, root):
    by_season = defaultdict(lambda:defaultdict(set))
    by_comp = defaultdict(lambda:defaultdict(set))
    qualified = set()
    for pid,seasons in observations.items():
        for season,rows in seasons.items():
            for row in rows:
                league = by_comp[season,row['competition']]
                for metric in row['values']:
                    by_season[season][metric].add(pid)
                    league[metric].add(pid)
                if (season==CURRENT and row['basics_complete_for_observed_appearances'] and
                    row['values'].get('minutes',0)>=180):
                    qualified.add(pid)
    priority = priority_coverage(root, cohort_ids=read_priority_cohort())
    extra = sorted(qualified.intersection(priority['missing_player_ids']))
    return {
        'roster_players':len(root['players']),'matched_players_with_appearances':len(observations),
        'players_by_season_and_metric':{s:{key:len(pids) for key,pids in fields.items()}
                                        for s,fields in sorted(by_season.items())},
        'players_by_competition_season':{season+' | '+league:{key:len(pids) for key,pids in fields.items()}
                                        for (season,league),fields in sorted(by_comp.items())},
        'players_with_current_basics_and_180_minutes':len(qualified),
        'priority_cohort':{key:priority[key] for key in ('priority_count','current_verified')},
        'priority_missing_with_independent_historical_snapshot':len(extra),
        'priority_additional_player_ids':extra,
    }


def selftest():
    site=[{'id':'A','name':'Example Name','birth':'2001-01-01'},
          {'id':'B','name':'Other Name','birth':'2002-08-04'}]
    source=[{'player_id':23,'name':'Example Name','short_name':'E. Name','birth_date':'2001-01-01'},
            {'player_id':24,'name':'Other Name','short_name':'O. Name','birth_date':'2002-08-01'}]
    assert match_people(site,source)=={23:'A'}
    assert not match_people(site+[dict(site[0],id='C')],source)
    data=metric_summary([{'minutes':60,'goals':0,'assists':1,'key_passes':2},
                         {'minutes':30,'goals':0,'npxg':0}])
    assert data['values']['goals']==0 and 'shots' not in data['values']
    assert not data['basics_complete_for_observed_appearances']
    assert data['advanced_minutes_measured']['key_passes']==60 and data['per90']['key_passes']==3
    assert data['matches_measured']['npxg']==1 and data['per90']['npxg']==0
    print('11footy identity, missing observations and measured-minute checks PASS')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--site',type=Path,default=ROOT/'_site'/'index.html')
    parser.add_argument('--source',type=Path,default=ROOT/'.local-sources'/RELEASE)
    parser.add_argument('--output',type=Path,default=ROOT/'_scouting'/'11footy-research.json')
    parser.add_argument('--league',action='append',choices=list(ASSETS)[1:])
    parser.add_argument('--self-test',action='store_true')
    args=parser.parse_args()
    if args.self_test:
        selftest()
        return
    if args.output.resolve().is_relative_to(args.site.resolve().parent):
        parser.error('11footy research records must stay outside the public build')
    root=load_site(args.site)
    as_of=parse_day(root['siteBuiltAtUTC']).date()
    if as_of<date(2026,11,10):
        raise ValueError('The release postdates this TransferLab build')
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with open_asset(args.source,'players',args.output.parent) as db:
        identities=match_people(root['players'],db.execute(
            'SELECT player_id,name,short_name,birth_date FROM players'))
    selected=args.league or [name for name in tuple(ASSETS)[1:]
                             if name in DEFAULT_ASSETS or (args.source/(name+'.db.xz')).is_file()]
    records=defaultdict(lambda:defaultdict(list))
    for asset in dict.fromkeys(selected):
        with open_asset(args.source,asset,args.output.parent) as db:
            for pid,season,row in competition_rows(db,identities,as_of):
                records[pid][season].append(row)
        print('Loaded 11footy '+asset,flush=True)
    report=coverage(records,root)
    source={
        'name':'11footy','release':RELEASE,'date':BUILT_AT,'url':SOURCE,
        'licence':LICENCE,'licence_url':TERMS,'use':'local_noncommercial_research',
        'assets':{name:ASSETS[name][1] for name in ('players',*selected)},
        'xg_definition':'11footy model for tracked shots only, excluding commentary-only shots',
        'npxg_definition':'Same tracked-shot model with observed penalties excluded',
    }
    with args.site.open('rb') as stream:
        site_hash=file_digest(stream,'sha256').hexdigest()
    payload={'schema_version':1,'as_of':as_of.isoformat(),'site_sha256':site_hash,
             'source':source,'coverage':report,'players':records}
    temporary=args.output.with_suffix('.tmp')
    temporary.write_text(json.dumps(payload,ensure_ascii=False,separators=(',',':'),allow_nan=False)+'\n',encoding='utf-8')
    temporary.replace(args.output)
    print('11footy research',json.dumps({k:report[k] for k in (
        'roster_players','matched_players_with_appearances','players_with_current_basics_and_180_minutes',
        'priority_missing_with_independent_historical_snapshot')}))


if __name__=='__main__':
    main()
