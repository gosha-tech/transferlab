#!/usr/bin/env python3
"""Verified one-off club fixtures: season-club eligibility plus exact match appearances.

Do not mistake the absence of a player record for a missing club fixture.
All players with a current club in the supported fixture get an explicit
0/0/0 row unless a match report documents an appearance. A roster can have
players who transferred after the fixture; those did not appear in this match.
Never invent minutes or advanced actions from a team line-up.
"""
from player_competitions import norm
from sync_pitchapi import team_norm

SHIELD_ID='eng-community-shield'
SOURCE='https://www.mancity.com/news/mens/arsenal-manchester-city-community-shield-match-report-63922483'
MATCH_DATE='2026-08-16'
# 11 confirmed starters + 6 used substitutes on each team.
# All goals/assists follow the match report and Opta's coverage.
CITY_STARTERS=('Gianluigi Donnarumma','Abdukodir Khusanov','Ruben Dias',
 'Josko Gvardiol','Nico OReilly','Mateo Kovacic','Elliot Anderson',
 'Antoine Semenyo','Phil Foden','Jeremy Doku','Erling Haaland')
CITY_SUBS=('Marc Guehi','Nico Gonzalez','Rico Lewis',
 'Rayan Cherki','Jack Grealish','Omar Marmoush')
ARSENAL_STARTERS=('David Raya','Ben White','Gabriel Magalhaes',
 'Cristhian Mosquera','Riccardo Calafiori','Myles Lewis-Skelly',
 'Bruno Guimaraes','Martin Odegaard','Noni Madueke',
 'Christos Tzolis','Kai Havertz')
ARSENAL_SUBS=('Piero Hincapie','Martin Zubimendi','Declan Rice',
 'Eberechi Eze','Bukayo Saka','Viktor Gyokeres')

# Normalized exact identifiers, including spellings used in club catalogues.
ALIASES={
 'ruben dias':('rubendias','rubendossantosgatoalvesdias'),
 'nico oreilly':('nicooreilly','nicolasoreilly'),
 # The single first name also matches an archived profile at the same club.
 'gabriel magalhaes':('gabrielmagalhaes','gabrieldossantosmagalhaes'),
 'martin odegaard':('martinodegaard','martindegaard'),
 'viktor gyokeres':('viktorgyokeres','viktorgyökeres'),
 'nicogonzalez':('nicogonzalez','nicolasgonzalez')
}
def keys(name):
    value=norm(name)
    for v in ALIASES.values():
        if value in v:return set(v)
    return {value}

def map_participants(starters,substitutes):
    result={}
    for name in starters:
        for key in keys(name):
            if key in result:raise ValueError('Duplicate player key '+key)
            result[key]=1
    for name in substitutes:
        for key in keys(name):
            if key in result:raise ValueError('Duplicate player key '+key)
            result[key]=0
    return result

CITY=map_participants(CITY_STARTERS,CITY_SUBS)
ARSENAL=map_participants(ARSENAL_STARTERS,ARSENAL_SUBS)
# SOURCE establishes the substitutions. Cached City matches corroborate
# registry identities across transfers, never minutes for this fixture.
# City substitutes: 114283 p_0aKGHI m_3VaqwY, 465694 p_1IqhK0 m_0RzVJW,
# 438234 p_0RQJnC m_427dmc.
ARSENAL_GOALS={key:1 for n in ('Riccardo Calafiori','Kai Havertz','Martin Odegaard') for key in keys(n)}
ARSENAL_ASSISTS={**{key:1 for key in keys('Myles Lewis-Skelly')},
                 **{key:2 for key in keys('Christos Tzolis')}}

def club_key(team):
    value=team_norm(team)
    if value in {team_norm('Manchester City'),team_norm('Man City'),team_norm('Manchester City FC')}:
        return 'city'
    if value in {team_norm('Arsenal'),team_norm('Arsenal FC')}:
        return 'arsenal'
    return None

def inject(rows,players):
    """Attach Shield records without inferring non-participation from archived clubs.

    Return counts, for explicit audit. Existing match evidence is never replaced.
    """
    counters={'city_players':0,'arsenal_players':0,'city_appearances':0,
              'arsenal_appearances':0,'zero_appearances':0,'existing':0,
              'unmatched_known_players':[]}
    for p in players:
        pid=str(p['id'])
        identity=norm(p.get('name'))
        appeared=pid in SHIELD_BY_ID
        if appeared:
            club,name,start=SHIELD_BY_ID[pid]
            if identity not in keys(name):
                raise RuntimeError('Community Shield registry identity mismatch')
        else:
            if identity in CITY or identity in ARSENAL:continue
            club=club_key(p.get('team'))
            if club is None or p.get('league')!='Premier League':continue
        # A July roster alone cannot establish membership at the August fixture.
        if not appeared and p.get('origin')=='transfermarkt_archived_2026' and not p.get('clubSource'):
            continue
        counters[club+'_players']+=1
        current=rows.setdefault('2026/27',{}).setdefault(pid,[])
        if any(str(r.get('id'))==SHIELD_ID for r in current):
            counters['existing']+=1
            continue
        played=1 if appeared else 0
        if played:counters[club+'_appearances']+=1
        else:counters['zero_appearances']+=1
        stats={'matches':played,'goals':0,'assists':0}
        if played:
            stats['starts']=start
        else:
            stats['starts']=0
            stats['minutes']=0
        if club=='arsenal':
            stats['goals']=ARSENAL_GOALS.get(identity,0)
            stats['assists']=ARSENAL_ASSISTS.get(identity,0)
        if identity==norm('Phil Foden') and club=='city':
            stats['minutes']=59  # Match log: substituted in the 60th minute
        current.append({'id':SHIELD_ID,'name':'FA Community Shield',
                        'source':'official_club_match_report',
                        'source_url':SOURCE,'team_verified':True,
                        'is_complete':True,'last_match_date':MATCH_DATE,
                        'club_fixture_completed':True,
                        'participation_verified':True,
                        'stats':stats})
    return counters

# Registry IDs in match-report order, independent of subsequent club changes.
SHIELD_LINEUPS=(
    (CITY_STARTERS, 1, ('204936','578153','171314','477424','472769','91651',
                        '215379','437730','209244','248875','223094')),
    (CITY_SUBS, 0, ('209036','465694','477064','466052','114283','438234')),
    (ARSENAL_STARTERS, 1, ('154561','198869','226597','500040','466075','499169',
                           '208706','184029','248857','439509','219847')),
    (ARSENAL_SUBS, 0, ('448104','481655','204480','232413','223340','224117')),
)

SHIELD_BY_ID={
    pid:('city' if names in (CITY_STARTERS,CITY_SUBS) else 'arsenal',name,start)
    for names,start,ids in SHIELD_LINEUPS for name,pid in zip(names,ids,strict=True)
}

def verify_shield_lineups(root):
    players={str(p['id']):p for p in root['players']}
    expected={}
    for names,start,ids in SHIELD_LINEUPS:
        for name,pid in zip(names,ids,strict=True):
            if pid in expected or pid not in players or norm(players[pid]['name']) not in keys(name):
                raise RuntimeError('Community Shield registry identity mismatch')
            expected[pid]=start
    pool=root['liveTournamentStats']['2026/27']
    for pid,rows in pool.items():
        fixtures=[r for r in rows if str(r['id'])==SHIELD_ID]
        if not fixtures:
            continue
        if len(fixtures)!=1:
            raise RuntimeError('Duplicate Community Shield observation')
        stats=fixtures[0]['stats']
        if pid not in expected and stats.get('matches')==0:
            continue
        if pid not in expected or stats.get('matches')!=1 or stats.get('starts')!=expected[pid]:
            raise RuntimeError('Community Shield appearance or starting role mismatch')
        del expected[pid]
    if expected:
        raise RuntimeError(f'Missing Community Shield appearances: {len(expected)}')

def selftest():
    sample={'players':[{'id':pid,'name':name} for names,_,ids in SHIELD_LINEUPS
                       for name,pid in zip(names,ids)],'liveTournamentStats':{}}
    for player in sample['players']:
        player.update(league='Other league',team='New club')
    inject(sample['liveTournamentStats'],sample['players'])
    verify_shield_lineups(sample)
    pool=sample['liveTournamentStats']['2026/27']
    original=pool['209244']
    for broken in ([],original*2,[dict(original[0],stats={'matches':1,'starts':0})]):
        pool['209244']=broken
        try:
            verify_shield_lineups(sample)
        except RuntimeError:
            continue
        raise AssertionError('Invalid Community Shield lineup accepted')
    shield={}
    club={'team':'Arsenal','league':'Premier League'}
    inject(shield,[dict(club,id='226597',name='Gabriel Magalhães'),
                   dict(club,id='short',name='Gabriel',team='Arsenal FC',
                        origin='transfermarkt_archived_2026')])
    assert set(shield['2026/27'])=={'226597'}
    assert shield['2026/27']['226597'][0]['stats']['starts']==1
    assert len(CITY_STARTERS)+len(CITY_SUBS)==17
    assert len(ARSENAL_STARTERS)+len(ARSENAL_SUBS)==17
    assert CITY[norm('Phil Foden')]==1 and CITY[norm('Rayan Cherki')]==0
    d={}
    roster=[{'id':pid,'team':'Manchester City','league':'Premier League','name':n}
            for pid,(team,n,_) in SHIELD_BY_ID.items() if team=='city']
    transfers={'Jack Grealish':('114283','Everton'),
               'Nico Gonzalez':('465694','Newcastle United'),
               'Omar Marmoush':('438234','Tottenham Hotspur')}
    for name,(pid,team) in transfers.items():
        moved=next(p for p in roster if p['name']==name)
        roster.append(dict(moved,id='namesake-'+pid))
        moved.update(id=pid,team=team)
    roster += [{'id':'not-played','team':'Manchester City','league':'Premier League','name':'Unused Player'}]
    roster[0]['origin']='transfermarkt_archived_2026'
    roster.append(dict(roster[-1],id='archive',origin='transfermarkt_archived_2026'))
    report=inject(d,roster)
    for pid,team in transfers.values():
        assert next(p for p in roster if p['id']==pid)['team']==team
        assert 'namesake-'+pid not in d['2026/27']
        sub=d['2026/27'][pid][0]['stats']
        assert sub['matches']==1 and sub['starts']==0 and sub.get('minutes') is None
    assert 'archive' not in d['2026/27']
    assert d['2026/27']['204936'][0]['stats']['matches']==1
    assert report['city_players']==18 and report['city_appearances']==17
    assert report['zero_appearances']==1
    assert len(d['2026/27'])==18
    assert d['2026/27']['not-played'][0]['stats']=={
        'matches':0,'goals':0,'assists':0,'starts':0,'minutes':0}
    print('Verified Community Shield club-player coverage PASS')
if __name__=='__main__':selftest()
