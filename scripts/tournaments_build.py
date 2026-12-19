#!/usr/bin/env python3
"""Embed provider-backed tournament stats into TransferLab and add competition UI.

This transforms the generated site (not the immutable archived source ZIP).
Only documented API-Football player-season entries become current-season data.
"""
import json, pathlib, re, unicodedata, datetime as dt
from collections import Counter, defaultdict
from itertools import groupby
from audit_match_consistency import INDEX_ADVANCED_METRICS
from math import isfinite
from player_competitions import (ADDITIONAL_DOMESTIC, CALENDAR_LEAGUES, DOMESTIC, add_choices, archive_competition_id,
                                 choices_for, domestic_season_at, domestic_season_contains_day)
from archive_seed_identity import reconcile_archive
from club_identities import ASSOCIATIONS, ClubIdentities
from pitch_identity import (DOMESTIC_LEAGUES, apply_premier_league_identity, club_matches, club_move_active,
                            club_season_divisions, player_registrations, positive_appearance,
                            premier_league_appearance_days, reconcile_pitch)
from player_identity import identity_conflict, same_birth, same_provider_id
from sync_pitchapi import (VERIFIED_LEAGUE_IDS, fixture_team_names, normalize_snapshot, read_cache,
                           team_norm, LEAGUE_IDS as PITCH_COMPETITION_IDS)
from roster_freshness import (apply_club_divisions, apply_verified, DEFAULT_CLUB_MAX_AGE_DAYS,
                              MATCH_CLUB_LOOKBACK_DAYS, MATCH_CLUB_MAX_AGE_DAYS,
                              LEAGUE_NAMES, MATCH_CLUB_MAX_AGE_DAYS, MATCH_CLUB_SOURCE)
from uniform_cards import inject_uniform_cards
from verified_competitions import add_verified_competitions, CUP_IDS
from role_calibration import inject_role_calibration
from european_exposure import inject_competition_exposure
from verified_club_fixtures import inject as attach_verified_fixtures
from verified_pl_fixtures import PremierLeagueFixtures
from verified_current_contracts import apply as attach_current_contracts
from transfer_history import attach as attach_verified_transfers,load as load_transfer_file
from transfer_ui import inject_transfer_ui
from statistical_twins import inject_statistical_twins
from opponent_strength import FULL_WEIGHT_MINUTES, evaluate as evaluate_opponents
from profile_consistency import reconcile as reconcile_positions
from commons_photos import reviewed_photos
from sync_asa_mls import attach_current_evidence as attach_asa_evidence, SOURCE as ASA_SOURCE

ROOT=pathlib.Path(__file__).resolve().parents[1]
DATA_PATH=ROOT/'data'/'live.json'
COMPETITIONS=[
 (39,'АПЛ'),(2,'Лига чемпионов'),(45,'Кубок Англии'),(48,'Кубок английской лиги'),
 (140,'Ла Лига'),(143,'Кубок Испании'),(78,'Бундеслига'),(81,'Кубок Германии'),
 (135,'Серия А'),(137,'Кубок Италии'),(61,'Лига 1'),(66,'Кубок Франции'),
 (94,'Португалия'),(144,'Бельгия'),(203,'Турция'),(307,'Саудовская лига'),
 ('nl-league','Эредивизи'),('at-league','Австрия'),('dk-league','Дания'),
 ('ch-league','Швейцария'),('gr-league','Греция'),('sco-league','Шотландия'),
 ('ru-league','Российская Премьер-лига'),
 ('eng-2','Чемпионшип'),('es-2','Сегунда'),('de-2','2. Бундеслига'),
 ('it-2','Серия B'),('fr-2','Лига 2'),
 (253,'MLS'),(3,'Лига Европы'),(848,'Лига конференций'),
 ('eng-community-shield','Суперкубок Англии'),('uefa-super-cup','Суперкубок УЕФА'),('fr-super-cup','Суперкубок Франции'),
 ('es-super-cup','Суперкубок Испании'),('it-super-cup','Суперкубок Италии'),
 ('de-super-cup','Суперкубок Германии'),('pt-super-cup','Суперкубок Португалии'),
 ('tr-super-cup','Суперкубок Турции'),('bel-super-cup','Суперкубок Бельгии'),
 ('sa-super-cup','Суперкубок Саудовской Аравии'),('nl-super-cup','Суперкубок Нидерландов'),
 ('fifa-intercontinental','Межконтинентальный кубок ФИФА'),
 ('fifa-club-world-cup','Клубный чемпионат мира ФИФА'),
 *ADDITIONAL_DOMESTIC.values(),
]
LEAGUES={39:'Premier League',140:'La Liga',78:'Bundesliga',135:'Serie A',61:'Ligue 1',
         94:'Primeira Liga',144:'Belgian Pro League',203:'Süper Lig',
         307:'Saudi Pro League',253:'MLS'}
POSITIONS={'Attacker':'Forward','Midfielder':'Midfielder','Defender':'Defender','Goalkeeper':'Goalkeeper'}
ADVANCED_METRICS = (
    'xg', 'xa', 'npxg', 'shots', 'shots_on_target', 'key_passes', 'passes',
    'tackles', 'interceptions', 'dribbles', 'recoveries', 'clearances',
    'blocks', 'touches', 'progressive_passes', 'progressive_carries',
)
PITCH_BASIC_METRICS = ('minutes', 'goals', 'assists')
START_FIELDS = ('starts', 'starts_min', 'starts_verified_matches')
APPEARANCE_EVIDENCE_FIELDS = ('verified_competition_appearance','verified_previous_club',
                              'club_spell_source','team_verified')
def measured(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value)


def has_pitch_appearance(stats):
    return any(measured(stats.get(key)) and stats[key]>0
               for key in ('minutes','goals','assists','shots','tackles','saves'))


def pitch_totals(fixtures, *, recorded_matches=None):
    """Aggregate one observation per appearance, with exact event denominators."""
    appearances = {}
    contradictory_starts = set()
    start_flags = defaultdict(set)
    invalid_start_flags = set()
    conflicting_dates = set()
    for match_id, stats, day in fixtures:
        if has_pitch_appearance(stats):
            if appearances.setdefault(match_id, (stats, day))[1]!=day:
                conflicting_dates.add(match_id)
            starts = stats.get('starts')
            if measured(starts) and starts in (0,1):
                start_flags[match_id].add(starts)
            elif starts is not None:
                invalid_start_flags.add(match_id)
        elif stats.get('starts') == 1:
            contradictory_starts.add(match_id)

    for match_id in conflicting_dates:
        appearances.pop(match_id)
        start_flags.pop(match_id,None)
    if recorded_matches is not None:
        recorded_matches.update(appearances)
    invalid_start_flags.difference_update(conflicting_dates)
    contradictory_starts.difference_update(conflicting_dates)

    totals = defaultdict(float)
    coverage = Counter()
    denominators = defaultdict(float)
    unknown_minutes = set()
    finishing = dict(goals=0, xg=0, minutes=0)
    for stats, _ in appearances.values():
        minutes = stats.get('minutes')
        if measured(minutes) and minutes > 0 and all(
            measured(stats.get(key)) and stats[key] >= 0 for key in ('goals','xg')
        ):
            for key in finishing:
                finishing[key] += stats[key]
        for key, value in stats.items():
            if key == 'starts' or not measured(value) or value < 0:
                continue
            totals[key] += value
            if key in PITCH_BASIC_METRICS or key in ADVANCED_METRICS:
                coverage[key] += 1
                if measured(minutes) and minutes > 0:
                    denominators[key] += minutes
                else:
                    unknown_minutes.add(key)
    conflicting_flags = {match_id for match_id, flags in start_flags.items() if len(flags)>1}
    rejected = invalid_start_flags | conflicting_flags
    verified_starts = [next(iter(flags)) for match_id,flags in start_flags.items()
                       if match_id not in rejected]
    if appearances:
        totals['matches'] = len(appearances)
        if len(verified_starts) == len(appearances):
            totals['starts'] = sum(verified_starts)
        else:
            if verified_starts:
                totals['starts_min'] = sum(verified_starts)
            totals['starts_verified_matches'] = len(verified_starts)
    return (
        {key: round(value, 3) for key, value in totals.items()}, dict(coverage),
        {key: None if key in unknown_minutes else round(denominators[key], 3)
         for key in coverage},
        max((day for _, day in appearances.values() if day), default=None),
        len(rejected | (contradictory_starts - appearances.keys())),
        {key:round(value,3) for key,value in finishing.items()},
    )


def norm(v):
    t=''.join(c for c in unicodedata.normalize('NFKD',str(v or '').casefold()) if not unicodedata.combining(c))
    return re.sub(r'[^a-zа-я0-9]','',t)

def merge_start_totals(base, delta):
    before=base.get('starts')
    after=delta.get('starts')
    if before is not None and after is not None:
        return {'starts':before+after}
    known=[value for value in (before,after,delta.get('starts_min')) if value is not None]
    return {'starts_min':sum(known)} if known else {}


def basic_metric_evidence(events,metric):
    """Return a denominator for the measured count and whether it is a lower bound."""
    denominators=[]
    incomplete=False
    for item in events:
        stats=item.get('stats') or {}
        played=any(measured(stats.get(key)) and stats[key]>0 for key in
                   ('matches','matches_min','minutes','starts','starts_min','goals','assists'))
        # A documented nonappearance cannot reduce coverage or contaminate a rate.
        if not played and stats.get('matches')==0:
            continue
        if stats.get(metric) is None:
            incomplete|=played
            continue
        incomplete|=stats.get(metric+'_min') is not None
        coverage=(item.get('basic_metric_match_coverage') or {}).get(metric)
        if measured(coverage) and measured(stats.get('matches')) and coverage<stats['matches']:
            incomplete=True
        minutes=item.get('basic_metric_minutes',item.get('basic_aggregate_metric_minutes'))
        denominators.append(minutes.get(metric) if minutes is not None else stats.get('minutes'))
    total=round(sum(denominators),3) if denominators and all(measured(n) and n>0 for n in denominators) else 0
    return total,incomplete

def preserve_mls_basic_evidence(combined, existing):
    """Preserve confirmed counts with the minutes of the same observations."""
    stats = combined['stats']
    minutes = {metric: basic_metric_evidence((combined,), metric)[0] or None
               for metric in ('goals', 'assists') if measured(stats.get(metric))}
    provenance = {}
    for metric in ('goals', 'assists'):
        peer = max((row for row in existing if measured((row.get('stats') or {}).get(metric))),
                   key=lambda row: (row['stats'][metric], str(row.get('as_of') or '')), default=None)
        if peer is None or (measured(stats.get(metric)) and stats[metric] >= peer['stats'][metric]):
            continue
        # The ASA sum only includes primary assists. Never add it to the
        # other provider's total, or divide that total by ASA minutes.
        value = peer['stats'][metric]
        denominator, _ = basic_metric_evidence((peer,), metric)
        stats[metric] = stats[metric + '_min'] = value
        minutes[metric] = denominator if 0 < denominator <= stats['minutes'] else None
        provenance[metric] = {'source': peer.get('source'), 'as_of': peer.get('as_of'),
                              'minimum_observed': True}
    if provenance:
        combined['basic_aggregate_metric_minutes'] = minutes
        combined['basic_metric_provenance'] = provenance


def tournament_sources(rows):
    return sorted({source for row in rows for source in (
        row.get('source'), *(metric.get('source') for metric in (row.get('basic_metric_provenance') or {}).values())
    ) if source})


def merged_basic_metric_minutes(base,delta,totals):
    minutes={}
    for metric in ('goals','assists'):
        if totals.get(metric) is None:
            continue
        denominator,incomplete=basic_metric_evidence((base,delta),metric)
        minutes[metric]=denominator or None
        if incomplete:
            totals[metric+'_min']=totals[metric]
    return minutes


def club_mismatch_timing(player, match_day):
    previous=player.get('clubMatchPreviousDate')
    latest=player.get('clubSourceAsOf')
    if player.get('clubSource')!=MATCH_CLUB_SOURCE or not previous or not latest:
        return 'without_match_based_club_dates'
    if match_day<previous:
        return 'before_both_confirmation_matches'
    if match_day<latest:
        return 'between_confirmation_matches'
    return 'on_or_after_latest_confirmation_match'

def corroborated_club_appearances(approved_matches):
    """Find dated club spells in fixtures that passed identity reconciliation."""
    timelines=defaultdict(lambda:defaultdict(list))
    for match in approved_matches.values():
        teams=fixture_team_names(match)
        has_both_teams=len(teams)==2
        league=match.get('league')
        domestic=league in LEAGUE_NAMES
        code=str(match.get('competition_id') or PITCH_COMPETITION_IDS.get(league) or '')
        if not domestic and code not in CUP_IDS:
            continue
        try:
            day=dt.date.fromisoformat(str(match.get('date') or '')[:10])
        except ValueError:
            continue
        season=match.get('season')
        if domestic and season!=domestic_season_at(league,day):
            continue
        mid=str(match.get('id') or '')
        if not mid.startswith('m_'):
            continue
        competition=(league if domestic else code,season)
        for row in match.get('players') or ():
            team=team_norm(row['team'])
            stats=row['stats']
            if (has_both_teams and team not in teams) or not has_pitch_appearance(stats):
                continue
            timeline=timelines[str(row['player_id']),row['pitch_id']]
            anchor=domestic and has_both_teams and any(
                measured(stats.get(key)) and stats[key]>0 for key in ('minutes','goals','assists'))
            timeline[day].append((team,mid,competition,has_both_teams,anchor))

    confirmed=set()
    for (pid,_),timeline in timelines.items():
        clubs_by_day={day:{entry[0] for entry in entries} for day,entries in timeline.items()}
        club_by_day={day:next(iter(clubs)) if len(clubs)==1 else None
                     for day,clubs in clubs_by_day.items()}
        for club,spell in groupby(sorted(timeline),key=club_by_day.__getitem__):
            if club is None:
                continue
            days=list(spell)
            anchor_days=defaultdict(set)
            cup_fixtures=set()
            for day in days:
                for _,_,competition,has_both_teams,anchor in timeline[day]:
                    if anchor:
                        anchor_days[competition].add(day)
                    if has_both_teams and competition[0] in CUP_IDS:
                        cup_fixtures.add(competition)
            witnessed={}
            for competition,played in anchor_days.items():
                dates=sorted(played)
                witnessed[competition]={day
                    for earlier,later in zip(dates,dates[1:])
                    if (later-earlier).days<=MATCH_CLUB_LOOKBACK_DAYS
                    for day in (earlier,later)}
            domestic_days=set()
            for day in days:
                for _,mid,competition,_,_ in timeline[day]:
                    # Older admitted lines may lack the fixture sides. Their
                    # own club spell and competition must supply both anchors.
                    if any(abs((day-anchor).days)<=MATCH_CLUB_LOOKBACK_DAYS
                           for anchor in witnessed.get(competition,())):
                        confirmed.add((pid,mid))
                        domestic_days.add(day)
            for day in days:
                for _,mid,competition,_,_ in timeline[day]:
                    if competition in cup_fixtures and any(
                            abs((day-home_day).days)<=MATCH_CLUB_MAX_AGE_DAYS for home_day in domestic_days):
                        confirmed.add((pid,mid))
    return confirmed


def prior_domestic_appearances(current, candidates):
    """Use a distinct, completed run of appearances before the current club."""
    current_days={day for _,stats,day in current
                  if measured(stats.get('minutes')) and stats['minutes']>0}
    if len(current_days)<2 or len({team_norm(club) for club,_,_,_ in candidates})!=1:
        return []
    played_dates={}
    for mid,stats,day in current:
        if has_pitch_appearance(stats) and played_dates.setdefault(mid,day)!=day:
            return []
    first_current=min(played_dates.values())
    previous={}
    current_ids={mid for mid,_,_ in current}
    for _,mid,stats,day in candidates:
        if day>=first_current or mid in current_ids:
            return []
        entry=(mid,stats,day)
        if previous.setdefault(day,entry)!=entry:
            return []
    unique_ids={mid for mid,_,_ in previous.values()}
    return list(previous.values()) if len(previous)==len(unique_ids)>=2 else []

def patch(s,old,new):
    if s.count(old)!=1:raise RuntimeError('Tournament integration marker missing: '+old[:65]+' ('+str(s.count(old))+')')
    return s.replace(old,new,1)
def dated_league_minutes(season, row):
    """Only recognise season totals for the provider's own competition."""
    key=(season, str(row.get('id')))
    source=row.get('source')
    supported=(
        (key==('2026','253') and source=='asa_mls') or
        (key==('2026/27','39') and source in (
            'pl_catalogue','pl_catalogue_plus_pitch','pl_catalogue_plus_official'))
    )
    return supported and bool(row.get('as_of')) and ((row.get('stats') or {}).get('minutes') or 0)>0


def load_historical_appearances(players):
    hist_path=ROOT/'data'/'historical_stats.json'
    historical=json.loads(hist_path.read_text(encoding='utf-8')) if hist_path.exists() else {}
    # Expanded archival players have their own exact Transfermarkt-ID match history.
    # It is not a current-season record and must not change existing player rows.
    expansion_path=ROOT/'data'/'catalog_expansion.json'
    expansion=json.loads(expansion_path.read_text(encoding='utf-8')) if expansion_path.exists() else {}
    expanded_ids={str(p.get('id')) for p in players if
                  p.get('origin')=='transfermarkt_archived_2026'}
    for season,extra_players in (expansion.get('by_season') or {}).items():
        target=historical.setdefault('by_season',{}).setdefault(season,{})
        for pid,rows in extra_players.items():
            if str(pid) not in expanded_ids:
                continue
            # Two independent archival importers can refer to the same player.
            # A preexisting empty/partial competition record must not erase a
            # newly verified positive-minute source record from the expansion.
            old=target.get(str(pid)) or []
            by_comp={str(row.get('id')):row for row in old if isinstance(row,dict)}
            for row in rows:
                if not isinstance(row,dict):
                    continue
                comp=str(row.get('id'))
                prior=by_comp.get(comp)
                def quality(item):
                    stats=item.get('stats') or {}
                    return (int(item.get('source')=='historical_appearances' and
                                float(stats.get('minutes') or 0)>0 and
                                float(stats.get('matches') or 0)>0),
                            float(stats.get('minutes') or 0),
                            float(stats.get('matches') or 0))
                if prior is None or quality(row)>quality(prior):
                    by_comp[comp]=row
            target[str(pid)]=list(by_comp.values())
    historical['covered_players']=len({p for y in
        (historical.get('by_season') or {}).values() for p in y})
    return historical


def observation_day(stamp):
    try:
        return dt.date.fromisoformat(str(stamp or '')[:10])
    except ValueError:
        return None


def confirmed_tournament_row(row):
    stats=row.get('stats') or {}
    return row.get('source') not in (None,'thesportsdb_sample') and any(
        measured(stats.get(key)) and stats[key]>0
        for key in ('matches','matches_min','minutes','goals','assists'))


def publish_tournament_history(root,tournaments):
    """Publish frozen results with club-dependent choices for upcoming fixtures."""
    root['liveTournamentStats']=tournaments
    add_choices(root)
    for season in ('2026/27','2026'):
        for pid,rows in tournaments.get(season,{}).items():
            choices=root['currentCompetitionByPlayer'].setdefault(str(pid),[])
            allowed={str(x['id']):x for x in choices}
            for row in rows:
                code=str(row.get('id') or '')
                if not confirmed_tournament_row(row):
                    continue
                if code in allowed:
                    allowed[code]['data_available']=True
                else:
                    choice={'id':code,'name':row.get('name') or code,
                            'reason':'подтверждено выступление игрока',
                            'source':row.get('club_spell_source') or row.get('source_url') or 'https://pitchapi.dev/',
                            'data_available':True}
                    choices.append(choice)
                    allowed[code]=choice


def embed(html, *, as_of=None, audit=None):
    m=re.search(r'(<script id="embeddedData" type="application/json">)(.*?)(</script>)',html,re.S)
    if not m:raise RuntimeError('No embedded data')
    root=json.loads(m.group(2))
    snapshot=json.loads(DATA_PATH.read_text(encoding='utf-8')) if DATA_PATH.exists() else {}
    historical=load_historical_appearances(root['players'])
    starts_path=ROOT/'data'/'historical_starts.json'
    starts_cache=json.loads(starts_path.read_text(encoding='utf-8')) if starts_path.exists() else {}
    archived_lineups=starts_cache.get('by_season') or {}
    for season,players_starts in archived_lineups.items():
        for pid,competition_starts in players_starts.items():
            for record in (historical.get('by_season') or {}).get(season,{}).get(pid,[]):
                verified=competition_starts.get(str(record.get('id')))
                if not verified:continue
                # Starts in the frozen archive are complete only when a lineup
                # is recorded for every player appearance in that competition.
                for key in ('starts','starts_min','starts_verified_matches'):
                    if verified.get(key) is not None:
                        record.setdefault('stats',{})[key]=verified[key]
                record['starts_source']=verified.get('starts_source')
    free_path=ROOT/'data'/'free_sources.json'
    free=json.loads(free_path.read_text(encoding='utf-8')) if free_path.exists() else {}
    pl_path=ROOT/'data'/'pl_current.json'
    pl=json.loads(pl_path.read_text(encoding='utf-8')) if pl_path.exists() else {}
    commons_path=ROOT/'data'/'commons_photos.json'
    commons=json.loads(commons_path.read_text(encoding='utf-8')) if commons_path.exists() else {}
    pitch_path=ROOT/'data'/'pitchapi.json'
    try:
        pitch=normalize_snapshot(read_cache(pitch_path))
    except FileNotFoundError:
        pitch={}
    root['pitchCompetitionCorrections'] = pitch.get('competition_corrections', {})
    asa_path=ROOT/'data'/'asa_mls.json'
    asa=json.loads(asa_path.read_bytes()) if asa_path.exists() else {}
    if asa and (asa.get('schema_version')!=1 or asa.get('provider')!=ASA_SOURCE):
        raise RuntimeError('Unsupported ASA data or missing source attribution')
    market_path=ROOT/'data'/'market_history.json'
    market=json.loads(market_path.read_text(encoding='utf-8')) if market_path.exists() else {}
    root['marketHistory5Y']=market.get('series') or {}
    root['marketHistorySource']=market.get('source')
    root['marketHistoryWindow']=[market.get('window_start'),market.get('window_end')]
    root['marketHistoryLastObserved']=market.get('latest_observation')
    root['marketHistoryCoverage']={
        'profiles':len(root['marketHistory5Y']),
        'two_or_more':sum(len(x)>=2 for x in root['marketHistory5Y'].values())}
    original=root['players']

    reviewed_path=ROOT/'data'/'verified_commons_photos.json'
    reviewed=json.loads(reviewed_path.read_text(encoding='utf-8')) if reviewed_path.exists() else {}
    photos={**(commons.get('photos') or {}),**reviewed_photos(original,reviewed)}
    for p in original:
        photo=photos.get(str(p.get('id')))
        if not isinstance(photo,dict) or not photo.get('url'):continue
        p['commonsPhoto']=photo['url']
        p['commonsArtist']=photo.get('artist')
        p['commonsLicense']=photo.get('licence')
        p['commonsLicenseUrl']=photo.get('licence_url')
        p['commonsSourcePage']=photo.get('file_page')
        if photo.get('taken_on'):
            p['commonsPhotoTakenOn']=photo['taken_on']
            p['commonsPhotoContext']=photo.get('context')
    # Current-season EPL IDs are matched by the upstream fetcher on unique official
    # Premier League code AND player name. Never fuzzy-join across clubs here.
    p_by_id={str(p['id']):p for p in original}
    config_path=ROOT/'data'/'verified_roster.json'
    config=json.loads(config_path.read_text(encoding='utf-8')) if config_path.exists() else {}
    pl_rows=apply_premier_league_identity(original,pl.get('players') or {},config.get('verified_pl_birth_corrections'))
    pl_fixture_rows=pl.get('fixtures') or {}
    club_evidence_day=as_of or dt.date.today()
    confirmed_path=ROOT/'data'/'verified_competition_totals.json'
    confirmed=json.loads(confirmed_path.read_text(encoding='utf-8')) if confirmed_path.exists() else {}
    pitch_observed=observation_day(pitch.get('updated_at'))
    pl_observed=observation_day(pl.get('published_at'))
    recorded_sources=(pitch_observed,pl_observed,observation_day(asa.get('updated_at')),
                      observation_day(snapshot.get('updated_at')),observation_day(confirmed.get('as_of')),
                      observation_day(historical.get('as_of')))
    if any(day and day>club_evidence_day for day in recorded_sources):
        raise ValueError('Tournament source observation is after the build date')
    pitch_cutoff=pitch_observed or club_evidence_day
    divisions=club_season_divisions(pitch.get('matches') or {},pitch_cutoff)
    registrations,_=player_registrations(original,pl_rows,config,pl_fixture_rows)
    approved_matches,club_changes,dated_prior,identity_audit,_=reconcile_pitch(
        pitch,original,pl_rows,config,pitch_cutoff,pl_fixture_rows,divisions)
    pitch={**pitch,'matches':approved_matches}
    corroborated_appearances=corroborated_club_appearances(approved_matches)
    # Use the dates of admitted appearances for historical club eligibility.
    # Provider poll timestamps can advance without adding any playing evidence.
    history_day=max((dt.date.fromisoformat(match['date'][:10]) for match in approved_matches.values()
                     if any(positive_appearance(row) for row in match['players'])),
                    default=observation_day(historical.get('as_of')) or pitch_cutoff)
    asa_days=(observation_day(row.get('last_match_date'))
              for season in (asa.get('seasons') or {}).values()
              for row in (season.get('players') or {}).values())
    asa_history_day=max((day for day in asa_days if day and day<=club_evidence_day),default=None)
    root['pitchIdentityAudit']=identity_audit
    root['tournamentEvidenceAsOf']=history_day.isoformat()
    # Historical joins use the club and identity evidence recorded with the
    # sources. The independently dated public profile can still age or change.
    history_players=[dict(player) for player in original]
    apply_verified(history_players,approved_matches,config,history_day,registrations,club_changes,divisions)
    apply_club_divisions(history_players,divisions,history_day)
    if asa_history_day:
        attach_asa_evidence(history_players,asa,asa_history_day)
    history_by_id={str(player['id']):player for player in history_players}
    if audit is not None:
        audit.update(profile_seed=[dict(player) for player in original], match_cache=approved_matches,
                     roster=config, registrations=registrations, club_changes=club_changes, divisions=divisions,
                     asa=asa, fixture_facts={})
    corrected=apply_verified(original,approved_matches,config,club_evidence_day,registrations,club_changes,divisions)
    for p in original:
        live=pl_rows.get(str(p['id']))
        if (not live or p.get('league')!='Premier League'
                or team_norm(p.get('team'))!=team_norm(live.get('team'))):continue
        if live.get('height_cm') and not p.get('height'):p['height']=live['height_cm']
        if live.get('foot') and not p.get('foot'):p['foot']=live['foot']
        contract=str(live.get('contract_until') or '')
        if not p.get('contractUntilCurrent') and re.fullmatch(r'20\d{2}-\d{2}-\d{2}',contract):
            p['contractUntilCurrent']=contract
            p['contractSource']='pl-catalogue'
            p['contractSourceAsOf']=live.get('as_of')
        role=str(live.get('position_detail') or '')
        roles={'Right-Back':'RB','Left-Back':'LB','Centre-Back':'CB',
               'Right Winger':'RW','Left Winger':'LW','Defensive Midfield':'DM',
               'Central Midfield':'CM','Attacking Midfield':'AM',
               'Centre-Forward':'ST','Goalkeeper':'GK'}
        if role in roles and not p.get('positionVerified'):
            precise=roles[role]
            p['displayPosition']=precise
            p['scoutRole']={'RB':'LB/RB','LB':'LB/RB',
                            'RW':'LW/RW','LW':'LW/RW',
                            'GK':'GK'}.get(precise,precise)
            p['pos']=('Goalkeeper' if precise=='GK' else
                      'Defender' if precise in ('RB','LB','CB') else
                      'Forward' if precise in ('RW','LW','ST') else 'Midfielder')
            p['position_source']=live['source']
    root['clubEvidenceAsOf']=club_evidence_day.isoformat()
    root['clubMatchEvidenceIncludesPreviousDate']=True
    root['clubEvidenceMaxAgeDays']={
        'default':DEFAULT_CLUB_MAX_AGE_DAYS, 'bySource':{MATCH_CLUB_SOURCE:MATCH_CLUB_MAX_AGE_DAYS}
    }
    root['asaMlsEvidence']=attach_asa_evidence(original,asa,club_evidence_day)
    apply_club_divisions(original,divisions,club_evidence_day)
    root['rosterCorrections']=corrected
    root['rosterEvidenceAsOf']=config.get('as_of')
    root['verifiedTransfersByPlayer'],root['transferEvidenceCoverage']=attach_verified_transfers(
        original,
        load_transfer_file(ROOT/'data'/'verified_transfers.json'),
        load_transfer_file(ROOT/'data'/'valuation_forecast_snapshots.json'),
        load_transfer_file(ROOT/'data'/'profile_enrichment.json'))

    # Verified cross-provider contract YEAR only; provider did not supply a
    # precise expiration date. Do not override an official or published date.
    secondary_path=ROOT/'data'/'contract_enrichment.json'
    secondary=json.loads(secondary_path.read_text(encoding='utf-8')) if secondary_path.exists() else {}
    extended=0
    for p in original:
        evidence=(secondary.get('profiles') or {}).get(str(p.get('id'))) or {}
        if p.get('contractUntilCurrent') or p.get('contractThroughYear'):continue
        year=str(evidence.get('contractThroughYear') or '')
        if (len(year)==4 and year.isdigit() and year.startswith('20') and
            not identity_conflict(p,evidence) and
            int(year)>club_evidence_day.year and
            evidence.get('team') and team_norm(evidence['team'])==team_norm(p.get('team'))):
            p['contractThroughYear']=year
            p['contractSource']=evidence.get('source')
            p['contractSourceAsOf']=evidence.get('as_of')
            p['contractPrecision']='year_only'
            extended+=1
    # Supplement incomplete public contract feeds with independently confirmed
    # club-specific current contract expiry records. Missing values stay missing.
    official_contract_path=ROOT/'data'/'verified_current_contracts.json'
    official_contracts=json.loads(official_contract_path.read_text(encoding='utf-8')) if official_contract_path.exists() else {}
    root['officialContractReconciliation']=attach_current_contracts(original,official_contracts)
    root['newContractEvidence']=extended
    root['contractSourceLastChecked']=secondary.get('last_check')
    # A late export can contain earlier appearances. Use the played fixture
    # days for their club spell and the export date only for coverage overlap.
    prior_pl={}
    for pid,row in pl_rows.items():
        if history_by_id[pid].get('league')=='Premier League' or not positive_appearance(row):
            continue
        days=premier_league_appearance_days(row,pl_fixture_rows)
        fully_dated=(row.get('match_coverage')=='complete_fixture_logs' and days
                     and len(days)==len(row.get('fixture_ids') or ()))
        move=club_changes.get(pid)
        if move and move['from_league']=='Premier League' and team_norm(move['from_club'])==team_norm(row['team']):
            if (fully_dated or pl_observed and club_move_active(move,pl_observed.isoformat())) and all(
                    day<move['starts_on'] for day in days):
                prior_pl[pid]=move['source']
        elif fully_dated:
            prior_pl[pid]='https://github.com/oladeeayo/pl-catalogue'
    pl_rows={pid:row for pid,row in pl_rows.items() if pid in prior_pl or history_by_id[pid].get('league')=='Premier League'}
    print('Current club, position and contract corrections:',corrected)
    match_by_name_club=defaultdict(list)
    for player in history_players:
        match_by_name_club[(norm(player.get('name')),norm(player.get('team')))].append(player)
    assigned={}
    records={}
    for r in snapshot.get('records',[]):
        if not isinstance(r,dict):continue
        api_id=r.get('api_id')
        cid=r.get('competition_id')
        season=r.get('season')
        if not isinstance(api_id,int) or cid is None or not season or not r.get('name'):continue
        if api_id not in assigned:
            choices=[]
            candidates=[r.get('first','')+' '+r.get('last',''),r['name']]
            for cand in candidates:
                choices.extend(match_by_name_club.get((norm(cand),norm(r.get('team'))),[]))
            existing=history_by_id.get('api-football-'+str(api_id))
            if existing:
                choices.append({**existing,'api_football_id':api_id})
            choices={str(p['id']) for p in choices if not identity_conflict(p,r)
                     and (same_birth(p,r) or same_provider_id(p,r))}
            if len(choices)!=1:
                continue
            assigned[api_id]=history_by_id[choices.pop()]
        identity=assigned[api_id]
        if identity_conflict(identity,r):continue
        player=p_by_id[str(identity['id'])]
        if r.get('photo') and re.fullmatch(r'https://media\.api-sports\.io/football/players/\d+\.png',str(r['photo'])):
            player['apiPhoto']=r['photo']
        if r.get('birth') and not player.get('birth'):player['birth']=r['birth']
        if r.get('height') and not player.get('height'):player['height']=r['height']
        record={'id':int(cid),'name':r.get('competition') or dict(COMPETITIONS).get(int(cid),'Турнир'),
                'source':'api_football_authenticated','as_of':snapshot.get('updated_at'),
                'source_url':'https://www.api-football.com/documentation-v3',
                'reported_clubs':[r['team']] if r.get('team') else [],
                'stats':dict(r.get('games') or {})}
        # Multiple clubs from a transfer in the same tournament must be summed, not overwritten.
        key=(season,str(player['id']),int(cid))
        old=records.get(key)
        if old is None:records[key]=record
        else:
            totals=dict(old['stats'])
            for name,value in record['stats'].items():
                if value is not None:
                    totals[name]=value+(totals.get(name) or 0)
            old['basic_aggregate_metric_minutes']=merged_basic_metric_minutes(old,record,totals)
            old['reported_clubs']=sorted(set(old['reported_clubs']+record['reported_clubs']))
            old['stats']=totals
    by_season={}
    for (season,pid,_),entry in records.items():
        by_season.setdefault(season,{}).setdefault(pid,[]).append(entry)
    # Current 2026/27 EPL stats. Never override the same season and competition
    # from an authenticated API. The pl-catalogue export timestamp is visible.
    pl_aggregate_rows={}
    for pid,entry in pl_rows.items():
        if not isinstance(entry,dict):continue
        if not any(str(p.get('id'))==str(pid) for p in original):continue
        games=entry.get('stats') or {}
        if not any(measured(games.get(key)) for key in ('minutes','goals','assists')):continue
        cur=by_season.setdefault('2026/27',{}).setdefault(str(pid),[])
        if not any(str(x.get('id'))=='39' for x in cur):
            pl_aggregate_rows[pid]=entry
            cur.append({'id':39,'name':'Premier League','source':'pl_catalogue',
                        'as_of':entry.get('as_of'),'is_complete':True,
                        'reported_clubs':[entry['team']] if entry.get('team') else [],
                        'stats':games,**({'verified_previous_club':True,'team_verified':True,
                                           'club_spell_source':prior_pl[pid]} if pid in prior_pl else {})})
    # Optional free PitchAPI per-match source. An API key is required but free;
    # no new rows are assumed until a real successful provider fetch exists.
    # Full EPL data from pl-catalogue takes priority over partial match imports.
    pitch_groups=defaultdict(list)
    pitch_names={}
    match_clubs={} if audit is not None else None
    rejected_fixture_team_rows=identity_audit['reasons'].get('club_not_in_fixture',0)
    rejected_fixture_dates=identity_audit['invalid_fixtures']
    rejected_domestic_season_dates=identity_audit['fixtures_outside_season']
    domestic_club_mismatches=defaultdict(lambda:defaultdict(set))
    prior_domestic_candidates=defaultdict(list)
    prior_competitions={}
    verified_players=history_by_id
    pl_fixtures=PremierLeagueFixtures(pl_fixture_rows)
    for match in (pitch.get('matches') or {}).values():
        if not isinstance(match,dict):continue
        season=match.get('season')
        mid=str(match.get('id') or '')
        cid=match.get('competition_id') or PITCH_COMPETITION_IDS.get(str(match.get('league') or ''))
        if season not in ('2024/25','2025/26','2026/27','2024','2025','2026') or not mid.startswith('m_'):continue
        if not match.get('players'):continue
        try:
            match_day=dt.date.fromisoformat(str(match.get('date') or '')[:10])
        except ValueError:
            rejected_fixture_dates+=1
            continue
        if match_day>pitch_cutoff:
            rejected_fixture_dates+=1
            continue
        if match.get('league') in LEAGUE_NAMES and not domestic_season_contains_day(season,match_day):
            rejected_domestic_season_dates+=1
            continue
        played=match_day.isoformat()
        ident=str(cid) if cid else 'pitch-'+str(match.get('league_id') or '')
        fixture_teams=fixture_team_names(match)
        fixture_id=pl_fixtures.identify(played,fixture_teams) if ident=='39' else None
        verified_appearances=set(match['verified_club_appearances'])
        for row in match.get('players') or []:
            pid=str(row.get('player_id') or '')
            if not pid or not isinstance(row.get('stats'),dict):continue
            if ident=='39' and pid in pl_rows and season=='2026/27':
                if not pl_fixtures.outside_aggregate(pl_rows[pid],played,fixture_id,pl.get('published_at')):
                    continue
            athlete=verified_players.get(pid)
            if athlete is None:continue
            team=team_norm(row.get('team'))
            if len(fixture_teams)==2 and team not in fixture_teams:
                rejected_fixture_team_rows+=1
                continue
            if match_clubs is not None:
                match_clubs[pid,mid]=team
                if fixture_id:
                    match_clubs[pid,'pl:'+fixture_id]=team
            registration=(team_norm(athlete.get('team')),athlete.get('league'))
            same_club=club_matches(team,match.get('league'),registration,divisions,season)
            documented_previous=dated_prior.get((pid,mid))
            historical_appearance=documented_previous or (pid in verified_appearances and not same_club)
            corroborated=not same_club and (pid,mid) in corroborated_appearances
            if season==domestic_season_at(registration[1],history_day) and not historical_appearance:
                if not same_club:
                    minutes=row['stats'].get('minutes')
                    if (match.get('league') in LEAGUE_NAMES and len(fixture_teams)==2
                            and measured(minutes) and minutes>0):
                        timings=domestic_club_mismatches[season,archive_competition_id(ident)]
                        timings[pid,mid].add(club_mismatch_timing(athlete,played))
                        if (match.get('league')==athlete.get('league')
                                and athlete.get('clubSource')==MATCH_CLUB_SOURCE and minutes<=130):
                            prior_domestic_candidates[season,pid,ident].append((row['team'],mid,row['stats'],played))
                            continue
                    if not corroborated:
                        continue
                    # Repeated, identity-cleared appearances are tied to played
                    # fixtures. A stale profile label cannot invalidate them.
                    mismatches=domestic_club_mismatches.get((season,archive_competition_id(ident)))
                    if mismatches is not None:
                        mismatches.pop((pid,mid),None)
                else:
                    allowed={str(x['id']) for x in choices_for(athlete)}
                    domestic_ids={str(x[0]) for x in DOMESTIC.get(athlete.get('league'),())}
                    if ident not in allowed and ident not in CUP_IDS and ident not in domestic_ids:
                        league=match.get('league')
                        division=divisions.get((ASSOCIATIONS.get(league),team,season),{})
                        league_id=match.get('league_id')
                        unmapped_league=(cid is None and league_id and (
                            VERIFIED_LEAGUE_IDS.get(league_id)==league or division.get('league')==league))
                        verified_domestic=(len(fixture_teams)==2 and (
                            ident==str(PITCH_COMPETITION_IDS.get(league)) or unmapped_league))
                        if league not in DOMESTIC_LEAGUES or (
                                not verified_domestic and pid not in verified_appearances):
                            continue
                        historical_appearance=True
            if historical_appearance or corroborated:
                evidence=prior_competitions.setdefault((season,pid,ident),{'verified_competition_appearance':True})
                if historical_appearance and team!=registration[0]:
                    evidence['verified_previous_club']=True
                if documented_previous:
                    evidence['club_spell_source']=documented_previous
            pitch_names.setdefault(ident,str(match.get('league') or 'Турнир'))
            group_mid='pl:'+fixture_id if fixture_id and season=='2026/27' else mid
            pitch_groups[(season,pid,ident)].append((group_mid,row['stats'],played))
    root['pitchRejectedFixtureTeamRows']=rejected_fixture_team_rows
    root['pitchRejectedFixtureDates']=rejected_fixture_dates
    root['pitchRejectedDomesticSeasonDates']=rejected_domestic_season_dates
    recovered_rpl=Counter(profiles=0,appearances=0)
    recovered_domestic=defaultdict(lambda:defaultdict(Counter))
    rejected_starts=defaultdict(Counter)
    official_pl=pl_fixtures.add_official(pitch_groups,pl_rows,verified_players,club_evidence_day,
                                        pl.get('published_at'))
    root['verifiedPremierLeagueFixtureCoverage']=official_pl
    pl_supplements={}
    for (season,pid,ident),data in pitch_groups.items():
        cur=by_season.setdefault(season,{}).setdefault(pid,[])
        overlapping=next((row for row in cur if str(row.get('id'))==ident
                          and row.get('source')!='pitchapi_partial'),None)
        if overlapping and overlapping.get('source')!='pl_catalogue':
            continue
        candidates=prior_domestic_candidates.get((season,pid,ident))
        prior=[]
        if candidates and not overlapping:
            canonical_id=archive_competition_id(ident)
            historical_rows=(historical.get('by_season') or {}).get(season,{}).get(pid,())
            asa_rows=(asa.get('seasons') or {}).get(season,{}).get('players',{})
            # Separate source slices cannot prove non-overlap with a season total.
            if (not any(row.get('id')==canonical_id for row in historical_rows)
                    and not (canonical_id=='tm-MLS1' and pid in asa_rows)):
                prior=prior_domestic_appearances(data,candidates)
        if prior:
            data=[*data,*prior]
        pl_supplement=season=='2026/27' and ident=='39' and pid in pl_aggregate_rows
        observed={} if audit is not None or pl_supplement else None
        totals,metric_coverage,metric_minute_coverage,last_game,invalid_starts,finishing=pitch_totals(
            data,recorded_matches=observed)
        if pl_supplement:
            pl_supplements[pid]={mid.removeprefix('pl:'):stats.get('minutes')
                                 for mid,(stats,_) in observed.items()}
        if audit is not None and observed:
            observations={}
            for game,(stats,played) in observed.items():
                club=match_clubs.get((pid,game))
                if game=='pl:148' and pid in official_pl:
                    club=team_norm('Liverpool')
                observations[game]=(club,played,*(stats.get(k) for k in ('minutes','goals','assists')))
            audit['fixture_facts'][season,pid,ident]=observations
        if invalid_starts:
            rejected_starts[season][archive_competition_id(ident)]+=invalid_starts
        if not totals:continue
        basic_coverage={key:metric_coverage.pop(key,0) for key in PITCH_BASIC_METRICS}
        basic_minutes={key:metric_minute_coverage.pop(key,None) for key in ('goals','assists')}
        metric_minute_coverage.pop('minutes',None)
        if overlapping and overlapping.get('source')=='pl_catalogue':
            # Identified matches postdate the weekly EPL snapshot. We add ONLY
            # non-overlapping matches, never overwrite the full-season base.
            merged=dict(overlapping['stats'])
            # A published PL metric and a PitchAPI event metric may have different definitions.
            # Keep the official PL slice if present and record precisely what it covers.
            base_minute_coverage={
                key:merged.get('minutes') for key in ADVANCED_METRICS
                if measured(merged.get(key))
            }
            base_metrics=sorted(base_minute_coverage)
            for field,value in totals.items():
                if field in base_minute_coverage:
                    continue
                if field in START_FIELDS:
                    continue
                if field not in ADVANCED_METRICS and merged.get(field) is None and field not in ('goals','assists'):
                    # A delta cannot establish an unknown season total.
                    continue
                merged[field]=round(float(merged.get(field) or 0)+value,3)
            # An unverified lineup in either slice leaves only a lower bound.
            starts=merge_start_totals(merged,totals)
            merged.pop('starts',None)
            merged.update(starts)
            overlapping['basic_aggregate_metric_minutes']=merged_basic_metric_minutes(overlapping,
                {'stats':totals,'basic_metric_minutes':basic_minutes,'basic_metric_match_coverage':basic_coverage},merged)
            overlapping['stats']=merged
            proof=official_pl.get(pid) if season=='2026/27' and ident=='39' else None
            overlapping['source']='pl_catalogue_plus_official' if proof else 'pl_catalogue_plus_pitch'
            overlapping['is_complete']=False
            overlapping['matches_loaded']=int(totals['matches'])
            overlapping['as_of']=pitch.get('updated_at')
            overlapping['base_as_of']=pl_rows.get(pid,{}).get('as_of')
            overlapping['last_match_date']=last_game
            if proof:
                overlapping['official_fixture']=proof
                overlapping['as_of']=max(str(overlapping.get('as_of') or '')[:10],proof['as_of'])
            overlapping['paired_finishing']=finishing
            overlapping['pl_advanced_metrics']=base_metrics
            overlapping['advanced_metric_coverage']={
                key:value for key,value in metric_coverage.items() if key not in base_minute_coverage}
            overlapping['advanced_metric_minutes']={**metric_minute_coverage,**base_minute_coverage}
            continue
        record={'id':int(ident) if ident.isdigit() else ident,'name':pitch_names[ident],
                    'source':'pitchapi_partial','is_complete':False,'stats':totals,
                    'basic_metric_match_coverage':basic_coverage,
                    'basic_metric_minutes':basic_minutes,
                    'paired_finishing':finishing,
                    'matches_loaded':int(totals['matches']),'advanced_metric_coverage':metric_coverage,
                    'advanced_metric_minutes':metric_minute_coverage,
                    'as_of':pitch.get('updated_at'),
                    'team_verified':True,'last_match_date':last_game,
                    'source_url':'https://pitchapi.dev/'}
        if (season,pid,ident) in prior_competitions:
            record.update(prior_competitions[season,pid,ident])
        if prior:
            record['prior_club_matches_loaded']=len(prior)
            record['prior_club_evidence']={
                'club':max(candidates,key=lambda row:(row[3],row[0]))[0],
                'minutes':round(sum(stats['minutes'] for _,stats,_ in prior),3),
                'first_match_date':min(day for _,_,day in prior),
                'last_match_date':max(day for _,_,day in prior),
            }
            for metric in ('goals','assists'):
                values=[stats.get(metric) for _,stats,_ in prior]
                record['prior_club_evidence'][metric]=(
                    sum(values) if all(measured(value) and value>=0 for value in values) else None
                )
            canonical_id=archive_competition_id(ident)
            count=recovered_domestic[season][canonical_id]
            count['profiles']+=1
            count['appearances']+=len(prior)
            if ident=='ru-league':
                recovered_rpl.update(profiles=1,appearances=len(prior))
            timings=domestic_club_mismatches[season,canonical_id]
            for mid,_,_ in prior:
                timings.pop((pid,mid),None)
        cur.append(record)
    root['plMinuteEvidence']=pl_fixtures.minute_evidence(pl_aggregate_rows,pl_supplements)
    root['pitchRecoveredPriorRplAppearances']=dict(recovered_rpl)
    root['pitchPriorRplCountsByProfile']=True
    root['pitchRecoveredPriorDomesticAppearances']={
        season:{cid:dict(counts) for cid,counts in sorted(tournaments.items())}
        for season,tournaments in sorted(recovered_domestic.items())
    }
    club_gaps=defaultdict(dict)
    for (season,competition),appearances in sorted(domestic_club_mismatches.items()):
        if not appearances:continue
        by_timing=Counter(next(iter(values)) if len(values)==1 else 'conflicting_match_dates'
                          for values in appearances.values())
        club_gaps[season][competition]={
            'appearances':len(appearances),
            'profiles':len({pid for pid,_ in appearances}),
            'appearances_by_timing':dict(sorted(by_timing.items())),
        }
    root['pitchDomesticClubMismatchCoverage']=dict(club_gaps)
    root['pitchRejectedStartFlags']=sum(counts.total() for counts in rejected_starts.values())
    root['pitchRejectedStartFlagsByCompetition']={
        season:dict(sorted(counts.items())) for season,counts in sorted(rejected_starts.items())
    }
    # Archive up to June 2026: authentic minutes/goals/assists, separately
    # labeled as old data, never presented as current 2026/27 statistics.
    # Avoid counting the same competition twice when a current API snapshot
    # overlaps with the older Transfermarkt archive (notably MLS 2026).
    overlap_counts=Counter()
    for season,player_map in (historical.get('by_season') or {}).items():
        for pid,history in player_map.items():
            recent=by_season.setdefault(season,{}).setdefault(pid,[])
            for record in history:
                archive_id=archive_competition_id(record['id'])
                matching=next((q for q in recent
                               if archive_competition_id(q['id'])==archive_id),None)
                if matching is None:
                    recent.append({**record,'id':archive_id})
                elif matching.get('source')=='historical_appearances':
                    # Canonical archived aggregate wins over an overlapping alias.
                    # Both raw records remain in historical_stats.json for review.
                    overlap_counts[archive_id]+=1
                    if str(record['id'])==archive_id:
                        recent[recent.index(matching)]=record
                elif matching.get('source')=='pitchapi_partial':
                    overlap_counts[archive_id]+=1
                    # Incomplete PitchAPI coverage must not overwrite full
                    # archived minutes/goals/assists for the same competition.
                    # Merge only the advanced metrics absent from the archive.
                    archive=dict(record)
                    archive['id']=archive_id
                    archive['stats']=dict(record.get('stats') or {})
                    if matching.get('verified_competition_appearance'):
                        archive.update({field:matching[field] for field in APPEARANCE_EVIDENCE_FIELDS
                                        if field in matching})
                    additions={metric:value for metric,value in matching['stats'].items()
                               if metric in ADVANCED_METRICS and archive['stats'].get(metric) is None}
                    if additions:
                        archive['stats'].update(additions)
                        archive['advanced_partial_source']='pitchapi_partial'
                        archive['advanced_matches_loaded']=matching.get('matches_loaded',0)
                        archive['advanced_as_of']=matching.get('as_of')
                        archive['advanced_last_match_date']=matching.get('last_match_date')
                        archive['advanced_metric_minutes']={
                            key:matching['advanced_metric_minutes'].get(key) for key in additions}
                        archive['advanced_metric_coverage']={
                            key:matching['advanced_metric_coverage'].get(key) for key in additions}
                    recent[recent.index(matching)]=archive
    root['crossSourceCompetitionOverlaps']=dict(overlap_counts)
    # TheSportsDB free API only exposes a SMALL SAMPLE of player-stat records.
    # Do not override API-Football current-season rows or older more complete
    # Transfermarkt appearance totals.
    for pid,profile in (free.get('players') or {}).items():
        if not isinstance(profile,dict):continue
        p=p_by_id.get(str(pid))
        if p is None or identity_conflict(history_by_id[str(pid)],profile):continue
        picture=str(profile.get('photo') or '')
        if profile.get('photo_rights_checked') is True and re.fullmatch(r'https://r2\.thesportsdb\.com/images/media/player/(?:cutout|thumb)/[a-zA-Z0-9._-]+\.(?:png|jpg|webp)',picture):
            if not p.get('apiPhoto'):
                p['apiPhoto']=picture
                p['photoAttribution']='TheSportsDB.com'+(': '+str(profile['photo_attribution']) if profile.get('photo_attribution') else '')
                p['photoSource']='TheSportsDB Creative Commons'
        role_name=str(profile.get('position_source') or '').strip()
        known_roles={
            'Goalkeeper':('Goalkeeper','GK','GK'),
            'Centre-Back':('Defender','CB','CB'),
            'Center-Back':('Defender','CB','CB'),
            'Right-Back':('Defender','LB/RB','RB'),
            'Left-Back':('Defender','LB/RB','LB'),
            'Right Winger':('Forward','LW/RW','RW'),
            'Left Winger':('Forward','LW/RW','LW'),
            'Defensive Midfield':('Midfielder','DM','DM'),
            'Central Midfield':('Midfielder','CM','CM'),
            'Attacking Midfield':('Midfielder','AM','AM'),
            'Centre-Forward':('Forward','ST','ST')}
        if role_name in known_roles and not p.get('positionVerified') and not p.get('displayPosition'):
            p['pos'],p['scoutRole'],p['displayPosition']=known_roles[role_name]
            p['position_source']='TheSportsDB · verified profile'
        for record in profile.get('stats') or []:
            if not isinstance(record,dict):continue
            season=str(record.get('season') or '')
            # Historic archive is more complete: use TheSportsDB for current season only.
            if season not in ('2026/27','2026'):continue
            cur=by_season.setdefault(season,{}).setdefault(str(pid),[])
            label=norm(record.get('name'))
            # Only supplement when there is no provider-backed total for the same
            # footballer/competition. Free fragments are ALWAYS partial.
            aliases={'englishpremierleague':'premierleague','uefachampionsleague':'championsleague',
                     'uefaeuropaleague':'europaleague','frenchligue1':'ligue1',
                     'spanishlaliga':'laliga','italianseriea':'seriea'}
            def normalized_comp(row):
                code=norm(row.get('name'))
                return aliases.get(code,code)
            if not any(normalized_comp(q)==aliases.get(label,label) for q in cur):
                cur.append({'id':str(record['id']),'name':str(record.get('name') or 'Турнир'),
                            'source':'thesportsdb_sample','is_complete':False,
                            'stats':record.get('stats') or {}})
    # Keep one MLS season observation per player across provider aliases.
    asa_reconciled=0
    asa_mixed_metrics=0
    registry_ids={str(p['id']) for p in original}
    for season,edition in (asa.get('seasons') or {}).items():
        for pid,observation in edition['players'].items():
            if pid not in registry_ids:
                continue
            rows=by_season.setdefault(season,{}).setdefault(pid,[])
            same=[row for row in rows if archive_competition_id(row['id'])=='tm-MLS1']
            stats=observation['stats']
            if any((row.get('stats',{}).get('minutes') or 0)>stats['minutes'] or
                   (row.get('stats',{}).get('matches') or 0)>stats['matches'] for row in same):
                continue
            combined={**observation,'stats':dict(stats),
                      'advanced_metric_minutes':dict(observation['advanced_metric_minutes']),
                      'advanced_metric_coverage':dict(observation['advanced_metric_coverage'])}
            preserve_mls_basic_evidence(combined, same)
            asa_mixed_metrics += 'basic_metric_provenance' in combined
            metric_sources={}
            lower_bound=None
            for previous in same:
                old=previous.get('stats') or {}
                if previous.get('verified_previous_club'):
                    combined.update({field:previous[field] for field in APPEARANCE_EVIDENCE_FIELDS
                                     if field in previous})
                starts=old.get('starts') if measured(old.get('starts')) else old.get('starts_min')
                if measured(starts) and 0<=starts<=stats['matches']:
                    lower_bound=starts if lower_bound is None else max(lower_bound,starts)
                for metric in ADVANCED_METRICS:
                    if metric in combined['stats'] or not measured(old.get(metric)):
                        continue
                    combined['stats'][metric]=old[metric]
                    combined['advanced_metric_minutes'][metric]=(previous.get('advanced_metric_minutes') or {}).get(metric)
                    combined['advanced_metric_coverage'][metric]=(previous.get('advanced_metric_coverage') or {}).get(metric)
                    metric_sources[metric]={
                        'source':previous.get('advanced_partial_source') or previous.get('source'),
                        'as_of':previous.get('advanced_as_of') or previous.get('as_of') or previous.get('source_as_of'),
                    }
            if lower_bound is not None:
                combined['stats']['starts_min']=lower_bound
            if metric_sources:
                combined['advanced_metric_provenance']=metric_sources
            rows[:]=[row for row in rows if row not in same]
            rows.append({**combined,'id':253,'name':'MLS','source':'asa_mls','source_url':ASA_SOURCE['url'],
                         'as_of':observation['last_match_date'],'is_complete':False,
                         'licence':ASA_SOURCE['licence'],'licence_url':ASA_SOURCE['licence_url']})
            asa_reconciled+=1
    root['asaMlsEvidence']['player_seasons']=asa_reconciled
    root['asaMlsEvidence']['preserved_secondary_basic_metrics']=asa_mixed_metrics
    # Additional documented season-level player totals cover source gaps such
    # as one-off super cups. Match club membership in the recorded snapshot.
    verified_totals=add_verified_competitions(history_players,by_season,confirmed)
    root['verifiedCompetitionImports']=verified_totals
    # Both 2026 Community Shield squads get a match record, not just Foden.
    # An unused City/Arsenal player receives an explicit verified 0/0/0.
    root['verifiedClubFixtures']=attach_verified_fixtures(by_season,history_players)
    # Feed competition totals into the existing 36-month index only when actual
    # minutes are available; never supply zeroes for unknown metrics.
    index_stats={}
    for season,players_map in by_season.items():
        for pid,events in players_map.items():
            collected={}
            for field in ('matches','starts','minutes','goals','assists','xg','xa','npxg',
                          'shots','shots_on_target','key_passes','passes','tackles',
                          'interceptions','dribbles','recoveries','clearances','blocks',
                          'progressive_passes','progressive_carries','clean_sheets','yellow_cards','red_cards'):
                valid=[item['stats'][field] for item in events
                       if item.get('stats',{}).get(field) is not None
                       and not (field in ('xg','xa','npxg','shots','shots_on_target',
                                         'key_passes','passes','tackles','interceptions',
                                         'dribbles','recoveries','clearances','blocks',
                                         'progressive_passes','progressive_carries','clean_sheets')
                                and item.get('advanced_partial_source'))]
                if valid:collected[field]=sum(valid)
            # An advanced metric covers only the minutes of matches that
            # measured it. A finished cup with no xG must not dilute xG/90.
            source_minutes={}
            for metric in ('goals','assists'):
                if metric not in collected:
                    continue
                denominator,incomplete=basic_metric_evidence(events,metric)
                source_minutes[metric]=denominator
                if incomplete:
                    collected[metric+'_min']=collected[metric]
            for metric in INDEX_ADVANCED_METRICS:
                contributions=[item for item in events
                    if item.get('stats',{}).get(metric) is not None
                    and not item.get('advanced_partial_source')]
                if not contributions:continue
                measured_minutes=[(item.get('advanced_metric_minutes') or {}).get(
                    metric,item.get('stats',{}).get('minutes')) for item in contributions]
                if all(measured(n) and n>0 for n in measured_minutes):
                    source_minutes[metric]=round(sum(measured_minutes),3)
                elif metric in collected:
                    # Clear any older value when this row replaces the index inputs.
                    collected[metric]=None
            if source_minutes:collected['metricMinutes']=source_minutes
            if collected.get('minutes',0)<180:continue
            paired=[item['paired_finishing'] for item in events if 'paired_finishing' in item]
            if paired:
                collected['pairedFinishing']={
                    key:round(sum(item[key] for item in paired),3)
                    for key in ('goals','xg','minutes')
                }
            archival=all(x.get('source')=='historical_appearances' for x in events)
            community=all(x.get('source')=='thesportsdb_sample' for x in events)
            premier=all(x.get('source')=='pl_catalogue' for x in events)
            pitchonly=all(x.get('source')=='pitchapi_partial' for x in events)
            if archival:
                source,stamp,url=('transfermarkt_historical',historical.get('as_of'),
                                  'https://github.com/dcaribou/transfermarkt-datasets')
            elif community:
                source,stamp,url='thesportsdb_partial',free.get('last_success_at'),'https://www.thesportsdb.com/'
            elif premier:
                source,stamp,url='pl_catalogue',pl.get('published_at'),'https://github.com/oladeeayo/pl-catalogue'
            elif pitchonly:
                source,stamp,url='pitchapi_partial',pitch.get('updated_at'),'https://pitchapi.dev/'
            else:
                # Each contributing tournament keeps its provider and date.
                # A merged total has no single provider URL.
                dates=[]
                for event in events:
                    try:
                        dates.append(dt.date.fromisoformat(
                            str(event.get('last_match_date') or event.get('as_of') or '')[:10]))
                    except ValueError:
                        continue
                source,stamp,url='verified_multi_source_partial',max(dates).isoformat() if dates else None,None
            collected.update({'advancedPartial':any(x.get('advanced_partial_source') for x in events),
                              'source':source,'sourceNames':tournament_sources(events),
                              'partial':True,'as_of':stamp,'source_url':url})
            index_stats.setdefault(season,{})[pid]=collected
    root['liveIndexStats']=index_stats
    root['indexAdvancedMetricMinutesRequired']=True
    uefa_path=ROOT/'data'/'uefa_coefficients_2026.json'
    uefa_coeff=json.loads(uefa_path.read_text(encoding='utf-8')) if uefa_path.exists() else {}
    root['opponentStrengthByPlayer']=evaluate_opponents(
        original,pitch.get('matches') or {},uefa_coeff,club_evidence_day)
    root['opponentStrengthCoverage']=len(root['opponentStrengthByPlayer'])
    root['opponentStrengthFullWeightMinutes']=FULL_WEIGHT_MINUTES
    root['opponentStrengthAsOf']=club_evidence_day.isoformat()
    root['opponentStrengthSource']=uefa_coeff.get('source')

    root['positionConsistency']=reconcile_positions(original)
    print('Global position corrections:',root['positionConsistency']['repaired_broad_positions'])
    root['profileCoverage']={
        'total':len(original),
        'with_precise_position':sum(bool(p.get('displayPosition')) for p in original),
        'with_foot':sum(p.get('foot') in ('left','right','both') for p in original),
        'with_contract':sum(bool(p.get('contractUntilCurrent') or p.get('contractThroughYear') or p.get('contractUntilArchive')) for p in original),
        'with_current_verified_contract':sum(bool(p.get('contractUntilCurrent') or p.get('contractThroughYear')) for p in original),
        'with_archive_only_contract':sum(bool(p.get('contractUntilArchive')) and not (p.get('contractUntilCurrent') or p.get('contractThroughYear')) for p in original),
        'with_current_club_evidence':sum(bool(p.get('clubSource')) for p in original),
        'with_licensed_commons_photo':sum(bool(p.get('commonsPhoto')) for p in original),
        'with_current_player_stats':len({str(pid) for season in ('2026/27','2026')
                                        for pid,entries in by_season.get(season,{}).items()
                                        if any(r.get('stats') for r in entries)}),
        'with_archive_player_stats':len({str(pid) for season in ('2023/24','2024/25','2025/26')
                                        for pid in (historical.get('by_season') or {}).get(season,{})})}
    root['siteBuiltAtUTC']=dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')
    root['calendarSeasonLeagues']=sorted(CALENDAR_LEAGUES)
    root['archiveSeedObservations']=reconcile_archive(
        root.get('sampleStats25_26') or [], history_players, by_season.get('2025/26', {}))
    club_registry=config.get('club_identities')
    if club_registry:
        clubs=ClubIdentities(club_registry)
        root['clubIdentityCoverage']={'version':clubs.version,'players':clubs.attach(original)}
        root['clubTiersById']=clubs.tiers
    root['freeMatchResults']=free.get('matches') or {}
    root['freeSourceSyncAt']=free.get('last_success_at')
    root['freeSourceIssues']=len(free.get('issues') or [])
    root['freeSourcePlayerProfiles']=free.get('profiles_verified',0)
    root['freeSourcePlayerStats']=free.get('players_with_current_stats',0)
    root['plCurrentCoverage']=len(pl_rows)
    root['plCurrentAsOf']=pl.get('published_at')
    root['plCurrentSource']=pl.get('source')
    root['commonsPhotoCount']=sum(bool(p.get('commonsPhoto')) for p in original)
    root['pitchAPIStatsCoverage']=len({row.get('player_id') for m in (pitch.get('matches') or {}).values() for row in m.get('players',[])})
    root['pitchAPILastSync']=pitch.get('updated_at')
    root['lineupSyncAt']=pitch.get('lineup_sync_at')
    root['lineupCoverage']=pitch.get('lineup_refresh_stats') or {}
    root['pitchAPILastMatchDate']=max(
        (str(m.get('date'))[:10] for m in (pitch.get('matches') or {}).values()
         if isinstance(m,dict) and m.get('season') in ('2026/27','2026')
         and m.get('players') and str(m.get('date') or '')[:10]),
        default=None)
    root['pitchAPIKeyConfigured']=pitch.get('key_configured',False)
    root['pitchAPISeasonCoverage']=pitch.get('season_player_coverage') or {}
    root['pitchAPIMinutesCoverage'] = pitch.get('minutes_coverage') or {}
    root['pitchAPIBackfillIncomplete']=pitch.get('backfill_incomplete',True)
    root['pitchAPIErrors']=pitch.get('errors') or []
    root['liveUpdatedAt']=snapshot.get('updated_at')
    root['liveCoverage']=snapshot.get('coverage',[])
    root['liveStatus']=snapshot.get('status','awaiting_api_key')
    root['historicalThrough']=historical.get('as_of')
    root['historicalCoveragePlayers']=historical.get('covered_players',0)
    root['historicalStartsCoverage']=starts_cache.get('matched_player_seasons',0)
    root['liveCompetitionCatalog']=[{'id':cid,'name':name} for cid,name in COMPETITIONS]
    root['profileDomesticFallbackIds'] = {league: str(PITCH_COMPETITION_IDS[league]) for league in (
        'Premier League', 'La Liga', 'Bundesliga', 'Serie A', 'Ligue 1', 'Primeira Liga',
        'Belgian Pro League', 'Süper Lig', 'Saudi Pro League', 'MLS', 'Brasileirão',
        'Greek Super League', 'Danish Superliga', 'Scottish Premiership', 'Russian Premier League',
    )}
    publish_tournament_history(root,by_season)
    root['leagueCatalog']=list(dict.fromkeys(root.get('leagueCatalog',[])+[p.get('league') for p in original if p.get('league')]))
    # Write embedded JSON before modifying the runtime script.
    content=json.dumps(root,ensure_ascii=False,separators=(',',':')).replace('</','<\\/')
    html=html[:m.start(2)]+content+html[m.end(2):]
    # GitHub Pages and browsers cache static assets. Each daily build must load
    # the newest code for the automatic stats refresh and freshness indicator.
    asset_version=str(root['siteBuiltAtUTC']).replace(':','').replace('+','')[:18]
    html=html.replace('src="assets/site.js"',
                      'src="assets/site.js?v='+asset_version+'"')
    html=html.replace('href="assets/site.css"',
                      'href="assets/site.css?v='+asset_version+'"')
    # The public UI must never conflate a successful site deployment with
    # a successful current-season statistics sync.
    def measured_players(season):
        return len({str(pid) for pid,rows in (by_season.get(season) or {}).items()
                    if any(isinstance(r,dict) and isinstance(r.get('stats'),dict)
                           and any(value is not None for value in r['stats'].values())
                           for r in rows)})
    by_year={year:measured_players(year) for year in ('2024/25','2025/26','2026/27')}
    if pitch.get('key_configured'):
        provider_info='PitchAPI: '+str(pitch.get('updated_at') or 'дата неизвестна')[:10]
        if pitch.get('backfill_incomplete'):
            provider_info+=' (идёт дозагрузка матчей)'
    else:
        provider_info='PitchAPI: подтверждённый импорт ещё не активирован'
    msg=('Проверенная статистика игроков: 2024/25 — '+str(by_year['2024/25'])+
         ', 2025/26 — '+str(by_year['2025/26'])+
         ', 2026/27 — '+str(by_year['2026/27'])+' из '+str(len(original))+
         ' · '+provider_info+' · неполные данные не считаются нулями.')
    html=html.replace('Архивная база · данные не обновляются в реальном времени · клубы и контракты могут измениться.',
                      msg,1)
    # This panel shows competition match SCORES, never claims individual goals/assists.
    html=patch(html,
      '<div class="quality-note">',
      '<div class="quality-note">',)
    html=patch(html,
      '</div><select id="sortBy" class="filter"',
      '</div><select id="sortBy" class="filter"') if False else html
    html=patch(html,'<div class="quality-note">',
      '<details class="free-scoreboard" id="freeMatchesPanel"><summary>Последние результаты матчей 2026/27 · бесплатные источники</summary>'
      '<div class="free-scoreboard-controls"><label for="freeMatchLeague">Лига</label><select id="freeMatchLeague"></select><span id="freeMatchSource"></span></div>'
      '<div id="freeMatchRows" class="free-match-rows"></div>'
      '<p class="free-scoreboard-note">Это результаты команд, а не статистика конкретного игрока. Источники: OpenFootball / football-data.org.</p></details>'
      '<div class="quality-note">')
    # Required non-commercial attribution of the EPL compilation and source date.
    note=('<div class="pl-source-credit">Статистика АПЛ 2026/27: '
          '<a href="https://github.com/oladeeayo/pl-catalogue" target="_blank" rel="noopener noreferrer">pl-catalogue</a>'
          ' · срез '+str(pl.get('published_at') or 'ещё не загружен')[:10]+
          ' · некоммерческое использование · источник обновляется еженедельно.</div>')
    html=html.replace('<details class="free-scoreboard"',note+'<details class="free-scoreboard"',1)
    anchor='<div class="stat-grid">'
    toolbar=('<div class="current-season-banner" id="currentSeasonBanner" aria-live="polite"></div>'
       '<div class="competition-toolbar"><label for="competitionSelect">Турнир</label>'
       '<select id="competitionSelect" class="chart-switch" aria-label="Выбор турнира">'
       '<option value="all">Все загруженные турниры</option></select></div>'
       '<div id="competitionStatus" class="competition-status" aria-live="polite"></div>'
       '<div id="basicCoverageNote" class="advanced-coverage-status" aria-live="polite"></div>'
       '<div id="advancedCoverageNote" class="advanced-coverage-status"></div>'
       '<details class="profile-source-details" id="profileEvidence">'
       '<summary id="profileEvidenceLabel">Источники и качество данных</summary>'
       '<div class="verified-profile-meta" id="verifiedProfileMeta" aria-live="polite"></div>'
       '</details>')
    html=patch(html,anchor,toolbar+anchor)
    # Tennis-style rolling window: every confirmed match contributes 100%
    # until it exits the 36-month period, not a fractional age multiplier.
    # The existing per-role metric weights remain separate from time weight.
    html=patch(html,
      "return Math.max(0,Math.min(1,(dt-start)/(end-start)));",
      "return 1;")
    html=patch(html,
      "const avg=Math.max(0,(wA+wB)/2),factor=share*avg;",
      "const factor=share;")
    html=patch(html,
      "const ROLLING_PRIOR_MINUTES=900;",
      "const ROLLING_PRIOR_MINUTES=180;")
    html=patch(html,
      "const sampleStrength=Math.sqrt(sample/(sample+220));",
      "const sampleStrength=Math.min(1,Math.sqrt(sample/180));")
    # Runtime rolling averages need metric-specific denominators, since
    # e.g. two real cup appearances can have minutes and goals but no xG.
    # These minutes must count for availability, NOT dilute xG or xA / 90.
    html=patch(html,
      "totals[key]+=value*decay.factor;metricMinutes[key]+=weightedMm;metricCoverage[key]=true;",
      """const measuredMinutes=ROOT.liveIndexStats?.[season]?.[id]?.metricMinutes?.[key] ??
          seasonStat.metricMinutes?.[key];
        if(measuredMinutes===0)continue;
        totals[key]+=value*decay.factor;
        metricMinutes[key]+=(measuredMinutes==null?weightedMm:
          Math.max(0,Math.min(mm,Number(measuredMinutes)||0))*decay.factor);
        metricCoverage[key]=true;""")
    # Use matched goals and xG when detailed match evidence is available.
    html=patch(html,
      "const gv=nval(seasonStat.goals),xv=nval(seasonStat.xg);",
      """const paired=ROOT.liveIndexStats?.[season]?.[id]?.pairedFinishing;
      const unpaired=seasonStat.metricMinutes?.goals===0||seasonStat.metricMinutes?.xg===0;
      const gv=nval(paired?paired.goals:unpaired?null:seasonStat.goals);
      const xv=nval(paired?paired.xg:seasonStat.xg);""")
    html=patch(html,
      "pairedFinishing.minutes+=weightedMm;}",
      """pairedFinishing.minutes+=(paired?.minutes ??
          ROOT.liveIndexStats?.[season]?.[id]?.metricMinutes?.xg ??
          seasonStat.metricMinutes?.xg ?? mm)*decay.factor;}""")
    html=patch(html,
      "const per90=k=>s?.advancedPartial&&['xg','xa','npxg'].includes(k)?null:(s?.minutes>0&&s[k]!=null?Number(s[k])*90/Number(s.minutes):null);",
      """const per90=k=>{
      const measured=s?.metricMinutes?.[k];
      const denominator=measured==null?Number(s?.minutes||0):Number(measured);
      return s?.advancedPartial&&['xg','xa','npxg'].includes(k)?null:
        (denominator>0&&s?.[k]!=null?Number(s[k])*90/denominator:null);
    };""")
    # Explain the real weighting in the formula panel rather than displaying
    # the obsolete 100% / 67% / 33% time-decay illustration.
    html=html.replace(
      "Рейтинг строится за 36 месяцев с постепенным снижением веса, а не обнуляется в августе.",
      "Рейтинг учитывает матчи за последние 36 месяцев полностью, как в теннисном скользящем рейтинге. По истечении периода результат выбывает.")
    html=html.replace(
      "The index spans 36 rolling months with gradually decaying weights, without an August reset.",
      "Every verified match counts fully over the rolling 36 months; its contribution expires at the cutoff.")
    html=html.replace(
      "Важность результата снижается каждый день, через 36 месяцев становится нулевой.",
      "Результат учитывается полностью до истечения 36 месяцев, затем перестаёт учитываться.")
    html=html.replace(
      "The result loses weight daily and reaches zero after 36 months.",
      "Each match retains full weight for 36 months, then expires.")
    html=patch(html,"[100,67,33,0].map((n,i)=>",
               "[100,100,100,0].map((n,i)=>")
    html=html.replace("Recency-weighted minutes","Eligible minutes in rolling window")
    html=html.replace("Эквивалент минут с учётом давности","Минуты в скользящем окне")
    # Dated observed valuations override hand-curated examples. Preserve
    # original user-entered history ONLY for players absent from the archive.
    html=patch(html,
      "function marketSeries(p){const seeded=HISTORY_REFERENCES[p.id];",
      """function marketSeries(p){
      const observed=ROOT.marketHistory5Y?.[String(p.id)];
      if(Array.isArray(observed)&&observed.length){
        return {points:observed,source:ROOT.marketHistorySource,
                label:'Transfermarkt archive, latest '+(ROOT.marketHistoryLastObserved||'2026-06')};
      }
      const seeded=HISTORY_REFERENCES[p.id];""")
    # The time axis should cover the most recent five years, not a fixed
    # 2022 start that hides November/December 2021 observations.
    html=patch(html,
      "const startMs=Date.parse('2022-01-01');const y=v=>",
      "const now=new Date();const startMs=Date.UTC(now.getUTCFullYear()-5,now.getUTCMonth(),now.getUTCDate());const y=v=>")
    html=patch(html,
      "for(const year of ['2022','2023','2024','2025','2026']){",
      "for(const year of Array.from({length:5},(_,i)=>String(new Date().getFullYear()-4+i))){")
    html=patch(html,
      "$('chartHeadline').textContent=ru?'Динамика стоимости':'Value history';",
      "$('chartHeadline').textContent=ru?'Стоимость за 5 лет':'Five-year value history';")
    html=patch(html,
      "    $('chartSubtitle').textContent=hist.points.length>1?",
      """    $('chartSubtitle').textContent=hist.points.length>1?""")
    html=html.replace("Жёлтая точка — текущий прогноз, исторические оценки недоступны.",
                      "Недостаточно наблюдений для исторической линии; жёлтая точка — прогноз TransferLab.")
    html=html.replace("History unavailable — current forecast only",
                      "Not enough historical observations — the amber point is a model estimate")
    html=html.replace("Истории мало — показан текущий прогноз",
                      "Мало исторических оценок · жёлтый — прогноз")
    html=html.replace("chartDateString(dayAsOf(),ru)+', €'+asM(modelValue)+'M'",
                      "chartDateString(dayAsOf(),ru)+', €'+asM(modelValue)+'M'")
    # The history contains only known observations; do not infer 2026-11
    # market values from frozen June 2026 data.
    # A top-five-league elite season remains within the 36-month window after
    # a move. Only a confirmed new-season output allows portability relief.
    html=patch(html,
      "const tier=MONETARY_MODEL.club_tiers[clubLevel(p)]||1.15;",
      """const baselineTier=MONETARY_MODEL.club_tiers[clubLevel(p)]||1.15;
    const top5IDs=new Set(['39','140','78','135','61','tm-GB1','tm-ES1',
                          'tm-L1','tm-IT1','tm-FR1']);
    const currentEliteLeague=['Premier League','La Liga','Bundesliga','Serie A','Ligue 1'].includes(p.league);
    const topFiveTrackRecord=['2024/25','2025/26'].some(year=>
      (ROOT.liveTournamentStats?.[year]?.[String(p.id)]||[]).some(r=>
         top5IDs.has(String(r.id))&&Number(r.stats?.minutes||0)>=1500&&
         (Number(r.stats?.goals||0)>=12||Number(r.stats?.assists||0)>=12)));
    const now2026=ROOT.liveIndexStats?.['2026/27']?.[String(p.id)];
    const currentForm=now2026 && Number(now2026.minutes||0)>=650 &&
      Number(now2026.goals||0)*90/Number(now2026.minutes)>=0.45;
    const carriedElitePerformance=!currentEliteLeague&&topFiveTrackRecord&&
       currentForm&&!idx.proxy&&idx.score>=80;
    const tier=carriedElitePerformance?Math.max(baselineTier,2.45):baselineTier;""")
    html=patch(html,
      "    const contractInfo=contract(p);let contractFactor=1;",
      """    if(carriedElitePerformance&&age!=null&&age>=33&&age<=35)
      ageFactor=Math.min(.88,ageFactor+.28);
    const contractInfo=p.contractUntilCurrent?
      {year:Number(String(p.contractUntilCurrent).slice(0,4))}:
      p.contractThroughYear?{year:Number(p.contractThroughYear)}:contract(p);
    let contractFactor=1;""")
    html=patch(html,
      "const elitePremium=(!idx.proxy && eliteLeagues.has(p.league))",
      "const elitePremium=(!idx.proxy && (eliteLeagues.has(p.league)||carriedElitePerformance))")
    # Quality (what the player does per 90) must not be confused with
    # availability (how often the player is selected or fit).
    # For all LB/RB players, remove 36-month exposure as a positive score
    # component; minutes already control minimum sample requirements and
    # monetary availability/confidence. Assign its former 12 points to
    # chance creation (+8) and xG (+4). No identity-specific overrides.
    # Missing defensive/dribbling/progressive metrics are not fabricated.
    html=patch(html,
      '"LB/RB":{"goals":3,"xg":6,"creation":21,"minutes":25,"defense":45}',
      '"LB/RB":{"goals":9,"xg":14,"creation":45,"defense":32}')
    # The beta monetary model initially priced the world's best fullbacks
    # using a positional base 36% below a striker. Recalibrate every role
    # without naming or overriding any particular footballer.
    html=patch(html,
      '"LB/RB":3.6,"CB":4.1,"GK":3.4',
      '"LB/RB":5.5,"CB":4.7,"GK":4.1')
    html=patch(html,
      "    const manualFloor=0;\n    const estimate=rawEstimate;",
      """    const manualFloor=0;
    // A recent independently observed valuation anchors uncertain beta-model
    // projections more strongly (80% maximum versus 65%). The prior decays
    // with age and is never silently relabeled as a current market quote.
    // An observed, precisely dated market valuation is a valuable weak prior,
    // not a claim that the same price still holds months later. Use it only
    // when genuine match data support a personalized index. This is applied
    // consistently across every position and player.
    const observed=ROOT.marketHistory5Y?.[String(p.id)]||[];
    const last=observed.length?observed[observed.length-1]:null;
    const marketPriorValue=last?Number(last[1]):null;
    const marketPriorAsOf=last?.[0]||null;
    const marketAgeDays=last?(Date.parse(dayAsOf())-Date.parse(last[0]))/86400000:Infinity;
    const hasReliableIndex=!idx.proxy&&evidenceMinutes>=450&&idx.coverage>=40;
    const marketPriorWeight=hasReliableIndex&&marketPriorValue>0&&
      marketAgeDays>=0&&marketAgeDays<=365?
      0.80*Math.max(0.15,Math.min(1,(365-marketAgeDays)/190))*(carriedElitePerformance?0.45:1):0;
    const estimate=clamp(rawEstimate*(1-marketPriorWeight)+
       (marketPriorValue||0)*marketPriorWeight,0.4,260);""")
    html=patch(html,
      "return {estimate,index:idx,lo:",
      "return {estimate,rawEstimate,marketPriorValue,marketPriorAsOf,marketPriorWeight,carriedElitePerformance,index:idx,lo:")
    html=patch(html,
      "    extra+=rows.map(r=>",
      """    if(model.carriedElitePerformance)extra+=
      '<div class="model-row"><span>'+
      (ru?'Элитная форма за 36 месяцев сохранена после смены лиги':
          'Verified top-league output retained after transfer')+
      '</span><strong>✓</strong></div>';
    if(model.marketPriorWeight>0)extra+=
      '<div class="model-row"><span>'+
      (ru?'Реальная архивная оценка (не текущая цена)':'Historical market observation (not current)')+
      '</span><strong>€'+Number(model.marketPriorValue).toLocaleString(ru?'ru-RU':'en-GB')+
      ' млн · '+model.marketPriorAsOf+'</strong></div>'+
      '<div class="model-row"><span>'+
      (ru?'Вес архивной привязки в прогнозе':'Weight of observed market prior')+
      '</span><strong>'+Math.round(model.marketPriorWeight*100)+'%</strong></div>';
    extra+=rows.map(r=>""")
    # International tournaments are evidence of strength: players with
    # confirmed Champions League minutes should not be penalized entirely
    # as if they competed only against their domestic league.
    html=patch(html,
      "function competitionAdjustedIndex(raw,league){",
      "function competitionAdjustedIndex(raw,league,player){")
    html=patch(html,
      "const adjusted=raw>=50?50+(raw-50)*setting.factor:raw*setting.factor;",
      """const ucl=player?(ROOT.liveTournamentStats?.['2026/27']?.[String(player.id)]||[]).
        find(x=>String(x.id)==='2'&&Number(x.stats?.minutes)>0):null;
      const uclMins=Number(ucl?.stats?.minutes||0);
      const leagueFactor=setting.factor+(1-setting.factor)*Math.min(0.65,uclMins/600*0.65);
      const adjusted=raw>=50?50+(raw-50)*leagueFactor:raw*leagueFactor;""")
    html=patch(html,
      "const adjusted=competitionAdjustedIndex(actual.score,p.league||'Premier League');",
      "const adjusted=competitionAdjustedIndex(actual.score,p.league||'Premier League',p);")
    # If no archive exists, keep the original beta model without a fabricated
    # price observation.
    html=patch(html,
      "factor:setting.factor,ceiling:setting.ceiling",
      "factor:leagueFactor,ceiling:setting.ceiling")
    html=html.replace(" · вес стареет каждый день"," · полный вес матча 36 месяцев")
    html=html.replace(" · daily decay"," · each match counts for 36 months")
    html=patch(html,
      "source.textContent=ru?'История рынка ↗':'Market history ↗';",
      """source.textContent=hist.source===ROOT.marketHistorySource?
        (ru?'Рыночные оценки до ':'Market observations through ')+
          (ROOT.marketHistoryLastObserved||'2026-06')+' ↗':
        (ru?'История рынка ↗':'Market history ↗');""")
    # Appearances, NOT starts. A substitute appearance counts as one match.
    # A verified 0 is valid only when a whole competition has complete data.
    html=patch(html,
      "$('statStarts').textContent=nf(s?.starts);",
      """$('statStarts').textContent=s?.matchesExact===false && s?.matches!=null ?
      '≥'+nf(s.matches):nf(s?.matches);
    const matchesLabel=$('statStarts');
    if(matchesLabel)matchesLabel.title=s?.matchesExact===false?
      (state.language==='ru'?'Подтверждённый минимум матчей: один или несколько турниров имеют неполные данные':'Verified minimum appearances: one or more competitions have incomplete counts'):'';
    const appearancesCell=$('statStarts')?.parentElement;
    if(appearancesCell){
      for(const tag of appearancesCell.querySelectorAll('span,div,small,label')){
        if(tag.children.length===0 && /^(Старты|Starts|Матчи|Matches)$/.test(tag.textContent.trim()))
          tag.textContent=state.language==='ru'?'Матчи':'Matches';
      }
    }""")
    # The original profile markup has a text label independent of the stat
    # DOM ID. Translate it as well without renaming internal element IDs.
    html=html.replace('>Старты<','>Матчи<').replace('>Starts<','>Matches<')
    html=patch(html,"const contracts = ROOT.contracts;",r"""const contracts = ROOT.contracts;
  const tournamentRows=ROOT.liveTournamentStats||{};
  // Sourced tournament totals may also improve the rolling index. Existing
  // league-only data are retained when the provider snapshot is less complete.
  for(const [season,map] of Object.entries(ROOT.liveIndexStats||{})){
    const target=statsBySeason[season]??={};
    for(const [id,v] of Object.entries(map)){
      const previous=target[id];
      if(!previous||Number(v.minutes)>=Number(previous.minutes||0)){
        target[id]={...previous,...v};
      }
    }
  }
  const tournamentCatalogue=ROOT.liveCompetitionCatalog||[];
  const tournamentCoverage=ROOT.liveCoverage||[];
  const tournamentMetricKeys=['matches','starts','starts_min','starts_verified_matches','minutes','goals','assists','shots','shots_on_target',
    'passes','key_passes','tackles','interceptions','dribbles','xg','xa','npxg',
    'recoveries','clearances','blocks','progressive_passes','progressive_carries',
    'yellow_cards','red_cards'];
  function eligibleRows(p,season){
    const pool=tournamentRows[season]?.[p.id]||[];
    const currentSeason=currentProfileSeason(p);
    if(season!==currentSeason)return pool;
    const permitted=new Set((ROOT.currentCompetitionByPlayer?.[p.id]||[]).map(c=>String(c.id)));
    // An unverified current competition from a community sample must not
    // add unrelated leagues/cups. Allow authenticated match appearances.
    return pool.filter(x=>permitted.has(String(x.id))||
      x.verified_previous_club===true||x.verified_competition_appearance===true||
      (x.source==='pitchapi_partial'&&x.team_verified===true&&
       Number(x.matches_loaded)>0&&['2','3','848'].includes(String(x.id)))||
      (x.source==='api_football_authenticated'&&x.team_verified===true));
  }
  function hasTournamentParticipation(row){
    return ['matches','matches_min','minutes','starts','starts_min','goals','assists']
      .some(key=>Number(row.stats?.[key])>0);
  }
  function tournamentSources(rows){
    return [...new Set(rows.flatMap(row=>[row.source,
      ...Object.values(row.basic_metric_provenance||{}).map(metric=>metric.source)]).filter(Boolean))];
  }
  function tournamentSourceName(source,ru){
    const names={historical_appearances:'Transfermarkt',pl_catalogue:'pl-catalogue',
      pl_catalogue_plus_pitch:'pl-catalogue + PitchAPI',
      pl_catalogue_plus_official:ru?'pl-catalogue + официальный отчёт':'pl-catalogue + official match report',
      pitchapi_partial:'PitchAPI',asa_mls:'American Soccer Analysis',
      api_football_authenticated:'API-Football',thesportsdb_sample:'TheSportsDB',
      official_club_match_report:ru?'Официальный отчёт клуба':'Official club match report'};
    return names[source]||source;
  }
  function tournamentSum(rows){
    const archived=rows.length>0&&rows.every(r=>r.source==='historical_appearances');
    const community=rows.length>0&&rows.every(r=>r.source==='thesportsdb_sample');
    const premier=rows.length>0&&rows.every(r=>r.source==='pl_catalogue');
    const pitched=rows.length>0&&rows.every(r=>r.source==='pitchapi_partial');
    const result={source:archived?'transfermarkt_historical':community?'thesportsdb_partial':premier?'pl_catalogue':pitched?'pitchapi_partial':'verified_multi_source_partial',sourceNames:tournamentSources(rows),
      partial:!premier,advancedPartial:rows.some(x=>x.advanced_partial_source),updated_at:archived?ROOT.historicalThrough:community?ROOT.freeSourceSyncAt:premier?ROOT.plCurrentAsOf:pitched?ROOT.pitchAPILastSync:ROOT.liveUpdatedAt};
    for(const key of tournamentMetricKeys){
      const vals=rows.map(x=>x.stats?.[key]).filter(x=>x!=null&&Number.isFinite(Number(x)));
      result[key]=vals.length?vals.reduce((sum,val)=>sum+Number(val),0):null;
    }
    const playedRows=rows.filter(hasTournamentParticipation);
    for(const metric of ['minutes','goals','assists']){
      // A known subtotal cannot stand in for an all-competition total.
      if(playedRows.some(row=>{
        const covered=row.basic_metric_match_coverage?.[metric];
        const matches=row.stats?.matches;
        return row.stats?.[metric]==null || row.stats?.[metric+'_min']!=null ||
          (Number.isInteger(covered) && Number.isInteger(matches) && covered<matches);
      })){
        if(result[metric]!=null)result[metric+'_min']=result[metric];
        if(metric==='minutes')result.minutes=null;
      }
    }
    // The number of reported appearances must cover the SAME tournaments as
    // the summed minutes. PL season snapshots can have starts/minutes but no
    // appearances; adding them to four UEFA matches is not "4 matches".
    // A start is proof of at least one appearance, never the exact count.
    const matchBounds=rows.map(row=>{
      const stat=row.stats||{};
      const n=stat.matches==null?null:Number(stat.matches);
      const starts=stat.starts==null?0:Number(stat.starts);
      const startsMin=stat.starts_min==null?0:Number(stat.starts_min);
      const fixtureMin=stat.matches_min==null?0:Number(stat.matches_min);
      const minutes=Number(stat.minutes||0);
      // Each football appearance can contain at most about 130 observed
      // minutes (including extra time and stoppage). If one source reports
      // 1,040 minutes and four games, it is mathematically incomplete.
      // Show an independently defensible MINIMUM rather than four games.
      const minutesFloor=Number.isFinite(minutes)&&minutes>0?
        Math.ceil(minutes/130):0;
      const lower=Math.max(0,Number.isFinite(n)?n:0,
        Number.isFinite(starts)?starts:0,
        Number.isFinite(startsMin)?startsMin:0,
        Number.isFinite(fixtureMin)?fixtureMin:0,minutesFloor);
      const exact=n!=null&&Number.isFinite(n)&&n>=lower &&
        (row.matches_complete===true||row.is_complete!==false);
      return {lower,exact,source:row.source||'unknown'};
    });
    result.matches=matchBounds.reduce((total,x)=>total+x.lower,0);
    result.matchesExact=matchBounds.every(x=>x.exact);
    result.matchesPartialSources=[...new Set(matchBounds.filter(x=>!x.exact)
      .map(x=>x.source))];
    // A metric only covers matches that supplied that metric. Never use
    // total season minutes to compute partial xG or recoveries per 90.
    result.metricMinutes={};
    for(const metric of ['goals','assists']){
      const observed=rows.filter(row=>row.stats?.[metric]!=null &&
        (hasTournamentParticipation(row)||row.stats?.matches!==0));
      if(!observed.length)continue;
      const minutes=observed.map(row=>{
        const measured=row.basic_metric_minutes??row.basic_aggregate_metric_minutes;
        return measured==null?row.stats.minutes:measured[metric];
      });
      // A zero denominator suppresses the per-90 rate without erasing the count.
      result.metricMinutes[metric]=minutes.every(n=>Number.isFinite(n)&&n>0)?
        minutes.reduce((sum,n)=>sum+n,0):0;
    }
    for(const metric of ['xg','xa','npxg','shots','shots_on_target',
      'key_passes','tackles','interceptions','recoveries','clearances',
      'blocks','progressive_passes','progressive_carries']){
      const observed=rows.filter(row=>row.stats?.[metric]!=null);
      if(!observed.length)continue;
      const minutes=observed.map(row=>{
        const coverage=row.advanced_metric_minutes||{};
        return Object.hasOwn(coverage,metric)?coverage[metric]:row.stats.minutes;
      });
      result.metricMinutes[metric]=minutes.every(n=>Number.isFinite(n)&&n>0)?
        minutes.reduce((sum,n)=>sum+n,0):0;
    }
    const completeStarts=rows.length>0&&rows.every(x=>x.stats?.starts!=null && x.stats?.starts_min==null);
    if(!completeStarts){
      const verified=Number(result.starts||0)+Number(result.starts_min||0);
      result.starts_min=(rows.some(x=>x.stats?.starts!=null||x.stats?.starts_min!=null)?verified:null);
      result.starts=null;
    }
    return result;
  }""")
    html=patch(html,"favorites:[], timeline:{}, seasonLoading:{}, photoDisabled:false};",
               "favorites:[], timeline:{}, seasonLoading:{}, photoDisabled:false,competition:'all'};state.season='2026/27';")
    html=patch(html,"function stat(p,season=state.season){return statsBySeason[season]?.[p.id]||null};",
               r"""function stat(p,season=state.season){
    const all=eligibleRows(p,season);
    const rows=state.competition==='all'?all.filter(x=>!(x.source==='official_club_match_report' && Number(x.stats?.matches)===0)):all.filter(x=>String(x.id)===state.competition);
    if(rows.length)return tournamentSum(rows);
    if(state.competition!=='all'){
      const home=ROOT.profileDomesticFallbackIds?.[p.league];
      if(home===state.competition && season!=='2026/27' && season!=='2026')
        return statsBySeason[season]?.[p.id]||null;
      return null;
    }
    // Do not fall back to an unverified current-season seed.
    if(season==='2026/27'||season==='2026')return null;
    return statsBySeason[season]?.[p.id]||null;
  }""")
    # Start portrait CDN connections early, before player cards render.
    html=html.replace('</head>', '''<link rel="preconnect" href="https://media.premierleague.com" crossorigin>
<link rel="preconnect" href="https://resources.premierleague.com" crossorigin>
<link rel="preconnect" href="https://img.sofascore.com" crossorigin>
<link rel="preconnect" href="https://upload.wikimedia.org" crossorigin>
</head>''',1)
    # A single deterministic, identity-backed headshot source per player.
    # Previously images raced in parallel across providers, so each reload
    # could display a different pose (or a full-body candid shot). Official
    # portrait sizes are preferred, followed by verified ID-backed images.
    html=patch(html,"const urls=[];\n    const custom=storedPhoto(code);",
               """const urls=[];
    if(p.commonsPhoto)urls.push({url:p.commonsPhoto,source:'Wikimedia Commons',
      artist:p.commonsArtist,licence:p.commonsLicense,
      licence_url:p.commonsLicenseUrl,file_page:p.commonsSourcePage});
    if(/^\\d+$/.test(String(code)) && p.league==='Premier League'){
      urls.push({url:'https://media.premierleague.com/photos/players/250x250/p'+code+'.png',
                 source:'Premier League ID portrait'});
      urls.push({url:'https://resources.premierleague.com/premierleague/photos/players/250x250/p'+code+'.png',
                 source:'Premier League ID portrait'});
    }
    if(p.apiPhoto)urls.push({url:p.apiPhoto,source:'API-Football / ID'});
    if(p.sofaId)urls.push({url:'https://img.sofascore.com/api/v1/player/'+
        encodeURIComponent(p.sofaId)+'/image',source:'SofaScore / ID'});
    const custom=storedPhoto(code);
    if(custom)urls.unshift({url:custom,source:'User supplied'});""")
    # Sequential fallback keeps source consistent between page loads. A first
    # finished network request should not randomly decide which face/pose is
    # displayed. The next candidate is tried only after the first failed.
    html=patch(html,"const batch=options.slice(0,Math.min(options.length,4));",
               "const batch=options.slice(0,1);")

    controls=r"""  function localizeComp(id,name,ru){
    const code=String(id);
    const rus={
      '39':'АПЛ','140':'Ла Лига','78':'Бундеслига','135':'Серия А',
      '61':'Лига 1','94':'Чемпионат Португалии','144':'Чемпионат Бельгии',
      '203':'Суперлига Турции','307':'Саудовская Про-лига','253':'MLS',
      'nl-league':'Эредивизи','br-league':'Бразилейран',
      'gr-league':'Суперлига Греции','tm-GR1':'Суперлига Греции',
      'tm-BE1':'Чемпионат Бельгии',
      'dk-league':'Суперлига Дании','tm-DK1':'Суперлига Дании',
      'sco-league':'Премьершип Шотландии','tm-SC1':'Премьершип Шотландии',
      'ru-league':'Российская Премьер-лига','tm-RU1':'Российская Премьер-лига',
      'tm-UKR1':'Украинская Премьер-лига',
      '2':'Лига чемпионов','3':'Лига Европы','848':'Лига конференций',
      'eng-community-shield':'Суперкубок Англии',
      'uefa-super-cup':'Суперкубок УЕФА','fr-super-cup':'Суперкубок Франции',
      'es-super-cup':'Суперкубок Испании','it-super-cup':'Суперкубок Италии',
      'de-super-cup':'Суперкубок Германии','pt-super-cup':'Суперкубок Португалии',
      'tr-super-cup':'Суперкубок Турции','bel-super-cup':'Суперкубок Бельгии',
      'sa-super-cup':'Суперкубок Саудовской Аравии','nl-super-cup':'Суперкубок Нидерландов',
      'fifa-intercontinental':'Межконтинентальный кубок ФИФА',
      'fifa-club-world-cup':'Клубный чемпионат мира ФИФА',
      '45':'Кубок Англии','48':'Кубок английской лиги',
      '143':'Кубок Испании','137':'Кубок Италии',
      '81':'Кубок Германии','66':'Кубок Франции',
      'cup-turkey':'Кубок Турции','cup-portugal':'Кубок Португалии',
      'cup-belgium':'Кубок Бельгии','cup-saudi':'Кубок короля Саудовской Аравии',
      'cup-brazil':'Кубок Бразилии','cup-netherlands':'Кубок Нидерландов'};
    const eng={
      'gr-league':'Greek Super League','tm-GR1':'Greek Super League',
      '144':'Belgian Pro League','tm-BE1':'Belgian Pro League',
      'dk-league':'Danish Superliga','tm-DK1':'Danish Superliga',
      'sco-league':'Scottish Premiership','tm-SC1':'Scottish Premiership',
      'ru-league':'Russian Premier League','tm-RU1':'Russian Premier League',
      'tm-UKR1':'Ukrainian Premier League',
      '2':'UEFA Champions League','3':'UEFA Europa League','848':'UEFA Conference League',
      'eng-community-shield':'FA Community Shield',
      'uefa-super-cup':'UEFA Super Cup','fr-super-cup':'Trophée des Champions',
      'es-super-cup':'Supercopa de España','it-super-cup':'Supercoppa Italiana',
      'de-super-cup':'DFL-Supercup','pt-super-cup':'Supertaça de Portugal',
      'tr-super-cup':'Turkish Super Cup','bel-super-cup':'Belgian Super Cup',
      'sa-super-cup':'Saudi Super Cup','nl-super-cup':'Johan Cruyff Shield',
      'fifa-intercontinental':'FIFA Intercontinental Cup',
      'fifa-club-world-cup':'FIFA Club World Cup',
      'cup-turkey':'Turkish Cup','cup-portugal':'Portuguese Cup',
      'cup-belgium':'Belgian Cup','cup-saudi':"King's Cup",
      'cup-brazil':'Copa do Brasil','cup-netherlands':'KNVB Cup',
      '45':'FA Cup','48':'EFL Cup','143':'Copa del Rey',
      '137':'Coppa Italia','81':'DFB Pokal','66':'Coupe de France'};
    if(ru && rus[code])return rus[code];
    if(!ru && eng[code])return eng[code];
    if(ru){
      const n=String(name||'').toLowerCase();
      if(/conference league|лига конференц/.test(n))return 'Лига конференций';
      if(/turkish cup|turkiye kup|türkiye kup|кубок турц/.test(n))return 'Кубок Турции';
      if(/champions league/.test(n))return 'Лига чемпионов';
      if(/europa league/.test(n))return 'Лига Европы';
    }
    return name;
  }
  function renderTournamentSelector(p){
    const ru=state.language==='ru';
    const competitionLabel=document.querySelector('label[for="competitionSelect"]');
    if(competitionLabel)competitionLabel.textContent=ru?'Турнир':'Competition';
    const select=$('competitionSelect');
    const rows=eligibleRows(p,state.season);
    const currentSeason=currentProfileSeason(p);
    const current=state.season===currentSeason;
    const banner=$('currentSeasonBanner');
    if(banner){
      const dates=rows.map(x=>String(x.last_match_date||x.as_of||'').slice(0,10))
        .filter(d=>/^20\d{2}-\d{2}-\d{2}$/.test(d)).sort();
      const dated=dates.at(-1);
      banner.textContent=state.season+' · '+
        (current?(rows.length?
          (ru?'Данные по турнирам: ':'Competitions with data: ')+rows.length:
          (ru?'Статистика пока не загружена (не 0)':'No player stats loaded yet (not zero)')):
          (ru?'Архивный сезон':'Archived season'))+
        (dated?' · '+(ru?'срез ':'as of ')+dated:'');
      // A missing live feed does NOT mean the player has no historical
      // football record. Offer the latest genuine archived season explicitly
      // without silently backdating it to 2026/27.
      if(current&&!rows.some(x=>Number(x.stats?.minutes)>0)){
        const last=seasonOptionsFor(p).slice(1).find(season=>{
          const record=ROOT.liveIndexStats?.[season]?.[String(p.id)];
          return Number(record?.minutes)>0||eligibleRows(p,season).some(hasTournamentParticipation);
        });
        if(last){
          const button=document.createElement('button');
          button.type='button';
          button.className='archive-season-shortcut';
          button.textContent=ru?'Показать статистику '+last:
                                'Show '+last+' recorded statistics';
          button.onclick=()=>{
            state.season=last;
            state.competition='all';
            renderProfile();
          };
          banner.append(' · ',button);
        }
      }
    }
    const choices=current?(ROOT.currentCompetitionByPlayer?.[p.id]||[]):[];
    const allNames=new Map(choices.map(x=>[String(x.id),localizeComp(x.id,x.name,ru)]));
    // Older season: show only recorded competitions. Current season: domestic
    // competitions and verified UEFA clubs, never unrelated countries' cups.
    for(const x of rows){
      const key=String(x.id);
      if(!allNames.has(key) && (!current || x.source!=='historical_appearances'))allNames.set(key,localizeComp(x.id,x.name,ru));
    }
    if(!current && !allNames.size && statsBySeason[state.season]?.[p.id]){
      const home=ROOT.profileDomesticFallbackIds?.[p.league];
      if(home)allNames.set(home,p.league);
    }
    select.innerHTML='<option value="all">'+(ru?'Все загруженные турниры':'All available competitions')+'</option>'+
      [...allNames].map(([id,name])=>'<option value="'+esc(id)+'">'+esc(name)+'</option>').join('');
    select.value=state.competition;
    if(select.value!==state.competition){state.competition='all';select.value='all';return renderProfile();}
    select.onchange=()=>{state.competition=select.value;renderProfile()};
    const items=state.competition==='all'?rows:rows.filter(x=>String(x.id)===state.competition);
    const basic=$('basicCoverageNote');
    if(basic){
      const labels=ru?{minutes:'Минуты',goals:'Голы',assists:'Передачи'}:
        {minutes:'Minutes',goals:'Goals',assists:'Assists'};
      const notes=[];
      if(state.competition==='all'){
        const played=items.filter(hasTournamentParticipation);
        for(const metric of ['minutes','goals','assists']){
          if(!played.some(row=>row.stats?.[metric]!=null))continue;
          const missing=[...new Set(played.filter(row=>row.stats?.[metric]==null)
            .map(row=>localizeComp(row.id,row.name,ru)))];
          if(missing.length)
            notes.push(labels[metric]+' · '+(ru?'нет данных: ':'missing data: ')+missing.join(', '));
        }
      }
      for(const row of items){
        const name=localizeComp(row.id,row.name,ru);
        const counts=row.basic_metric_match_coverage;
        const matches=row.stats?.matches;
        for(const [metric,evidence] of Object.entries(row.basic_metric_provenance||{})){
          if(!labels[metric]||!evidence.source||row.stats?.[metric]==null)continue;
          const scope=evidence.minimum_observed?(ru?' · подтверждённый минимум':' · verified minimum'):'';
          notes.push(labels[metric]+' ('+name+') · '+tournamentSourceName(evidence.source,ru)+scope);
        }
        if(row.prior_club_matches_loaded>0){
          const prior=row.prior_club_evidence;
          const minutes=prior?.minutes>0?' · '+prior.minutes+(ru?' мин.':' min'):'';
          const scoring=['goals','assists']
            .filter(metric=>Number.isFinite(prior?.[metric]))
            .map(metric=>' · '+labels[metric]+' '+prior[metric]).join('');
          const details=prior?.club&&prior.first_match_date&&prior.last_match_date?
            ' · '+prior.club+' · '+prior.first_match_date+' — '+prior.last_match_date:'';
          notes.push(name+' · '+(ru?'Матчи за прежний клуб: ':'Matches for previous club: ')+
            row.prior_club_matches_loaded+details+minutes+scoring);
          const current=[];
          for(const [metric,label] of Object.entries(labels)){
            const before=prior?.[metric];
            const total=row.stats?.[metric];
            if(matches>0 && counts?.[metric]===matches && Number.isFinite(before)
                && Number.isFinite(total) && before>=0 && before<=total)
              current.push(label+' '+Number((total-before).toFixed(3)));
          }
          if(current.length)
            notes.push((ru?'За нынешний клуб: ':'For current club: ')+current.join(', '));
        }
        if(!counts || !Number.isInteger(matches))continue;
        for(const [metric,label] of Object.entries(labels)){
          const observed=counts[metric];
          if(Number.isInteger(observed) && observed>=0 && observed<matches)
            notes.push(label+' ('+name+') · '+observed+'/'+matches+' '+(ru?'учтённых матчей':'recorded matches'));
        }
      }
      basic.textContent=notes.join(' · ');
    }
    const advanced=$('advancedCoverageNote');
    if(advanced){
      const available=items.filter(x=>x.stats?.recoveries!=null);
      if(!available.length){advanced.textContent='';advanced.title='';}
      else{
        const notes=available.map(x=>{
          const covered=x.advanced_metric_coverage?.recoveries ??
            x.advanced_matches_loaded ?? x.matches_loaded;
          const recorded=x.stats?.matches;
          const name=localizeComp(x.id,x.name,ru);
          if(Number.isFinite(Number(covered)) && covered!=null && Number(covered)>0)
            return name+': '+covered+(Number.isFinite(Number(recorded))&&recorded!=null?
              '/'+recorded:'')+' '+(ru?'матч.':'matches');
          return name+': '+(ru?'покрытие не подтверждено':'coverage unknown');
        });
        advanced.textContent=ru?
          'Возвраты: покрытие матчей неполное — подробности по наведению':
          'Recoveries: partial match coverage — hover for sources';
        advanced.title=notes.join('; ');
      }
    }
    const missingCurrent=state.competition!=='all'&&!items.length&&current &&
      choices.some(x=>String(x.id)===state.competition);
    const title=state.competition==='all'?(ru?'Все турниры':'All competitions'):(allNames.get(state.competition)||state.competition);
    const date=ROOT.liveUpdatedAt?new Date(ROOT.liveUpdatedAt).toLocaleDateString(ru?'ru-RU':'en-GB'):'';
    let message='';
    if(items.length){
      const pitched=items.every(x=>x.source==='pitchapi_partial');
      if(pitched){
        $('competitionStatus').textContent=title+' · '+(ru?'PitchAPI: данные по '+items.reduce((n,x)=>n+(x.matches_loaded||0),0)+' матчам, покрытие ещё неполное':
          'PitchAPI: '+items.reduce((n,x)=>n+(x.matches_loaded||0),0)+' matched games; coverage still partial');
        return;
      }
      const official=items.find(x=>x.source==='pl_catalogue_plus_official');
      if(official&&items.length===1){
        $('competitionStatus').textContent=title+' · '+(ru?'Срез АПЛ и проверенный матч ':'PL snapshot and verified fixture ')+official.official_fixture.as_of;
        return;
      }
      const boosted=items.every(x=>x.source==='pl_catalogue_plus_pitch');
     if(boosted){
       $('competitionStatus').textContent=title+' · '+(ru?'АПЛ: срез '+(ROOT.plCurrentAsOf||'—').slice(0,10)+' + проверенные более новые матчи PitchAPI':'PL snapshot + newer PitchAPI games; partial coverage');
       return;
     }
     const premier=items.every(x=>x.source==='pl_catalogue');
      if(premier){
        $('competitionStatus').textContent=title+' · '+(ru?'АПЛ: актуальный опубликованный срез от ':'PL: published weekly snapshot ')+(ROOT.plCurrentAsOf||'—').slice(0,10);
        return;
      }
      const community=items.every(x=>x.source==='thesportsdb_sample');
      if(community){
        $('competitionStatus').textContent=title+' · '+(ru?'TheSportsDB: неполная выборка (не все матчи/показатели)':'TheSportsDB: partial sample (not all matches/stats)');
        return;
      }
      const onlyArchive=items.every(x=>x.source==='historical_appearances');
      if(onlyArchive){
        $('competitionStatus').textContent=title+' · '+(ru?'Архив до ':'Archive through ')+(ROOT.historicalThrough||'2026-06-28')+
          ' · '+(ru?'матчи из Transfermarkt, не текущий сезон':'Transfermarkt match data, not live')+
          (items.some(x=>x.advanced_partial_source==='pitchapi_partial')?
           (ru?' · расширенные показатели PitchAPI по части матчей':' · partial PitchAPI advanced metrics'):'');
        return;
      }
      message=(ru?'Загружено: ':'Available: ')+items.length+' '+(ru?'турн.':'comp.')+
        (date?' · '+(ru?'обновлено ':'updated ')+date:'')+' · '+(ru?'покрытие неполное':'partial coverage');
    }else if(missingCurrent){
      const finished=choices.find(x=>String(x.id)===state.competition)?.club_fixture_completed;
      message=finished?(ru?'Матч клуба подтверждён · нет данных об участии игрока':
        'Club fixture confirmed · player participation unverified'):
        (ru?'Клуб заявлен в турнире · статистика игрока ещё не получена':
        'Club entered in this competition · player statistics unavailable');
    }else if(ROOT.liveStatus==='awaiting_api_key'||!ROOT.liveUpdatedAt){
      message=ru?'Статистика игрока ещё не получена':'Verified player statistics not available';
    }else{
      message=(ru?'Нет подтверждённой статистики по выбору':'No verified data for this selection')+
        (date?' · '+date:'');
    }
    $('competitionStatus').textContent=title+' · '+message;
  }
"""
    # Accurate role display: never assert that all broad defenders are centre-backs.
    html=patch(html,
      "function roleFor(p){const override=roleOverrides[p.id]||rolesByName[normalize(p.name)];",
      "function roleFor(p){const override=p.scoutRole||roleOverrides[p.id]||rolesByName[normalize(p.name)];")
    html=patch(html,"$('pPosition').textContent=roleFor(p).role;",
      "$('pPosition').textContent=p.displayPosition||(roleFor(p).exact?roleFor(p).role:({'Defender':'DEF','Midfielder':'MID','Forward':'FWD','Goalkeeper':'GK'}[p.pos]||'—'));")
    html=patch(html,
      "$('pFoot').textContent=meta.foot?(ru?(meta.foot==='left'?'Левая':'Правая'):(meta.foot==='left'?'Left':'Right')):'—';",
      "const playerFoot=p.foot||meta.foot;$('pFoot').textContent=playerFoot?(ru?(playerFoot==='left'?'Левая':playerFoot==='both'?'Обе':'Правая'):(playerFoot==='left'?'Left':playerFoot==='both'?'Both':'Right')):'—';")
    html=patch(html,"function derivedAge(player){if(player?.age!=null",
      "function derivedAge(player){if(player?.birth){const born=new Date(player.birth),today=new Date();if(!Number.isNaN(born.getTime()))return today.getUTCFullYear()-born.getUTCFullYear()-(today.getUTCMonth()<born.getUTCMonth()||(today.getUTCMonth()===born.getUTCMonth()&&today.getUTCDate()<born.getUTCDate())?1:0);}if(player?.age!=null")
    # No automatic Wikipedia thumbnails: name search often returns the wrong person.
    html=patch(html,"if(profile||firstCards){lookupWikipedia(p).then(found=>",
      "if(false && (profile||firstCards)){lookupWikipedia(p).then(found=>")
    html=patch(html,"${esc(position[state.language][p.pos]||p.pos)}</div>${sub}","${esc(p.displayPosition?(p.displayPosition+' · '+(position[state.language][p.pos]||p.pos)):(position[state.language][p.pos]||p.pos))}</div>${sub}")
    html=patch(html,"function cardMarkup(p){const c=contract(p),s=stat(p);const sub=","function cardMarkup(p){const c=contract(p),s=stat(p),idx=projectedIndex(p);const indexTag=idx.proxy?'<small class=\"player-index unavailable\">'+(state.language==='ru'?'Индекс: нет данных':'Index: no data')+'</small>':'<small class=\"player-index\">'+(state.language==='ru'?'Индекс ':'Index ')+idx.score+'/100'+(idx.exact?'':' ≈')+'</small>';const sub=")
    html=patch(html,"${esc(p.season||'2026/27')}</span></span></button>","${esc(p.season||'2026/27')}</span>${indexTag}</span></button>")
    html=patch(html,"function seasonOptionsFor(p){return ['MLS','Brasileirão'].includes(p?.league)?['2026','2025','2024']:['2026/27','2025/26','2024/25'];}",
      """function currentProfileSeason(p){return ROOT.calendarSeasonLeagues.includes(p?.league)?'2026':'2026/27';}
  function seasonOptionsFor(p){
    const current=currentProfileSeason(p);
    const defaults=current==='2026'?['2025','2024']:['2025/26','2024/25'];
    const recorded=Object.keys(tournamentRows).filter(season=>season!==current&&
      eligibleRows(p,season).some(hasTournamentParticipation));
    return [current,...new Set([...defaults,...recorded].sort().reverse())];
  }""")
    html=patch(html,"function choosePlayer(id){state.player=String(id);",
       """function choosePlayer(id){state.player=String(id);state.competition='all';
      // Default to the actual current season on each player open. The previous
      // archive auto-fallback silently switched users to 2025/26 when PitchAPI
      // had goals or assists but no minute count, making 2026/27 look empty.
      const athlete=players.find(x=>String(x.id)===String(id));
      const currentSeason=currentProfileSeason(athlete);
      const calendar=currentSeason==='2026';
      const currentRow=ROOT.liveIndexStats?.[currentSeason]?.[String(id)]||null;
      const currentPlayerStats=currentRow&&Number(currentRow.minutes)>0&&
        !['transfermarkt_historical','historical_appearances',
          'club_fixture_unverified_player'].includes(String(currentRow.source||''));
      const archivedSeed=athlete?.origin==='transfermarkt_archived_2026'&&!currentPlayerStats;
      state.season=archivedSeed?(athlete?.archiveReferenceSeason||athlete?.season||(calendar?'2025':'2025/26')):currentSeason;""")
    html=patch(html,"    const apply=o=>{",
      """    const showCredit=o=>{
      if(!label)return;label.textContent='Фото: '+o.source;
      if(o.artist)label.append(document.createTextNode(' · '+o.artist));
      for(const [url,txt] of [[o.file_page,'файл'],[o.licence_url,o.licence||'лицензия']]){
      if(!url||!url.startsWith('https://'))continue;
        const a=document.createElement('a');a.href=url;a.target='_blank';a.rel='noopener noreferrer';
        a.textContent=' · '+txt;label.append(a);
      }
    };
    const apply=o=>{""")
    html=html.replace("if(label)label.textContent='Фото: '+o.source","showCredit(o)")
    profile_meta=r"""  function renderVerifiedProfileMeta(p){
    const el=$('verifiedProfileMeta');
    if(!el)return;
    const ru=state.language==='ru';
    const label=(r,e)=>ru?r:e;
    const facts=[];
    const clubDate=Date.parse(String(p.clubSourceAsOf||'').slice(0,10));
    const reference=new Date();
    const today=Date.UTC(reference.getFullYear(),reference.getMonth(),reference.getDate());
    const policy=ROOT.clubEvidenceMaxAgeDays;
    const maxAge=policy.bySource[p.clubSource]??policy.default;
    const clubFresh=Boolean(p.clubSource&&p.team)&&Number.isFinite(clubDate)&&clubDate<=today&&
      today-clubDate<=maxAge*86400000;
    if(p.origin==='transfermarkt_archived_2026'&&!clubFresh&&!p.clubSource)
      facts.push(label('Клуб '+(p.team||'—')+
                       ' указан по историческому источнику; актуальный клуб не подтверждён',
                       'Club '+(p.team||'—')+
                       ' is historical; current team has not been verified'));
    else if(!clubFresh)
      facts.push(label('Клуб '+(p.team||'—')+
                       ' указан по последней записи, актуальный клуб требует подтверждения',
                       'Last recorded club '+(p.team||'—')+
                       ', current club verification pending'));
    else{
      const hasMatchDates=Object.hasOwn(policy.bySource,p.clubSource)&&p.clubMatchPreviousDate;
      const evidence=hasMatchDates?
        label('по матчам ','from matches ')+p.clubMatchPreviousDate+' '+label('и','and')+' '+p.clubSourceAsOf:
        p.clubSourceAsOf;
      facts.push(label('Подтверждённый клуб · ','Verified club · ')+p.team+' · '+evidence);
    }
    if(p.registrationEvidence?.status==='on_loan')
      facts.push(label('Аренда · клуб-владелец ','On loan · parent club ')+
        p.registrationEvidence.parent_club+(p.registrationEvidence.through_month?' · '+p.registrationEvidence.through_month:''));
    if(p.registrationEvidence?.status==='returned_from_loan')
      facts.push(label('Вернулся из аренды · ','Returned from loan · ')+
        p.registrationEvidence.from_club+' · '+p.registrationEvidence.as_of);
    if(p.registrationEvidence?.status==='permanent_transfer')
      facts.push(label('Переход · ','Transfer · ')+
        p.registrationEvidence.from_club+' → '+p.team+' · '+p.registrationEvidence.as_of);
    if(p.displayPosition)facts.push(label('Амплуа: ','Role: ')+p.displayPosition+
      (p.positionAsOf?' ('+p.positionAsOf+')':''));
    if(p.foot)facts.push(label('Рабочая нога: ','Foot: ')+
      ({left:label('левая','left'),right:label('правая','right'),
        both:label('обе','both')}[p.foot]||p.foot));
    const standing=relativeRoleRank(p);
    if(standing&&standing.total>=12)
      facts.push(label('Ранг в базе среди игроков с проверенным индексом: №',
                       'Rank among players with reliable indices: #')+
        standing.rank+'/'+standing.total+' · '+standing.role+
        label(' (модель β)',' (beta model)'));
    if(p.contractUntilCurrent){
      facts.push(label('Контракт по опубликованному срезу: ','Contract (published snapshot): ')+
        p.contractUntilCurrent+' · '+(p.contractSourceAsOf||''));
    }else if(p.contractThroughYear){
      facts.push(label('Подтверждённый срок контракта · ','Confirmed contract term · ')+
        (p.contractTermLabel||p.contractThroughYear)+' · '+(p.contractSourceAsOf||''));
    }else if(p.contractUntilArchive){
      facts.push(label('Контракт по архиву: ','Contract (archived): ')+
        p.contractUntilArchive+' · '+(p.contractArchiveAsOf||'2026-07'));
    }

    if(p.marketValueArchiveEUR!=null){
      facts.push(label('Архивная стоимость: €','Archived value: €')+
        Number(p.marketValueArchiveEUR).toLocaleString(ru?'ru-RU':'en-GB'));
    }
    const summary=$('profileEvidenceLabel');
    if(summary)summary.textContent=label('Источники и качество данных','Sources and data quality')+
      ' · '+facts.length;
    el.replaceChildren();
    for(const fact of facts.length?facts:[
       label('Дополнительные данные профиля пока не подтверждены',
             'Additional profile attributes not yet verified')]){
      const paragraph=document.createElement('p');
      paragraph.textContent=fact;
      el.append(paragraph);
    }
  }
"""
    html=patch(html,"  function renderProfile(){",controls+profile_meta+"  function renderProfile(){")
    html=patch(html,"$('statMinutes').textContent=nf(s?.minutes);", r"""{
      const minutes=$('statMinutes');
      minutes.textContent=s?.minutes_min>0?'≥'+nf(s.minutes_min):nf(s?.minutes);
      minutes.title=s?.minutes_min>0?(state.language==='ru'?
        'Минимум по матчам с подтверждёнными минутами':'Minimum from matches with verified minutes'):'';
    }""")
    for field,node in (('goals','statGoals'),('assists','statAssists')):
        html=patch(html,f"$('{node}').textContent=nf(s?.{field});",f"""{{
      const cell=$('{node}');
      const lower=s?.{field}_min;
      cell.textContent=lower!=null?'≥'+nf(lower):nf(s?.{field});
      cell.title=lower==null?'':(state.language==='ru'?'Подтверждённый минимум':'Verified minimum');
    }}""")
    html=patch(html,
      "$('valueMain').textContent=model.index.proxy?(ru?'Нет данных':'No data'):euroM(model.estimate);",
      "$('valueMain').textContent=model.index.proxy||!Number.isFinite(model.estimate)||model.estimate<=0?(ru?'Нет данных':'No data'):(model.index.exact?'':'≈ ')+euroM(model.estimate);")
    html=patch(html,"renderChart(p,s);renderStrengths(s,p);renderAdvanced(s);",
               """renderChart(p,s);renderStrengths(s,p);renderAdvanced(s);renderTournamentSelector(p);renderVerifiedProfileMeta(p);
    const valuationCaption=$('valueCaption');
    if(valuationCaption){
      const ru=state.language==='ru';
      const model=pricedPlayer(p);
      const archived=Number(p.marketValueArchiveEUR);
      const archiveDate=String(p.teamArchiveAsOf||p.archive_as_of||'').slice(0,10);
      const archiveNote=Number.isFinite(archived)&&archived>0?
        (ru?' · Рыночная оценка (архив':' · Market valuation (archive')+
        (archiveDate?', '+archiveDate:'')+'): '+euroM(archived/1000000):'';
      valuationCaption.textContent=(model.index.proxy?
        (ru?'TransferLab β: недостаточно подтверждённых данных':'TransferLab β: insufficient verified data'):
        (ru?'Оценка TransferLab β · экспериментальный прогноз':'TransferLab β estimate · experimental forecast'))+archiveNote;
    }
    if(s?.matchesExact===false&&s?.matches!=null){
      const note=$('competitionStatus');
      if(note)note.textContent+=' · '+(state.language==='ru'?
        'Матчи: показан подтверждённый минимум, статистика турниров неполная':
        'Appearances: verified minimum shown; some competition counts incomplete');
    }
    if(s?.source==='pitchapi_partial'){
      $('statsSourceCaption').textContent=state.language==='ru'?'PitchAPI · проверенные матчи, частичная статистика':'PitchAPI · verified games, partial season';
    }else if(s?.source==='pl_catalogue'){
      $('statsSourceCaption').textContent='pl-catalogue · '+(ROOT.plCurrentAsOf||'').slice(0,10)+' · некоммерческое использование';
    }else if(s?.source==='thesportsdb_partial'){
      $('statsSourceCaption').textContent=state.language==='ru'?'TheSportsDB · неполные показатели, не сезонный итог':'TheSportsDB · incomplete records, not a season total';
    }else if(s?.source==='api_football_partial'){
      $('statsSourceCaption').textContent='API-Football · '+(state.language==='ru'?'по загруженным турнирам (неполное покрытие)':'loaded competitions only (partial)');
    }else if(s?.source==='verified_multi_source_partial'){
      const caption=$('statsSourceCaption');
      caption.textContent=(s.sourceNames||[]).map(source=>tournamentSourceName(source,state.language==='ru')).join(' + ')+
        (state.language==='ru'?' · неполное покрытие':' · partial coverage');
      if(s.sourceNames?.includes('asa_mls')){
        const licence=document.createElement('a');
        licence.href='https://creativecommons.org/licenses/by-sa/4.0/';
        licence.textContent='CC BY-SA 4.0';
        licence.target='_blank';licence.rel='noopener noreferrer';
        caption.append(' · ',licence);
      }
    }else if(s){
      $('statsSourceCaption').textContent=s.source==='transfermarkt_historical'
        ?(state.language==='ru'?'Архив матчей до июня 2026 · все доступные турниры':'Match archive through June 2026 · available competitions')
        :(state.language==='ru'?'Архивные данные · не обновлялись сегодня':'Archived statistics · not a current update');
    }""")
    html=patch(html,"const meta=PLAYER_META[p.id]||{},a=derivedAge(p),ru=state.language==='ru';",
               "const meta=PLAYER_META[p.id]||{},a=derivedAge(p)??(p.birth?(()=>{const d=new Date(p.birth),now=new Date();return Number.isNaN(d.getTime())?null:now.getUTCFullYear()-d.getUTCFullYear()-(now.getUTCMonth()<d.getUTCMonth()||(now.getUTCMonth()===d.getUTCMonth()&&now.getUTCDate()<d.getUTCDate())?1:0)})():null),ru=state.language==='ru';")
    html=patch(html,"$('pHeight').textContent=meta.height?meta.height+' '+(ru?'см':'cm'):'—';",
               "$('pHeight').textContent=(meta.height||p.height)?String(meta.height||p.height).replace(/[^0-9]/g,'')+' '+(ru?'см':'cm'):'—';")
    html=inject_uniform_cards(html)
    html=inject_competition_exposure(html)
    html=inject_role_calibration(html)
    html=inject_transfer_ui(html)
    html=inject_statistical_twins(html)
    return html

if __name__=='__main__':
    import sys
    path=pathlib.Path(sys.argv[1])
    path.write_text(embed(path.read_text(encoding='utf-8')),encoding='utf-8')
    print('Embedded provider snapshot into',path)
