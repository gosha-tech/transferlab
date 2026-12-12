#!/usr/bin/env python3
"""2026/27 opponent strength from identifiable UEFA matches only.

A five-season UEFA club coefficient is not a match result or an Elo score.
It is used as a conservative dated opponent-strength *proxy*. No documented
opponent => no bonus. Pre-2026/27 matches are deliberately excluded because
this 2026 coefficient snapshot would leak future results into prior seasons.
"""
import json
import pathlib
import unicodedata
import re
from collections import defaultdict
from datetime import date

ROOT=pathlib.Path(__file__).resolve().parents[1]
COEFFICIENTS=ROOT/'data'/'uefa_coefficients_2026.json'
FULL_WEIGHT_MINUTES=450
ALIASES={
 'bayernmunich':'bayernmunchen','fcbayernmunchen':'bayernmunchen',
 'parissg':'parissaintgermain','psg':'parissaintgermain',
 'intermilan':'inter','internazionale':'inter','fcinternazionale':'inter',
 'mancity':'manchestercity','manchestercityfc':'manchestercity',
 'fcbarcelona':'barcelona','barcelonafc':'barcelona',
 'sportinglisbon':'sportingcp','sportingcplisbon':'sportingcp',
 'atleticodemadrid':'atleticomadrid',
 'tottenham':'tottenhamhotspur',
 'porto':'fcporto','olympiquedemarseille':'marseille',
 'olympiquelyonnais':'olympiquelyon',
 'losclille':'lille',
 'asroma':'roma','asmonaco':'monaco',
 'clubbruggekv':'clubbrugge',
 'redbullsalzburg':'salzburg','fcsalzburg':'salzburg',
 'viktoriaplzen':'viktoriaplzen','kobenhavn':'copenhagen',
 'fckobenhavn':'copenhagen',
 'psveindhoven':'psveindhoven','psv':'psveindhoven',
 'galatasaraysk':'galatasaray','olympiakospiraeus':'olympiacos',
 'bragasc':'braga','sportingbraga':'braga',
 'rbslavia':'slaviaprague','slaviapraha':'slaviaprague',
 'bodoglimt':'bodoglimt',
}
def club_key(value):
    text=unicodedata.normalize('NFKD',str(value or '').casefold())
    key=re.sub(r'[^a-z0-9]','', ''.join(x for x in text if not unicodedata.combining(x)))
    return ALIASES.get(key,key)

def evaluate(players,matches,coefficients,as_of=None):
    try:
        rank_day=date.fromisoformat(coefficients.get('as_of') or '')
    except (TypeError,ValueError):
        return {}
    review_day=as_of or date.today()
    points={club_key(name):float(value) for name,value in (coefficients.get('clubs') or {}).items()
        if isinstance(value,(float,int)) and not isinstance(value,bool) and 0<float(value)<=200}
    valid_ids={str(p['id']) for p in players}
    observations=defaultdict(set)
    for match in (matches or {}).values():
        if not isinstance(match,dict) or match.get('season')!='2026/27':continue
        if str(match.get('competition_id')) not in ('2','3','848'):continue
        try:
            match_day=date.fromisoformat(str(match.get('date') or '')[:10])
        except ValueError:
            continue
        if not rank_day<=match_day<=review_day:continue
        entries=match.get('players') or []
        if not isinstance(entries,list):continue
        home=club_key(match.get('home_team_name'))
        away=club_key(match.get('away_team_name'))
        mid=str(match.get('id') or '')
        if not mid or not home or not away or home==away:continue
        for row in entries:
            if not isinstance(row,dict):continue
            pid=str(row.get('player_id') or '')
            club=club_key(row.get('team'))
            if pid not in valid_ids or club not in (home,away):
                continue
            opponent=away if club==home else home
            raw_minutes=(row.get('stats') or {}).get('minutes')
            if isinstance(raw_minutes,bool):continue
            try:minutes=float(raw_minutes)
            except (TypeError,ValueError):continue
            if not 0<minutes<=130:continue
            observations[pid,mid].add((opponent,minutes,match_day))
    aggregate=defaultdict(lambda:{'weighted':0.0,'minutes':0.0,'matches':0,'opponents':set()})
    for (pid,_),samples in observations.items():
        # A provider may repeat a match; conflicting rows yield no evidence.
        if len(samples)!=1:continue
        opponent,minutes,match_day=next(iter(samples))
        val=points.get(opponent)
        if val is None:continue
        item=aggregate[pid]
        item['minutes']+=minutes
        item['weighted']+=minutes*val
        item['matches']+=1
        item['opponents'].add(opponent)
        item['first_match_date']=min(item.get('first_match_date',match_day),match_day)
        item['last_match_date']=max(item.get('last_match_date',match_day),match_day)
    result={}
    for pid,data in aggregate.items():
        result[pid]={
            'minutes':round(data['minutes']),
            'matches':data['matches'],
            'average_uefa_coefficient':round(data['weighted']/data['minutes'],2),
            'opponents_count':len(data['opponents']),
            'first_match_date':data['first_match_date'].isoformat(),
            'last_match_date':data['last_match_date'].isoformat(),
            'rank_as_of':rank_day.isoformat(),
            'source':str(coefficients.get('source') or '')}
    return result

def selftest():
    coeff={'as_of':'2026-07-03','source':'https://example.com',
           'clubs':{'Real Madrid':144.5,'Lille':68.75}}
    rows={'one':{'id':'one','season':'2026/27','competition_id':2,'date':'2026-11-10',
        'home_team_name':'Paris Saint-Germain','away_team_name':'Real Madrid',
        'players':[{'player_id':'x','team':'Paris Saint-Germain',
                    'stats':{'minutes':90}},
                   {'player_id':'y','team':'Real Madrid','stats':{'minutes':90}}]},
          'old':{'id':'old','season':'2025/26','competition_id':2,
        'home_team_name':'Paris Saint-Germain','away_team_name':'Real Madrid',
        'players':[{'player_id':'x','team':'Paris Saint-Germain',
                    'stats':{'minutes':90}}]}}
    rows['missing_teams']=dict(rows['one'],id='missing',home_team_name=None,away_team_name=None)
    rows['one_team']=dict(rows['one'],id='one_team',away_team_name=None)
    rows['wrong_side']=dict(rows['one'],id='wrong_side',players=[
        {'player_id':'x','team':'Lille','stats':{'minutes':90}}])
    rows['missing_id']=dict(rows['one'],id=None)
    rows['missing_date']=dict(rows['one'],id='missing_date',date=None)
    rows['before_rank']=dict(rows['one'],id='before_rank',date='2026-07-02')
    rows['after_review']=dict(rows['one'],id='after_review',date='2026-11-23')
    rows['same_match']=dict(rows['one'])
    evidence=evaluate([{'id':'x'},{'id':'y'}],rows,coeff,date(2026,11,22))
    assert evidence['x']['average_uefa_coefficient']==144.5
    assert 'y' not in evidence and evidence['x']['minutes']==90
    assert evidence['x']['matches']==1
    assert evidence['x']['first_match_date']==evidence['x']['last_match_date']=='2026-11-10'
    rows['conflict']=dict(rows['one'],players=[
        {'player_id':'x','team':'Paris Saint-Germain','stats':{'minutes':75}}])
    assert evaluate([{'id':'x'}],rows,coeff,date(2026,11,22))=={}
    assert evaluate([{'id':'x'}],dict(reversed(list(rows.items()))),coeff,date(2026,11,22))=={}
    assert club_key('FC Bayern München')==club_key('Bayern Munich')
    print('Opponent strength: verified 2026/27 fixtures only, no unknown opponent boost PASS')

if __name__=='__main__':
    selftest()
