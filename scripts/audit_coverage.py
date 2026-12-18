#!/usr/bin/env python3
"""Publish measured coverage of each season and league; never fill gaps with 0.

This is generated from the exact HTML delivered to visitors, so the report
cannot claim more player coverage than the actual built site.
"""
from __future__ import annotations
from collections import Counter,defaultdict
from profile_consistency import canonical_group
from player_competitions import archive_competition_id
from audit_match_consistency import INDEX_ADVANCED_METRICS
from opponent_strength import FULL_WEIGHT_MINUTES
from roster_freshness import DEFAULT_CLUB_MAX_AGE_DAYS,MATCH_CLUB_MAX_AGE_DAYS,MATCH_CLUB_SOURCE
from datetime import date,datetime,timezone
import json,pathlib,re,sys

ROOT=pathlib.Path(__file__).resolve().parents[1]
SEASONS=('2023/24','2024/25','2025/26','2026/27')
CALENDAR_SEASONS=('2023','2024','2025','2026')
BASIC_STATS=('matches','minutes','goals','assists')
STAT_COVERAGE_STATES=('current','previous_only','neither')

def load_site(path):
    txt=path.read_text(encoding='utf-8')
    m=re.search(r'<script id="embeddedData" type="application/json">(.*?)</script>',txt,re.S)
    if not m:
        raise RuntimeError('Embedded player data missing')
    return json.loads(m.group(1))

def club_evidence_status(player, as_of):
    if not player.get('clubSource') or not player.get('team'):
        return 'without_dated_source'
    try:
        observed=date.fromisoformat(str(player.get('clubSourceAsOf') or '')[:10])
    except ValueError:
        return 'without_dated_source'
    age=(as_of-observed).days
    if age<0:
        return 'future_dated'
    limit=MATCH_CLUB_MAX_AGE_DAYS if player['clubSource']==MATCH_CLUB_SOURCE else DEFAULT_CLUB_MAX_AGE_DAYS
    return 'recent' if age<=limit else 'stale'

def summarize(root):
    players=root.get('players') or []
    ids=[str(p['id']) for p in players]
    if len(ids)!=len(set(ids)) or len(ids)<1300:
        raise RuntimeError('Incomplete or duplicate player registry')
    contradictions=[(str(p.get('id')),p.get('name'),p.get('pos'),
        p.get('displayPosition')) for p in players
        if canonical_group(p) and p.get('pos')!=canonical_group(p)]
    if contradictions:
        raise RuntimeError('Inconsistent broad/detailed positions: '+
                           repr(contradictions[:12]))
    index=root.get('liveIndexStats') or {}
    events=root.get('liveTournamentStats') or {}
    expected=set(ids)
    now=datetime.now(timezone.utc)
    club_stamp=root.get('clubEvidenceAsOf') or root.get('siteBuiltAtUTC')
    as_of=date.fromisoformat(club_stamp[:10]) if club_stamp else now.date()
    seasons={}
    for season in (*SEASONS,*CALENDAR_SEASONS):
        pool=events.get(season) or {}
        actual={str(pid) for pid,rows in pool.items()
                if str(pid) in expected and isinstance(rows,list) and
                any(isinstance(r,dict) and isinstance(r.get('stats'),dict) and
                    any(v is not None for v in r['stats'].values()) for r in rows)}
        from_index={str(pid) for pid,v in (index.get(season) or {}).items()
                    if str(pid) in expected and isinstance(v,dict) and
                    v.get('minutes') is not None}
        source_counts=Counter()
        for pid in actual:
            source_counts.update({str(r.get('source') or 'unknown')
                for r in pool.get(pid,[]) if isinstance(r,dict) and r.get('stats')})
        seasons[season]={
            'with_verified_player_stats':len(actual),
            'with_minutes_for_index':len(from_index),
            'without_verified_stats':len(expected-actual),
            'source_profiles':dict(source_counts),
        }
    leagues=defaultdict(lambda:{'players':0,'seasons':defaultdict(int)})
    for p in players:
        pid=str(p['id'])
        league=str(p.get('league') or 'Unknown')
        leagues[league]['players']+=1
        for season in (CALENDAR_SEASONS if league in ('MLS','Brasileirão','Argentine Primera División','Eliteserien','Allsvenskan','J1 League','K League 1') else SEASONS):
            if pid in (events.get(season) or {}) and any(
                 isinstance(r,dict) and r.get('stats') for r in events[season][pid]):
                leagues[league]['seasons'][season]+=1
    competitions={}
    index_match_gaps={}
    for season in (*SEASONS,*CALENDAR_SEASONS):
        season_index=index.get(season) or {}
        index_gaps=defaultdict(set)
        by_comp=defaultdict(lambda:{
            'players':set(), 'with_minutes':set(), 'with_basic_stats':set(),
            'with_dated_basic_stats':set(), 'sources':Counter(), 'names':set(),
            'with_full_basic_row':set(), 'by_basic_metric':defaultdict(set),
            'partial_pitch_metrics':defaultdict(set),
            'archive_metrics_missing_minutes':defaultdict(set),
            'with_starts_evidence':set(), 'with_incomplete_starts':set(),
            'prior_club_evidence':[],
        })
        for pid,rows in (events.get(season) or {}).items():
            if str(pid) not in expected or not isinstance(rows,list):continue
            for record in rows:
                if not isinstance(record,dict) or not isinstance(record.get('stats'),dict):
                    continue
                if not record['stats']:continue
                name=str(record.get('name') or '?')
                competition_id=record.get('id')
                key=(archive_competition_id(competition_id)
                     if competition_id not in (None, '') else 'unidentified · '+name)
                row=by_comp[key]
                row['names'].add(name)
                row['players'].add(str(pid))
                stats=record['stats']
                if record.get('advanced_partial_source')=='pitchapi_partial':
                    denominators=record.get('advanced_metric_minutes') or {}
                    for metric in record.get('advanced_metric_coverage') or {}:
                        if stats.get(metric) is not None and denominators.get(metric) is None:
                            row['archive_metrics_missing_minutes'][metric].add(str(pid))
                if record.get('prior_club_matches_loaded'):
                    evidence=record.get('prior_club_evidence') or {}
                    matches=stats.get('matches')
                    coverage=record.get('basic_metric_match_coverage') or {}
                    split=dict(evidence)
                    for metric in ('minutes','goals','assists'):
                        prior=evidence.get(metric)
                        total=stats.get(metric)
                        current=None
                        if (matches and matches==coverage.get(metric) and prior is not None
                                and total is not None and 0<=prior<=total):
                            current=total-prior
                        split['current_'+metric]=current
                    row['prior_club_evidence'].append(split)
                starts,minimum=stats.get('starts'),stats.get('starts_min')
                matches=stats.get('matches')
                verified_matches=stats.get('starts_verified_matches')
                if starts is not None or minimum is not None:
                    row['with_starts_evidence'].add(str(pid))
                if (starts is None or minimum is not None or matches is None
                        or (verified_matches is not None and verified_matches!=matches)):
                    row['with_incomplete_starts'].add(str(pid))
                available=[metric for metric in BASIC_STATS
                           if record['stats'].get(metric) is not None]
                for metric in available:
                    row['by_basic_metric'][metric].add(str(pid))
                for metric, observed in (record.get('basic_metric_match_coverage') or {}).items():
                    if observed < (record['stats'].get('matches') or 0):
                        if observed > 0:
                            row['partial_pitch_metrics'][metric].add(str(pid))
                        if isinstance(season_index.get(str(pid)),dict):
                            index_gaps[metric].add(str(pid))
                if len(available)==len(BASIC_STATS):
                    row['with_full_basic_row'].add(str(pid))
                if available:
                    row['with_basic_stats'].add(str(pid))
                    # Snapshot timestamps and dates for advanced metrics describe
                    # different observations.
                    match_day = record.get('last_match_date')
                    if isinstance(match_day, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}', match_day):
                        try:
                            datetime.strptime(match_day, '%Y-%m-%d')
                        except ValueError:
                            pass
                        else:
                            row['with_dated_basic_stats'].add(str(pid))
                if float(record['stats'].get('minutes') or 0)>0:
                    row['with_minutes'].add(str(pid))
                row['sources'][str(record.get('source') or 'unknown')]+=1
        competitions[season]={key:{
            'observed_names':sorted(val['names']),
            'players':len(val['players']),
            'with_minutes':len(val['with_minutes']),
            'with_basic_stats':len(val['with_basic_stats']),
            'starts_coverage':{
                'complete_for_recorded_matches':len(val['with_starts_evidence']-val['with_incomplete_starts']),
                'lower_bound_only':len(val['with_starts_evidence']&val['with_incomplete_starts']),
                'unknown':len(val['players']-val['with_starts_evidence']),
            },
            'with_all_basic_stats_in_one_row':len(val['with_full_basic_row']),
            'profiles_by_basic_metric':{
                metric:len(val['by_basic_metric'][metric]) for metric in BASIC_STATS},
            'profiles_with_partial_pitch_match_coverage':{
                metric:len(ids) for metric,ids in sorted(val['partial_pitch_metrics'].items())},
            'profiles_with_archive_pitch_metrics_missing_minutes':{
                metric:len(ids) for metric,ids in sorted(val['archive_metrics_missing_minutes'].items())},
            'with_basic_stats_and_last_match_date':len(val['with_dated_basic_stats']),
            'with_basic_stats_missing_last_match_date':len(
                val['with_basic_stats']-val['with_dated_basic_stats']),
            'source_rows':dict(val['sources'])}
            for key,val in sorted(by_comp.items())}
        for key,competition in by_comp.items():
            evidence=competition['prior_club_evidence']
            if evidence:
                minutes=[entry.get('minutes') for entry in evidence]
                missing=minutes.count(None)
                current=[entry['current_minutes'] for entry in evidence]
                missing_current=current.count(None)
                competitions[season][key]['prior_club_minute_coverage']={
                    'minutes':None if missing else round(sum(minutes),3),
                    'rows_missing_minutes':missing,
                    'current_club_minutes':None if missing_current else round(sum(current),3),
                    'rows_missing_current_club_minutes':missing_current,
                }
                scoring={}
                for metric in ('goals','assists'):
                    values=[entry.get(metric) for entry in evidence]
                    missing=values.count(None)
                    current_values=[entry['current_'+metric] for entry in evidence]
                    missing_current=current_values.count(None)
                    scoring[metric]={
                        'total':None if missing else sum(values),'rows_missing':missing,
                        'current_club_total':None if missing_current else sum(current_values),
                        'rows_missing_current_club_total':missing_current,
                    }
                competitions[season][key]['prior_club_scoring_coverage']=scoring
        index_match_gaps[season]={
            metric:{
                'index_profiles':len(affected),
                'index_profiles_with_450_minutes':sum(
                    (season_index[pid].get('minutes') or 0)>=450 for pid in affected),
            } for metric,affected in sorted(index_gaps.items())
        }

    current_row_gaps=Counter()
    current_match_missing=set()
    for year in ('2026/27','2026'):
        for pid,rows in (events.get(year) or {}).items():
            for row in rows or []:
                metrics=row.get('stats') or {}
                if float(metrics.get('minutes') or 0)>0 and metrics.get('matches') is None:
                    current_match_missing.add(str(pid))
                    current_row_gaps[str(row.get('source') or 'unknown')]+=1
    market=root.get('marketHistory5Y') or {}
    market_count=len(market)
    profile=root.get('profileCoverage') or {}
    photo_candidates={
      'api_football_id':sum(bool(p.get('apiPhoto')) for p in players),
      'wikimedia_commons_licensed':sum(bool(p.get('commonsPhoto')) for p in players),
      'sofascore_matched_id':sum(bool(p.get('sofaId')) for p in players),
      'premier_league_identity_candidate':sum(bool(str(p.get('id') or '').isdigit()) and
          p.get('league')=='Premier League' for p in players),
    }
    any_photo_candidate=sum(any((
      bool(p.get('apiPhoto')),bool(p.get('commonsPhoto')),
      bool(p.get('sofaId')),
      bool(str(p.get('id') or '').isdigit()) and p.get('league')=='Premier League'
    )) for p in players)
    def profiles_with_basic_stats(seasons):
        return {str(pid) for season in seasons
                for pid, rows in (events.get(season) or {}).items()
                if str(pid) in expected and isinstance(rows, list) and any(
                    isinstance(row, dict) and isinstance(row.get('stats'), dict)
                    and any(row['stats'].get(key) is not None for key in BASIC_STATS)
                    for row in rows)}

    current = profiles_with_basic_stats(('2026/27', '2026'))
    previous_only = profiles_with_basic_stats(('2025/26', '2025')) - current
    coverage_by_league = defaultdict(Counter)
    club_evidence_by_league = defaultdict(Counter)
    club_gaps_by_stat_coverage = defaultdict(Counter)
    opponent_coverage_by_league = defaultdict(Counter)
    opponent_records = root.get('opponentStrengthByPlayer') or {}
    opponent_minute_target = root.get('opponentStrengthFullWeightMinutes',FULL_WEIGHT_MINUTES)
    for player in players:
        pid = str(player['id'])
        league = str(player.get('league') or 'Unknown')
        opponent_minutes = (opponent_records.get(pid) or {}).get('minutes') or 0
        if opponent_minutes > 0:
            opponent_coverage_by_league[league]['with_evidence'] += 1
            if opponent_minutes >= opponent_minute_target:
                opponent_coverage_by_league[league]['at_full_weight'] += 1
        club_status = club_evidence_status(player,as_of)
        club_evidence_by_league[league][club_status] += 1
        if pid in current:
            stat_status = 'current'
        elif pid in previous_only:
            stat_status = 'previous_only'
        else:
            stat_status = 'neither'
        coverage_by_league[league][stat_status] += 1
        if club_status != 'recent':
            club_gaps_by_stat_coverage[league][stat_status] += 1
    # Explicit role/contract/stat coverage: an archived observation is not
    # proof of a current-season appearance, current team or current contract.
    new=[p for p in players if p.get('origin')=='transfermarkt_archived_2026']
    # Every additional public profile must contain at least one real,
    # positive-minute season row with a dated, named provider.
    def recorded_archival_matches(p):
        pid=str(p['id'])
        # Player identity is stable across transfers between calendar-year and
        # European-season leagues. Their legitimate archived matches may use
        # either date convention, irrespective of the CURRENT club's league.
        years=('2023','2024','2025','2026','2023/24','2024/25','2025/26')
        return any(isinstance(r,dict) and
            r.get('source')=='historical_appearances' and
            (r.get('stats') or {}).get('matches',0)>0 and
            (r.get('stats') or {}).get('minutes',0)>0 and
            r.get('source_as_of')
            for yr in years for r in (events.get(yr) or {}).get(pid,[]))
    source_backed={str(p['id']) for p in new if recorded_archival_matches(p)}
    if len(source_backed)!=len(new):
        bad=[str(p['id']) for p in new if str(p['id']) not in source_backed]
        # Leave this QA gate strict; explain exactly why the importer lost rows.
        cache_path=ROOT/'data'/'catalog_expansion.json'
        try:cache=json.loads(cache_path.read_text(encoding='utf-8'))
        except (OSError,ValueError):cache={}
        diagnostics={}
        for pid in bad[:3]:
            person=next(p for p in new if str(p['id'])==pid)
            site_rows={year:[(r.get('source'),(r.get('stats') or {}).get('matches'),
                              (r.get('stats') or {}).get('minutes')) for r in
                              (events.get(year) or {}).get(pid,[])] for year in
                       ('2023/24','2024/25','2025/26','2023','2024','2025')}
            cached_rows={year:[(r.get('source'),(r.get('stats') or {}).get('matches'),
                                (r.get('stats') or {}).get('minutes')) for r in
                                (items or {}).get(pid,[])] for year,items in
                         (cache.get('by_season') or {}).items() if pid in (items or {})}
            diagnostics[pid]={'league':person.get('league'),
                              'ref_season':person.get('archiveReferenceSeason'),
                              'site':site_rows,'cache':cached_rows}
        raise RuntimeError('Additional profiles missing verified archival match rows: '+
                           str(bad[:10])+'; diagnostics='+str(diagnostics))
    evidence_counts=Counter(p.get('archiveStatEvidence') or 'unknown' for p in new)
    contract_labels=Counter('current' if p.get('contractUntilCurrent') or p.get('contractThroughYear')
        else 'archival' if p.get('contractUntilArchive') else 'not_confirmed' for p in players)

    def index_minutes(p,seasons):
        pid=str(p['id'])
        return sum(max(0,float((index.get(season) or {}).get(pid,{}).get('minutes') or 0))
                   for season in seasons)
    current_seasons=lambda p: ('2026',) if p.get('league') in ('MLS','Brasileirão','Argentine Primera División','Eliteserien','Allsvenskan','J1 League','K League 1') else ('2026/27',)
    archive_seasons=lambda p: ('2025',) if p.get('league') in ('MLS','Brasileirão','Argentine Primera División','Eliteserien','Allsvenskan','J1 League','K League 1') else ('2025/26',)
    previous_index={str(p['id']) for p in players if
                    index_minutes(p,archive_seasons(p))>=450}
    current_index={str(p['id']) for p in players if
                   index_minutes(p,current_seasons(p))>=450}
    archives={str(p['id']) for p in players if p.get('contractUntilArchive')}
    current_contracts={str(p['id']) for p in players if
        p.get('contractUntilCurrent') or p.get('contractThroughYear')}
    with_market={str(p['id']) for p in players if
                 p.get('marketValueArchiveEUR') is not None or
                 (market.get(str(p['id'])) or [])}
    age_today=datetime.now(timezone.utc).date()
    def valid_youth(p):
        try:
            birth=datetime.strptime(str(p['birth']), '%Y-%m-%d').date()
            age=age_today.year-birth.year-((age_today.month,age_today.day)<
                 (birth.month,birth.day))
            return 16<=age<=23
        except (ValueError,KeyError,TypeError):
            return False
    archive_candidates=[p for p in new if valid_youth(p) and
        str(p['id']) in previous_index and p.get('marketValueArchiveEUR') is not None and
        0<float(p['marketValueArchiveEUR'])<=15_000_000]
    result={
      'built_at_utc':root.get('siteBuiltAtUTC') or now.isoformat(timespec='seconds'),
      'source':'TransferLab built site: embedded, provider-backed player statistics',
      'players_total':len(players),
      'seasons':seasons,
      'leagues':{key:{'players':v['players'],'seasons':dict(v['seasons'])}
                 for key,v in sorted(leagues.items())},
      'profiles':profile,
      'club_evidence_coverage':{
          'as_of':as_of.isoformat(),
          'recent_max_age_days':DEFAULT_CLUB_MAX_AGE_DAYS,
          'recent_max_age_days_by_source':{MATCH_CLUB_SOURCE:MATCH_CLUB_MAX_AGE_DAYS},
          'by_catalog_league':{
              league:{status:counts[status] for status in
                      ('recent','stale','future_dated','without_dated_source')}
              for league,counts in sorted(club_evidence_by_league.items())
          },
          'without_recent_evidence_by_catalog_league_and_stat_coverage':{
              league:{status:club_gaps_by_stat_coverage[league][status]
                      for status in STAT_COVERAGE_STATES}
              for league in sorted(club_evidence_by_league)
          },
      },
      'expansion':{
          'archived_profiles_added':len(new),
          'all_added_profiles_have_dated_real_match_stats':len(source_backed)==len(new),
          'added_with_actual_match_stats':len(source_backed),
          'evidence_tiers':dict(evidence_counts),
          'added_with_archival_contract':sum(bool(p.get('contractUntilArchive')) for p in new),
          'added_without_known_contract':sum(not bool(p.get('contractUntilArchive') or
              p.get('contractUntilCurrent') or p.get('contractThroughYear')) for p in new),
          'new_profiles_with_previous_index_minutes_450':
             sum(str(p['id']) in previous_index for p in new),
          'new_profiles_with_current_index_minutes_450':
             sum(str(p['id']) in current_index for p in new),
          'new_profiles_with_archived_contract_date':
             sum(str(p['id']) in archives for p in new),
          'new_profiles_with_current_contract_evidence':
             sum(str(p['id']) in current_contracts for p in new),
          'new_profiles_with_market_archive':
             sum(str(p['id']) in with_market for p in new),
          'young_players_with_archived_market_under_15m_and_450_minutes':
             len(archive_candidates),
          'season_and_contract_note':'Archive 2025/26 does not verify November 2026 price, club, contract or current form'
      },
      'index_inputs':{
         'advanced_metrics_without_verified_minutes_by_season':{
             season:dict(Counter(
                 metric for pid,row in pool.items()
                 if str(pid) in expected and isinstance(row,dict)
                 for metric in INDEX_ADVANCED_METRICS
                 if metric in row and row[metric] is None
             )) for season,pool in sorted(index.items())
         } if root.get('indexAdvancedMetricMinutesRequired') else None,
         'opponent_strength_coverage':{
            'full_weight_minutes':opponent_minute_target,
            'by_catalog_league':{
                league:{level:opponent_coverage_by_league[league][level]
                        for level in ('with_evidence','at_full_weight')}
                for league in sorted(coverage_by_league)
            },
         },
         'profiles_with_pitch_match_gaps_by_season':index_match_gaps,
         'players_with_450_min_current':len(current_index),
         'players_with_450_min_previous':len(previous_index),
         'players_with_450_min_in_either':len(current_index|previous_index),
         'all_models_require_quality_check':'Minute evidence alone does not guarantee a non-proxy index'
      },
      'contract_evidence':{
         'per_player_status':dict(contract_labels),
         'all_profiles_have_explicit_display_state':True,
         'players_with_current_verified_contract':len(current_contracts),
         'players_with_only_archived_contract':
              len(archives-current_contracts),
         'players_without_record':len(expected-(archives|current_contracts)),
         'archived_expiries_are_not_current_verification':True
      },
      'photo_candidate_coverage':{
        'candidates_by_provider':photo_candidates,
        'players_with_id_backed_candidates':any_photo_candidate,
        'players_without_id_backed_candidates':len(players)-any_photo_candidate,
        'note':'These are portrait URL candidates, NOT confirmed loaded or licensed images. Generic verified photographs may be available for additional players.'
      },
      'catalog_stat_coverage':{
        'players_with_verified_current_season':len(current),
        'players_with_current_or_explicit_previous_season':len(current | previous_only),
        'players_with_neither':len(expected - current - previous_only),
        'by_catalog_league':{
            league:{status:counts[status] for status in STAT_COVERAGE_STATES}
            for league, counts in sorted(coverage_by_league.items())
        },
        'league_grouping_note':'Grouped by the profile league. Observations can come from either season format or a different league after a transfer.',
        'note':'Previous-season stats are labeled archive; missing current-season values are never replaced with zero.'
      },
      'competition_coverage':competitions,
      'five_year_market_values':{
        'players_with_actual_observations':market_count,
        'players_with_two_or_more':sum(len(v)>=2 for v in market.values()),
        'last_real_market_date':root.get('marketHistoryLastObserved'),
        'source':root.get('marketHistorySource'),
        'observations':sum(len(v) for v in market.values()),
      },
      'pitchapi':{
         'key_configured_on_last_successful_sync':root.get('pitchAPIKeyConfigured',False),
         'source_last_sync':root.get('pitchAPILastSync'),
         'players_by_season':root.get('pitchAPISeasonCoverage') or {},
         'backfill_incomplete':root.get('pitchAPIBackfillIncomplete',True),
         'rejected_start_flags':root.get('pitchRejectedStartFlags'),
         'rejected_fixture_team_rows':root.get('pitchRejectedFixtureTeamRows'),
         'fixtures_rejected_for_invalid_or_future_date':root.get('pitchRejectedFixtureDates'),
         'domestic_fixtures_rejected_for_season_date_mismatch':
             root.get('pitchRejectedDomesticSeasonDates'),
         'excluded_current_domestic_appearances_by_season_and_competition':
             root.get('pitchDomesticClubMismatchCoverage') or {},
         'recovered_prior_rpl_appearances':root.get('pitchRecoveredPriorRplAppearances'),
         'recovered_prior_domestic_appearances_by_season_and_competition':
             root.get('pitchRecoveredPriorDomesticAppearances') or {},
         'rejected_start_flags_by_season_and_competition':
             root.get('pitchRejectedStartFlagsByCompetition') or {},
         'errors':(root.get('pitchAPIErrors') or [])[:30],
      },
      'position_consistency':root.get('positionConsistency') or {},
      'current_appearance_count_gaps':{
         'players_with_minutes_but_no_exact_match_count':len(current_match_missing),
         'rows_by_source':dict(current_row_gaps),
         'display_policy':'Show verified minimum appearances (≥), never treat UEFA-only counts as a full-season total'
      },
      'interpretation':'Partial coverage is not zero appearances. A value is only supplied when its provider backed data exists.'
    }
    return result

def main():
    site=ROOT/'_site'/'index.html'
    output=ROOT/'_site'/'data'/'coverage.json'
    report=summarize(load_site(site))
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print('Three-season player coverage:',{s:(v['with_verified_player_stats'],
          v['with_minutes_for_index']) for s,v in report['seasons'].items()})
    print('Coverage report:',output)
    print('ADDED LEAGUES / PLAYER COUNTS:')
    for league,metrics in sorted(report['leagues'].items()):
        print('  '+league+': '+str(metrics['players']))
    print('EXPANSION AUDIT:',json.dumps(report['expansion'],ensure_ascii=False))
    print('CONTRACT AUDIT:',json.dumps(report['contract_evidence'],ensure_ascii=False))
    print('INDEX INPUT AUDIT:',json.dumps(report['index_inputs'],ensure_ascii=False))

if __name__=='__main__':
    sys.stdout.reconfigure(errors='backslashreplace')
    main()
