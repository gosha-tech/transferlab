#!/usr/bin/env python3
"""Export the built site's observations for local scouting, or a public census."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import timedelta
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from audit_coverage import load_site
from audit_player_stats import categorize
from beta_readiness import priority_coverage, read_priority_cohort
from catalog_expansion import LEAGUES
from player_competitions import archive_competition_id
from source_health import parse_day, read_json
from sync_pitchapi import norm
from transfer_history import load as load_transfer_snapshot
from tournaments_build import ADVANCED_METRICS, basic_metric_evidence, measured

ROOT = Path(__file__).resolve().parents[1]
VERSION = 1
SEASONS = ('2026/27', '2025/26', '2024/25', '2026', '2025', '2024')
BASIC = ('matches', 'minutes', 'goals', 'assists')
PREVIOUS_SEASON = {'2026/27': '2025/26', '2026': '2025'}
FIELDS = (*BASIC, 'starts', 'yellow_cards', 'red_cards', *ADVANCED_METRICS)
SOURCES = {
    'pitchapi_partial': ('https://pitchapi.dev/', 4),
    'asa_mls': ('https://www.americansocceranalysis.com/', 45),
    'pl_catalogue': ('https://github.com/oladeeayo/pl-catalogue', 7),
    'pl_catalogue_plus_pitch': ('https://github.com/oladeeayo/pl-catalogue', 4),
    'pl_catalogue_plus_official': ('https://github.com/oladeeayo/pl-catalogue', 4),
    'api_football_authenticated': ('https://www.api-football.com/documentation-v3', 4),
    'historical_appearances': ('https://github.com/dcaribou/transfermarkt-datasets', None),
    'thesportsdb_sample': ('https://www.thesportsdb.com/', 8),
}
SOURCE_TERMS = {
    'pitchapi_partial': 'https://pitchapi.dev/terms',
    'asa_mls': 'https://creativecommons.org/licenses/by-sa/4.0/',
    'pl_catalogue': 'https://github.com/oladeeayo/pl-catalogue',
    'api_football_authenticated': 'https://www.api-football.com/terms',
    'historical_appearances': 'https://github.com/dcaribou/transfermarkt-datasets',
}
METRIC_DEFINITIONS = {
    'matches': 'Provider-recorded appearances for this competition and season',
    'minutes': 'Minutes played in the observation',
    'goals': 'Goals recorded by this provider, including penalties where counted by the provider',
    'assists': 'Assists attributed under this provider’s definition',
    'starts': 'Verified starts where the source has a total, separate from appearances',
    'yellow_cards': 'Yellow cards recorded by the provider',
    'red_cards': 'Red cards recorded by the provider',
    'xg': 'Provider expected goals, including penalties if supplied by the provider',
    'xa': 'Provider expected assists',
    'npxg': 'Provider non-penalty expected goals when given as a separate metric',
    'shots': 'Total shot attempts as defined by the provider',
    'shots_on_target': 'Provider shots on target',
    'key_passes': 'Provider key passes, or chances created for pl_catalogue',
    'passes': 'Total passes as defined by the provider',
    'tackles': 'Provider tackles',
    'interceptions': 'Provider interceptions',
    'dribbles': 'Successful dribbles for PitchAPI and API-Football',
    'recoveries': 'Provider ball recoveries',
    'clearances': 'Provider clearances',
    'blocks': 'Provider blocks',
    'touches': 'Provider touches',
    'progressive_passes': 'Provider progressive passes where explicitly supplied',
    'progressive_carries': 'Provider progressive carries where explicitly supplied',
}


def encode(value):
    return (json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
            + '\n').encode('utf-8')


def registry_fingerprint(players):
    identities = sorted((str(player['id']), norm(player['name']), str(player.get('birth') or '')[:10])
                        for player in players)
    return sha256(encode(identities)).hexdigest()


def latest_forecasts(data, as_of):
    forecasts = {}
    for snapshot in sorted(data.get('snapshots') or (), key=lambda s: s.get('as_of') or ''):
        timestamp = parse_day(snapshot.get('as_of'))
        if timestamp is None or timestamp.date() > as_of.date() or not snapshot.get('model_version'):
            continue
        for pid, row in (snapshot.get('forecasts') or {}).items():
            eur_m = row.get('eur_m')
            if measured(eur_m) and 0 < eur_m <= 500 and row.get('club'):
                forecasts[pid] = {'eur_m': eur_m, 'as_of': snapshot['as_of'],
                                  'model_version': snapshot['model_version'],
                                  'model_commit': snapshot.get('model_commit') or None,
                                  'club_as_of': row['club'], 'index': row.get('index'),
                                  'evidence_as_of': row.get('evidence_as_of'),
                                  'index_confidence': row.get('index_confidence'),
                                  'status': 'dated_model_observation'}
    return forecasts


def observed_scoring_sources(row, values, source, as_observed):
    scoring = {}
    for metric in ('goals', 'assists'):
        if metric not in values:
            continue
        override = (row.get('basic_metric_provenance') or {}).get(metric) or {}
        provider = (override.get('source') or 'unknown') if override else source
        minutes, lower_bound = basic_metric_evidence((row,), metric)
        definition = METRIC_DEFINITIONS[metric]
        if metric == 'assists' and provider == 'asa_mls':
            definition = 'Primary assists attributed by American Soccer Analysis'
        scoring[metric] = {
            'source': provider,
            'as_of': override.get('as_of') if override else as_observed,
            'source_url': (None if override else row.get('source_url')) or SOURCES.get(provider, (None, None))[0],
            'terms_url': SOURCE_TERMS.get(provider),
            'definition': definition,
            'minimum_observed': lower_bound or override.get('minimum_observed') is True,
            'minutes_measured': minutes or None,
        }
    return scoring


def observed_row(row, season, as_of):
    stat = row.get('stats') or {}
    source = row.get('source') or 'unknown'
    url, freshness_days = SOURCES.get(source, (None, None))
    as_observed = row.get('source_as_of') or row.get('as_of')
    captured = parse_day(row.get('last_match_date') or as_observed)
    archive = source == 'historical_appearances'
    if archive or season not in ('2026/27', '2026'):
        freshness = 'historical'
    elif captured is None or captured.date() > as_of.date() or freshness_days is None:
        freshness = 'unknown'
    else:
        freshness = 'stale' if as_of-captured > timedelta(days=freshness_days) else 'recent'

    values = {key: stat[key] for key in FIELDS if measured(stat.get(key)) and stat[key] >= 0}
    matches = values.get('matches')
    minutes = values.get('minutes')
    basic_match_coverage = row.get('basic_metric_match_coverage')
    starts = values.get('starts', stat.get('starts_min'))
    inconsistent = matches is not None and (
        (measured(starts) and starts > matches) or (minutes is not None and minutes > 130*matches))
    provenance = {
        'source': source, 'source_url': row.get('source_url') or url,
        'as_of': as_observed, 'last_match_date': row.get('last_match_date'),
        'rights': 'noncommercial_source' if source == 'pl_catalogue' else 'verify_for_reuse',
        'terms_url': SOURCE_TERMS.get(source),
    }
    scoring = observed_scoring_sources(row, values, source, as_observed)
    if source == 'asa_mls':
        provenance.update({'rights': 'cc_by_sa_4_0', 'attribution': 'American Soccer Analysis'})
        if 'assists' in scoring:
            provenance['assists_definition'] = scoring['assists']['definition']
    advanced = {}
    for key in ADVANCED_METRICS:
        if key not in values:
            continue
        minute_map = row.get('advanced_metric_minutes') or {}
        actual_source = source
        metric_as_of = as_observed
        if archive and key in minute_map and row.get('advanced_partial_source'):
            actual_source = row['advanced_partial_source']
            metric_as_of = row.get('advanced_as_of')
        if source in ('pl_catalogue_plus_pitch', 'pl_catalogue_plus_official'):
            if key in (row.get('pl_advanced_metrics') or ()):
                actual_source = 'pl_catalogue'
                metric_as_of = row.get('base_as_of')
            else:
                actual_source = 'pitchapi_partial'
        metric_source=(row.get('advanced_metric_provenance') or {}).get(key)
        if metric_source:
            actual_source=metric_source['source']
            metric_as_of=metric_source['as_of']
        denominator = minute_map.get(key)
        if key not in minute_map and source in ('pl_catalogue', 'api_football_authenticated'):
            denominator = minutes
        denominator = denominator if measured(denominator) and denominator > 0 else None
        advanced[key] = {
            'source': actual_source, 'as_of': metric_as_of,
            'source_url': SOURCES.get(actual_source, (provenance['source_url'], None))[0],
            'terms_url': SOURCE_TERMS.get(actual_source),
            'minutes_measured': denominator,
            'matches_measured': (row.get('advanced_metric_coverage') or {}).get(key),
            'per90': round(90*values[key]/denominator, 4) if denominator else None,
        }
    return {
        'competition_id': str(row['id']), 'competition': row.get('name'),
        'provenance': provenance, 'freshness': freshness, 'values': values, 'advanced': advanced,
        'basic_metric_provenance': scoring,
        'basic_metric_match_coverage': basic_match_coverage,
        'season_total_complete': (row.get('is_complete') is True and has_aligned_basics({
            'values': values, 'reported_appearance_count_consistent': not inconsistent,
            'basic_metric_match_coverage': basic_match_coverage,
        })),
        'reported_appearance_count_consistent': None if matches is None else not inconsistent,
        'starts_lower_bound': stat.get('starts_min'),
    }


def export_players(root, forecasts, as_of):
    market_history = root.get('marketHistory5Y') or {}
    for player in root['players']:
        pid = str(player['id'])
        rows = {
            season: [observed_row(row, season, as_of)
                     for row in root['liveTournamentStats'].get(season, {}).get(pid, ())]
            for season in SEASONS
        }
        current, coverage_status, _ = categorize(player, root['liveIndexStats'])
        history = market_history.get(pid) or []
        archival_market = None
        for date, eur_m in reversed(history):
            timestamp = parse_day(date)
            if timestamp and timestamp.date() <= as_of.date() and measured(eur_m) and eur_m > 0:
                archival_market = {
                    'eur_m': eur_m, 'as_of': date, 'source': root.get('marketHistorySource'),
                    'source_url': SOURCE_TERMS['historical_appearances'],
                    'rights': 'verify_for_reuse',
                }
                break
        photo = None
        if all(player.get(key) for key in (
            'commonsPhoto', 'commonsLicense', 'commonsLicenseUrl', 'commonsSourcePage'
        )):
            photo = {
                'url': player['commonsPhoto'], 'source_url': player['commonsSourcePage'],
                'license': player['commonsLicense'], 'license_url': player['commonsLicenseUrl'],
                'artist': player.get('commonsArtist'), 'source': 'Wikimedia Commons',
                'captured_on': player.get('commonsPhotoTakenOn'),
                'context': player.get('commonsPhotoContext'),
                'current_club_and_game_action_verified': None,
            }
        yield {
            'player_id': pid, 'name': player['name'],
            'club': {'name': player.get('team'), 'league': player.get('league'),
                     'source': player.get('clubSource'),
                     'as_of': player.get('clubSourceAsOf'),
                     'archive_as_of': player.get('teamArchiveAsOf') or player.get('archive_as_of')},
            'position': player.get('pos'), 'role': player.get('scoutRole'),
            'registration_evidence': player.get('registrationEvidence'),
            'position_as_of': player.get('positionAsOf'),
            'position_source': player.get('position_source'),
            'position_verified': player.get('positionVerified') is True,
            'birth_date': player.get('birth'),
            'birth_source': player.get('birthSource'),
            'contract': {'current_until': player.get('contractUntilCurrent')
                         or player.get('contractTermLabel') or player.get('contractThroughYear'),
                         'current_source': player.get('contractSource'),
                         'term_source': player.get('contractTermSource'),
                         'current_as_of': player.get('contractSourceAsOf'),
                         'announced_on': player.get('contractSourcePublishedOn'),
                         'precision': player.get('contractPrecision'),
                         'archive_until': player.get('contractUntilArchive'),
                         'archive_as_of': player.get('contractArchiveAsOf')},
            'current_season': current, 'coverage_status': coverage_status,
            'seasons': rows, 'model_valuation': forecasts.get(pid),
            'independent_market_value': root.get('hiddenGemsMarket', {}).get(pid),
            'archival_market_observation': archival_market,
            'photo': photo,
        }


def has_aligned_basics(row):
    values = row['values']
    coverage = row.get('basic_metric_match_coverage')
    return (row['reported_appearance_count_consistent']
            and all(key in values for key in BASIC)
            and values['matches'] > 0 and values['minutes'] > 0
            and all(values[key] % 1 == 0 for key in ('matches', 'goals', 'assists'))
            and (coverage is None or (isinstance(coverage, dict) and all(
                type(coverage.get(key)) is int and coverage[key] == values['matches']
                for key in BASIC if key != 'matches'))))


def has_dated_basics(rows, as_of, *, recent_only=False, complete_only=False,
                     explicit_match_coverage=False):
    for row in rows:
        if recent_only and row['freshness'] != 'recent':
            continue
        if complete_only and not row['season_total_complete']:
            continue
        if explicit_match_coverage and row.get('basic_metric_match_coverage') is None:
            continue
        provenance = row['provenance']
        if provenance['source'] not in SOURCES or not has_aligned_basics(row):
            continue
        snapshot_day = parse_day(provenance['as_of'])
        if snapshot_day is not None and snapshot_day.date() > as_of.date():
            continue
        day = parse_day(provenance['last_match_date'] or provenance['as_of'])
        if day is not None and day.date() <= as_of.date():
            return True
    return False


def census(root, records, as_of):
    seasons = {season: Counter(dict.fromkeys(FIELDS, 0)) for season in SEASONS}
    current_fields = Counter(dict.fromkeys(FIELDS, 0))
    positions = defaultdict(Counter)
    leagues = defaultdict(Counter)
    league_season_fields = defaultdict(lambda: {season: Counter(dict.fromkeys(FIELDS, 0)) for season in SEASONS})
    competition_samples = {season: defaultdict(Counter) for season in SEASONS}
    statuses = Counter(dict.fromkeys(
        ('current_basics', 'current_partial', 'archival_only', 'no_measured_minutes'), 0))
    profile_fields = Counter(dict.fromkeys(
        ('position', 'verified_position', 'position_verified_last_45_days', 'club_with_source',
         'club_verified_last_45_days', 'verified_loan', 'verified_loan_return',
         'verified_permanent_transfer', 'current_contract', 'current_contract_dated_source',
         'current_contract_source_last_45_days', 'archival_contract',
         'licensed_photo', 'dated_model_valuation', 'dated_model_valuation_with_index',
         'dated_model_valuation_with_recent_evidence_at_forecast', 'rights_reviewed_independent_market',
         'dated_archival_market',
         'both_valuation_inputs'), 0))
    priority_profile_fields = profile_fields.copy()
    current_player_freshness = Counter(dict.fromkeys(('recent', 'stale', 'unknown', 'missing'), 0))
    cohort = read_priority_cohort()
    priority_ids = set(cohort or ())
    evidence = {group: Counter(dict.fromkeys((
        'players', 'current_dated_basics', 'previous_dated_basics', 'previous_dated_complete_totals',
        'previous_dated_complete_totals_with_recent_current_stats_and_club',
        'both_seasons_dated_basics', 'recent_current_club',
        'both_seasons_dated_basics_and_recent_current_club', 'current_recent_basics',
        'current_recent_basics_with_explicit_match_coverage',
        'current_recent_explicit_coverage_with_previous_basics_and_recent_club',
        'previous_dated_basics_with_explicit_match_coverage',
        'both_seasons_explicit_match_coverage_with_recent_current_stats_and_club',
        'current_recent_basics_and_previous_dated_basics_and_recent_current_club'), 0))
        for group in ('catalog', 'fixed_priority')}
    league_evidence = {
        league: {group: counts.copy() for group, counts in evidence.items()}
        for league in ('Greek Super League', 'Belgian Pro League', 'Danish Superliga',
                       'Scottish Premiership', 'Russian Premier League', 'Ukrainian Premier League')
    }
    domestic_ids = {league: 'tm-' + code for code, league in LEAGUES.items()
                    if league in league_evidence}
    for groups in league_evidence.values():
        for counts in groups.values():
            counts.update({'current_domestic_dated_basics': 0, 'previous_domestic_dated_basics': 0,
                           'current_domestic_recent_basics': 0, 'current_domestic_dated_basics_without_recent': 0,
                           'current_domestic_without_dated_basics': 0,
                           'recent_domestic_basics_with_previous_domestic_basics_and_recent_club': 0})
    def recent(value):
        day=parse_day(value)
        return day is not None and 0<=(as_of.date()-day.date()).days<=45

    for record in records:
        league = record['club']['league'] or 'Unknown'
        current = record['seasons'][record['current_season']]
        current_source_rows = [r for r in current if r['freshness'] != 'historical']
        one_aligned_competition = any(has_aligned_basics(row) for row in current_source_rows)
        current_basics = has_dated_basics(current_source_rows, as_of)
        recent_basics = has_dated_basics(current_source_rows, as_of, recent_only=True)
        recent_explicit = has_dated_basics(current_source_rows, as_of, recent_only=True,
                                          explicit_match_coverage=True)
        previous_rows = record['seasons'][PREVIOUS_SEASON[record['current_season']]]
        previous_basics = has_dated_basics(previous_rows, as_of)
        previous_explicit = has_dated_basics(previous_rows, as_of, explicit_match_coverage=True)
        previous_complete = has_dated_basics(previous_rows, as_of, complete_only=True)
        club = record['club']
        recent_club = bool(club['name'] and club['source'] and recent(club['as_of']))
        observed_evidence = [key for key, present in {
            'players': True,
            'current_dated_basics': current_basics,
            'current_recent_basics': recent_basics,
            'current_recent_basics_with_explicit_match_coverage': recent_explicit,
            'current_recent_explicit_coverage_with_previous_basics_and_recent_club': (
                recent_explicit and previous_basics and recent_club),
            'previous_dated_basics': previous_basics,
            'previous_dated_basics_with_explicit_match_coverage': previous_explicit,
            'both_seasons_explicit_match_coverage_with_recent_current_stats_and_club': (
                recent_explicit and previous_explicit and recent_club),
            'previous_dated_complete_totals': previous_complete,
            'previous_dated_complete_totals_with_recent_current_stats_and_club': (
                previous_complete and recent_basics and recent_club),
            'both_seasons_dated_basics': current_basics and previous_basics,
            'recent_current_club': recent_club,
            'both_seasons_dated_basics_and_recent_current_club': current_basics and previous_basics and recent_club,
            'current_recent_basics_and_previous_dated_basics_and_recent_current_club': (
                recent_basics and previous_basics and recent_club),
        }.items() if present]
        evidence['catalog'].update(observed_evidence)
        if league in league_evidence:
            domestic_id = domestic_ids[league]
            current_domestic, previous_domestic = (
                [row for row in rows if archive_competition_id(row['competition_id']) == domestic_id]
                for rows in (current_source_rows, previous_rows)
            )
            previous_domestic_basics = has_dated_basics(previous_domestic, as_of)
            current_domestic_basics = has_dated_basics(current_domestic, as_of)
            recent_domestic_basics = has_dated_basics(current_domestic, as_of, recent_only=True)
            domestic_evidence = [key for key, present in {
                'current_domestic_dated_basics': current_domestic_basics,
                'current_domestic_recent_basics': recent_domestic_basics,
                'current_domestic_dated_basics_without_recent': current_domestic_basics and not recent_domestic_basics,
                'current_domestic_without_dated_basics': not current_domestic_basics,
                'previous_domestic_dated_basics': previous_domestic_basics,
                'recent_domestic_basics_with_previous_domestic_basics_and_recent_club': (
                    recent_club and previous_domestic_basics and recent_domestic_basics),
            }.items() if present]
            league_evidence[league]['catalog'].update(observed_evidence + domestic_evidence)
        if record['player_id'] in priority_ids:
            evidence['fixed_priority'].update(observed_evidence)
            if league in league_evidence:
                league_evidence[league]['fixed_priority'].update(observed_evidence + domestic_evidence)
        observed = {key for row in current_source_rows
                    for key in row['values']
                    if key != 'matches' or row['reported_appearance_count_consistent']}
        current_fields.update(observed)
        freshnesses = {row['freshness'] for row in current_source_rows if row['values']}
        current_player_freshness[next(
            (state for state in ('recent', 'stale', 'unknown') if state in freshnesses), 'missing'
        )] += 1
        status = record['coverage_status']
        statuses[status] += 1
        for group in (positions[record['position'] or 'Unknown'],
                      leagues[league]):
            group['players'] += 1
            group[status] += 1
            group['with_recent_row'] += any(r['freshness'] == 'recent' for r in current)
            group['with_basics_in_one_current_competition'] += one_aligned_competition
        for season, rows in record['seasons'].items():
            observed_in_season = {key for row in rows for key in row['values']
                                  if key != 'matches' or row['reported_appearance_count_consistent']}
            seasons[season].update(observed_in_season)
            league_season_fields[league][season].update(observed_in_season)
            by_competition = defaultdict(set)
            for row in rows:
                by_competition[row['competition_id']].update(
                    key for key in row['values'] if key!='matches' or row['reported_appearance_count_consistent'])
            for competition, fields in by_competition.items():
                if fields:
                    bucket=competition_samples[season][competition]
                    bucket['profiles_with_observations']+=1
                    bucket.update(fields)
        contract = record['contract']
        contract_day = parse_day(contract['current_as_of'])
        dated_contract = (contract['current_until'] and contract['current_source']
                          and contract_day is not None and contract_day.date() <= as_of.date())
        forecast = record['model_valuation'] or {}
        forecast_day = parse_day(forecast.get('as_of'))
        forecast_evidence_day = parse_day(forecast.get('evidence_as_of'))
        forecast_index = forecast.get('index')
        observed_profile_fields = [key for key, value in {
            'position': record['position'], 'club_with_source': record['club']['source'],
            'club_verified_last_45_days': record['club']['source'] and recent(record['club']['as_of']),
            'verified_position': record['position_verified'] and record['position_source'],
            'position_verified_last_45_days': record['position_verified'] and record['position_source']
                                              and recent(record['position_as_of']),
            'verified_loan': (record['registration_evidence'] or {}).get('status')=='on_loan',
            'verified_loan_return': (record['registration_evidence'] or {}).get('status')=='returned_from_loan',
            'verified_permanent_transfer': (record['registration_evidence'] or {}).get('status')=='permanent_transfer',
            'current_contract': contract['current_until'],
            'current_contract_dated_source': dated_contract,
            'current_contract_source_last_45_days': dated_contract and recent(contract['current_as_of']),
            'archival_contract': contract['archive_until'],
            'licensed_photo': record['photo'], 'dated_model_valuation': record['model_valuation'],
            'dated_model_valuation_with_index': measured(forecast_index) and 0 <= forecast_index <= 100,
            'dated_model_valuation_with_recent_evidence_at_forecast': (
                forecast_day and forecast_evidence_day
                and 0 <= (forecast_day.date() - forecast_evidence_day.date()).days <= 45),
            'rights_reviewed_independent_market': record['independent_market_value'],
            'dated_archival_market': record['archival_market_observation'],
            'both_valuation_inputs': record['model_valuation'] and record['independent_market_value'],
        }.items() if value]
        profile_fields.update(observed_profile_fields)
        if record['player_id'] in priority_ids:
            priority_profile_fields.update(observed_profile_fields)
    priority = priority_coverage(root, cohort_ids=cohort)
    names_and_birthdays = Counter((norm(p['name']), p['birth_date'])
                                 for p in records if p['birth_date'])
    return {
        'schema_version': VERSION, 'as_of': as_of.date().isoformat(),
        'players': len(records), 'population': 'All unique player IDs in the built website',
        'possible_duplicate_name_birth_groups': sum(n > 1 for n in names_and_birthdays.values()),
        'priority_current_basics': {key: priority[key] for key in (
            'priority_count', 'current_verified', 'current_verified_pct', 'method')},
        'two_season_evidence': {
            'catalog': dict(evidence['catalog']),
            'fixed_priority': dict(evidence['fixed_priority']) if cohort is not None else None,
        },
        'two_season_evidence_by_priority_league': {
            league: {'catalog': dict(groups['catalog']),
                     'fixed_priority': dict(groups['fixed_priority']) if cohort is not None else None}
            for league, groups in league_evidence.items()
        },
        'current_status': dict(statuses), 'current_players_by_field': dict(current_fields),
        'with_basics_in_one_current_competition': sum(
            group['with_basics_in_one_current_competition'] for group in leagues.values()),
        'current_player_freshness': dict(current_player_freshness),
        'all_roster_players_by_season_and_field': dict(seasons),
        'profile_fields': dict(profile_fields),
        'priority_profile_fields': dict(priority_profile_fields) if cohort is not None else None,
        'current_by_position': dict(positions), 'current_by_league': dict(leagues),
        'season_fields_by_profile_league': {
            league: {'profiles': leagues[league]['players'], 'seasons': seasons}
            for league, seasons in sorted(league_season_fields.items())
        },
        'season_fields_by_competition': competition_samples,
        'pitch_corrected_fixtures': root.get('pitchCompetitionCorrections', {}),
        'pitch_match_minutes_coverage': root.get('pitchAPIMinutesCoverage', {}),
        'pitch_rejected_start_flags': root.get('pitchRejectedStartFlags', 0),
        'overlapping_competition_rows_reconciled': root.get('crossSourceCompetitionOverlaps', {}),
        'metric_definitions': METRIC_DEFINITIONS,
    }


def write_dataset(output, records, summary):
    output.mkdir(parents=True, exist_ok=True)
    grouped = defaultdict(dict)
    for record in records:
        pid = record['player_id']
        grouped[sha256(pid.encode('utf-8')).hexdigest()[:2]][pid] = record

    with TemporaryDirectory(dir=output) as temp:
        staging = Path(temp)/'shards'
        staging.mkdir()
        shards = {}
        for prefix, items in sorted(grouped.items()):
            content = encode(items)
            (staging/f'{prefix}.json').write_bytes(content)
            shards[prefix] = {'players': len(items), 'sha256': sha256(content).hexdigest()}
        dataset_id = sha256(encode(shards)).hexdigest()
        dest = output/dataset_id
        if not dest.exists():
            staging.rename(dest)
        manifest = {'schema_version': VERSION, 'dataset_id': dataset_id,
                    'as_of': summary['as_of'], 'players': len(records), 'shards': shards,
                    'metric_definitions': METRIC_DEFINITIONS,
                    'rights': 'local_research_only_review_source_rights_before_public_use'}
        pointer = Path(temp)/'index.json'
        pointer.write_bytes(encode(manifest))
        pointer.replace(output/'index.json')
    return dataset_id


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--site', type=Path, default=ROOT/'_site'/'index.html')
    parser.add_argument('--summary', type=Path)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--research', type=Path, help='Attach the optional local 11footy analysis')
    parser.add_argument('--api-research', type=Path, help='Attach verified local API-Football observations')
    args = parser.parse_args()
    if not (args.output or args.summary):
        parser.error('Use --output for local player records or --summary for aggregate coverage')
    if args.output and args.output.resolve().is_relative_to(args.site.resolve().parent):
        parser.error('Local scouting records must stay outside the website output')
    if (args.research or args.api_research) and not args.output:
        parser.error('Research inputs require a local --output')
    root = load_site(args.site)
    ids = [str(p['id']) for p in root['players']]
    if not ids or len(ids) != len(set(ids)) or not all(
        re.fullmatch(r'[A-Za-z0-9_-]{1,100}', pid) for pid in ids
    ):
        raise RuntimeError('Invalid or duplicate player IDs')
    as_of = parse_day(root.get('siteBuiltAtUTC'))
    if as_of is None:
        raise RuntimeError('Build timestamp missing')
    observations = load_transfer_snapshot(ROOT/'data'/'valuation_forecast_snapshots.json')
    forecasts = latest_forecasts(observations, as_of)
    records = list(export_players(root, forecasts, as_of))
    summary = census(root, records, as_of)
    summary['site_sha256'] = sha256(args.site.read_bytes()).hexdigest()
    if args.output:
        if args.research:
            research = read_json(args.research)
            source = research.get('source') or {}
            if (research.get('schema_version')!=1 or research.get('site_sha256')!=summary['site_sha256']
                or source.get('name')!='11footy'
                or source.get('use')!='local_noncommercial_research'):
                raise RuntimeError('The research input must match the build date and the local 11footy schema')
            provenance = {key:source[key] for key in
                          ('name','date','url','licence','licence_url','xg_definition','npxg_definition')}
            for record in records:
                seasons = research['players'].get(record['player_id'])
                if seasons:
                    record['noncommercial_research'] = {'source':provenance,'seasons':seasons}
        if args.api_research:
            research = read_json(args.api_research)
            source = research.get('source') or {}
            season = research.get('season')
            when = parse_day(research.get('as_of'))
            same_registry=research.get('registry_sha256')==registry_fingerprint(root['players'])
            if not same_registry and research.get('player_identity_sha256'):
                identities={str(p['id']):p for p in root['players']}
                proofs=research['player_identity_sha256']
                same_registry=all(pid in identities and proofs.get(pid)==registry_fingerprint([identities[pid]])
                                  for pid in research.get('players') or {})
            if (research.get('schema_version') != 1 or source.get('name') != 'API-Football'
                    or source.get('use') != 'local_historical_research' or not when or not season
                    or not same_registry):
                raise RuntimeError('API-Football research must match the current player registry')
            for record in records:
                player_rows = research['players'].get(record['player_id'])
                if player_rows:
                    record['api_football_research'] = {
                        'source': source, 'as_of': research['as_of'], 'season': season,
                        'source_site_sha256': research.get('site_sha256'), 'rows': player_rows,
                    }
        dataset_id = write_dataset(args.output, records, summary)
        print(f'Scouting dataset {dataset_id}, {len(records)} players')
    if args.summary:
        args.summary.parent.mkdir(parents=True, exist_ok=True)
        args.summary.write_bytes(encode(summary))
        print(f'Scouting coverage {args.summary}, {len(records)} players')


if __name__ == '__main__':
    main()
