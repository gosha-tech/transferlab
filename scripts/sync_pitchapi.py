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
from collections import defaultdict
from ingest_priority import load_queue,prioritized_tasks,should_retry

ROOT=pathlib.Path(__file__).resolve().parents[1]
OUT=ROOT/'data'/'pitchapi.json'
API='https://api.pitchapi.dev/v1'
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
 'FIFA Club World Cup':'fifa-club-world-cup'}
# PitchAPI documents grouped values with a metric key and a stat.value.
METRICS={'goals':'goals','assists':'assists','minutes_played':'minutes',
 'total_shots':'shots','shots_on_target':'shots_on_target','key_passes':'key_passes',
 'tackles':'tackles','interceptions':'interceptions','recoveries':'recoveries',
 'clearances':'clearances','blocks':'blocks','touches':'touches',
 'successful_dribbles':'dribbles','xg':'xg','xa':'xa','expected_goals':'xg',
 'expected_assists':'xa','yellow_cards':'yellow_cards','red_cards':'red_cards',
 'progressive_passes':'progressive_passes','progressive_carries':'progressive_carries'}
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
       'borussiadortmund':'dortmund','bvb':'dortmund'}.get(v,v)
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


class RefuseRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


OPENER = urllib.request.build_opener(RefuseRedirect())


def get(path,key,params=None):
    uri=API+path+(('?'+urllib.parse.urlencode(params)) if params else '')
    req=urllib.request.Request(uri,headers={'X-API-KEY':key,'Accept':'application/json',
                                            'User-Agent':'TransferLab/6.1 (GitHub Pages)'})
    with OPENER.open(req,timeout=30) as response:
        if response.headers.get('X-Cache','').strip().upper()=='STALE':
            raise ValueError('PitchAPI returned an explicitly stale response')
        obj=json.load(response)
    if not isinstance(obj,dict) or obj.get('error'):raise RuntimeError('Unexpected PitchAPI response')
    return obj.get('data')
def discover(catalogue):
    """All actually available seasons, not only the current one."""
    selected=[]
    seen=set()
    for league in (catalogue or {}).get('leagues',[]):
        name=norm(league.get('name'))
        for canonical,variants in TARGETS.items():
            if name not in {norm(x) for x in variants} or not league.get('id'):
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
            break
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

def aggregate_match_rows(match_rows,teams,roster,known,detail_cache,api_key,
                         can_request_details,lookup=None,request=get):
    """Only confirmed team + unique person; never infer missing stats."""
    processed=[]
    details_called=0
    lookup=lookup or build_roster_lookup(roster)
    for entry in match_rows:
        if not isinstance(entry,dict):
            continue
        player=entry.get('player') or {}
        pid=str(player.get('id') or '')
        team=teams.get(str(entry.get('team_id')))
        if not re.fullmatch(r'p_[A-Za-z0-9]{6}',pid) or not team:
            continue
        current=lookup['by_id'].get(str(known.get(pid))) if known.get(pid) else None
        if current is None:
            current=lookup['by_club'].get((team_norm(team),norm(player.get('name'))))
        # The match provider sometimes includes a complete legal name.
        # Unique exact full names are sufficient even when the archive team
        # is old; initials or ambiguous full names are never sufficient.
        if current is None:
            current=indexed_fullname_match(player.get('name'),lookup)
        if current is None:
            full=detail_cache.get(pid)
            if full is None and can_request_details():
                details_called+=1
                try:
                    full=request('/players/'+pid,api_key)
                    if isinstance(full,dict):
                        detail_cache[pid]=full
                except (OSError,ValueError,RuntimeError):
                    full=None
            if isinstance(full,dict):
                current=indexed_fullname_match(full.get('name'),lookup)
        if current is None:
            continue
        sid=str(current['id'])
        metrics=parse_groups(entry.get('stats'))
        if not metrics:
            continue
        known[pid]=sid
        processed.append({'player_id':sid,'pitch_id':pid,'team':team,
                          'stats':metrics})
    return processed,details_called


def merge_player_rows(previous, observed):
    players={str(row['player_id']):row for row in previous if row.get('player_id')}
    for row in observed:
        pid=str(row['player_id'])
        old=players.get(pid,{})
        if old and any(old.get(key)!=row.get(key) for key in ('pitch_id','team')):
            continue
        players[pid]={**old,**row,'stats':{**(old.get('stats') or {}),**row['stats']}}
    return list(players.values())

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
def sync():
    key=os.getenv('PITCHAPI_KEY','').strip()
    if not key:
        if os.getenv('PITCHAPI_REQUIRED')=='1':
            raise RuntimeError('PITCHAPI_KEY not configured: daily player statistics cannot update')
        print('PITCHAPI_KEY absent: match-player importer not activated')
        return
    try:
        prior=json.loads(OUT.read_text(encoding='utf-8'))
    except (OSError,ValueError):
        prior={}
    cached=dict(prior.get('matches') or {})
    known=dict(prior.get('pitch_id_matches') or {})
    details=dict(prior.get('player_details') or {})
    roster=read_roster()
    lookup=build_roster_lookup(roster)
    budget=max(1,min(int(os.getenv('PITCHAPI_REQUEST_BUDGET','640')),5000))
    detail_budget=max(0,min(int(os.getenv('PITCHAPI_DETAIL_BUDGET','120')),1000))
    max_report_size=max(50,min(int(os.getenv('PITCHAPI_MAX_CACHE_MATCHES','50000')),100000))
    pause=max(.18,min(2.0,float(os.getenv('PITCHAPI_PAUSE','0.18'))))
    requests=0
    detail_requests=0
    fetched=0
    checked=0
    errors=[]
    denied=False
    now_utc=dt.datetime.now(dt.timezone.utc)
    season_year=now_utc.year-(now_utc.month<7)
    current_reports=0
    current_changed=0
    current_leagues=set()
    latest_current_match=None

    def request(path, api_key, params=None):
        nonlocal requests,denied
        for attempt in range(2):
            if denied or requests>=budget:
                raise RuntimeError('PitchAPI request budget or access exhausted')
            requests+=1
            try:
                return get(path,api_key,params)
            except urllib.error.HTTPError as exc:
                if exc.code in (401,403,429):
                    denied=True
                if exc.code not in (502,503,504) or attempt or requests>=budget:
                    raise
            except (OSError,TimeoutError):
                if attempt or requests>=budget:
                    raise
            time.sleep(2)

    leagues=discover(request('/leagues',key))
    if not leagues:
        raise RuntimeError('No provider-supported target seasons found; keeping cache')
    # Fetch every league-season match index; one API call per supported season.
    tasks=[]
    initial_cursor=int(prior.get('league_cursor') or 0)
    order=leagues[initial_cursor%len(leagues):]+leagues[:initial_cursor%len(leagues)]
    for canonical,league_id,season in order:
        if requests>=budget or denied:
            break
        try:
            data=request('/leagues/'+urllib.parse.quote(league_id)+'/matches',key,
                         {'season':season})
            if not isinstance(data,dict):
                errors.append(canonical+' '+season+': unexpected league response')
                continue
            matches=data.get('matches')
            if not isinstance(matches,list):
                errors.append(canonical+' '+season+': match list missing')
                continue
            pending=[]
            is_current=(season==str(now_utc.year) or season==f'{season_year}/{season_year+1}')
            recent=[]
            for m in matches:
                if not isinstance(m,dict) or m.get('status')!='finished':
                    continue
                mid=str(m.get('id') or '')
                if not re.fullmatch(r'm_[A-Za-z0-9]{6}',mid):
                    continue
                try:
                    played=dt.date.fromisoformat(str(m.get('date') or '')[:10])
                except ValueError:
                    continue
                if played>now_utc.date():
                    continue
                if is_current and played>=now_utc.date()-dt.timedelta(days=28):
                    recent.append(m)
                previous=cached.get(mid) or {}
                if not previous:
                    pending.append(m)
                    continue
                # Re-query only reports eligible for a source refresh.
                # A newly expanded 10k archival roster alone must not trigger
                # a full re-download of every cached current-season game.
                if should_retry(previous,season,len(roster),now_utc):
                    pending.append(m)
            # Reconfirm a recent actual player report even on a day with no new fixtures.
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
                          'indexed_matches':len(matches),'is_current':is_current})
        except urllib.error.HTTPError as exc:
            errors.append(canonical+' '+season+': HTTP '+str(exc.code))
            if exc.code in (401,403):
                raise RuntimeError('PitchAPI key rejected (HTTP '+str(exc.code)+')') from exc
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
    while active and requests<budget and not denied:
        next_active=[]
        for task in active:
            if requests>=budget or denied:
                break
            if task['cursor']>=len(task['pending']):
                continue
            match=task['pending'][task['cursor']]
            task['cursor']+=1
            mid=str(match['id'])
            if mid not in cached and len(cached)>=max_report_size:
                if task['cursor']<len(task['pending']):
                    next_active.append(task)
                continue
            home=match.get('home_team') or {}
            away=match.get('away_team') or {}
            teams={str(x.get('id')):x.get('name') for x in (home,away)
                   if x.get('id') and x.get('name')}
            if len(teams)!=2:
                continue
            try:
                rows=request('/matches/'+mid+'/players',key)
                checked+=1
                if not isinstance(rows,list):
                    errors.append(task['canonical']+': invalid player stat payload')
                    continue
                def detail_allowed():
                    return not denied and requests<budget and detail_requests<detail_budget

                def detail_request(path, api_key):
                    nonlocal detail_requests
                    detail_requests+=1
                    return request(path,api_key)

                processed,_=aggregate_match_rows(rows,teams,roster,known,details,key,
                                                 detail_allowed,lookup,detail_request)
                previous=cached.get(mid) or {}
                old_rows=previous.get('players') or []
                if not processed:
                    if not old_rows:
                        cached[mid]={**previous,'id':mid,'date':match['date'],
                                     'season':canonical_season(task['season']),
                                     'league':task['canonical'],'players':[],
                                     'roster_profiles':len(roster),
                                     'checked_at':dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')}
                else:
                    merged=merge_player_rows(old_rows,processed)
                    cached[mid]={**previous,'id':mid,'date':match['date'],
                                 'season':canonical_season(task['season']),
                                 'league':task['canonical'],'league_id':task['league_id'],
                                 'competition_id':LEAGUE_IDS.get(task['canonical']),
                                 'home_team_name':home.get('name'),'away_team_name':away.get('name'),
                                 'players':merged,'source':'PitchAPI','roster_profiles':len(roster),
                                 'checked_at':dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')}
                    fetched+=1
                    if task['is_current'] and any((row['stats'].get('minutes') or 0)>0 for row in processed):
                        current_reports+=1
                        current_changed+=merged!=old_rows
                        current_leagues.add(task['canonical'])
                        latest_current_match=max(latest_current_match or '',str(match['date'])[:10])
            except urllib.error.HTTPError as exc:
                errors.append(task['canonical']+': HTTP '+str(exc.code))
                if exc.code in (401,403,429):
                    denied=True
            except (ValueError,OSError,RuntimeError) as exc:
                errors.append(task['canonical']+': '+type(exc).__name__)
            finally:
                time.sleep(pause)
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
    if not fetched:
        raise RuntimeError('No verified PitchAPI player reports; keeping cache. '+', '.join(errors[:4]))
    observed_at=dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')
    payload={'provider':'PitchAPI','source':'https://pitchapi.dev/',
             'updated_at':observed_at if current_reports else prior.get('updated_at'),
             'sync_attempted_at':observed_at,'current_reports_verified':current_reports,
             'current_reports_changed':current_changed,'current_competitions_verified':sorted(current_leagues),
             'latest_current_match':latest_current_match,
             'latest_verified_match':max(latest_current_match or '',prior.get('latest_verified_match') or '') or None,
             'request_access_stopped':denied,
             'key_configured':True,'requests_used':requests,'matches_fetched':fetched,
             'leagues_available':len(leagues),'league_cursor':initial_cursor+1,
             'match_stats_checked':checked,'matches':cached,
             'pitch_id_matches':known,'player_details':details,
             'season_player_coverage':{k:len(v) for k,v in sorted(coverage.items())},
             'catalogue_seasons':[{'name':name,'season':canonical_season(season)}
                                  for name,_,season in leagues],
             'errors':errors,'backfill_incomplete':bool(active),
             'match_cache_limit_reached':len(cached)>=max_report_size}
    OUT.parent.mkdir(exist_ok=True,parents=True)
    tmp=OUT.with_suffix('.tmp')
    tmp.write_text(json.dumps(payload,ensure_ascii=False,separators=(',',':'))+'\n',encoding='utf-8')
    tmp.replace(OUT)
    print('PitchAPI: '+str(fetched)+' checked match reports; '+str(len(known))+
          ' identified players; seasons '+str(payload['season_player_coverage'])+
          '; '+str(requests)+' HTTP requests; errors '+str(len(errors)))
def test():
    assert parse_groups([{'key':'top_stats','stats':{
        'Goals':{'key':'goals','stat':{'type':'integer','value':2}},
        'xG':{'key':'xg','stat':{'type':'double','value':1.32}},
        'Missing':{'key':'assists','stat':{'type':'integer','value':None}}}}])=={'goals':2,'xg':1.32}
    roster=[{'id':'9','name':'Erling Haaland','team':'Manchester City'},
            {'id':'10','name':'Phil Foden','team':'Manchester City'},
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
    assert discover({'leagues':[{'id':'l_ABC123','name':'Premier League',
                                 'seasons':['2024/2025','2025/2026','2026/2027']},
                                {'id':'l_DEF456','name':'Serie A',
                                 'seasons':['2023/2024']}]})==[
        ('Premier League','l_ABC123','2026/2027'),
        ('Premier League','l_ABC123','2025/2026'),
        ('Premier League','l_ABC123','2024/2025')]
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
    # An exact provider name can identify a new club after an archive transfer
    # without guessing based on surname or old club data.
    mapped,extra=aggregate_match_rows(
      [{'player':{'id':'p_a12345','name':'Phil Foden'},
        'team_id':'s_1',
        'stats':[{'stats':{'minutes':{'key':'minutes',
                          'stat':{'value':90}},
                          'goals':{'key':'goals','stat':{'value':1}}}}]}],
      {'s_1':'New Club'},roster,{}, {},'',lambda:False,lookup)
    assert extra==0 and len(mapped)==1 and mapped[0]['player_id']=='10'
    # Ambiguous names cannot be inferred from club changes.
    ambiguous,extra=aggregate_match_rows(
      [{'player':{'id':'p_b12345','name':'Erling Haaland'},
        'team_id':'s_1',
        'stats':[{'stats':{'minutes':{'key':'minutes',
                          'stat':{'value':90}}}}]}],
      {'s_1':'New Club'},roster,{}, {},'',lambda:False,lookup)
    assert not ambiguous and extra==0
    from tempfile import TemporaryDirectory
    from unittest.mock import patch

    today=dt.datetime.now(dt.timezone.utc).date()
    year=today.year-(today.month<7)
    season=f'{year}/{year+1}'
    match={'id':'m_ABC123','date':today.isoformat(),'status':'finished',
           'home_team':{'id':'home','name':'Manchester City'},
           'away_team':{'id':'away','name':'Away Club'}}
    sample={'player':{'id':'p_a12345','name':'Phil Foden'},'team_id':'home',
            'stats':[{'stats':{'minutes':{'key':'minutes_played','stat':{'value':90}}}}]}
    prior={**mapped[0],'team':'Manchester City','stats':{'minutes':90,'goals':1,'starts':1}}
    with TemporaryDirectory() as folder:
        dest=pathlib.Path(folder)/'pitchapi.json'
        dest.write_text(json.dumps({'matches':{match['id']:{'players':[prior]}}}),encoding='utf-8')
        with (patch(__name__+'.OUT',dest),
              patch(__name__+'.read_roster',return_value=roster),
              patch(__name__+'.get',side_effect=[
                  {'leagues':[{'id':'l_ABC123','name':'Premier League','seasons':[season]}]},
                  {'matches':[match]},[sample],
              ]) as fetch,
              patch.dict(os.environ,{'PITCHAPI_KEY':'self-test','PITCHAPI_REQUEST_BUDGET':'3'}),
              patch.object(time,'sleep')):
            sync()
            assert fetch.call_count==3
            cached=json.loads(dest.read_bytes())
            assert cached['current_reports_verified']==1 and cached['current_reports_changed']==0
            assert cached['matches'][match['id']]['players'][0]['stats']['starts']==1
            original=dest.read_bytes()
            fetch.side_effect=[
                {'leagues':[{'id':'l_ABC123','name':'Premier League','seasons':[season]}]},
                {'matches':[match]},[],
            ]
            try:
                sync()
            except RuntimeError as exc:
                assert str(exc).startswith('No verified PitchAPI player reports')
            else:
                raise AssertionError('Empty reports were accepted')
            assert dest.read_bytes()==original
    print('PitchAPI unique club/player matches, three seasons, typed metrics PASS')
if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('--self-test',action='store_true')
    args=p.parse_args()
    if args.self_test:test()
    else:sync()
