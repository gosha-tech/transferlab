#!/usr/bin/env python3
"""Per-player evidence audit and review queue for TransferLab Hidden Gems.

This script DOES NOT supply market prices, assert current club from an archival
dataset, or call any unofficial scraping API. It records which independent
checks remain missing for each default-filter candidate. Full confirmation
requires a fresh, licensed/authorized value, an identifiable current club and
current-season match evidence, all cross-checked by player ID.
"""
from __future__ import annotations
from collections import Counter
from datetime import date
import json
from pathlib import Path

CALENDAR={'MLS','Brasileirão','Argentine Primera División','Eliteserien',
          'Allsvenskan','J1 League','K League 1'}
CURRENT_STATS_SOURCES = {
    'api_football_authenticated', 'externally_verified_competition_total',
    'pitchapi_partial', 'pl_catalogue', 'pl_catalogue_plus_pitch', 'pl_catalogue_plus_official', 'asa_mls',
}
CURRENT_STATS_MAX_AGE_DAYS = 45

def valid_date(s):
    try:
        v=date.fromisoformat(str(s)[:10])
        return v if len(str(s))>=10 else None
    except (TypeError,ValueError):return None

def age(born,today):
    d=valid_date(born)
    if not d or d>today:return None
    return today.year-d.year-((today.month,today.day)<(d.month,d.day))

def numeric(value):
    try:return max(0,float(value or 0))
    except (TypeError,ValueError):return 0

def current_club_date(player, as_of):
    day = valid_date(player.get('clubSourceAsOf') or player.get('clubVerifiedAsOf'))
    source = player.get('clubSource') or player.get('clubSourceUrl')
    return day if day and source and 0 <= (as_of-day).days <= 180 else None


def current_stat_evidence(root, as_of):
    """Count dated minutes in distinct competitions from the current season."""
    result = {}
    for player in root.get('players') or ():
        pid = str(player['id'])
        season = '2026' if player.get('league') in CALENDAR else '2026/27'
        rows = (root.get('liveTournamentStats', {}).get(season) or {}).get(pid) or ()
        measured = {}
        for row in rows:
            snapshot_date = row.get('source_as_of') or row.get('as_of')
            snapshot_day = valid_date(snapshot_date)
            day = valid_date(row.get('last_match_date') or snapshot_date)
            if (row.get('source') not in CURRENT_STATS_SOURCES or not day
                    or (snapshot_day is not None and snapshot_day > as_of)
                    or not 0 <= (as_of-day).days <= CURRENT_STATS_MAX_AGE_DAYS):
                continue
            stats = row.get('stats') or {}
            minutes = numeric(stats.get('minutes'))
            matches = numeric(stats.get('matches'))
            competition = row.get('id')
            if not competition or not minutes or not matches or minutes > 130*matches:
                continue
            key = str(competition)
            observation = (minutes, day)
            measured[key] = max(observation, measured.get(key, observation))
        if measured:
            club_day = current_club_date(player, as_of)
            result[pid] = {'minutes': round(sum(minutes for minutes, _ in measured.values()), 3),
                           'as_of': max(day for _, day in measured.values()).isoformat(),
                           'club_as_of': club_day.isoformat() if club_day else None}
    return result


def evidence(players,root,as_of,age_max=23,price_limit=15_000_000,min_minutes=450):
    """Audit all default-budget candidates, not just those with a score.

    Unavailable price and current match logs have explicit missing statuses.
    'archive_stats' means source-backed historical appearances, not live stats.
    """
    by_season=root.get('liveIndexStats') or {}
    market=root.get('hiddenGemsMarket') or {}
    current=root.get('gemsCurrentStatEvidence')
    if current is None:
        current=current_stat_evidence({**root, 'players':players},as_of)
    rows=[]
    counts=Counter()
    for p in players:
        current_age=age(p.get('birth'),as_of)
        if current_age is None or current_age>age_max:continue
        if p.get('pos') not in ('Goalkeeper','Defender','Midfielder','Forward'):continue
        if not (p.get('displayPosition') or p.get('position_source') or p.get('positionVerified')):continue
        calendar=p.get('league') in CALENDAR
        current_season='2026' if calendar else '2026/27'
        previous_season='2025' if calendar else '2025/26'
        pid=str(p.get('id'))
        live=current.get(pid) or {}
        old=(by_season.get(previous_season) or {}).get(pid) or {}
        live_minutes=numeric(live.get('minutes'))
        archive_minutes=numeric(old.get('minutes'))
        current_verified=live_minutes>=min_minutes
        season_minutes=live_minutes if current_verified else archive_minutes
        if season_minutes<min_minutes:continue
        raw_market=market.get(pid) or {}
        current_price=raw_market.get('value_eur')
        has_current_price=isinstance(current_price,int) and not isinstance(current_price,bool) and 0<current_price<=500_000_000
        if has_current_price and current_price>price_limit:continue
        archived_value=p.get('marketValueArchiveEUR')
        if not has_current_price and archived_value is not None and numeric(archived_value)>price_limit:continue
        club_as_of=current_club_date(p,as_of)
        club_verified=club_as_of is not None
        # Older archive matches already have historical provenance, not a new
        # independent recheck or proof that the player is active now.
        archive_verified=archive_minutes>=min_minutes and bool(old.get('source'))
        missing=[]
        if not current_verified:missing.append('current_matches')
        if not club_verified:missing.append('current_club')
        if not has_current_price:missing.append('licensed_fresh_market_value')
        # A current price and a match record are still insufficient to assert
        # a bargain until there are enough role/age peers for comparisons.
        ready=current_verified and club_verified and has_current_price
        counts['review_candidates']+=1
        counts['verified_archive_matches']+=int(archive_verified)
        counts['verified_current_matches']+=int(current_verified)
        counts['verified_current_club']+=int(club_verified)
        counts['licensed_current_values']+=int(has_current_price)
        counts['all_three_data_checks']+=int(ready)
        if 'current_matches' in missing:counts['missing_current_matches']+=1
        if 'current_club' in missing:counts['missing_current_club']+=1
        if 'licensed_fresh_market_value' in missing:counts['missing_market']+=1
        rows.append({
            'player_id':pid,'name':p.get('name'),'league':p.get('league'),
            'club':p.get('team'),'age':current_age,
            'season':current_season if current_verified else previous_season,
            'minutes':round(season_minutes),
            'historical_stats_verified':archive_verified,
            'current_stats_verified':current_verified,
            'current_club_verified':club_verified,
            'fresh_value_verified':has_current_price,
            'data_ready_for_market_comparison':ready,
            'missing':missing,
            'evidence_as_of':{
                'matches':live.get('as_of') if current_verified else old.get('as_of'),
                'club':club_as_of.isoformat() if club_verified else None,
                'market':raw_market.get('as_of') if has_current_price else None}
        })
    # First review candidates with most data already validated; then those
    # with recent matches and many minutes. No valuation is fabricated.
    rows.sort(key=lambda row:(len(row['missing']),-int(row['current_stats_verified']),
        -row['minutes'],row['name'] or ''))
    return {'schema_version':1,'as_of':as_of.isoformat(),
       'criteria':{'max_age':age_max,'max_market_eur':price_limit,
                   'min_season_minutes':min_minutes,'max_current_stats_age_days':CURRENT_STATS_MAX_AGE_DAYS},
       'coverage':dict(counts),'players':rows}

def selftest():
    today=date(2026,11,22)
    base={'id':'p1','name':'Example','league':'Premier League',
          'birth':'2004-01-01','pos':'Forward','displayPosition':'LW',
          'team':'Example FC','clubSource':'https://example.com/club',
          'clubSourceAsOf':'2026-11-01'}
    root={'liveIndexStats':{
      '2025/26':{'p1':{'minutes':1200,'source':'transfermarkt_historical'}}},
      'liveTournamentStats':{'2026/27':{'p1':[
         {'id':'39','source':'pl_catalogue','as_of':'2026-11-19','stats':{'matches':7,'minutes':550}},
         {'id':'39','source':'pitchapi_partial','as_of':'2026-11-20','stats':{'matches':4,'minutes':350}},
         {'id':'2','source':'pitchapi_partial','last_match_date':'2026-08-01','as_of':'2026-11-20',
          'stats':{'matches':8,'minutes':700}},
         {'id':'3','source':'pitchapi_partial','as_of':'2026-11-29','stats':{'matches':8,'minutes':700}},
      ]}},
      'hiddenGemsMarket':{}}
    report=evidence([base],root,today)
    assert report['coverage']['review_candidates']==1
    row=report['players'][0]
    assert row['current_stats_verified'] and row['current_club_verified']
    assert row['minutes']==550 and row['evidence_as_of']['matches']=='2026-11-19'
    assert not row['data_ready_for_market_comparison']
    assert row['missing']==['licensed_fresh_market_value']
    root['hiddenGemsMarket']={'p1':{'value_eur':12000000,'as_of':'2026-11-20'}}
    row=evidence([base],root,today)['players'][0]
    assert row['data_ready_for_market_comparison'] and row['missing']==[]
    assert evidence([dict(base,birth='1994-01-01')],root,today)['coverage']=={}
    print('Hidden Gems source-evidence audit and honest unverified queue PASS')

if __name__=='__main__':selftest()
