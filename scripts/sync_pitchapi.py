#!/usr/bin/env python3
"""Optional FREE PitchAPI ingestion: match-by-match season statistics for 77 leagues.

Requires a free PITCHAPI_KEY secret, never a card or paid subscription.
No guessing: names must match within the confirmed match team and be unique.
Match ids are stable; re-fetching cannot double-count. Missing values are None,
never zero. Photos returned by the CDN are saved as references only until
separate display rights have been verified.
"""
from __future__ import annotations
import datetime as dt
import json
import os
import pathlib
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from email.utils import parsedate_to_datetime
from api_football import NoRedirect
from ingest_priority import load_queue,prioritized_tasks,should_retry
from player_competitions import ADDITIONAL_DOMESTIC
from player_identity import birth_dates, identity_conflict, same_birth
from snapshot_storage import read_snapshot, write_snapshot

ROOT=pathlib.Path(__file__).resolve().parents[1]
OUT=ROOT/'data'/'pitchapi.json'
API='https://api.pitchapi.dev/v1'
PITCH_OPENER=urllib.request.build_opener(NoRedirect())
# Include league and UEFA names; actual league IDs always come from /leagues.
TARGETS={
 'Premier League':['premier league','english premier league'],
 'La Liga':['la liga','primera division'],
 'Bundesliga':['bundesliga'],
 'Serie A':['serie a','italian serie a'],
 'Ligue 1':['ligue 1','french ligue 1'],
 'Primeira Liga':['primeira liga','liga portugal'],
 'Belgian Pro League':['belgian pro league','jupiler pro league'],
 'Süper Lig':['super lig','süper lig','turkish super lig'],
 'Saudi Pro League':['saudi pro league','saudi professional league'],
 'MLS':['mls','major league soccer'],
 'Brasileirão':['brasileirao','brasileirão','brasileirao serie a','brasileirão série a','brazilian serie a'],
 'UEFA Champions League':['champions league','uefa champions league'],
 'UEFA Europa League':['europa league','uefa europa league'],
 'UEFA Conference League':['conference league','uefa conference league'],
 'FA Cup':['fa cup','english fa cup'],
 'EFL Cup':['efl cup','carabao cup','league cup','efl carabao cup'],
 'Copa del Rey':['copa del rey'],
 'Coppa Italia':['coppa italia'],
 'DFB Pokal':['dfb pokal','dfb-pokal'],
 'Coupe de France':['coupe de france'],
 'Taça de Portugal':['taca de portugal','taça de portugal'],
 'KNVB Cup':['knvb beker','knvb cup'],
 'Eredivisie':['eredivisie'],
 'Austrian Bundesliga':['austrian bundesliga','bundesliga austria'],
 'Danish Superliga':['danish superliga','superliga denmark'],
 'Swiss Super League':['swiss super league','swiss superleague'],
 'Greek Super League':['greek super league','super league greece'],
 'Scottish Premiership':['scottish premiership'],
 'EFL Championship':['efl championship','english championship'],
 'Segunda División':['segunda division','la liga 2','segunda división'],
 '2. Bundesliga':['2 bundesliga','zweite bundesliga'],
 'Serie B':['italian serie b','serie b italy'],
 'Ligue 2':['french ligue 2','ligue 2'],
 'Czech First League':['czech first league','czech liga','chance liga'],
 'Ekstraklasa':['ekstraklasa','polish ekstraklasa'],
 'Croatian HNL':['hnl','croatian hnl','supersport hnl'],
 'Serbian SuperLiga':['serbian superliga','super liga serbia'],
 'Romanian SuperLiga':['romanian superliga','superliga romania'],
 'Ukrainian Premier League':['ukrainian premier league'],
 'Russian Premier League':['russian premier league'],
 'Liga MX':['liga mx','liga mx clausura','liga mx apertura'],
 'A-League Men':['a league men','a-league men'],
 'Argentine Primera División':['argentine primera division','liga profesional argentina','torneo apertura'],
 'Eliteserien':['eliteserien','norwegian eliteserien'],
 'Allsvenskan':['allsvenskan','swedish allsvenskan'],
 'J1 League':['j1 league','j league 1'],
 'K League 1':['k league 1','k-league 1'],

 'Turkish Cup':['turkish cup','turkiye kupasi','türkiye kupası'],
 'Belgian Cup':['belgian cup','croky cup','coupe de belgique'],
 'Saudi King Cup':['saudi king cup','king cup of champions','king cup saudi arabia'],
 'Copa do Brasil':['copa do brasil','brazilian cup'],
 'KNVB Cup':['knvb cup','knvb beker','dutch cup'],
 'UEFA Super Cup':['uefa super cup','uefa supercup','super cup uefa'],
 'Trophée des Champions':['trophee des champions','trophée des champions','french super cup','supercoupe de france'],
 'Supercopa de España':['supercopa de espana','supercopa de españa','spanish super cup'],
 'Supercoppa Italiana':['supercoppa italiana','italian super cup'],
 'DFL-Supercup':['dfl-supercup','dfl supercup','german super cup'],
 'Supertaça Cândido de Oliveira':['supertaca candido de oliveira','supertaça cândido de oliveira','portuguese super cup'],
 'Turkish Super Cup':['turkish super cup','turkiye super kupasi','türkiye süper kupası'],
 'Belgian Super Cup':['belgian super cup','supercoupe de belgique'],
 'Saudi Super Cup':['saudi super cup'],
 'Johan Cruyff Shield':['johan cruyff shield','johan cruyff schaal','dutch super cup'],
 'FIFA Intercontinental Cup':['fifa intercontinental cup'],
 'FIFA Club World Cup':['fifa club world cup']
}
# Directly mapped internal competition ids, no cross-league conflation.
LEAGUE_IDS={'Premier League':39,'La Liga':140,'Bundesliga':78,'Serie A':135,
 'Ligue 1':61,'Primeira Liga':94,'Belgian Pro League':144,'Süper Lig':203,
 'Saudi Pro League':307,'MLS':253,'Brasileirão':'br-league','Eredivisie':'nl-league',
 'Austrian Bundesliga':'at-league','Danish Superliga':'dk-league',
 'Russian Premier League':'ru-league',
 'Swiss Super League':'ch-league','Greek Super League':'gr-league',
 'Scottish Premiership':'sco-league','EFL Championship':'eng-2',
 'Segunda División':'es-2','2. Bundesliga':'de-2','Serie B':'it-2','Ligue 2':'fr-2',
 'Taça de Portugal':'cup-portugal','UEFA Champions League':2,
 'UEFA Europa League':3,'UEFA Conference League':848,'FA Cup':45,
 'EFL Cup':48,'Copa del Rey':143,'Coppa Italia':137,'DFB Pokal':81,
 'Coupe de France':66,'Turkish Cup':'cup-turkey',
 'Belgian Cup':'cup-belgium','Saudi King Cup':'cup-saudi',
 'Copa do Brasil':'cup-brazil','KNVB Cup':'cup-netherlands',
 'UEFA Super Cup':'uefa-super-cup','Trophée des Champions':'fr-super-cup',
 'Supercopa de España':'es-super-cup','Supercoppa Italiana':'it-super-cup',
 'DFL-Supercup':'de-super-cup','Supertaça Cândido de Oliveira':'pt-super-cup',
 'Turkish Super Cup':'tr-super-cup','Belgian Super Cup':'bel-super-cup',
 'Saudi Super Cup':'sa-super-cup','Johan Cruyff Shield':'nl-super-cup',
 'FIFA Intercontinental Cup':'fifa-intercontinental',
 'FIFA Club World Cup':'fifa-club-world-cup',
 **{league:competition[0] for league,competition in ADDITIONAL_DOMESTIC.items()}}
# PitchAPI documents grouped values with a metric key and a stat.value.
METRICS={'goals':'goals','assists':'assists','minutes_played':'minutes',
 'total_shots':'shots','shots_on_target':'shots_on_target','key_passes':'key_passes',
 'tackles':'tackles','interceptions':'interceptions','recoveries':'recoveries',
 'clearances':'clearances','blocks':'blocks','touches':'touches',
 'successful_dribbles':'dribbles','xg':'xg','xa':'xa','expected_goals':'xg',
 'expected_assists':'xa','yellow_cards':'yellow_cards','red_cards':'red_cards',
 'progressive_passes':'progressive_passes','progressive_carries':'progressive_carries'}

# Opaque IDs verified against club identities in the retained provider fixtures.
# https://pitchapi.dev/leagues lists these as distinct country competitions.
VERIFIED_LEAGUE_IDS = {
    'l_4WFCIZ': 'Premier League',
    'l_2Mh0jT': 'Russian Premier League',
    'l_46aZMC': None,  # Egyptian Premier League is outside the current site catalogue.
    'l_1Isor4': 'Bundesliga',
    'l_3zsMpo': 'Austrian Bundesliga',
    'l_0ALvwF': 'Serie A',
    'l_3FJFUl': 'Ligue 1',
}

COUNTRY_COMPETITIONS = {
    'premierleague': {'england': 'Premier League', 'eng': 'Premier League',
                      'russia': 'Russian Premier League', 'ru': 'Russian Premier League'},
    'bundesliga': {'germany': 'Bundesliga', 'de': 'Bundesliga',
                   'austria': 'Austrian Bundesliga', 'at': 'Austrian Bundesliga'},
    'seriea': {'italy': 'Serie A', 'it': 'Serie A',
               'brazil': 'Brasileirão', 'br': 'Brasileirão'},
    'ligue1': {'france': 'Ligue 1', 'fr': 'Ligue 1'},
    'firstdivisiona': {'belgium': 'Belgian Pro League', 'be': 'Belgian Pro League'},
    'superligaen': {'denmark': 'Danish Superliga', 'dk': 'Danish Superliga'},
    'superleague1': {'greece': 'Greek Super League', 'gr': 'Greek Super League'},
    'premiership': {'scotland': 'Scottish Premiership', 'sco': 'Scottish Premiership'},
    'championship': {'england': 'EFL Championship', 'eng': 'EFL Championship'},
    '1liga': {'czechia': 'Czech First League', 'czechrepublic': 'Czech First League',
              'cz': 'Czech First League'},
    'superliga': {'serbia': 'Serbian SuperLiga', 'rs': 'Serbian SuperLiga'},
    'ligai': {'romania': 'Romanian SuperLiga', 'ro': 'Romanian SuperLiga'},
    'aleague': {'australia': 'A-League Men', 'au': 'A-League Men'},
    'ligaprofesional': {'argentina': 'Argentine Primera División',
                        'ar': 'Argentine Primera División'},
    'jleague': {'japan': 'J1 League', 'jp': 'J1 League'},
    'serieb': {'italy': 'Serie B', 'it': 'Serie B'},
    'superleague': {'switzerland': 'Swiss Super League', 'ch': 'Swiss Super League'},
}

# The authenticated catalogue can omit country and supply these provider codes.
PROVIDER_COUNTRY_CODES = {
    'arg': 'ar', 'aus': 'au', 'aut': 'at', 'bel': 'be', 'bra': 'br',
    'cze': 'cz', 'den': 'dk', 'fra': 'fr', 'ger': 'de', 'gre': 'gr',
    'ita': 'it', 'jpn': 'jp', 'rou': 'ro', 'rus': 'ru', 'srb': 'rs', 'sui': 'ch',
}
def norm(v):
    text=unicodedata.normalize('NFKD',str(v or '').casefold())
    return re.sub(r'[^a-z0-9а-я]','', ''.join(c for c in text if not unicodedata.combining(c)))
def team_norm(v):
    v=norm(v)
    # Known official/short-name variants, not arbitrary fuzzy team matching.
    v={'mancity':'manchestercity','manutd':'manchesterunited',
       'psg':'parissaintgermain','parissg':'parissaintgermain',
       'atleticomadrid':'atleticodemadrid','intermilan':'internazionale',
       'inter':'internazionale','bayernmunchen':'bayernmunich',
       'barca':'barcelona','fcbarcelona':'barcelona',
       'borussiadortmund':'dortmund','bvb':'dortmund',
       'pfkcskamoskva':'cskamoscow','pfkcskamoscow':'cskamoscow','cskamoskva':'cskamoscow',
       'alkhaleejclubsaihat':'alkhaleej','spurs':'tottenham','afcbournemouth':'bournemouth',
       '1fckoln':'koln','newcastle':'newcastleunited',
       'brighton':'brightonhovealbion','brightonandhovealbion':'brightonhovealbion',
       'nottmforest':'nottinghamforest',
       'cdsantaclara':'santaclara','cagliaricalcio':'cagliari','kaagent':'gent',
       'angerssco':'angers','gdestorilpraia':'estoril','estorilpraia':'estoril',
       'oudheverleeleuven':'ohleuven','1fcunionberlin':'unionberlin',
       'vitoriadeguimaraes':'vitoriaguimaraes',
       'rcdmallorca':'mallorca','udlaspalmas':'laspalmas','hammarbyif':'hammarby',
       'royalcharleroisportingclub':'sportingcharleroi','rcsportingcharleroi':'sportingcharleroi'}.get(v,v)
    for prefix in ('fc','cf','ac','sc'):
        if v.startswith(prefix) and len(v)>6:v=v[len(prefix):]
    for suffix in ('fc','cf','afc','sc'):
        if v.endswith(suffix) and len(v)>6:v=v[:-len(suffix)]
    v={'bayernmunchen':'bayernmunich','bayernmunchen1900':'bayernmunich',
       'internazionalemilano':'internazionale',
       'rbleipzig':'leipzig','rasenballsportleipzig':'leipzig',
       'sportinglisbon':'sportingcp',
       'realbetisbalompie':'realbetis',
       'acmilan':'milan','milanac':'milan',
       'athleticclub':'athleticbilbao','athleticdebilbao':'athleticbilbao',
       'tottenhamhotspur':'tottenham',
       'borussiadortmund':'dortmund'}.get(v,v)
    return v
def fixture_team_names(match):
    return {team_norm(match.get(key)) for key in ('home_team_name','away_team_name')} - {''}

def aliases(name):
    name=str(name or '').replace('.',' ').replace('-',' ')
    words=[norm(x) for x in name.split() if x]
    out={norm(name)}
    if len(words)>=2:
        out.add(words[-1]+words[0][:1])
        out.add(words[0][:1]+words[-1])
        # Compound surnames: Kevin De Bruyne -> K. De Bruyne.
        out.add(words[0][:1]+''.join(words[1:]))
        # Initial-only matches still require the exact verified team.
    return out
def roster_match(name,team,roster):
    candidates=[p for p in roster if team_norm(p.get('team'))==team_norm(team) and
                (norm(name) in aliases(p.get('name')) or
                 norm(name) in aliases(p.get('web')))]
    return candidates[0] if len(candidates)==1 else None
def build_roster_lookup(roster):
    """Reusable O(1) verified identity lookup for 10k+ roster entries.

    Abbreviations require matching the actual confirmed fixture team. Full
    names can bridge club transfers only when unique across the whole roster.
    """
    by_id={}
    club_candidates=defaultdict(list)
    names=defaultdict(list)
    for person in roster:
        pid=str(person.get('id') or '')
        if not pid:continue
        by_id[pid]=person
        club=team_norm(person.get('team'))
        if club:
            for spelling in (aliases(person.get('name')) |
                             aliases(person.get('web'))):
                if spelling:
                    club_candidates[(club,spelling)].append(person)
        full=norm(person.get('name'))
        if full:names[full].append(person)
    return {'by_id':by_id,
            'by_club':{key:rows[0] if len(rows)==1 else None
                       for key,rows in club_candidates.items()},
            'by_full':{key:rows[0] if len(rows)==1 else None
                       for key,rows in names.items()}}

def indexed_fullname_match(name,lookup):
    fullname=str(name or '').strip()
    if len(fullname.split())<2 or re.search(r'(^|\s)[A-Za-zÀ-ÿ]\.',fullname):
        return None
    return lookup['by_full'].get(norm(fullname))

def parse_groups(groups):
    data={}
    for group in groups or []:
        for part in (group.get('stats') or {}).values():
            if not isinstance(part,dict):continue
            key=METRICS.get(str(part.get('key') or '').lower())
            stat=part.get('stat') or {}
            value=stat.get('value')
            if not key or value is None:continue
            try:
                v=float(value)
                if v!=v or v<0 or v>100000:continue
            except (ValueError,TypeError):continue
            data[key]=round(v,3) if v%1 else int(v)
    return data
def read_cache(path=None):
    return read_snapshot(OUT if path is None else path)


def write_cache(payload, path=None):
    write_snapshot(payload,OUT if path is None else path)


def get(path,key,params=None,quota=None):
    uri=API+path+(('?'+urllib.parse.urlencode(params)) if params else '')
    req=urllib.request.Request(uri,headers={'X-API-KEY':key,'Accept':'application/json',
                                            'User-Agent':'TransferLab/6.1 (GitHub Pages)'})
    with PITCH_OPENER.open(req,timeout=30) as response:
        if quota is not None:
            for field in ('limit','remaining','reset'):
                raw=response.headers.get('X-Quota-'+field) or ''
                if re.fullmatch(r'[0-9]{1,13}',raw):
                    quota[field]=int(raw)
        if response.headers.get('X-Cache','').strip().upper()=='STALE':
            raise ValueError('PitchAPI returned an explicitly stale response')
        obj=json.load(response)
    if not isinstance(obj,dict) or obj.get('error'):raise RuntimeError('Unexpected PitchAPI response')
    return obj.get('data')


def quota_wait(error):
    now=dt.datetime.now(dt.timezone.utc)
    value=(error.headers or {}).get('Retry-After') or ''
    if value.isdigit():
        return (now+dt.timedelta(seconds=min(int(value),86400))).isoformat(timespec='seconds')
    try:
        return parsedate_to_datetime(value).astimezone(dt.timezone.utc).isoformat(timespec='seconds')
    except (TypeError,ValueError):
        return (now+dt.timedelta(minutes=1)).isoformat(timespec='seconds')


def quota_wait_active(snapshot,now):
    try:
        return now<dt.datetime.fromisoformat(snapshot['quota_retry_at'])
    except (KeyError,TypeError,ValueError):
        return False

def provider_competition(league):
    provider_id = league.get('id')
    if provider_id in VERIFIED_LEAGUE_IDS:
        return VERIFIED_LEAGUE_IDS[provider_id]
    name = norm(league.get('name'))
    if name in COUNTRY_COMPETITIONS:
        country = league.get('country')
        values = (country.get('name'), country.get('code')) if isinstance(country, dict) else (country,)
        countries = {norm(value) for value in (*values, league.get('country_code'))}
        scoped = COUNTRY_COMPETITIONS[name]
        matches = {scoped[code] for raw in countries
                   if (code := PROVIDER_COUNTRY_CODES.get(raw, raw)) in scoped}
        return next(iter(matches)) if len(matches) == 1 else None
    return next((canonical for canonical, names in TARGETS.items()
                 if name in {norm(value) for value in names}), None)

# Confirmed namesakes. See the club and competition sources in SCOUTING_EXPORT.md.
REJECTED_PLAYER_LINKS = {
    ('p_0G2VWO', 'tm-player-328429'),  # Sampdoria / Falkirk Liam Henderson
    ('p_3bQEqV', 'seed-0160'),  # New England / Bayern Luis Díaz
    ('p_1BdwT6', 'star-suarez'),  # Sporting / Inter Miami Luis Suárez
    ('p_3hmSjr', '475168'),  # Charlotte / Radomiak / Gwangju João Pedro
    ('p_1aBPpx', '475168'),  # Atlético de San Luis / Hull João Pedro
    ('p_2EmepI', '475168'),  # Al-Taawoun João Pedro
    ('p_29uBW5', '475168'),  # Kyoto João Pedro
    ('p_0ymh8S', '475168'),  # Casa Pia João Pedro
    ('p_3MNk5l', '475168'),  # Grêmio João Pedro
    ('p_2q4CXs', 'tm-player-1294052'),  # HamKam senior signing / Boavista academy João Barros
    ('p_3TZ3o5', 'tm-player-1296876'),  # Andorra midfielder / Mallorca forward Marc Domènech
    ('p_3wSjK2', 'tm-player-308989'),  # Burgos 1997 / Al-Riyadh 1992 Sergio González
    ('p_1vCJaN', 'tm-player-526111'),  # Asteras left back 2001 / Vizela midfielder 2000 Alex Méndez
    ('p_29xFOf', 'tm-player-608382'),  # Las Palmas defender 2005 / Alavés goalkeeper 2000 Adrián Rodríguez
    ('p_2nvpAR', 'tm-player-670710'),  # Columbus midfielder 1993 / Casa Pia goalkeeper 2004 André Gomes
    ('p_09rYFN', 'tm-player-814306'),  # Tijuana Mexican player / Baník's Colombian Pablo Ortiz
    ('p_0IGUYL', 'tm-player-908936'),  # Rio Ave 1998 / Gil Vicente 2001 Zé Carlos
    ('p_1teYIk', 'tm-player-911985'),  # Annecy midfielder / Charleroi goalkeeper Mohamed Koné
    ('p_44pzOW', 'tm-player-662446'),  # Pari NN's Juan Camilo Castillo / Vitória's Juan Diego Castillo
}


def normalize_snapshot(snapshot):
    """Correct verified league and player links without changing the source cache."""
    matches = {}
    corrections = defaultdict(int)
    season_players = defaultdict(set)
    minutes_coverage = defaultdict(Counter)
    catalogue = {(row['name'], row['season']) for row in snapshot.get('catalogue_seasons') or []
                 if isinstance(row, dict) and row.get('name') and row.get('season')}
    for key, match in (snapshot.get('matches') or {}).items():
        if not isinstance(match, dict):
            continue
        league = match.get('league')
        corrected = VERIFIED_LEAGUE_IDS.get(match.get('league_id'), league)
        if corrected is None:
            corrections['outside_site_catalogue'] += 1
            continue
        recorded_id = match.get('competition_id')
        if corrected != league or (match.get('league_id') in VERIFIED_LEAGUE_IDS
                                   and recorded_id != LEAGUE_IDS[corrected]):
            corrections[corrected] += 1
            match = dict(match, league=corrected, competition_id=LEAGUE_IDS[corrected])
            if match.get('season'):
                catalogue.add((corrected, match['season']))
        players = match.get('players') or []
        verified = [row for row in players if not isinstance(row, dict) or
                    (row.get('pitch_id'), row.get('player_id')) not in REJECTED_PLAYER_LINKS]
        if len(verified) != len(players):
            match = dict(match, players=verified)
        matches[key] = match
        if match.get('season'):
            identified = [row for row in verified if isinstance(row, dict) and row.get('player_id')]
            if identified:
                coverage = minutes_coverage[match['season']]
                coverage['identified_player_rows'] += len(identified)
                coverage['rows_without_minutes'] += sum(
                    (row.get('stats') or {}).get('minutes') is None for row in identified)
                coverage['fixtures_without_any_minutes'] += all(
                    (row.get('stats') or {}).get('minutes') is None for row in identified)
            season_players[match['season']].update(row['player_id'] for row in match.get('players') or []
                                                  if isinstance(row, dict) and row.get('player_id'))
    return dict(snapshot, matches=matches, competition_corrections=dict(corrections),
                minutes_coverage={season: dict(counts) for season, counts in sorted(minutes_coverage.items())},
                season_player_coverage={season:len(ids) for season,ids in sorted(season_players.items())},
                catalogue_seasons=[{'name': name, 'season': season} for name, season in sorted(catalogue)])

def discover(catalogue):
    """All actually available seasons, not only the current one."""
    selected=[]
    seen=set()
    for league in (catalogue or {}).get('leagues',[]):
        if not isinstance(league, dict) or not league.get('id'):
            continue
        canonical = provider_competition(league)
        if not canonical:
            continue
        calendar=canonical in ('MLS','Brasileirão','Copa do Brasil',
            'Argentine Primera División','Eliteserien','Allsvenskan',
            'J1 League','K League 1')
        requested=('2026','2025','2024') if calendar else (
            '2026/2027','2025/2026','2024/2025')
        seasons=set(str(x) for x in (league.get('seasons') or []))
        for season in requested:
            key=(canonical,str(league['id']),season)
            if season in seasons and key not in seen:
                seen.add(key)
                selected.append(key)
    return selected

def canonical_season(provider_season):
    return provider_season if len(provider_season)==4 else (
        provider_season[:4]+'/'+provider_season[-2:])

def safe_fullname_match(fullname,roster):
    """A verified PitchAPI full name can bridge a historical transfer.
    Abbreviated names and duplicated names are deliberately rejected.
    """
    name=str(fullname or '').strip()
    if len(name.split())<2 or re.search(r'(^|\s)[A-Za-zÀ-ÿ]\.',name):
        return None
    matches=[p for p in roster if norm(p.get('name'))==norm(name)]
    return matches[0] if len(matches)==1 else None

def aggregate_match_rows(match_rows,teams,roster,known,detail_cache,
                         request_details,lookup=None,trusted_links=()):
    """Only confirmed team + unique person; never infer missing stats."""
    processed=[]
    lookup=lookup or build_roster_lookup(roster)
    for entry in match_rows:
        if not isinstance(entry,dict):
            continue
        player=entry.get('player') or {}
        pid=str(player.get('id') or '')
        team=teams.get(str(entry.get('team_id')))
        if not re.fullmatch(r'p_[A-Za-z0-9]{6}',pid) or not team:
            continue
        club=team_norm(team)
        known_id=str(known.get(pid) or '')
        previous=None if (pid,known_id) in REJECTED_PLAYER_LINKS else lookup['by_id'].get(known_id)
        detail=detail_cache.get(pid) or {}
        current=lookup['by_club'].get((club,norm(player.get('name'))))
        if current and previous and str(current['id'])!=known_id:
            # A cached alias cannot overrule a different exact club identity.
            continue
        if current is None and previous and (team_norm(previous.get('team'))==club or
                (pid,known_id) in trusted_links):
            current=previous
        if current is None:
            candidate=indexed_fullname_match(player.get('name'),lookup)
            if candidate and same_birth(candidate,player):
                current=candidate
        if current is None:
            if pid not in detail_cache:
                full=request_details(pid)
                if isinstance(full,dict):
                    detail_cache[pid]=detail=full
            current=lookup['by_club'].get((club,norm(detail.get('short_name'))))
            if current is None:
                candidate=indexed_fullname_match(detail.get('name'),lookup)
                if candidate and same_birth(candidate,detail):
                    current=candidate
        if (current is None or identity_conflict(current,player) or identity_conflict(current,detail)
                or identity_conflict(player,detail)):
            continue
        sid=str(current['id'])
        if (pid,sid) in REJECTED_PLAYER_LINKS or (previous and str(previous['id'])!=sid):
            continue
        metrics=parse_groups(entry.get('stats'))
        if not metrics:
            continue
        birth=birth_dates(player)|birth_dates(detail)
        processed.append({'player_id':sid,'pitch_id':pid,'team':team,'stats':metrics,
                          **({'birth':next(iter(birth))} if birth else {})})
    providers=Counter(row['pitch_id'] for row in processed)
    people=Counter(row['player_id'] for row in processed)
    unique=[row for row in processed if providers[row['pitch_id']]==1 and people[row['player_id']]==1]
    known.update((row['pitch_id'],row['player_id']) for row in unique)
    return unique


def merge_fixture_players(confirmed, incoming):
    """Keep source observations missed by a later partial response."""
    if not incoming:
        return confirmed
    players=list(confirmed)
    eligible=[(offset,row) for offset,row in enumerate(confirmed)
              if (row['pitch_id'],row['player_id']) not in REJECTED_PLAYER_LINKS]
    positions={row['player_id']:offset for offset,row in eligible}
    counts=Counter(row['player_id'] for _,row in eligible)
    provider_ids={str(row['pitch_id']):str(row['player_id']) for _,row in eligible}
    for row in incoming:
        sid=row['player_id']
        pid=row['pitch_id']
        if (pid,sid) in REJECTED_PLAYER_LINKS:
            continue
        if pid in provider_ids and provider_ids[pid]!=sid:
            continue
        if sid in positions:
            if counts[sid]!=1:
                continue
            offset=positions[sid]
            previous=players[offset]
            if (previous['pitch_id']!=pid or team_norm(previous.get('team'))!=team_norm(row['team'])
                    or identity_conflict(previous,row)):
                continue
            players[offset]=dict(previous,stats={**previous['stats'],**row['stats']})
        else:
            positions[sid]=len(players)
            counts[sid]=1
            provider_ids[pid]=sid
            players.append(row)
    return players

def read_roster():
    from zipfile import ZipFile
    with ZipFile(ROOT/'TransferLab_RESTORED_2026-11-16.zip') as archive:
        html=archive.read('index.html').decode('utf-8')
    m=re.search(r'<script id="embeddedData" type="application/json">(.*?)</script>',html,re.S)
    if not m:raise RuntimeError('No embedded roster')
    base=json.loads(m.group(1))['players']
    # New records are match-backed but their clubs are archival. Matching current
    # league fixtures still requires exact team identity, or a unique full name
    # that the existing roster freshness checker can corroborate later.
    try:
        expansion=json.loads((ROOT/'data'/'catalog_expansion.json').read_text(encoding='utf-8'))
        seen={norm(p.get('name')) for p in base}
        for p in expansion.get('players') or []:
            if p.get('name') and norm(p['name']) not in seen:
                base.append(p)
                seen.add(norm(p['name']))
    except (OSError,ValueError):
        pass
    return base
def sync(roster=None):
    key=os.getenv('PITCHAPI_KEY','').strip()
    if not key:
        if os.getenv('PITCHAPI_REQUIRED')=='1':
            raise RuntimeError('PITCHAPI_KEY not configured: daily player statistics cannot update')
        print('PITCHAPI_KEY absent: match-player importer not activated')
        return
    try:
        prior=read_cache()
    except FileNotFoundError:
        prior={}
    cached=dict(prior.get('matches') or {})
    known={pid:sid for pid,sid in (prior.get('pitch_id_matches') or {}).items()
           if (pid,sid) not in REJECTED_PLAYER_LINKS}
    details=dict(prior.get('player_details') or {})
    if roster is None:
        roster=read_roster()
    lookup=build_roster_lookup(roster)
    trusted_links=set()
    for match in cached.values():
        if not isinstance(match,dict):continue
        clubs=fixture_team_names(match)
        for row in match.get('players') or ():
            external,pid=row.get('pitch_id'),str(row.get('player_id') or '')
            person=lookup['by_id'].get(pid)
            team=team_norm(row.get('team'))
            if (person and known.get(external)==pid and team in clubs and team_norm(person.get('team'))==team
                    and not identity_conflict(person,row) and not identity_conflict(person,details.get(external) or {})):
                trusted_links.add((external,pid))
    # The rolling Free window advertises the current and previous seasons.
    # Retain the older verified cache and avoid sending known blocked queries.
    budget=max(1,min(int(os.getenv('PITCHAPI_REQUEST_BUDGET','2400')),5000))
    detail_budget=max(0,min(int(os.getenv('PITCHAPI_DETAIL_BUDGET','350')),1000))
    max_report_size=max(50,min(int(os.getenv('PITCHAPI_MAX_CACHE_MATCHES','50000')),100000))
    requests=0
    detail_requests=0
    fetched=0
    checked=0
    changed_seasons=Counter()
    current_reports=0
    current_changed=0
    current_competitions=set()
    latest_current_match=None
    quota={}
    cutoff=dt.datetime.now(dt.timezone.utc)
    if quota_wait_active(prior,cutoff):
        print('PitchAPI deferred by the provider retry window')
        return
    retry_at=None
    errors=[]
    pause=max(.08,min(2.0,float(os.getenv('PITCHAPI_PAUSE','0.18'))))
    split_year=cutoff.year-(cutoff.month<7)
    current_seasons={str(cutoff.year),f'{split_year}/{split_year+1}'}

    def fetch(path, params=None):
        nonlocal requests
        def request():
            nonlocal requests
            requests+=1
            try:
                return get(path,key,params,quota=quota)
            finally:
                time.sleep(pause)
        try:
            return request()
        except urllib.error.HTTPError as error:
            if error.code not in (502,503,504) or not available():
                raise
        except OSError:
            if not available():
                raise
        time.sleep(2)
        return request()

    def available():
        return requests<budget and quota.get('remaining',1)>0

    def request_details(pid):
        nonlocal detail_requests
        if not available() or detail_requests>=detail_budget:
            return None
        detail_requests+=1
        try:
            return fetch('/players/'+pid)
        except urllib.error.HTTPError as exc:
            if exc.code in (401,429):
                raise
            return {} if exc.code==404 else None
        except (OSError,ValueError,RuntimeError):
            return None

    try:
        leagues=discover(fetch('/leagues'))
    except urllib.error.HTTPError as error:
        if error.code!=429:
            raise
        write_cache({**prior,'key_configured':True,'matches':cached,'requests_used':requests,
                     'matches_changed_by_season':{},'quota_retry_at':quota_wait(error),
                     'last_attempt_at':cutoff.isoformat(timespec='seconds'),'errors':['catalogue: HTTP 429']})
        return
    if not leagues:
        raise RuntimeError('No provider-supported target seasons found; keeping cache')
    # Leave room for actual match reports on capped plans. Rotate the indexed
    # window so unvisited leagues and seasons get their own requests next time.
    tasks=[]
    denied=False
    indexed=0
    initial_cursor=int(prior.get('league_cursor') or 0)
    order=leagues[initial_cursor%len(leagues):]+leagues[:initial_cursor%len(leagues)]
    index_limit=min(len(leagues),max(0,budget-2),max(1,(budget-1)//3))
    for canonical,league_id,season in order[:index_limit]:
        if not available():
            break
        indexed+=1
        try:
            data=fetch('/leagues/'+urllib.parse.quote(league_id)+'/matches',
                       {'season':season,'status':'played'})
            if not isinstance(data,dict):
                errors.append(canonical+' '+season+': unexpected league response')
                continue
            matches=data.get('matches')
            if not isinstance(matches,list):
                errors.append(canonical+' '+season+': match list missing')
                continue
            pending=[]
            recent=[]
            for m in matches:
                if not isinstance(m,dict) or m.get('status')!='finished':
                    continue
                mid=str(m.get('id') or '')
                if not re.fullmatch(r'm_[A-Za-z0-9]{6}',mid):
                    continue
                try:
                    played=dt.date.fromisoformat(str(m.get('date') or '')[:10])
                    if played>cutoff.date():
                        continue
                except ValueError:
                    continue
                if season in current_seasons and played>=cutoff.date()-dt.timedelta(days=28):
                    recent.append(m)
                previous=cached.get(mid) or {}
                if not previous:
                    pending.append(m)
                    continue
                # Re-query only reports eligible for a source refresh.
                # A newly expanded 10k archival roster alone must not trigger
                # a full re-download of every cached current-season game.
                if should_retry(previous,season,len(roster),cutoff):
                    pending.append(m)
            if recent:
                latest=max(recent,key=lambda m:str(m['date']))
                if latest not in pending:
                    pending.append(latest)
            # Uncached matches first, then older empty results requiring review.
            pending.sort(key=lambda m:(
                str(m.get('id')) not in cached,
                str(m.get('date') or ''),str(m.get('id'))),reverse=True)
            tasks.append({'canonical':canonical,'league_id':league_id,
                          'season':season,'pending':pending,'cursor':0,
                          'indexed_matches':len(matches)})
        except urllib.error.HTTPError as exc:
            errors.append(canonical+' '+season+': HTTP '+str(exc.code))
            if exc.code==401:
                raise RuntimeError('PitchAPI key rejected (HTTP '+str(exc.code)+')') from exc
            if exc.code==429:
                denied=True
                retry_at=quota_wait(exc)
                break
        except (OSError,ValueError,RuntimeError) as exc:
            errors.append(canonical+' '+season+': '+type(exc).__name__)
    # Interleave leagues and seasons. One long-running league must not use the
    # entire run while other countries receive no data.
    missing_by_league=load_queue()
    active=prioritized_tasks([t for t in tasks if t['pending']],missing_by_league)
    print('PitchAPI prioritized:',len(active),'competition-season queues,',
          sum(int(t.get('indexed_matches') or 0) for t in active),
          'indexed fixtures; player evidence gaps',
          sum(missing_by_league.values()))
    while active and available() and len(cached)<max_report_size and not denied:
        next_active=[]
        for task in active:
            if not available() or denied:
                break
            if task['cursor']>=len(task['pending']):
                continue
            match=task['pending'][task['cursor']]
            task['cursor']+=1
            mid=str(match['id'])
            home=match.get('home_team') or {}
            away=match.get('away_team') or {}
            teams={str(x.get('id')):x.get('name') for x in (home,away)
                   if x.get('id') and x.get('name')}
            if len(teams)!=2:
                continue
            previous=cached.get(mid) or {}
            if previous and previous.get('league_id') not in (None,task['league_id']):
                errors.append(task['canonical']+': conflicting cache fixture competition')
                continue
            try:
                rows=fetch('/matches/'+mid+'/players')
                checked+=1
                if not isinstance(rows,list):
                    errors.append(task['canonical']+': invalid player stat payload')
                    continue
                processed=aggregate_match_rows(rows,teams,roster,known,details,request_details,lookup,trusted_links)
                confirmed=previous.get('players') or []
                retained=merge_fixture_players(confirmed,processed)
                if retained!=confirmed:
                    fetched+=1
                    changed_seasons[canonical_season(task['season'])]+=1
                if (task['season'] in current_seasons and
                    any((row.get('stats',{}).get('minutes') or 0)>0 for row in processed)):
                    current_reports+=1
                    current_changed+=retained!=confirmed
                    current_competitions.add(task['canonical'])
                    latest_current_match=max(latest_current_match or '',str(match['date'])[:10])
                cached[mid]={**previous,'id':mid,'date':match.get('date'),
                             'season':canonical_season(task['season']),
                             'league':task['canonical'],
                             'league_id':task['league_id'],
                             'competition_id':LEAGUE_IDS.get(task['canonical']),
                             'home_team_name':home.get('name'),
                             'away_team_name':away.get('name'),
                             'players':retained,'source':'PitchAPI',
                             'reported_player_rows':len(rows),
                             'roster_profiles':len(roster),
                             'checked_at':dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')}
            except urllib.error.HTTPError as exc:
                errors.append(task['canonical']+': HTTP '+str(exc.code))
                if exc.code in (401,429):
                    denied=True
                    if exc.code==429:
                        retry_at=quota_wait(exc)
            except (ValueError,OSError,RuntimeError) as exc:
                errors.append(task['canonical']+': '+type(exc).__name__)
            if task['cursor']<len(task['pending']):
                next_active.append(task)
        active=next_active
    coverage=defaultdict(set)
    for m in cached.values():
        if not isinstance(m,dict):
            continue
        for row in m.get('players') or []:
            if row.get('player_id'):
                coverage[str(m.get('season'))].add(str(row['player_id']))
    attempted_at=dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')
    if quota.get('remaining')==0 and retry_at is None:
        retry_at=dt.datetime.combine(cutoff.date()+dt.timedelta(days=1),dt.time.min,
                                    tzinfo=dt.timezone.utc).isoformat(timespec='seconds')
    payload={'provider':'PitchAPI','source':'https://pitchapi.dev/',
             'updated_at':attempted_at if fetched else prior.get('updated_at'),
             'current_retrieval_at':attempted_at if current_reports else None,
             'current_reports_verified':current_reports,'current_reports_changed':current_changed,
             'current_competitions_verified':sorted(current_competitions),
             'latest_current_match':latest_current_match,
             'latest_verified_match':max(latest_current_match or '',prior.get('latest_verified_match') or '') or None,
             'last_attempt_at':attempted_at,
             'key_configured':True,'requests_used':requests,'matches_fetched':fetched,
             'matches_changed_by_season':dict(changed_seasons),'provider_quota':quota,
             'quota_retry_at':retry_at,
             'leagues_available':len(leagues),
             'league_cursor':initial_cursor+(indexed if indexed<len(leagues) else 1),
             'match_stats_checked':checked,'matches':cached,
             'pitch_id_matches':known,'player_details':details,
             'season_player_coverage':{k:len(v) for k,v in sorted(coverage.items())},
             'catalogue_seasons':[{'name':name,'season':canonical_season(season)}
                                  for name,_,season in leagues],
             'errors':errors,'backfill_incomplete':bool(errors) or indexed<len(leagues) or any(
                 t['cursor']<len(t['pending']) for t in tasks),
             'match_cache_limit_reached':len(cached)>=max_report_size}
    for field in ('lineup_sync_at','lineup_attempt_at','lineup_refresh_stats'):
        if field in prior:
            payload[field]=prior[field]
    write_cache(payload)
    print('PitchAPI: '+str(checked)+' checked match reports, '+str(fetched)+' with changed statistics; '+str(len(known))+
          ' identified players; seasons '+str(payload['season_player_coverage'])+
          '; '+str(requests)+' HTTP requests; errors '+str(len(errors)))
def test():
    assert parse_groups([{'key':'top_stats','stats':{
        'Goals':{'key':'goals','stat':{'type':'integer','value':2}},
        'xG':{'key':'xg','stat':{'type':'double','value':1.32}},
        'Missing':{'key':'assists','stat':{'type':'integer','value':None}}}}])=={'goals':2,'xg':1.32}
    roster=[{'id':'9','name':'Erling Haaland','team':'Manchester City'},
            {'id':'10','name':'Phil Foden','team':'Manchester City','birth':'2000-05-28'},
            {'id':'99','name':'Erling Haaland','team':'Paris Saint-Germain'}]
    assert roster_match('E. Haaland','Manchester City',roster)['id']=='9'
    assert roster_match('E. Haaland','Paris Saint-Germain',roster)['id']=='99'
    assert roster_match('P. Foden','Manchester City',roster)['id']=='10'
    assert roster_match('E. Haaland','Unknown Club',roster) is None
    assert roster_match('K. De Bruyne','Manchester City',
        roster+[{'id':'77','name':'Kevin De Bruyne','team':'Manchester City'}])['id']=='77'
    assert team_norm('Man City')==team_norm('Manchester City')
    assert team_norm('Bayern München')==team_norm('FC Bayern Munich')
    assert roster_match('P. Foden','Man City',roster)['id']=='10'
    assert discover({'leagues':[{'id':'l_ABC123','name':'Premier League','country':'England',
                                 'seasons':['2024/2025','2025/2026','2026/2027']},
                                {'id':'l_DEF456','name':'Serie A','country':'Italy',
                                 'seasons':['2023/2024']}]})==[
        ('Premier League','l_ABC123','2026/2027'),
        ('Premier League','l_ABC123','2025/2026'),
        ('Premier League','l_ABC123','2024/2025')]
    cases = [
        ('Premier League', 'Russia', 'Russian Premier League'),
        ('Premier League', 'Egypt', None),
        ('Premier League', None, None),
        ('Bundesliga', 'Germany', 'Bundesliga'),
        ('Bundesliga', 'Austria', 'Austrian Bundesliga'),
        ('Serie A', 'Brazil', 'Brasileirão'),
        ('Serie A', 'Ecuador', None),
    ]
    for name, country, expected in cases:
        assert provider_competition({'name': name, 'country': country}) == expected
    for name, code, expected in (
        ('First Division A', 'BEL', 'Belgian Pro League'),
        ('Superligaen', 'DEN', 'Danish Superliga'),
        ('Super League 1', 'GRE', 'Greek Super League'),
        ('1. Liga', 'CZE', 'Czech First League'),
        ('1. liga', 'SVK', None),
        ('Serie A', 'BRA', 'Brasileirão'),
        ('Serie B', 'ITA', 'Serie B'),
        ('Serie B', 'BRA', None),
        ('Super League', 'SUI', 'Swiss Super League'),
        ('Super League', 'CHN', None),
        ('Super Liga', 'SRB', 'Serbian SuperLiga'),
        ('Liga I', 'ROU', 'Romanian SuperLiga'),
        ('A-League', 'AUS', 'A-League Men'),
        ('Liga Profesional', 'ARG', 'Argentine Primera División'),
        ('J. League', 'JPN', 'J1 League'),
    ):
        assert provider_competition({'name': name, 'country_code': code}) == expected
    assert provider_competition({'name':'Serie A','country':'Italy','country_code':'BRA'}) is None
    sample = {'matches': {
        'm_TEST01': {'league_id': 'l_2Mh0jT', 'league': 'Premier League', 'season': '2026/27', 'competition_id': 39},
        'm_TEST02': {'league_id': 'l_3zsMpo', 'league': 'Bundesliga', 'season': '2026/27', 'competition_id': 78},
        'm_TEST03': {'league_id': 'l_46aZMC', 'league': 'Premier League', 'season': '2026/27', 'competition_id': 39},
    }}
    corrected = normalize_snapshot(sample)
    assert corrected['matches']['m_TEST01']['competition_id'] == 'ru-league'
    assert corrected['matches']['m_TEST02']['competition_id'] == 'at-league'
    assert 'm_TEST03' not in corrected['matches']
    assert sample['matches']['m_TEST01']['competition_id'] == 39
    assert discover({'leagues':[{'id':'l_Zy12Ab','name':'Brasileirão',
                                  'seasons':['2026']}]})==[('Brasileirão','l_Zy12Ab','2026')]
    assert canonical_season('2024/2025')=='2024/25'
    assert canonical_season('2025')=='2025'
    assert safe_fullname_match('Erling Haaland',roster) is None
    assert safe_fullname_match('K. De Bruyne',roster) is None
    assert indexed_fullname_match('K. De Bruyne',build_roster_lookup(roster)) is None
    assert safe_fullname_match('Phil Foden',roster)['id']=='10'
    lookup=build_roster_lookup(roster)
    assert indexed_fullname_match('Phil Foden',lookup)['id']=='10'
    assert indexed_fullname_match('Erling Haaland',lookup) is None
    assert lookup['by_club'][(team_norm('Man City'),norm('P. Foden'))]['id']=='10'
    # The provider's birth date can corroborate a new club; the name alone cannot.
    player={'id':'p_a12345','name':'Phil Foden'}
    appearance={'team_id':'s_1','stats':[{'stats':{'minutes':{'key':'minutes_played','stat':{'value':90}}}}]}
    for birth,known,expected in ((None,{},[]),('1990-05-28',{'p_a12345':'10'},[]),
                                 ('2000-05-28',{},['10'])):
        mapped=aggregate_match_rows([{**appearance,'player':{**player,'birth':birth}}],
            {'s_1':'New Club'},roster,known,{},lambda _:None,lookup)
        assert [row['player_id'] for row in mapped]==expected
    # Ambiguous names cannot be inferred from club changes.
    ambiguous=aggregate_match_rows(
      [{'player':{'id':'p_b12345','name':'Erling Haaland'},
        'team_id':'s_1',
        'stats':[{'stats':{'minutes':{'key':'minutes',
                          'stat':{'value':90}}}}]}],
      {'s_1':'New Club'},roster,{}, {},lambda _:None,lookup)
    assert not ambiguous
    # Historical bad links must neither inflate published totals nor block a
    # later exact-club match to the right roster profile.
    miami={'id':'star-suarez','name':'Luis Suárez','team':'Inter Miami CF'}
    sporting={'id':'sporting-example','name':'Luis Suárez','team':'Sporting CP'}
    stats={'minutes':90,'goals':1}
    good={'pitch_id':'p_4RWkPh','player_id':miami['id'],'team':miami['team'],'stats':stats}
    bad={'pitch_id':'p_1BdwT6','player_id':miami['id'],'team':sporting['team'],'stats':stats}
    match={'league':'Primeira Liga','season':'2026/27','players':[good,bad]}
    corrected=normalize_snapshot({'matches':{'m_a12345':match}})
    assert corrected['matches']['m_a12345']['players']==[good]
    assert match['players']==[good,bad]
    wrong_castillo={'pitch_id':'p_44pzOW','player_id':'tm-player-662446',
                    'team':'Nizhny Novgorod','stats':{'minutes':84}}
    right_castillo={**wrong_castillo,'player_id':'tm-player-660000'}
    castillo_fixture={'league':'Russian Premier League','season':'2025/26',
                      'players':[wrong_castillo,right_castillo]}
    observations={'matches':{'m_2xqjca':castillo_fixture}}
    assert normalize_snapshot(observations)['matches']['m_2xqjca']['players']==[right_castillo]
    assert castillo_fixture['players']==[wrong_castillo,right_castillo]
    row={'player':{'id':bad['pitch_id'],'name':miami['name']},'team_id':'t_sporting',
         'stats':[{'stats':{'minutes':{'key':'minutes_played','stat':{'value':90}}}}]}
    clubs={'t_sporting':sporting['team']}
    cached_link={bad['pitch_id']:miami['id']}
    assert not aggregate_match_rows([row],clubs,[miami],cached_link,{},lambda _:None)
    matched=aggregate_match_rows([row],clubs,[miami,sporting],cached_link,{},lambda _:None)
    assert matched[0]['player_id']==sporting['id']
    conflict=dict(matched[0],player_id='unrelated-profile')
    assert merge_fixture_players([bad],matched+[conflict])==[bad,*matched]
    assert merge_fixture_players([conflict],matched)==[conflict]
    assert merge_fixture_players(matched,matched)==matched
    incoming=[{'player_id':'10','pitch_id':'p_a12345','team':'Man City',
               'stats':{'minutes':87,'xg':0}}]
    confirmed=[{**incoming[0],'team':'Manchester City','stats':{'minutes':90,'starts':1,'goals':0}}]
    assert merge_fixture_players(confirmed,[] )==confirmed
    merged=merge_fixture_players(confirmed,incoming)
    assert merged[0]['stats']=={'minutes':87,'starts':1,'goals':0,'xg':0}
    assert merge_fixture_players(confirmed,[dict(incoming[0],player_id='99')])==confirmed
    test_request_limits()
    print('PitchAPI unique club/player matches, three seasons, typed metrics PASS')


def test_request_limits():
    from tempfile import TemporaryDirectory
    from unittest.mock import Mock, patch

    match={'id':'m_a12345','status':'finished','date':'2026-11-17',
           'home_team':{'id':'s_1','name':'Home'},'away_team':{'id':'s_2','name':'Away'}}
    unknown=[{'player':{'id':f'p_a{n:05d}','name':f'Unknown {n}'},'team_id':'s_1'}
             for n in range(10)]

    def provider(path,key,params,quota=None):
        if path=='/leagues':
            return {'leagues':[{'id':'l_4WFCIZ','name':'Premier League',
                                'seasons':['2026/2027','2025/2026']}]}
        if path.endswith('/matches'):
            return {'matches':[match]}
        if path.endswith('/players'):
            return unknown
        raise urllib.error.HTTPError(path,503,'unavailable',None,None)

    with TemporaryDirectory() as tmp:
        fixture=pathlib.Path(tmp)/'pitchapi.json'
        env={'PITCHAPI_KEY':'test','PITCHAPI_REQUEST_BUDGET':'5','PITCHAPI_DETAIL_BUDGET':'4'}
        record_calls=Mock(side_effect=provider)
        with (patch.dict(os.environ,env), patch.object(time,'sleep'),
              patch.dict(globals(),{'OUT':fixture,'read_roster':list,'get':record_calls})):
            sync()
            assert record_calls.call_count==5
            payload=read_cache(fixture)
            assert payload['requests_used']==5 and payload['league_cursor']==1
            assert payload['backfill_incomplete'] and len(payload['matches'])==1
            record_calls.reset_mock()

            def limited(path,key,params,quota=None):
                if path.startswith('/leagues/'):
                    raise urllib.error.HTTPError(path,429,'rate limited',None,None)
                return provider(path,key,params)

            record_calls.side_effect=limited
            sync()
            current=read_cache(fixture)
            assert record_calls.call_count==2 and current['updated_at']==payload['updated_at']
            assert current['matches']==payload['matches'] and current['backfill_incomplete']


if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('--self-test',action='store_true')
    p.add_argument('--registry',type=pathlib.Path,help='Use the validated built player registry')
    args=p.parse_args()
    if args.self_test:test()
    elif args.registry:
        from audit_coverage import load_site
        sync(load_site(args.registry)['players'])
    else:sync()
