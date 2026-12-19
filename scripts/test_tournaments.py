#!/usr/bin/env python3
"""Tournament integration tests and independent acceptance controls."""
import argparse, hashlib, json, os, pathlib, re, shutil, subprocess, sys, tempfile
import tournaments_build
from archive_seed_identity import REVIEWED_FALLBACKS, REVIEWED_MEMBERSHIPS, reconcile_archive
from club_identities import ClubIdentities
from collections import defaultdict
from datetime import date
from pitch_identity import apply_premier_league_identity, club_season_divisions, player_registrations, reconcile_pitch
from roster_freshness import apply_club_divisions, apply_verified, reliable_current_membership
from verified_pl_fixtures import PremierLeagueFixtures

ROOT=pathlib.Path(__file__).resolve().parents[1]

def test_mls_source_replacement():
    pitch = {'source': 'pitchapi_partial', 'as_of': '2026-12-04',
             'stats': {'matches': 36, 'minutes': 2283, 'goals': 2, 'assists': 4},
             'basic_metric_minutes': {'goals': 2283, 'assists': 2000}}
    asa = {'source': 'asa_mls', 'stats': {'matches': 36, 'minutes': 2540, 'goals': 2, 'assists': 3}}
    tournaments_build.preserve_mls_basic_evidence(asa, [pitch])
    assert asa['stats']['assists'] == asa['stats']['assists_min'] == 4
    assert asa['stats']['minutes'] == 2540
    assert asa['basic_aggregate_metric_minutes'] == {'goals': 2540, 'assists': 2000}
    assert asa['basic_metric_provenance']['assists']['source'] == 'pitchapi_partial'
    assert tournaments_build.basic_metric_evidence([asa], 'assists') == (2000, True)
    assert tournaments_build.tournament_sources([asa]) == ['asa_mls', 'pitchapi_partial']
    missing = {'stats': {'matches': 36, 'minutes': 2540, 'goals': 2}}
    donor = dict(pitch, basic_metric_minutes={'goals': 2283, 'assists': None})
    tournaments_build.preserve_mls_basic_evidence(missing, [donor])
    assert missing['stats']['assists'] == 4
    assert tournaments_build.basic_metric_evidence([missing], 'assists') == (0, True)


def test_club_identities():
    data=json.loads((ROOT/'data'/'verified_roster.json').read_bytes())['club_identities']
    index=ClubIdentities(data)
    for entry in data['clubs']:
        for name in (entry['name'],*entry['aliases']):
            assert index.resolve(entry['association'],name)==(entry['id'],'verified_alias')
        for namespace, value in entry.get('provider_ids',{}).items():
            assert index.resolve(entry['association'],'Name from provider',namespace,value)==(entry['id'],'provider_id')
    for association,tier,aliases in (
            ('GER','elite',('Bayern München','FC Bayern München',' bayern münchen ')),
            ('GER','strong',('Dortmund','BVB','Borussia Dortmund')),
            ('GER','strong',('Leverkusen','Bayer Leverkusen','Bayer 04 Leverkusen')),
            ('GER','upper',('Stuttgart','VfB Stuttgart')),
            ('GER','upper',('Wolfsburg','VfL Wolfsburg')),
            ('ENG','elite',('Manchester City','Man City')),
            ('ENG','strong',('Newcastle United','Newcastle')),
            ('ENG','strong',('Tottenham Hotspur','Spurs')),
            ('ENG','upper',('Brighton & Hove Albion','Brighton')),
            ('ENG','upper',('Nottingham Forest',"Nott'm Forest")),
            ('FRA','elite',('PSG','Paris SG','Paris Saint-Germain')),
            ('ITA','strong',('Inter','Inter Milan','Internazionale'))):
        ids={index.resolve(association, alias)[0] for alias in aliases}
        assert len(ids)==1 and index.tiers.get(ids.pop())==tier, (association,aliases)
    for team in ('Stuttgart II','VfB Stuttgart II','Bayern Munich Women','Bayern München U19'):
        assert index.tiers.get(index.resolve('GER',team)[0],'standard')=='standard'
    assert index.resolve('ENG','Bayern Munich')[0] is None
    sample={'version':data['version'],'tiers':{},'clubs':[
        {'id':'tl:club:test:1','association':'FRA','name':'United','aliases':[],
         'source':'https://example.invalid','provider_ids':{'test':'1'}},
        {'id':'tl:club:test:2','association':'FRA','name':'United','aliases':[],
         'source':'https://example.invalid'},
        {'id':'tl:club:test:3','association':'ENG','name':'United','aliases':[],
         'source':'https://example.invalid'}]}
    collision=ClubIdentities(sample)
    assert collision.resolve('FRA','United')==(None,'ambiguous_alias')
    assert collision.resolve('ENG','United')[0]=='tl:club:test:3'
    assert collision.resolve('FRA','United','test','1')[0]=='tl:club:test:1'
    assert collision.resolve('ENG','United','test','1')==(None,'provider_conflict')

def test_archive_identity():
    rows = [dict(zip(('name','team','league'), fields), matches=2, minutes=90)
            for fields in REVIEWED_MEMBERSHIPS]
    players = [{'id': REVIEWED_MEMBERSHIPS[fields][0], 'name': fields[0],
                'team': 'Current Club', 'league': 'Current League'}
               for fields in REVIEWED_MEMBERSHIPS]
    rows += [{'name':'Test Player', 'team':'Former Club', 'league':'Ligue 1'},
             {'name':'Test Player', 'team':'Shared Club', 'league':'Ligue 1'},
             {'name':'Test Player', 'team':'Same Club', 'league':'Ligue 1', 'dob':'2004-02-03'},
             {'name':'Test Player', 'team':'Same Club', 'league':'Bundesliga', 'dob':'2004-02-03'},
             {'name':'Invalid Player'}]
    players += [{'id': pid, 'name':'Test Player', 'team':club, 'league':league, 'birth':'2004-02-03'}
                for pid,club,league in [('a','Shared Club','Ligue 1'),('b','Shared Club','Ligue 1'),
                                       ('c','Same Club','Ligue 1'),('d','Same Club','Bundesliga')]]
    rows.append(rows[-2].copy())
    before = json.dumps(rows)
    results = reconcile_archive(rows, players, {'c':[{'stats':{'matches':1}}]})
    ledger = results['rows']
    assert json.dumps(rows) == before and len(ledger) == len(rows)
    assert all(link['player_id'] == REVIEWED_MEMBERSHIPS[fields][0] and
               link['use_for_fallback'] == (link['player_id'] in REVIEWED_FALLBACKS)
               for link, fields in zip(ledger, REVIEWED_MEMBERSHIPS))
    former, shared, french, german, invalid, duplicated = ledger[len(REVIEWED_MEMBERSHIPS):]
    assert former['status'] == shared['status'] == 'unresolved'
    assert french['player_id'] == 'c' and not french['use_for_fallback']
    assert german['player_id'] == duplicated['player_id'] == 'd' and not german['use_for_fallback']
    assert invalid['status'] == 'rejected' and results['duplicate_rows'] == 1
    assert german['observation_id'] == duplicated['observation_id']
    # Dot's negative controls apply equally to exact and reviewed assignments.
    manual={**players[0], 'birth':'2004-02-03', 'tm_player_id':'701'}
    raw={'name':'Test Player','team':'Same Club','league':'Ligue 1'}
    exact={**players[-2], 'tm_player_id':'701'}
    for observation,player in ((rows[0],manual),(raw,exact)):
        errors=[{**observation,'dob':'1990-02-03'},
                {**observation,'dob':'2004-02-03','transfermarkt_id':'702'}]
        links=reconcile_archive(errors,[player],{})['rows']
        assert [(link['status'],link['reason']) for link in links]==[
            ('unresolved','conflicting_birth_dates'),('unresolved','conflicting_external_ids')]
    assert reconcile_archive([raw],[exact],{})['rows'][0]['status']=='unresolved'
    proof={**raw,'transfermarkt_id':'701'}
    assert reconcile_archive([proof],[exact],{})['rows'][0]['player_id']=='c'
    other={**exact,'id':'e','tm_player_id':'702'}
    assert reconcile_archive([proof],[exact,other],{})['rows'][0]['player_id']=='c'
    assert reconcile_archive([{**raw,'dob':'2004-02-03'}],[exact,other],{})['rows'][0]['status']=='unresolved'
    old_same_league={'c':[{'id':'tm-FR1','source':'historical_appearances','stats':{'matches':14}}]}
    candidate=reconcile_archive([raw],[exact],old_same_league)['rows'][0]
    assert candidate['status']=='unresolved' and not candidate.get('use_for_fallback')


def test_pitch_identity():
    players=[{'id':'a','name':'Alex Test','team':'Original','league':'Premier League','dob':'2004-02-03'},
             {'id':'b','name':'Alex Test','team':'Other','league':'Premier League','dob':'1990-02-03'},
             {'id':'c','name':'Casey Test','team':'Original','league':'Premier League'},
             {'id':'d','name':'Another Test','team':'Original','league':'Premier League'}]
    move={'from_club':'Original','from_league':'Premier League','to_club':'Target',
          'to_league':'Bundesliga','starts_on':'2026-09-01','through':'2027-06-30',
          'parent_club':'Contract Owner','source':'https://example.invalid/loan'}
    config={'verified_match_club_changes':{'a':move},'players':{'Another Test':{
        'player_id':'d','club':'Original','league':'Premier League',
        'source':'https://example.invalid/registration','source_as_of':'2026-11-01'}}}

    def row(pid,external,team,**evidence):
        return {'player_id':pid,'pitch_id':external,'team':team,'stats':{'minutes':90},**evidence}

    before=row('a','p_FIXED1','Original',birth_date='2004-02-03')
    after=row('a','p_FIXED1','Target')
    foreign=row('a','p_WRONG1','Other')
    wrong_birth=row('b','p_FIXED1','Other')
    first=row('c','p_FIRST1','Original')
    second=row('c','p_SECON1','Original')

    def match(day,home,away,*rows,league='Premier League'):
        return {'date':day,'home_team_name':home,'away_team_name':away,
                'season':'2026/27','league':league,'players':rows}

    snapshot={'player_details':{'p_FIXED1':{'birth':{'date':'2004-02-03'}}},'matches':{
        'before':match('2026-08-29','Original','Other',before,foreign),
        'after':match('2026-09-05','Target','Opponent',after,league='Bundesliga'),
        'legacy':match('2026-09-12',None,None,after,league='Bundesliga'),
        'outside':match('2026-09-05','Original','Other',before,wrong_birth),
        'ambiguous':match('2026-10-03','Original','Opponent',first,second),
        'unverified':match('2026-10-03','Other','Opponent',row('d','p_STRAY1','Other')),
    }}
    untouched=json.dumps(snapshot)
    trusted,moves,dated_prior,audit,review=reconcile_pitch(snapshot,players,{},config,date(2026,12,15))
    assert json.dumps(snapshot)==untouched
    assert trusted['before']['players']==[before] and ('a','before') in dated_prior
    assert trusted['after']['players']==trusted['legacy']['players']==[after]
    assert moves['a']==move and audit['accepted']==3
    assert all(not trusted[mid]['players'] for mid in ('outside','ambiguous','unverified'))
    assert {e[-1] for e in review}=={'ambiguous_external_link','conflicting_birth_dates',
                                   'outside_verified_club_spell','unverified_person_club_link'}
    # The same loan remains part of historical statistics after expiration.
    expired,_,past,_,_=reconcile_pitch(snapshot,players,{},config,date(2027,7,3))
    assert expired==trusted and past==dated_prior
    profile=dict(players[0])
    apply_verified([profile],trusted,config,date(2026,12,15),club_changes=moves)
    assert profile['team']=='Target'
    assert profile['registrationEvidence']['parent_club']=='Contract Owner'
    assert profile['registrationEvidence']['through']=='2027-06-30'
    profile=dict(players[0])
    apply_verified([profile],expired,config,date(2027,7,3),club_changes=moves)
    assert 'registrationEvidence' not in profile


def test_club_season_eligibility():
    player={'id':'a','name':'Example Player','team':'RCD Mallorca','league':'La Liga',
            'birth':'2004-02-03','clubSource':'https://example.invalid/registration'}
    row={'player_id':'a','pitch_id':'p_123ABC','team':'Mallorca','stats':{'goals':1}}
    prior={'date':'2026-04-11','season':'2025/26','league':'La Liga','competition_id':140,
           'home_team_name':'Mallorca','away_team_name':'Previous Opponent','players':[row]}
    recent={**prior,'date':'2026-08-21','season':'2026/27','league':'Segunda División','competition_id':'es-2'}
    corroborating={**recent,'date':'2026-08-27','away_team_name':'Another Opponent','players':[]}
    matches={'prior':prior,'recent':recent,'corroborating':corroborating}
    today=date(2026,12,15)
    divisions=club_season_divisions(matches,today)
    assert ('ESP','mallorca','2025/26') not in divisions
    assert divisions['ESP','mallorca','2026/27']['league']=='Segunda División'
    assert not club_season_divisions({'one':recent,'same_day':{**corroborating,'date':recent['date']}},today)
    assert not club_season_divisions({**matches,'conflict':{**recent,'league':'La Liga','competition_id':140}},today)
    apply_club_divisions([player],divisions,today)
    assert player['team']=='RCD Mallorca' and player['league']=='Segunda División'
    assert player['clubLeagueEvidence']['season']=='2026/27'
    identity={**player,'league':'La Liga'}
    catalogue={'Example Player':{'player_id':'a','club':'RCD Mallorca','league':'La Liga',
                                 'source_as_of':'2026-08-20','source':'https://example.invalid/snapshot'}}
    trusted,_,_,_,_=reconcile_pitch({'matches':matches},[identity],{}, {'players':catalogue},today)
    assert trusted['prior']['players']==trusted['recent']['players']==[row]
    assert 'minutes' not in trusted['recent']['players'][0]['stats']
    only_one={'prior':prior,'recent':recent}
    rejected,_,_,_,_=reconcile_pitch({'matches':only_one},[identity],{}, {'players':catalogue},today)
    assert rejected['prior']['players']==[row] and not rejected['recent']['players']


def test_calendar_club_history():
    player={'id':'a','name':'Example Player','birth':'2004-02-03','team':'Current Club','league':'Allsvenskan'}
    source='https://example.invalid/registration'
    move={'from_club':'Second Club','from_league':'MLS','to_club':'Current Club','to_league':'Allsvenskan',
          'birth':player['birth'],'starts_on':'2026-07-22','kind':'permanent_transfer','source':source,
          'prior_playing_spells':[
              {'club':'First Club','league':'Allsvenskan','starts_on':'2024-04-01',
               'ends_before':'2026-01-24','source':'https://example.invalid/first-club'},
              {'club':'Second Club','league':'MLS','starts_on':'2026-01-26',
               'ends_before':'2026-07-22','source':'https://example.invalid/second-club'}]}

    def fixture(day,club,league='Allsvenskan',**identity):
        return {'date':day,'season':day[:4],'league':league,'home_team_name':club,'away_team_name':'Opponents',
                'players':[{'player_id':'a','pitch_id':'p_TEST01','team':club,'stats':{'minutes':45},**identity}]}

    snapshot={'matches':{
        'old':fixture('2024-04-01','First Club'),
        'next_year':fixture('2025-05-24','First Club'),
        'mls':fixture('2026-03-16','Second Club','MLS'),
        'now':fixture('2026-07-22','Current Club'),
        'gap':fixture('2026-01-25','First Club'),
        'stale':fixture('2026-08-01','Second Club','MLS'),
        'namesake':fixture('2025-05-25','First Club',pitch_id='p_TEST02',birth='1997-02-03'),
    }}
    cfg={'verified_match_club_changes':{'a':move}}
    assert not player_registrations([dict(player,birth='1997-02-03')],{},cfg)[1]
    assert not player_registrations([dict(player,birth=None)],{},cfg)[1]
    observed,_,past,_,_=reconcile_pitch(snapshot,[player],{},cfg,date(2026,12,15))
    assert set(past)=={('a','old'),('a','next_year'),('a','mls')}
    assert past['a','next_year']=='https://example.invalid/first-club'
    assert past['a','mls']=='https://example.invalid/second-club'
    assert observed['now']['players']
    assert all(not observed[match]['players'] for match in ('gap','stale','namesake'))
    single_move={k:v for k,v in move.items() if k!='prior_playing_spells'}
    _,_,past,_,_=reconcile_pitch(snapshot,[player],{}, {'verified_match_club_changes':{'a':single_move}},
                                 date(2026,12,15))
    assert ('a','mls') in past


def test_club_evidence_expiry():
    # Fixtures include a cross-league move, a cup match and an appearance
    # with a goal but no measured minutes. Neither October nor November
    # fixtures acquire or lose evidence when the build date moves.
    players=[
        {'id':'a','name':'Alex Test','birth':'2004-02-03','team':'Archive','league':'Danish Superliga'},
        {'id':'b','name':'Blake Test','team':'Archive','league':'Danish Superliga'},
    ]

    def fixture(day,league,season,club,pid='a',code=None,stats=None,**identity):
        return {'date':day,'league':league,'season':season,'competition_id':code,
                'home_team_name':club,'away_team_name':'Opponent',
                'players':[{'player_id':pid,'pitch_id':{'a':'p_Test01','b':'p_Test02'}[pid],
                            'team':club,'stats':stats or {'minutes':45},**identity}]}

    fixtures={
        'm_prev01':fixture('2026-08-04','Ekstraklasa','2026/27','Previous'),
        'm_prev02':fixture('2026-08-17','Ekstraklasa','2026/27','Previous'),
        'm_legacy':{**fixture('2026-10-10','Allsvenskan','2026','Swedish Club'),
                    'home_team_name':None,'away_team_name':None},
        'm_now001':fixture('2026-10-24','Allsvenskan','2026','Swedish Club'),
        'm_now002':fixture('2026-11-01','Allsvenskan','2026','Swedish Club',stats={'goals':1}),
        'm_cupold':{**fixture('2026-10-01','UEFA Europa League','2026/27','Swedish Club',
                              code=3,stats={'assists':1}),
                    'home_team_name':None,'away_team_name':None},
        'm_cupbad':{**fixture('2026-09-29','UEFA Champions League','2026/27','Swedish Club',
                              code=2,stats={'assists':9}),
                    'home_team_name':None,'away_team_name':None},
        'm_cup001':fixture('2026-11-05','UEFA Europa League','2026/27','Swedish Club',code=3),
        'm_bad001':fixture('2026-09-01','Allsvenskan','2026','Unrelated',birth='1997-02-03'),
        'm_bad002':fixture('2026-09-06','Allsvenskan','2026','Unrelated',birth='1997-02-03'),
        'm_isol01':fixture('2026-09-18','Allsvenskan','2026','Isolated'),
        'm_one001':fixture('2026-08-04','Ekstraklasa','2026/27','First',pid='b'),
        'm_one002':fixture('2026-08-17','Ekstraklasa','2026/27','Second',pid='b'),
        'm_one003':fixture('2026-08-26','Ekstraklasa','2026/27','First',pid='b'),
    }
    snapshot={'matches':{mid:{**match,'id':mid} for mid,match in fixtures.items()}}
    expected={('a',mid) for mid in (
        'm_prev01','m_prev02','m_legacy','m_now001','m_now002','m_cupold','m_cup001')}
    for day,current in ((date(2026,12,16),True),(date(2026,12,17),False),(date(2027,1,3),False)):
        observed,_,_,audit,_=reconcile_pitch(snapshot,players,{}, {},day)
        assert audit['reasons']['conflicting_birth_dates']==2
        assert ('a' in reliable_current_membership(observed,day))==current
        historic=tournaments_build.corroborated_club_appearances(observed)
        assert historic==expected,(day,historic)
        assert observed['m_now002']['players'][0]['stats']=={'goals':1}


def test_dot_snapshot(site):
    from refresh_guard import (index_tournament_history, load_site, replay_verified_match_cache,
                               verify_archived_appearances, verify_dated_match_history)
    from sync_pitchapi import team_norm

    root=load_site(site)
    players={str(p['id']):p for p in root['players']}
    assert len(players)==len(root['players'])==10557
    registry=('\n'.join(sorted(players))+'\n').encode()
    assert hashlib.sha256(registry).hexdigest()=='818a66a086c4267604574ccda7f4e4bdf190187109ec2174310222f33b137772'
    print('Archived source totals retained:',verify_archived_appearances(root))
    retained=index_tournament_history(root)
    fields=('matches','minutes','goals','assists')
    assert ('2025/26','tm-player-662446','tm-RU1') not in retained
    castillo=retained['2025/26','tm-player-660000','tm-RU1']
    assert tuple(castillo.get(field) for field in fields)==(9,424,0,0),castillo
    goalkeeper=retained['2025/26','tm-player-662446','tm-PO1']
    assert tuple(goalkeeper.get(field) for field in fields)==(15,1350,0,0),goalkeeper
    for pid,code,expected in (
        ('tm-player-1317563','tm-RU1',(7,308,0,0)),
        ('tm-player-1367276','tm-PO1',(2,36,0,0)),
        ('tm-player-321095','tm-A1',(9,527,0,0)),
        ('tm-player-549354','tm-SC1',(12,994,0,5)),
        ('tm-player-568155','tm-ES2',(13,621,4,1)),
        ('tm-player-589273','pl-league',(6,389,0,1)),
        ('tm-player-620164','tm-EL',(3,143,0,0)),
        ('tm-player-620164','tm-SC1',(10,473,0,1)),
        ('tm-player-630032','mx-league',(6,213,0,0)),
        ('tm-player-698931','tm-RU1',(3,270,None,None)),
        ('tm-player-724966','tm-A1',(8,436,0,0)),
        ('tm-player-744074','tm-PO1',(5,447,0,0)),
        ('tm-player-793873','pl-league',(1,28,0,0)),
        ('tm-player-984544','tm-ES2',(6,151,0,0)),
        # Additional cases exposed by replay after the calendar-year boundary.
        ('fbref2526-daley-blind','tm-NL1',(3,29,0,0)),
        ('fbref2526-chidozie-awaziem','tm-TR1',(9,693,2,0)),
        ('fbref2526-vasilije-adzic','tm-IT1',(9,447,3,1)),
        ('seed-0089','tm-TR1',(8,447,2,0)),
        ('seed-0089','tm-CL',(3,144,0,1)),
        ('seed-0120','tm-IT1',(5,105,1,0)),
        ('tm-player-528652','tm-NL1',(1,22,0,0)),
        ('tm-player-782935','tm-TR1',(1,90,0,0)),
        ('tm-player-118302','pitch-l_4MPd7x',(3,247,1,0)),
        ('tm-player-119574','pitch-l_4MPd7x',(3,211,0,0)),
    ):
        actual=retained.get(('2026/27',pid,code),{})
        assert all(actual.get(field,-1)>=minimum for field,minimum in zip(fields,expected)
                   if minimum is not None),(pid,code,actual)

    # Calendar-year competitions must be recognized through their verified
    # fixtures even when the site has no separate competition ID in its menu.
    for pid,code,expected in (
        ('fbref2526-lucas-beltran','pitch-l_45VZuL',(3,139,0,0)),
        ('fbref2526-thiago-almada','pitch-l_45VZuL',(3,270,2,1)),
        ('tm-player-192557','pitch-l_2ApGa4',(2,180,0,0)),
        ('tm-player-266807','pitch-l_45VZuL',(3,247,4,0)),
        ('tm-player-308133','pitch-l_2ApGa4',(3,206,1,0)),
        ('tm-player-341110','pitch-l_45VZuL',(3,35,0,0)),
        ('tm-player-422460','pitch-l_2ApGa4',(2,38,0,0)),
        ('tm-player-423112','pitch-l_2ApGa4',(3,128,0,0)),
        ('tm-player-553663','pitch-l_45VZuL',(3,145,0,0)),
        ('tm-player-693037','pitch-l_2ApGa4',(3,172,0,0)),
        ('tm-player-700933','pitch-l_2ApGa4',(3,157,0,0)),
        ('tm-player-708099','pitch-l_2ApGa4',(2,99,0,0)),
        ('tm-player-849429','pitch-l_2ApGa4',(2,180,2,0)),
    ):
        values=retained.get(('2026',pid,code),{})
        assert all(values.get(field,-1)>=minimum for field,minimum in zip(fields,expected)),(pid,code,values)

    season=root['liveTournamentStats']['2026/27']

    def competition(pid,code):
        rows=[row for row in season.get(pid,()) if str(row['id'])==code or row['name']==code]
        assert len(rows)==1,(pid,code,rows)
        return rows[0]

    for pid,team,league,code,minimums in (
        ('489580','St Mirren','Scottish Premiership','sco-league',(15,1195,1,0)),
        ('569577','Sporting Charleroi','Belgian Pro League','144',(3,193,0,1)),
        ('549653','Westerlo','Belgian Pro League','144',(3,244,1,0)),
        ('tm-player-510396','UD Las Palmas','Segunda División','es-2',(13,1121,1,0)),
        ('tm-player-513031','RCD Mallorca','Segunda División','es-2',(9,415,0,0)),
        ('tm-player-546212','PAOK Thessaloniki','Greek Super League','gr-league',(3,270,0,0)),
        ('tm-player-941867','Excelsior','Eredivisie','nl-league',(6,235,1,0)),
        ('tm-player-908936','Gil Vicente','Primeira Liga','94',(10,330,0,0)),
        ('tm-player-357165','Universitatea Craiova','Romanian SuperLiga','Romanian SuperLiga',(3,134,0,0)),
    ):
        player=players[pid]
        if (player.get('clubSourceAsOf') or '')<='2026-12-15' and root['clubEvidenceAsOf']<='2027-06-30':
            assert (team_norm(player['team']),player['league'])==(team_norm(team),league),(pid,player)
        stats=competition(pid,code)['stats']
        assert all(stats.get(key) is not None and stats[key]>=minimum for key,minimum in
                   zip(('matches','minutes','goals','assists'),minimums)),(pid,code,stats)
        row=competition(pid,code)
        if root['clubEvidenceAsOf']<='2027-06-30':
            assert any(str(choice['id'])==str(row['id']) and choice['data_available']
                       for choice in root['currentCompetitionByPlayer'][pid]),(pid,code)
    for pid,parent in (('489580','Liverpool'),('569577','Aston Villa'),('549653','Coventry City')):
        if (players[pid].get('clubSourceAsOf') or '')<='2026-12-15' and root['clubEvidenceAsOf']<='2027-06-30':
            loan=players[pid]['registrationEvidence']
            assert loan['status']=='on_loan' and loan['parent_club']==parent,(pid,loan)
            assert loan['starts_on']<=loan['as_of'] and loan['through_season']=='2026/27',(pid,loan)
    assert competition('tm-player-357165','848')['stats']['minutes']>=207
    for pid,code,min_minutes in (('tm-player-670710','94',209),('tm-player-911985','144',270)):
        assert competition(pid,code)['stats']['minutes']>=min_minutes
    hull=competition('232905','39')
    assert hull['verified_previous_club'] and (hull['stats']['matches'],hull['stats']['minutes'])==(2,50)
    boudri='roster-0141-20261026'
    for year,expected in (('2024',(22,871,2,0)),('2025',(26,2036,6,2))):
        allsvenskan=[r for r in root['liveTournamentStats'][year].get(boudri,())
                     if str(r['id'])=='se-league' or r['name']=='Allsvenskan']
        assert len(allsvenskan)==1,(boudri,year,allsvenskan)
        assert tuple(allsvenskan[0]['stats'].get(k) for k in fields)==expected,(boudri,year,allsvenskan)
    if (players[boudri].get('clubSourceAsOf') or '')<='2026-12-15':
        assert players[boudri]['league']=='Allsvenskan'
        assert {str(c['id']) for c in root['currentCompetitionByPlayer'][boudri] if c['data_available']} >= {'253','se-league'}
    played_2026=root['liveTournamentStats']['2026'][boudri]
    mls=[r for r in played_2026 if str(r['id'])=='253']
    sweden=[r for r in played_2026 if str(r['id'])=='se-league']
    assert len(mls)==len(sweden)==1 and mls[0]['source']=='asa_mls'
    assert mls[0]['verified_previous_club'] and mls[0]['stats']['matches']>=4
    assert sweden[0]['stats']['matches']>=5 and sweden[0]['stats']['assists']>=2
    rejected={
        ('115556','p_1ocsah'),('457569','p_3z8YIB'),('457569','p_0HRcb9'),('561245','p_0U2ULu'),
        ('tm-player-671145','p_4Ib6wy'),('tm-player-671145','p_3DGM5p'),
        ('tm-player-257062','p_0tEC3b'),('tm-player-91059','p_4Xos2q'),('tm-player-879236','p_0Ba9vW'),
        ('tm-player-1294052','p_2q4CXs'),('tm-player-1296876','p_3TZ3o5'),
        ('tm-player-308989','p_3wSjK2'),('tm-player-526111','p_1vCJaN'),
        ('tm-player-608382','p_29xFOf'),('tm-player-670710','p_2nvpAR'),
        ('tm-player-814306','p_09rYFN'),('tm-player-911985','p_1teYIk'),('tm-player-908936','p_0IGUYL'),
    }
    matches,dated_past=replay_verified_match_cache(date.fromisoformat(root['clubEvidenceAsOf']),include_history=True)
    history=verify_dated_match_history(root,matches,dated_past)
    assert history['2024']>=22 and history['2025']>=26
    by_player=defaultdict(set)
    by_external=defaultdict(set)
    by_day=defaultdict(set)
    for match in matches.values():
        for row in match['players']:
            pid=str(row['player_id'])
            external=row['pitch_id']
            assert (pid,external) not in rejected,(pid,external)
            by_player[pid].add(external)
            by_external[external].add(pid)
            if tournaments_build.positive_appearance(row):
                by_day[pid,match['date'][:10]].add(team_norm(row['team']))
    assert all(len(keys)==1 for pool in (by_player,by_external,by_day) for keys in pool.values())
    for mid in ('m_42kFUf','m_0pAhUR','m_0xpfP6'):
        aliased=[row for row in matches[mid]['players'] if row['player_id']=='tm-player-357165']
        assert len(aliased)==1 and aliased[0]['pitch_id']=='p_0uK9RA',mid
    print('Dot acceptance: 10,557 stable IDs, verified loans, club divisions, match history and namesakes')


def test_premier_registration_evidence():
    profile={'id':'123','name':'Example Player','team':'Old Club','league':'Premier League','birth':'2004-02-03'}
    published={'pl_code':'123','name':'Example Player','team':'Old Club','dob':'2004-02-03',
               'as_of':'2026-12-13T11:00:00+00:00','fixture_ids':['1'],'stats':{'minutes':43}}
    fixtures={'1':{'kickoff':'2026-08-23T12:00:00+00:00','home':'Old Club','away':'Opponent'}}
    zero={**published,'stats':{'minutes':0,'starts':0,'goals':0,'assists':0}}
    registered,_=player_registrations([profile],{'123':published},{},fixtures)
    assert registered['123'][-1]=='2026-08-23'
    for row in (zero,{**published,'fixture_ids':['9']}):
        registered,_=player_registrations([profile],{'123':row},{},fixtures)
        assert not registered['123'][-1]
    old_birth={**published,'dob':'2004-06-03'}
    correction={'123':{'observed_birth':'2004-06-03','birth':'2004-02-03','name':'Example Player',
                       'club':'Old Club','source':'https://example.invalid/player'}}
    assert apply_premier_league_identity([profile],{'123':old_birth})=={}
    resolved=apply_premier_league_identity([profile],{'123':old_birth},correction)
    assert resolved['123']['dob']=='2004-02-03' and old_birth['dob']=='2004-06-03'
    for row in ({**old_birth,'pl_code':'999'},{**old_birth,'name':'Other Player'},
                {**old_birth,'dob':'1990-06-03'},{**old_birth,'team':'Other Club'}):
        assert apply_premier_league_identity([profile],{'123':row},correction)=={}


def test_goal_assist_evidence():
    known={'stats':{'matches':4,'minutes':360,'goals':3,'assists':1}}
    missing_minutes={'stats':{'matches':1,'goals':2,'assists':0}}
    missing_assists={'stats':{'matches':1,'minutes':45,'goals':0}}
    unused={'stats':{'matches':0,'minutes':0,'goals':0,'assists':0}}
    partial={'stats':{'matches':2,'minutes':120,'goals':1},
             'basic_metric_match_coverage':{'goals':1},'basic_metric_minutes':{'goals':45}}
    evidence=tournaments_build.basic_metric_evidence
    assert evidence([known,unused],'goals')==(360,False)
    assert evidence([known,missing_minutes],'goals')==(0,False)
    assert evidence([known,missing_assists],'assists')==(360,True)
    assert evidence([known,missing_minutes,missing_assists],'assists')==(0,True)
    assert evidence([known,partial],'goals')==(405,True)

def test_premier_fixture_merge():
    resolver=PremierLeagueFixtures({})
    when='2026-12-12'
    assert resolver.identify(when,('Liverpool','Leeds'))=='148'
    before={'as_of':when+'T03:00:46Z','team':'Liverpool','stats':{'minutes':1141}}
    same_day={**before,'as_of':when+'T23:00:00Z'}
    included={**same_day,'fixture_ids':['148'],'match_coverage':'complete_fixture_logs'}
    missing={**same_day,'fixture_ids':['1'],'match_coverage':'complete_fixture_logs'}
    assert resolver.outside_aggregate(before,when,'148',None)
    assert not resolver.outside_aggregate(same_day,when,'148',None)
    assert not resolver.outside_aggregate(included,when,'148',None)
    assert resolver.outside_aggregate(missing,when,'148',None)
    pid='494595'
    players={pid:{'league':'Premier League'}}
    data=defaultdict(list)
    key=('2026/27',pid,'39')
    day=date.fromisoformat(when)
    assert resolver.add_official(data,{pid:before},players,day,None)[pid]['fixture_id']=='pl:148'
    resolver.add_official(data,{pid:before},players,day,None)
    assert data[key]==[('pl:148',{'minutes':90,'starts':1,'goals':0,'assists':0},when)]
    assert not resolver.add_official(defaultdict(list),{pid:included},players,day,None)

def main():
    mls={'id':253,'source':'asa_mls','as_of':'2026-10-10','stats':{'minutes':45}}
    assert tournaments_build.dated_league_minutes('2026',mls)
    assert not tournaments_build.dated_league_minutes('2026/27',mls)
    for change in ({'id':39},{'source':'pl_catalogue'},{'as_of':None},
                   {'stats':{'minutes':None}},{'stats':{'minutes':0}}):
        assert not tournaments_build.dated_league_minutes('2026',{**mls,**change})
    test_archive_identity()
    test_pitch_identity()
    test_club_season_eligibility()
    test_calendar_club_history()
    test_club_evidence_expiry()
    test_premier_registration_evidence()
    test_goal_assist_evidence()
    test_club_identities()
    test_premier_fixture_merge()
    assert tournaments_build.archive_competition_id('nl-league') == 'tm-NL1'
    assert tournaments_build.archive_competition_id(' Eredivisie ') == 'tm-NL1'
    assert tournaments_build.archive_competition_id('cup-netherlands') == 'tm-NLP'
    assert tournaments_build.archive_competition_id(2) == 'tm-CL'
    assert tournaments_build.archive_competition_id('tm-CLQ') == 'tm-CLQ'
    totals, counts, minutes, _, invalid_starts, finishing = tournaments_build.pitch_totals([
        ('a', {'minutes': 45, 'goals': 0, 'xg': 0, 'shots': 1, 'starts': 1}, '2026-11-12'),
        ('a', {'minutes': 45, 'xg': 0, 'shots': 1, 'starts': 1}, '2026-11-12'),
        ('b', {'minutes': 90, 'shots': 3}, '2026-11-13'),
        ('c', {'goals': 1, 'shots': 2}, '2026-11-14'),
        ('d', {'minutes': 0, 'starts': 1}, '2026-11-15'),
    ])
    assert totals['matches'] == 3 and totals['starts_min'] == 1 and invalid_starts == 1
    assert counts['xg'] == 1 and minutes['xg'] == 45 and totals['xg'] == 0
    assert counts['shots'] == 3 and minutes['shots'] is None
    assert finishing == {'goals':0,'xg':0,'minutes':45}
    totals, _, _, _, invalid_starts, _ = tournaments_build.pitch_totals([
        (match_id, {'minutes':45,'starts':starts}, '2026-11-12')
        for match_id,starts in (
            ('a',0), ('a',0), ('b',True), ('c',2), ('d',1), ('d',0), ('e',None)
        )
    ])
    assert totals['matches']==5 and totals['starts_min']==0 and 'starts' not in totals
    assert totals['starts_verified_matches']==1 and invalid_starts==3
    assert tournaments_build.merge_start_totals({'starts':2},{'starts_verified_matches':0}) == {'starts_min':2}
    assert tournaments_build.merge_start_totals({'starts':0},{'starts_verified_matches':0}) == {'starts_min':0}
    assert tournaments_build.merge_start_totals({}, {'starts':1}) == {'starts_min':1}
    assert tournaments_build.merge_start_totals({'starts':2},{'starts':1}) == {'starts':3}
    assert tournaments_build.merge_start_totals({}, {'starts_verified_matches':0}) == {}
    stats={'minutes':90}
    current=[('a',stats,'2026-11-22'),('b',stats,'2026-11-30')]
    old=[('old','c',stats,'2026-10-01'),('old','d',stats,'2026-10-10')]
    assert tournaments_build.prior_domestic_appearances(current,old+[old[0]])==[row[1:] for row in old]
    assert not tournaments_build.prior_domestic_appearances(current,[old[0],('other',*old[1][1:])])
    assert not tournaments_build.prior_domestic_appearances(current,old+[('old','e',stats,'2026-11-22')])
    assert not tournaments_build.prior_domestic_appearances(current,old+[('old','c',stats,'2026-10-11')])
    assert not tournaments_build.prior_domestic_appearances(
        current+[('early',{'goals':1},'2026-10-08')],old)
    assert tournaments_build.prior_domestic_appearances(
        current+[('unused',{'minutes':0,'goals':0},'2026-10-08')],old)==[row[1:] for row in old]
    assert not tournaments_build.prior_domestic_appearances(
        [('a',stats,'2026-11-22'),('a',stats,'2026-11-30')],old)
    assert tournaments_build.prior_domestic_appearances(current+[current[0]],old)==[row[1:] for row in old]
    with tempfile.TemporaryDirectory() as tmp:
        root=pathlib.Path(tmp)
        archive = 'TransferLab_RESTORED_2026-11-16.zip'
        shutil.copyfile(ROOT/archive,root/archive)
        subprocess.check_call([sys.executable,str(ROOT/'scripts'/'prepare.py')],cwd=root,
                              stdout=subprocess.DEVNULL)
        page=(root/'_site'/'index.html').read_text(encoding='utf-8')
        person={'api_id':12345678,'name':'Phil Foden','first':'Phil','last':'Foden',
                'team':'Manchester City','team_id':50,'photo':None,
                'birth':'2000-05-28','position':'Midfielder',
                'season':'2026/27','season_year':2026}
        comp1={**person,'competition_id':39,'competition':'Premier League',
               'games':{'matches':3,'starts':2,'minutes':240,'goals':1,'assists':0}}
        comp2={**person,'competition_id':2,'competition':'UEFA Champions League',
               'games':{'matches':2,'starts':1,'minutes':100,'goals':2,'assists':1}}
        other={**person,'api_id':99999999,'name':'Unique Test Footballer','first':'Unique','last':'Footballer',
               'team':'Example City','team_id':987,
               'competition_id':2,'competition':'UEFA Champions League',
               'games':{'matches':1,'starts':1,'minutes':90,'goals':1,'assists':0}}
        sample=root/'synthetic.json'
        sample.write_text(json.dumps({'updated_at':'2026-11-17T00:00:00+00:00',
            'status':'partial','coverage':[{'id':39,'year':2026,'loaded_pages':1,'total_pages':30}],
            'records':[comp1,comp2,other,{**other,'competition_id':39,'competition':'Premier League'}]}),encoding='utf-8')
        # Free-feed synthetic test data are never written to the published site.
        seed=re.search(r'<script id="embeddedData" type="application/json">(.*?)</script>',page,re.S)
        original=json.loads(seed.group(1))
        foden_id=next(str(p['id']) for p in original['players'] if p['name']=='Phil Foden' and p['team']=='Manchester City')
        mbappe_id=next(str(p['id']) for p in original['players'] if 'Mbapp' in p['name'] and p['team']=='Real Madrid')
        hakimi_id=next(str(p['id']) for p in original['players'] if p['name']=='Achraf Hakimi' and p['team']=='Paris Saint-Germain')
        (root/'data').mkdir(exist_ok=True)
        (root/'data'/'free_sources.json').write_text(json.dumps({
            'last_success_at':'2026-11-17T00:00:00Z','profiles_verified':1,
            'players_with_current_stats':1,'matches':{
                'Premier League':[{'date':'2026-11-16','home':'Arsenal','away':'Chelsea',
                    'home_goals':2,'away_goals':1,'provider':'OpenFootball','is_player_stat':False}]
            },'players':{foden_id:{'sportsdb_id':'34500',
                'stats':[{'id':'tsdb-5999','name':'Other Competition','season':'2026/27',
                          'source':'thesportsdb_sample','stats':{'goals':2,'minutes':90}}]}}}),
          encoding='utf-8')
        pl_other=next(p for p in original['players']
                      if p.get('league')=='Premier League' and p.get('name')!='Phil Foden')
        other_pid=str(pl_other['id'])
        (root/'data'/'pl_current.json').write_text(json.dumps({
            'published_at':'2026-11-10T10:00:00',
            'players':{foden_id:{'name':'Phil Foden','team':'Manchester City',
                       'pl_code':foden_id,'dob':'2000-05-28','as_of':'2026-11-10T10:00:00'},
                       other_pid:{'name':pl_other['name'],'team':pl_other['team'],
                'as_of':'2026-11-10T10:00:00','stats':{'minutes':200,'starts':2,'goals':2,'assists':1}}}
        }),encoding='utf-8')
        (root/'data'/'pitchapi.json').write_text(json.dumps({
            'key_configured':True,'updated_at':'2026-11-22T19:00:00Z',
            'matches':{
                'm_B9cD4e':{'id':'m_B9cD4e','date':'2026-11-15',
                  'season':'2026/27','league':'Premier League','league_id':'l_PL1',
                  'competition_id':39,
                  'players':[{'player_id':other_pid,'pitch_id':'p_Xy1abc','team':pl_other['team'],
                              'stats':{'minutes':90,'starts':1,'goals':1,'assists':0}}]},
                'm_H3jK4l':{'id':'m_H3jK4l','date':'2026-11-18',
                  'season':'2026/27','league':'Premier League','league_id':'l_PL1',
                  'competition_id':39,
                  'players':[{'player_id':other_pid,'pitch_id':'p_Xy1abc','team':pl_other['team'],
                              'stats':{'minutes':35,'goals':0,'assists':0}}]},
                'm_S7tA8r':{'id':'m_S7tA8r','date':'2026-11-19',
                  'season':'2026/27','league':'Premier League','league_id':'l_PL1',
                  'competition_id':39,
                  'players':[{'player_id':other_pid,'pitch_id':'p_Xy1abc','team':pl_other['team'],
                              'stats':{'starts':1}}]},
                'm_T6eA2m':{'id':'m_T6eA2m','date':'2026-11-20',
                  'season':'2026/27','league':'Premier League','league_id':'l_PL1',
                  'competition_id':39,'home_team_name':'Unrelated A','away_team_name':'Unrelated B',
                  'players':[{'player_id':other_pid,'pitch_id':'p_Xy1abc','team':pl_other['team'],
                              'stats':{'minutes':90,'goals':4}}]},
                'm_C8pQ7r':{'id':'m_C8pQ7r','date':'2026-11-05',
                  'season':'2026/27','league':'Premier League','league_id':'l_PL1',
                  'competition_id':39,
                  'players':[{'player_id':other_pid,'pitch_id':'p_Xy1abc','team':pl_other['team'],
                              'stats':{'minutes':75,'goals':3,'assists':1}}]},
                **{mid:{'id':mid,'date':day,'season':'2026/27','league':'Premier League',
                        'league_id':'l_PL1','competition_id':39,
                        'players':[{'player_id':other_pid,'pitch_id':'p_Xy1abc','team':pl_other['team'],
                                    'stats':{'minutes':90,'goals':4}}]}
                   for mid,day in (('m_D4tE01',None),('m_D4tE02','2026-11-31'),('m_D4tE03','2099-01-01'),
                                   ('m_D4tE04','2026-06-30'))},
                'm_D1eF2g':{'id':'m_D1eF2g','date':'2026-11-16',
                  'season':'2026/27','league':'Bundesliga','league_id':'l_BUND',
                  'competition_id':78,'home_team_name':'Bayern Munich','away_team_name':'Other Club',
                  'players':[{'player_id':foden_id,'pitch_id':'p_BAD123',
                              'team':'Bayern Munich','stats':{'minutes':90,'goals':8}}]},
                'm_E1fG2h':{'id':'m_E1fG2h','date':'2026-11-16',
                  'season':'2026/27','league':'Bundesliga','league_id':'l_BUND',
                  'competition_id':78,
                  'players':[{'player_id':foden_id,'pitch_id':'p_BAD234',
                              'team':'Manchester City','stats':{'minutes':90,'goals':8}}]},
                'm_F1gH2i':{'id':'m_F1gH2i','date':'2026-11-18',
                  'season':'2026/27','league':'La Liga','league_id':'l_LL',
                  'competition_id':140,
                  'players':[{'player_id':mbappe_id,'pitch_id':'p_Mba123',
                              'team':'Real Madrid','stats':{'minutes':90,'goals':2}}]},
                'm_G2hJ3k':{'id':'m_G2hJ3k','date':'2026-11-19',
                  'season':'2026/27','league':'UEFA Champions League','league_id':'l_CL',
                  'competition_id':2,
                  'players':[{'player_id':mbappe_id,'pitch_id':'p_Mba123',
                              'team':'Real Madrid','stats':{'minutes':90,'goals':1,'xg':0.9}}]},
                'm_A1b2C3':{
                'id':'m_A1b2C3','date':'2026-11-16','season':'2026/27','league':'FA Cup',
                'league_id':'l_aB32dq','competition_id':45,'source':'PitchAPI',
                'players':[{'player_id':foden_id,'pitch_id':'p_xx0aB1',
                            'team':'Manchester City','stats':{'minutes':80,'goals':1,'xg':0.38}}]},
                'm_C9dE0f':{
                'id':'m_C9dE0f','date':'2026-11-21','season':'2026/27','league':'EFL Cup',
                'league_id':'l_EFLL','competition_id':48,'source':'PitchAPI',
                'players':[{'player_id':foden_id,'pitch_id':'p_xx0aB1',
                            'team':'Manchester City','stats':{'goals':2,'assists':1}}]},
            }}),encoding='utf-8')
        # A trusted external season total can supply the single-match 2026
        # UEFA/French super cups, even if PitchAPI does not index the cups.
        (root/'data'/'verified_competition_totals.json').write_text(json.dumps({
          'as_of':'2026-11-22','source_primary':'https://www.besoccer.com/player/achraf-hakimi-mouh',
          'players':[{'name':'Achraf Hakimi','club':'Paris Saint-Germain',
          'season':'2026/27','competition_totals':[
            {'id':61,'name':'Ligue 1','stats':{'matches':9,'minutes':659,'goals':3,'assists':3}},
            {'id':2,'name':'UEFA Champions League',
             'stats':{'matches':4,'minutes':318,'goals':0,'assists':1}},
            {'id':'uefa-super-cup','name':'UEFA Super Cup',
             'stats':{'matches':1,'minutes':90,'goals':0,'assists':0}},
            {'id':'fr-super-cup','name':'Trophée des Champions',
             'stats':{'matches':1,'minutes':90,'goals':0,'assists':0}}
          ]}]}),encoding='utf-8')
        # Transfer integration fixtures must be present in the isolated build.
        # Nothing from production is silently available inside this temp root.
        for filename in ('verified_transfers.json','profile_enrichment.json',
                         'verified_roster.json'):
            (root/'data'/filename).write_text(
                (ROOT/'data'/filename).read_text(encoding='utf-8'),
                encoding='utf-8')
        old=tournaments_build.DATA_PATH
        old_root=tournaments_build.ROOT
        try:
            tournaments_build.DATA_PATH=sample
            tournaments_build.ROOT=root
            result=tournaments_build.embed(page)
        finally:
            tournaments_build.DATA_PATH=old
            tournaments_build.ROOT=old_root
        item=re.search(r'<script id="embeddedData" type="application/json">(.*?)</script>',
                       result,re.S)
        assert item
        d=json.loads(item.group(1))
        foden=[p for p in d['players'] if p.get('name')=='Phil Foden' and p.get('team')=='Manchester City']
        assert len(foden)==1,'Must match a single existing player'
        pid=foden[0]['id']
        loaded=d['liveTournamentStats']['2026/27'][pid]
        assert {t['id'] for t in loaded}=={2,39,45,48,'tsdb-5999','eng-community-shield'},loaded
        combined=d['liveIndexStats']['2026/27'][pid]
        assert combined['goals']==8 and combined['assists']==2,combined
        assert combined['assists_min']==2 and 'goals_min' not in combined,combined
        assert combined['metricMinutes']['goals']==combined['metricMinutes']['assists']==0,combined
        assert combined['source']=='verified_multi_source_partial' and combined['source_url'] is None,combined
        assert set(combined['sourceNames'])=={t['source'] for t in loaded},combined
        assert combined['as_of']==max(str(t.get('last_match_date') or t.get('as_of') or '')[:10]
                                     for t in loaded),combined
        shield=next(x for x in loaded if x['id']=='eng-community-shield')
        assert shield['stats']['matches']==1 and shield['stats']['goals']==0
        assert shield['stats']['assists']==0 and shield['source']=='official_club_match_report'
        # Every City/Arsenal player has this tournament. Never show a dash
        # when the official squad proves the individual did not take part.
        contenders=[p for p in d['players'] if p.get('league')=='Premier League'
                    and p.get('team') in ('Manchester City','Arsenal')]
        assert len(contenders)>=20
        for athlete in contenders:
            cup=[x for x in d['liveTournamentStats']['2026/27'][str(athlete['id'])]
                 if str(x['id'])=='eng-community-shield']
            assert len(cup)==1,athlete['name']
            assert all(cup[0]['stats'].get(k) is not None
                       for k in ('matches','goals','assists')),athlete['name']
            assert any(x['id']=='eng-community-shield'
                       for x in d['currentCompetitionByPlayer'][str(athlete['id'])])
        assert d['verifiedClubFixtures']['city_players']>=1
        assert d['verifiedClubFixtures']['arsenal_players']>=1
        assert next(x for x in loaded if x['id']==45)['stats']['minutes']==80
        assert next(x for x in loaded if x['id']==2)['stats']['goals']==2
        assert not any(str(x['id'])=='78' for x in loaded), 'Foden must not show Bundesliga'
        hakimi=d['liveTournamentStats']['2026/27'][hakimi_id]
        assert {str(x['id']) for x in hakimi}=={'61','2','uefa-super-cup','fr-super-cup'},hakimi
        assert sum(x['stats']['matches'] for x in hakimi)==15,hakimi
        assert sum(x['stats']['minutes'] for x in hakimi)==1157,hakimi
        assert {str(x['id']) for x in hakimi if x['stats']['matches']==1}=={'uefa-super-cup','fr-super-cup'}
        assert {str(x['id']) for x in d['currentCompetitionByPlayer'][hakimi_id]} >= {'61','2','uefa-super-cup','fr-super-cup'}
        ucl=[x for x in d['currentCompetitionByPlayer'][mbappe_id] if str(x['id'])=='2']
        assert len(ucl)==1 and ucl[0]['data_available'] is True, ucl
        domestic=[x for x in d['currentCompetitionByPlayer'][mbappe_id] if str(x['id'])=='140']
        assert len(domestic)==1 and domestic[0]['data_available'] is True, domestic
        assert all(str(x['id'])!='78' for x in d['currentCompetitionByPlayer'][pid])
        assert "$('statStarts').textContent=s?.matchesExact===false" in result
        assert "const matchBounds=rows.map(row=>" in result
        assert "result.matchesPartialSources=" in result
        assert 'profileEvidenceLabel' in result
        assert "'uefa-super-cup':'Суперкубок УЕФА'" in result
        assert "'fr-super-cup':'Суперкубок Франции'" in result
        madrid=d['liveTournamentStats']['2026/27'][mbappe_id]
        assert {x['id'] for x in madrid}=={2,140},madrid
        assert next(x for x in madrid if x['id']==2)['stats']['goals']==1
        assert next(x for x in madrid if x['id']==140)['stats']['goals']==2
        pl_after=next(x for x in d['liveTournamentStats']['2026/27'][other_pid] if x['id']==39)
        assert pl_after['source']=='pl_catalogue_plus_pitch'
        pl_choices=[x for x in d['currentCompetitionByPlayer'][other_pid] if str(x['id'])=='39']
        assert len(pl_choices)==1 and pl_choices[0]['data_available'] is True, pl_choices
        assert pl_after['stats']['minutes']==325,pl_after
        assert pl_after['stats']['goals']==3,pl_after
        assert pl_after['matches_loaded']==2
        assert pl_after['stats'].get('starts') is None,pl_after
        assert pl_after['stats']['starts_min']==3,pl_after
        assert d['pitchRejectedStartFlags']==1
        assert d['pitchRejectedFixtureTeamRows']==1
        assert d['pitchRejectedFixtureDates']==3
        assert d['pitchRejectedDomesticSeasonDates']==1
        assert d['pitchIdentityAudit']['reasons']['ambiguous_external_link']>=1
        assert not d['pitchDomesticClubMismatchCoverage'],d['pitchDomesticClubMismatchCoverage']
        assert d['pitchRejectedStartFlagsByCompetition']=={'2026/27':{'tm-GB1':1}}
        assert "function europeanAppearanceEvidence(player)" in result
        assert "weightedEuropeanMinutes/totalMinutes" in result
        assert "setting.factor+(1-setting.factor)*evidence.share" in result
        assert "Math.max(byCompetition[category],minutes)" in result
        assert 'localizeComp(id,name,ru)' in result
        # A missing present-season stat can show a clearly dated previous
        # season, but never a fabricated zero or mislabeled current season.
        assert "stats?.archived" in result and "Архив " in result
        assert "function cardStatEvidence(p)" in result
        # Position normalization is global, sample-gated and never a
        # player-specific fixed index.
        assert "function peerNormalizedIndex(p,actual,adjusted)" in result
        assert "peers.length<25" in result
        assert "Number(actual.coverage||0)<60" in result
        assert "score:calibrated.score" in result
        # Official portraits have deterministic precedence; retries do not
        # race photographic styles between page loads.
        assert "const batch=options.slice(0,1);" in result
        assert "Premier League ID portrait" in result

        # Advanced match metrics survive the Python aggregation and JS
        # tournamentSum conversion rather than disappearing from indices.
        assert d['liveIndexStats']['2026/27'][pid]['xg']==0.38
        assert d['liveIndexStats']['2026/27'][pid]['metricMinutes']['xg']==80, (
            'xG denominator must exclude EPL, UCL and Community Shield minutes without xG')
        assert 'result.metricMinutes[metric]' in result
        assert 'const measured=s?.metricMinutes?.[k];' in result
        assert '0.80*Math.max(0.15' in result, 'Fresh independent market valuation must anchor uncertain predictions'
        assert 'eligibleRows(p,state.season)' in result
        assert 'verifiedProfileMeta' in result
        # The 8-role index must not equate a fullback's quality with only
        # the availability of tackle/recovery event feeds. All 100 weight
        # points remain normalized for every player at LB/RB.
        assert '"LB/RB":{"goals":9,"xg":14,"creation":45,"defense":32}' in result
        assert 9+14+45+32==100
        assert 'const factor=share;' in result, 'Tennis-style: season gets full in-window weight'
        assert 'const sampleStrength=Math.min(1,Math.sqrt(sample/180));' in result
        assert 'return Math.max(0,Math.min(1,(dt-start)/(end-start)));' not in result
        assert '[100,100,100,0].map((n,i)=>' in result

        assert 'opponentStrengthByPlayer' in d
        assert 'opponentDelta' in result
        assert 'transferComparison' in result
        assert 'window.transferLabForecastExport=function(includeCoverage=false)' in result
        assert "status:'insufficient_evidence'" in result
        assert 'TL valuation: ' in result
        print('TRANSFER_DIAGNOSTIC',
              [(p.get('id'),p.get('name'),p.get('team'),p.get('league'))
               for p in d['players'] if 'summerv' in p.get('name','').lower()],
              d['transferEvidenceCoverage'])
        assert d['transferEvidenceCoverage']['accepted']>=1
        summerville=next(p for p in d['players'] if p.get('name')=='Crysencio Summerville')
        moves=d['verifiedTransfersByPlayer'][str(summerville['id'])]
        assert moves[0]['reported_fee_eur_m']==70
        assert moves[0]['pre_transfer_prediction'] is None
        assert moves[0]['date']=='2026-07-24'
        assert d['profileCoverage']['with_current_player_stats']>=1
        assert 'advancedCoverageNote' in result and 'advanced_metric_coverage' in result
        assert 'competitionSelect' in result and 'renderTournamentSelector' in result
        assert 'archive-season-shortcut' in result
        assert "Show '+last+' recorded statistics" in result
        assert "ROOT.liveIndexStats?.[season]?.[String(p.id)]" in result
        assert 'freeMatchesPanel' in result
        assert d['freeMatchResults']['Premier League'][0]['home_goals']==2
        assert d['freeSourcePlayerStats']==1
        assert all(p['id']!='api-football-99999999' for p in d['players'])
        assert 'api-football-99999999' not in d['liveTournamentStats']['2026/27']
        assert len({p['id'] for p in d['players']})==len(d['players'])
    print('Competition integration tests: synthetic UCL + Premier League, identity, dedup OK')
if __name__=='__main__':
    parser=argparse.ArgumentParser()
    # Existing Actions jobs run this script after building the site.
    default_site=ROOT/'_site'/'index.html' if os.environ.get('GITHUB_ACTIONS')=='true' else None
    parser.add_argument('--site',type=pathlib.Path,default=default_site)
    arguments=parser.parse_args()
    test_mls_source_replacement()
    main()
    if arguments.site:
        test_dot_snapshot(arguments.site)
