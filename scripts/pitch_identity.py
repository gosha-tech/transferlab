"""Build the trusted view of cached PitchAPI observations without rewriting the cache."""
from collections import Counter, defaultdict
from datetime import date
import re

from club_identities import ASSOCIATIONS
from player_competitions import domestic_season_at, domestic_season_start
from player_identity import birth_dates, identity_conflict, same_birth, same_provider_id
from sync_pitchapi import LEAGUE_IDS, REJECTED_PLAYER_LINKS, fixture_team_names, norm, team_norm
from verified_pl_fixtures import pl_team


DOMESTIC_LEAGUES=frozenset(ASSOCIATIONS)
BIRTH_MATCH=3


def fixture_day(match,today):
    try:
        day=date.fromisoformat(str(match.get('date') or '')[:10])
    except ValueError:
        return None,'invalid_fixture_date'
    if day>today:
        return None,'invalid_fixture_date'
    league=match.get('league')
    if league in DOMESTIC_LEAGUES and match.get('season')!=domestic_season_at(league,day):
        return None,'outside_fixture_season'
    return day,None


def club_season_divisions(matches,today):
    """Infer club divisions from the competition schedule, independent of player rows."""
    observations=defaultdict(lambda:defaultdict(set))
    for match in matches.values():
        league=match.get('league')
        code=LEAGUE_IDS.get(league)
        if (league not in DOMESTIC_LEAGUES
                or (code is not None and str(match.get('competition_id'))!=str(code))
                or (code is None and not match.get('league_id'))):
            continue
        day,error=fixture_day(match,today)
        teams=fixture_team_names(match)
        if error or len(teams)!=2:
            continue
        for team in teams:
            observations[ASSOCIATIONS[league],team,match['season']][league].add(day.isoformat())
    return {
        key:{'league':league,'last_fixture_date':max(days),'fixture_days':len(days)}
        for key,leagues in observations.items() if len(leagues)==1
        for league,days in leagues.items() if len(days)>=2
    }


def apply_premier_league_identity(players,rows,birth_corrections=None):
    registry={str(p['id']):p for p in players}
    verified={}
    for pid,row in rows.items():
        p=registry.get(pid)
        if p is None or not isinstance(row,dict) or (row.get('pl_code') and str(row['pl_code'])!=pid):
            continue
        correction=(birth_corrections or {}).get(pid) or {}
        if (correction and str(row.get('pl_code') or '')==pid
                and norm(row.get('name'))==norm(p.get('name'))==norm(correction.get('name'))
                and team_norm(row.get('team'))==team_norm(correction.get('club'))
                and row.get('dob')==correction.get('observed_birth') and same_birth(p,correction)
                and str(correction.get('source') or '').startswith('https://')):
            row={**row,'dob':correction['birth']}
        if identity_conflict(p,row):
            continue
        verified[pid]=row
        if row.get('dob') and not p.get('birth'):p['birth']=row['dob']
    return verified


def premier_league_appearance_days(row, fixtures):
    club=pl_team(row.get('team'))
    if not club or not positive_appearance(row):
        return []
    days=[]
    for fid in row.get('fixture_ids') or ():
        fixture=fixtures.get(str(fid)) or {}
        if club not in (pl_team(fixture.get('home')),pl_team(fixture.get('away'))):
            continue
        try:
            days.append(date.fromisoformat(str(fixture['kickoff'])[:10]).isoformat())
        except (ValueError,KeyError):
            continue
    return days


def player_registrations(players, pl_rows, config, fixtures=None):
    registry={str(p['id']):p for p in players}
    confirmed={}
    moves={}
    for pid,row in pl_rows.items():
        if (pid in registry and row.get('team') and str(row.get('pl_code') or '')==pid
                and not identity_conflict(registry[pid],row)):
            # The club label can corroborate a provider ID. Only played
            # fixtures can put that evidence on the calendar.
            last_match=max(premier_league_appearance_days(row,fixtures or {}),default='')
            confirmed[pid]=(team_norm(row['team']),'Premier League',last_match)
    for name,entry in (config.get('players') or {}).items():
        pid=str(entry.get('player_id') or '')
        if (pid in registry and entry.get('club') and entry.get('league') and
                norm(name)==norm(registry[pid].get('name')) and
                str(entry.get('source') or '').startswith('https://') and
                not identity_conflict(registry[pid],entry)):
            confirmed[pid]=(team_norm(entry['club']),entry['league'],str(entry.get('source_as_of') or '')[:10])
    for pid,move in (config.get('verified_match_club_changes') or {}).items():
        if pid not in registry or not str(move.get('source') or '').startswith('https://'):
            continue
        if identity_conflict(registry[pid],move) or any(not move.get(field) for field in (
                'from_club','to_club','from_league','to_league')):
            continue
        try:
            start=date.fromisoformat(move['starts_on'])
            end=date.fromisoformat(move_end_day(move))
        except (KeyError,TypeError,ValueError):
            continue
        if start<=end:
            previous=move.get('prior_playing_spells')
            if previous:
                if not (same_birth(registry[pid],move) or same_provider_id(registry[pid],move)):
                    continue
                last_end=date.min
                for spell in previous:
                    begin=date.fromisoformat(spell['starts_on'])
                    until=date.fromisoformat(spell['ends_before'])
                    if (not last_end<=begin<until<=start or not team_norm(spell.get('club'))
                            or spell.get('league') not in DOMESTIC_LEAGUES
                            or not str(spell.get('source') or '').startswith('https://')):
                        raise ValueError('Invalid or overlapping reviewed playing spells: '+pid)
                    last_end=until
            moves[pid]=move
    return confirmed,moves


def club_matches(team,league,registration,divisions=None,season=None):
    if team!=registration[0]:
        return False
    if league==registration[1] or league not in DOMESTIC_LEAGUES:
        return True
    association=ASSOCIATIONS.get(registration[1])
    division=(divisions or {}).get((association,team,season),{})
    return league==division.get('league')


def move_end_day(move):
    if move.get('through'):
        return move['through']
    season=move.get('through_season')
    if season:
        if not re.fullmatch(r'20\d\d/\d\d',season):
            raise ValueError('Invalid loan season')
        year=int(season[:4])
        if season[-2:]!=str(year+1)[-2:]:
            raise ValueError('Invalid loan season')
        # An upper bound for season-dated observations, not a reported expiry date.
        return f'{year+1}-06-30'
    if move.get('kind')=='permanent_transfer':
        return date.max.isoformat()
    raise ValueError('Missing loan period')


def club_move_active(move,day):
    return bool(move and move['starts_on']<=day<=move_end_day(move))


def move_club(move,day):
    if club_move_active(move,day):
        return team_norm(move['to_club']),move['to_league'],move['source']
    if move.get('prior_playing_spells'):
        for spell in move['prior_playing_spells']:
            if spell['starts_on']<=day<spell['ends_before']:
                return team_norm(spell['club']),spell['league'],spell['source']
        return None
    start=date.fromisoformat(move['starts_on'])
    season_start=domestic_season_start(move['from_league'],start).isoformat()
    if season_start<=day<move['starts_on']:
        return team_norm(move['from_club']),move['from_league'],move['source']
    return None


def positive_appearance(row):
    stats=row.get('stats') or {}
    return any(type(stats.get(k)) in (int,float) and stats[k]>0
               for k in ('minutes','goals','assists','starts','matches','matches_min'))


def verified_fixture_aliases(people,config):
    aliases={}
    for pid,link in (config.get('verified_pitch_fixture_aliases') or {}).items():
        keys=(link.get('reported_id',''),link.get('canonical_id',''))
        if (pid in people and same_birth(people[pid],link)
                and keys[0]!=keys[1] and all(re.fullmatch(r'p_[A-Za-z0-9]{6}',key) for key in keys)):
            for mid,proof in link['fixtures'].items():
                key=(mid,keys[0])
                if key in aliases:
                    raise ValueError('Duplicate reviewed PitchAPI alias for '+mid)
                aliases[key]=(pid,link,proof)
    return aliases


def reconcile_pitch(snapshot,players,pl_rows,config,today,fixtures=None,divisions=None):
    people={str(p['id']):p for p in players}
    registered,moves=player_registrations(players,pl_rows,config,fixtures)
    if divisions is None:
        divisions=club_season_divisions(snapshot.get('matches') or {},today)
    details=snapshot.get('player_details') or {}
    aliases=verified_fixture_aliases(people,config)
    checked_alias_pairs=defaultdict(set)
    observations=defaultdict(list)
    by_person=defaultdict(set)
    by_external=defaultdict(set)
    by_day=defaultdict(list)
    known_fixture_teams=set()
    complete_fixtures=set()
    provider_births=defaultdict(set)
    reasons=Counter()
    review=[]

    def reject(mid,pid,external,day,team,reason):
        reasons[reason]+=1
        review.append((mid,pid,external,day,team,reason))

    for mid,match in (snapshot.get('matches') or {}).items():
        day=str(match.get('date') or '')[:10]
        league=match.get('league')
        season=match.get('season')
        clubs=fixture_team_names(match)
        if len(clubs)==2:
            complete_fixtures.add(mid)
        _,date_error=fixture_day(match,today)
        for row in match.get('players') or ():
            if not isinstance(row,dict) or not isinstance(row.get('stats'),dict):
                continue
            pid=str(row.get('player_id') or '')
            external=str(row.get('pitch_id') or '')
            team=team_norm(row.get('team'))
            if date_error:
                reject(mid,pid,external,day,team,date_error)
                continue
            if pid not in people or not re.fullmatch(r'p_[A-Za-z0-9]{6}',external):
                reject(mid,pid,external,day,team,'unverified_provider_key')
                continue
            if not team or (len(clubs)==2 and team not in clubs):
                reject(mid,pid,external,day,team,'club_not_in_fixture')
                continue
            profile=people[pid]
            detail=details.get(external) or {}
            provider_births[external].update(birth_dates(row)|birth_dates(detail))
            conflict=identity_conflict(profile,row) or identity_conflict(profile,detail) or identity_conflict(row,detail)
            if conflict or (external,pid) in REJECTED_PLAYER_LINKS:
                reject(mid,pid,external,day,team,conflict or 'reviewed_identity_mismatch')
                continue
            if (mid,external) in aliases:
                owner,alias,proof=aliases[mid,external]
                canonical=alias['canonical_id']
                # If both IDs appear in this fixture, the alias cannot
                # substitute for a missing identity or count as a second line.
                if (pid!=owner or day!=proof['day'] or league!=alias['league'] or season!=alias['season']
                        or team!=team_norm(alias['club']) or clubs!={team,team_norm(proof['opponent'])}
                        or not proof['source'].startswith('https://') or not positive_appearance(row)
                        or identity_conflict(alias,details.get(canonical) or {})
                        or any(item.get('pitch_id')==canonical for item in match['players'] if isinstance(item,dict))
                        or (canonical,pid) in REJECTED_PLAYER_LINKS):
                    reject(mid,pid,external,day,team,'conflicting_verified_alias')
                    continue
                checked_alias_pairs[pid,canonical].add(external)
                row={**row,'pitch_id':canonical,'reported_pitch_id':external}
                external=canonical
            pair=(pid,external)
            observed=(mid,day,team,league,row)
            observations[pair].append(observed)
            if len(clubs)==2 and positive_appearance(row):
                known_fixture_teams.add((pid,external,team,league,season))
            by_person[pid].add(external)
            by_external[external].add(pid)
            if positive_appearance(row):
                by_day[pid,day].append((mid,team,external))

    for (_,canonical),reported in checked_alias_pairs.items():
        for external in reported:
            provider_births[canonical].update(provider_births[external])

    def rank(pid,external):
        profile=people[pid]
        detail=details.get(external) or {}
        entries=observations[pid,external]
        if same_provider_id(profile,{'pitch_id':external}):
            return 4
        if ((pid,external) in checked_alias_pairs or same_birth(profile,detail)
                or any(same_birth(profile,row) for _,_,_,_,row in entries)):
            return BIRTH_MATCH
        fallback=(team_norm(profile.get('team')),profile.get('league'))
        score=0
        for mid,day,team,league,row in entries:
            if not positive_appearance(row):
                continue
            dated=move_club(moves[pid],day) if pid in moves else None
            registration=dated or registered.get(pid) or fallback
            season=snapshot['matches'][mid].get('season')
            if club_matches(team,league,registration,divisions,season):
                if dated and (day>=moves[pid]['starts_on'] or moves[pid].get('prior_playing_spells')):
                    return 2
                score=1
        return score

    scores={pair:rank(*pair) for pair in observations}
    def select(table,fixed_index):
        result={}
        for owner,values in table.items():
            if len(values)==1:
                result[owner]=next(iter(values))
                continue
            point={value:scores[(owner,value) if fixed_index==0 else (value,owner)] for value in values}
            maximum=max(point.values())
            best=[value for value,score in point.items() if score==maximum]
            if len(best)==1 and maximum>0:
                result[owner]=best[0]
        return result

    person_key=select(by_person,0)
    external_owner=select(by_external,1)
    accepted=defaultdict(list)
    dated_prior={}
    verified_appearances=defaultdict(set)
    for (pid,external),entries in observations.items():
        for mid,day,team,league,row in entries:
            cause=None
            day_events=by_day[pid,day]
            move=moves.get(pid)
            dated=move_club(move,day) if move else None
            profile=people[pid]
            anchor=dated or registered.get(pid) or (team_norm(profile.get('team')),profile.get('league'))
            fixture=snapshot['matches'][mid]
            season=fixture.get('season')
            club_in_fixture=mid in complete_fixtures or (pid,external,team,league,season) in known_fixture_teams
            legacy_club_confirmed=club_in_fixture or club_matches(team,league,anchor,divisions,season)
            matches_dated_spell=dated and club_matches(team,league,dated,divisions,season)
            if len(provider_births[external])>1:
                cause='conflicting_provider_birth_dates'
            elif person_key.get(pid)!=external or external_owner.get(external)!=pid:
                cause='ambiguous_external_link'
            elif not scores[pid,external] and pid in registered:
                # Earlier matches can reflect a real transfer, but an unrelated
                # provider ID with no corroboration cannot inherit this registration.
                cause='unverified_person_club_link'
            elif not legacy_club_confirmed and scores[pid,external]<BIRTH_MATCH:
                cause='unverified_legacy_fixture_club'
            elif ((dated and not matches_dated_spell) or
                  (move and move.get('prior_playing_spells') and day<move['starts_on'] and not dated)):
                cause='outside_verified_club_spell'
            elif len({event[1] for event in day_events if event[2]==external})>1:
                anchor=dated or registered.get(pid)
                if anchor is None or not club_matches(team,league,anchor,divisions,season):
                    cause='conflicting_clubs_same_day'
            elif pid in registered and registered[pid][2] and day>=registered[pid][2] and not dated:
                if not club_matches(team,league,registered[pid],divisions,season) and scores[pid,external]<BIRTH_MATCH:
                    cause='conflicts_with_verified_registration'
            if cause:
                reject(mid,pid,external,day,team,cause)
                continue
            if dated and day<move['starts_on']:
                dated_prior[pid,mid]=dated[2]
            if positive_appearance(row) and (matches_dated_spell or
                    club_in_fixture and scores[pid,external]>=BIRTH_MATCH):
                verified_appearances[mid].add(pid)
            accepted[mid].append(row)
    matches={mid:{**m,'players':accepted.get(mid,[]),
                  'verified_club_appearances':sorted(verified_appearances.get(mid,()))}
             for mid,m in snapshot.get('matches',{}).items()}
    match_owners=defaultdict(set)
    for (pid,ext),rows in observations.items():
        for mid,_,_,_,row in rows:
            if positive_appearance(row):
                match_owners[pid,mid].add(ext)
    audit={'observations':sum(len(m.get('players') or ()) for m in snapshot.get('matches',{}).values()),
           'accepted':sum(map(len,accepted.values())), 'unresolved':sum(reasons.values()),
           'reasons':dict(sorted(reasons.items())),
           'invalid_fixtures':len({e[0] for e in review if e[-1]=='invalid_fixture_date'}),
           'fixtures_outside_season':len({e[0] for e in review if e[-1]=='outside_fixture_season'}),
           'profiles_with_multiple_external_ids':sum(len(ids)>1 for ids in by_person.values()),
           'profiles_with_multiple_clubs_on_a_day':len({pid for (pid,_),events in by_day.items()
               if len({e[1] for e in events})>1}),
           'profiles_with_multiple_external_ids_in_a_match':len({pid for (pid,_),ids in match_owners.items() if len(ids)>1})}
    return matches,moves,dated_prior,audit,review
