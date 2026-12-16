#!/usr/bin/env python3
"""Refresh current player clubs from verified current-season match membership.

Immutable published transfers take priority. Unlisted transfers are accepted
only after two played matches at the same new club in a current domestic league.
No transfers inferred from a name alone or from UEFA/national-team fixtures.
"""
from __future__ import annotations
from collections import Counter,defaultdict
import datetime as dt
import json,pathlib,unicodedata,re
from profile_consistency import canonical_group
from club_identities import ASSOCIATIONS
from player_competitions import domestic_season_at, domestic_season_contains_day
from sync_pitchapi import fixture_team_names, team_norm
from player_identity import identity_conflict
from pitch_identity import club_matches, club_move_active, move_club, move_end_day

ROOT=pathlib.Path(__file__).resolve().parents[1]
VERIFIED=ROOT/'data/verified_roster.json'
LEAGUE_NAMES={
 'Premier League':'Premier League','La Liga':'La Liga','Bundesliga':'Bundesliga',
 'Serie A':'Serie A','Ligue 1':'Ligue 1','Primeira Liga':'Primeira Liga',
 'Belgian Pro League':'Belgian Pro League','Süper Lig':'Süper Lig',
 'Saudi Pro League':'Saudi Pro League','MLS':'MLS','Brasileirão':'Brasileirão',
 'Eredivisie':'Eredivisie',
 'Russian Premier League':'Russian Premier League',
 'Ukrainian Premier League':'Ukrainian Premier League',
 'Ekstraklasa':'Ekstraklasa',
 'Czech First League':'Czech First League',
 'Croatian HNL':'Croatian HNL',
 'Serbian SuperLiga':'Serbian SuperLiga',
 'Romanian SuperLiga':'Romanian SuperLiga',
 'Greek Super League':'Greek Super League',
 'Scottish Premiership':'Scottish Premiership',
 'Austrian Bundesliga':'Austrian Bundesliga',
 'Danish Superliga':'Danish Superliga',
 'Swiss Super League':'Swiss Super League',
 'EFL Championship':'EFL Championship',
 'Segunda División':'Segunda División',
 '2. Bundesliga':'2. Bundesliga',
 'Serie B':'Serie B',
 'Ligue 2':'Ligue 2',
 'Liga MX':'Liga MX',
 'A-League Men':'A-League Men',
 'Argentine Primera División':'Argentine Primera División',
 'Eliteserien':'Eliteserien',
 'Allsvenskan':'Allsvenskan',
 'J1 League':'J1 League',
 'K League 1':'K League 1'
}
ROLE_POS={'GK':'Goalkeeper','CB':'Defender','RB':'Defender','LB':'Defender',
 'AM':'Midfielder','CM':'Midfielder','DM':'Midfielder','RW':'Forward',
 'LW':'Forward','ST':'Forward','LW/RW':'Forward'}
def normalize(value):
    return ''.join(x for x in unicodedata.normalize('NFKD',str(value or '').casefold())
                   if x.isalnum() and not unicodedata.combining(x))
MATCH_CLUB_SOURCE='PitchAPI: current domestic match team'
MATCH_CLUB_MAX_AGE_DAYS=45
MATCH_CLUB_LOOKBACK_DAYS=115
DEFAULT_CLUB_MAX_AGE_DAYS=120

def compare_catalog_match_evidence(profile, evidence):
    if not evidence:
        return 'no_qualifying_cached_matches'
    if (team_norm(profile.get('team')), profile.get('league')) != (
        team_norm(evidence['team']), evidence['league']
    ):
        return 'club_or_league_differs'
    if not profile.get('clubMatchPreviousDate'):
        return 'previous_match_date_missing'
    if (profile.get('clubMatchPreviousDate'), profile.get('clubSourceAsOf')) != (
        evidence['previous_match'], evidence['last_match']
    ):
        return 'match_dates_differ'
    return 'agrees'

def reliable_current_membership(matches,as_of=None):
    """Return strongly verified recent-team observations keyed by player ID."""
    return current_membership_review(matches,as_of)[0]

def current_membership_review(matches,as_of=None):
    """Return verified memberships and reasons for rejecting other observations."""
    today=as_of or dt.date.today()
    by_id=defaultdict(list)
    mismatched_fixture_teams=set()
    for cache_id,m in (matches or {}).items():
        if not isinstance(m,dict) or m.get('league') not in LEAGUE_NAMES:
            continue
        league=m['league']
        season=domestic_season_at(league,today)
        if m.get('season')!=season:continue
        try:
            day=dt.date.fromisoformat(str(m.get('date'))[:10])
        except ValueError:continue
        if (not domestic_season_contains_day(season,day)
                or day>today or day<today-dt.timedelta(days=MATCH_CLUB_LOOKBACK_DAYS)):
            continue
        fixture_teams=fixture_team_names(m)
        for row in m.get('players') or []:
            if not row.get('team') or not row.get('player_id') or not isinstance(row.get('stats'),dict):continue
            metrics=row['stats']
            if float(metrics.get('minutes') or 0)<=0 and not any(metrics.get(k) for k in ('goals','assists')):
                continue
            pid=str(row['player_id'])
            club=team_norm(row['team'])
            if not club or (len(fixture_teams)==2 and club not in fixture_teams):
                mismatched_fixture_teams.add(pid)
                continue
            by_id[pid].append((day,club,row['team'],league,str(m.get('id') or cache_id)))
    trusted={}
    rejected={pid:'team_not_in_fixture' for pid in mismatched_fixture_teams-by_id.keys()}
    for pid,events in by_id.items():
        match_observations={mid:(day,club,league) for day,club,_,league,mid in events}
        if any(match_observations[mid]!=(day,club,league) for day,club,_,league,mid in events):
            rejected[pid]='conflicting_match_identity'
            continue
        newest=max(events,key=lambda row:row[0])
        last_match,club_norm,club,league,_=newest
        if len({(row[1],row[3]) for row in events if row[0]==last_match})!=1:
            rejected[pid]='conflicting_latest_clubs'
            continue
        if last_match<today-dt.timedelta(days=MATCH_CLUB_MAX_AGE_DAYS):
            rejected[pid]='latest_match_too_old'
            continue
        last_other_club=max((day for day,key,_,division,_ in events
                             if (key,division)!=(club_norm,league)),default=None)
        # Only the current spell counts. A match before an intervening club
        # cannot be used as a second appearance after a player's return.
        same_days={row[0] for row in events if last_other_club is None or row[0]>last_other_club}
        if len(same_days)<2:
            rejected[pid]='only_one_match_day' if last_other_club is None else 'only_one_match_day_after_other_club'
            continue
        trusted[pid]={'team':club,'league':league,'last_match':last_match.isoformat(),
                      'previous_match':max(same_days-{last_match}).isoformat(),
                      'games':len(same_days),'source':MATCH_CLUB_SOURCE}
    return trusted,rejected
def apply_club_divisions(players,divisions,today):
    for player in players:
        league=player.get('league')
        if not league or not player.get('clubSource'):
            continue
        season=domestic_season_at(league,today)
        facts=divisions.get((ASSOCIATIONS.get(league),team_norm(player.get('team')),season))
        if facts:
            player['league']=facts['league']
            player['clubLeagueEvidence']={**facts,'season':season,'source':'PitchAPI: domestic fixtures'}


def apply_verified(players,match_cache,config,as_of=None,registrations=None,club_changes=None,divisions=None):
    today=as_of or dt.date.today()
    by_name=defaultdict(list)
    by_id={str(p['id']):p for p in players}
    for p in players:by_name[normalize(p.get('name'))].append(p)
    manual={}
    for name,fields in (config.get('players') or {}).items():
        matches=by_name.get(normalize(name),[])
        if fields.get('player_id'):
            p=by_id.get(str(fields['player_id']))
            if not p or normalize(p.get('name'))!=normalize(name):continue
        else:
            if len(matches)!=1:continue
            p=matches[0]
        if identity_conflict(fields,p):continue
        if fields.get('player_id') and fields.get('birth') and not p.get('birth'):
            try:
                born=dt.date.fromisoformat(fields['birth'])
                if born>=today or not str(fields.get('source') or '').startswith('https://'):
                    continue
                p['birth']=born.isoformat()
                p['birthSource']=fields['source']
            except (TypeError,ValueError):
                continue
        manual[str(p['id'])]=fields
    current=reliable_current_membership(match_cache,as_of)
    count=0
    today_key=today.isoformat()
    for p in players:
        pid=str(p.get('id'))
        evidence=current.get(pid)
        registered=(registrations or {}).get(pid)
        move=(club_changes or {}).get(pid)
        active_move=move if club_move_active(move,today_key) else None
        if (evidence and registered and not active_move
                and evidence['last_match']<=registered[2]
                and (team_norm(evidence['team']),evidence['league'])!=registered[:2]):
            evidence=None
        if move and evidence and evidence['last_match']<=move_end_day(move)<today_key:
            # Historical appearances keep their dated club. They cannot keep
            # that club on the current profile after the documented loan ends.
            evidence=None
        fields=manual.get(pid)
        loan=(fields.get('loan') or {}) if fields else {}
        valid_loan=False
        if loan and fields.get('club') and loan.get('parent_club'):
            try:
                checked=dt.date.fromisoformat(fields['source_as_of'])
                term=loan.get('through_month')
                valid_loan=0<=(today-checked).days<=45 and (not term or today.isoformat()[:7]<=term)
            except (KeyError,TypeError,ValueError):
                pass
        manual_club=bool(fields and fields.get('club') and (not loan or valid_loan))
        if active_move:
            registration=move_club(active_move,today_key)
            matching_matches=(evidence and evidence['last_match']>=move['starts_on'] and
                              club_matches(team_norm(evidence['team']),evidence['league'],registration,
                                           divisions,domestic_season_at(evidence['league'],today)))
            manual_club=False
            if not matching_matches:
                p.update(team=move['to_club'],league=move['to_league'],clubSource=move['source'],
                         clubSourceAsOf=move['starts_on'])
                if (fields and fields.get('league')==move['to_league']
                        and team_norm(fields.get('club'))==registration[0]
                        and move['starts_on']<=str(fields.get('source_as_of') or '')<=today_key
                        and str(fields.get('source') or '').startswith('https://')):
                    p.update(clubSource=fields['source'],clubSourceAsOf=fields['source_as_of'])
                p.pop('clubMatchPreviousDate',None)
                evidence=None
                count+=1
            if move.get('through') or move.get('through_season'):
                p['registrationEvidence']={'status':'on_loan','club':move['to_club'],
                    'parent_club':move.get('parent_club') or move['from_club'],
                    'source':move['source'],'as_of':move['starts_on'],'starts_on':move['starts_on']}
                if move.get('through'):
                    p['registrationEvidence'].update(through=move['through'],through_month=move['through'][:7])
                else:
                    p['registrationEvidence']['through_season']=move['through_season']
            else:
                p['registrationEvidence']={'status':'permanent_transfer','club':move['to_club'],
                    'from_club':move.get('transfer_from_club') or move['from_club'],
                    'previous_playing_club':move['from_club'],
                    'source':move['source'],'as_of':move['starts_on']}
        consistent_loan=(valid_loan and evidence
                         and team_norm(evidence['team'])==team_norm(fields['club']))
        if evidence and (not manual_club
                         or not consistent_loan and evidence['last_match']>str(fields.get('source_as_of') or '')):
            manual_club=False
            moved=team_norm(evidence['team'])!=team_norm(p.get('team'))
            # An archive team matching two recent fixtures is now verifiable,
            # even when the player did not transfer. Never infer from one match.
            if moved or not p.get('clubSource') or evidence['last_match']>str(p.get('clubSourceAsOf') or ''):
                if moved:
                    p['team']=evidence['team']
                p['league']=evidence['league']
                p['clubSource']=evidence['source']
                p['clubSourceAsOf']=evidence['last_match']
                count+=1
            if p.get('clubSource')==MATCH_CLUB_SOURCE and p.get('clubSourceAsOf')==evidence['last_match']:
                p['clubMatchPreviousDate']=evidence['previous_match']
        if not fields:continue
        if manual_club:
            p['team']=fields['club']
            p['league']=fields['league']
            p['clubSource']=fields.get('source')
            p['clubSourceAsOf']=fields.get('source_as_of')
            p.pop('clubMatchPreviousDate',None)
            p['clubVerifiedAsOf']=fields.get('source_as_of') or config.get('as_of')
            if valid_loan:
                p['registrationEvidence']={'status':'on_loan','club':fields['club'],
                    'parent_club':loan['parent_club'],'through_month':loan.get('through_month'),
                    'source':fields['source'],'as_of':fields['source_as_of']}
            if fields.get('returned_from_loan'):
                p['registrationEvidence']={'status':'returned_from_loan','club':fields['club'],
                    'from_club':fields['returned_from_loan'],'source':fields['source'],
                    'as_of':fields['source_as_of']}
            transfer=fields.get('transfer')
            if transfer and all(transfer.get(key) for key in ('from_club','source','date')):
                p['registrationEvidence']={'status':'permanent_transfer','club':fields['club'],
                    'from_club':transfer['from_club'],'source':transfer['source'],'as_of':transfer['date']}
        if fields.get('position'):
            previous_group=canonical_group(p)
            if previous_group and previous_group!=fields['position']:
                p.pop('scoutRole',None)
                p.pop('displayPosition',None)
            p['pos']=fields['position']
            if fields.get('scoutRole'):p['scoutRole']=fields['scoutRole']
            if fields.get('displayPosition'):p['displayPosition']=fields['displayPosition']
            p['positionVerified']=True
            p['position_source']=fields.get('source')
            p['positionAsOf']=fields.get('source_as_of')
        if fields.get('foot'):p['foot']=fields['foot']
        if fields.get('contractUntil'):
            p['contractUntilCurrent']=fields['contractUntil']
            p['contractSource']=fields.get('source')
            p['contractSourceAsOf']=fields.get('source_as_of')
        if fields.get('contractThrough'):
            p['contractThroughYear']=fields['contractThrough']
            p['contractSource']=fields.get('source')
            p['contractSourceAsOf']=fields.get('source_as_of')
        count+=1
    return count

def selftest():
    roster=[{'id':'1','name':'Ademola Lookman','team':'Atalanta','league':'Serie A','scoutRole':'AM'},
            {'id':'2','name':'Unchanged Player','team':'Old Club','league':'Premier League'}]
    matches={}
    for i,day in enumerate(['2026-11-01','2026-11-09']):
        matches['m'+str(i)]={'season':'2026/27','league':'Premier League','date':day,
             'players':[{'player_id':'2','team':'New Club','stats':{'minutes':90}}]}
    cfg={'as_of':'2026-11-22','players':{'Ademola Lookman':{
        'club':'Atlético Madrid','league':'La Liga','position':'Forward',
        'scoutRole':'LW/RW','displayPosition':'LW/RW','contractUntil':'2030-06-30'}}}
    count=apply_verified(roster,matches,cfg,dt.date(2026,11,22))
    assert count==2,(count,roster)
    assert roster[0]['team']=='Atlético Madrid' and roster[0]['contractUntilCurrent']=='2030-06-30'
    assert roster[1]['team']=='New Club'
    # Current RPL appearances should correct a stale archived club, not get
    # silently discarded because the domestic league was absent from the map.
    rpl=[{'id':'tm-player-909','name':'Test Russian League Player','team':'Archive Club',
          'league':'Russian Premier League','origin':'transfermarkt_archived_2026'}]
    fixtures={}
    for i,day in enumerate(('2026-10-21','2026-11-10')):
        fixtures[str(i)]={'season':'2026/27','league':'Russian Premier League',
            'date':day,'players':[{'player_id':'tm-player-909','team':'Confirmed Team',
                                   'stats':{'minutes':90}}]}
    assert apply_verified(rpl,fixtures,{'players':{}},dt.date(2026,11,22))==1
    assert rpl[0]['team']=='Confirmed Team' and rpl[0]['clubSourceAsOf']=='2026-11-10'
    assert rpl[0]['clubMatchPreviousDate']=='2026-10-21'
    for m in fixtures.values():m['season']='2025/26'
    rpl[0]['team']='Archive Club';rpl[0].pop('clubSource',None)
    assert apply_verified(rpl,fixtures,{'players':{}},dt.date(2026,11,22))==0
    assert rpl[0]['team']=='Archive Club'
    for m in fixtures.values():
        m['season']='2026/27';m['date']='2026-11-10'
    assert apply_verified(rpl,fixtures,{'players':{}},dt.date(2026,11,22))==0
    assert rpl[0]['team']=='Archive Club', 'duplicate match day cannot prove transfer'
    boundary={
        'before':dict(fixtures['0'],date='2026-06-30'),
        'after':dict(fixtures['1'],date='2026-07-02'),
    }
    trusted,rejected=current_membership_review(boundary,dt.date(2026,7,15))
    assert not trusted and rejected=={'tm-player-909':'only_one_match_day'}
    boundary['second']=dict(fixtures['1'],date='2026-07-03')
    assert reliable_current_membership(boundary,dt.date(2026,7,15))['tm-player-909']['games']==2
    assert domestic_season_contains_day('2026',dt.date(2026,1,1))
    assert not domestic_season_contains_day('2026',dt.date(2025,12,31))

    loan_player={'id':'a','name':'Loan Player','birth':None,'team':'Parent Club','league':'Ligue 1'}
    source='https://example.com/roster'
    loan_record={'players':{'Loan Player':{'player_id':'a','birth':'2002-03-04',
                 'club':'Receiving Club','league':'Premier League','source':source,'source_as_of':'2026-11-08',
                 'loan':{'parent_club':'Parent Club','through_month':'2026-11'}}}}
    fixtures={f'm{i}':{'season':'2026/27','league':'Premier League','date':date,
        'players':[{'player_id':'a','team':'Receiving Club','stats':{'minutes':90}}]}
        for i,date in enumerate(('2026-11-07','2026-11-21'))}
    on_loan=dict(loan_player)
    apply_verified([on_loan],fixtures,loan_record,dt.date(2026,11,22))
    assert on_loan['birth']=='2002-03-04' and on_loan['registrationEvidence']['status']=='on_loan'
    expired=dict(loan_player)
    apply_verified([expired],fixtures,loan_record,dt.date(2026,12,2))
    assert 'registrationEvidence' not in expired
    conflicting=dict(fixtures['m1'],players=[{'player_id':'a','team':'Another Club','stats':{'minutes':90}}])
    assert 'a' not in reliable_current_membership({**fixtures,'m2':conflicting},dt.date(2026,11,22))
    intervening=dict(conflicting,date='2026-11-15')
    returned={**fixtures,'other':intervening}
    trusted,rejected=current_membership_review(returned,dt.date(2026,11,22))
    assert not trusted and rejected=={'a':'only_one_match_day_after_other_club'}
    returned['second']=dict(fixtures['m1'],date='2026-11-22')
    assert reliable_current_membership(returned,dt.date(2026,11,22))['a']['games']==2
    wrong_side={key:dict(match,home_team_name='Another Club',away_team_name='Third Club')
                for key,match in fixtures.items()}
    trusted,rejected=current_membership_review(wrong_side,dt.date(2026,11,22))
    assert not trusted and rejected=={'a':'team_not_in_fixture'}
    right_side={key:dict(match,home_team_name='Receiving Club',away_team_name='Third Club')
                for key,match in fixtures.items()}
    assert reliable_current_membership(right_side,dt.date(2026,11,22))['a']['games']==2

    print('Verified transfer overrides and recent match-team reconciliation PASS')

if __name__=='__main__':selftest()
