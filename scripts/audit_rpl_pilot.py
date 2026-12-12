#!/usr/bin/env python3
"""Compare a local RPL match and squad sample with the existing catalog."""

import argparse
from collections import Counter, defaultdict
from datetime import date, datetime
import json
from math import isfinite
from pathlib import Path

from audit_coverage import load_site
from catalog_expansion import season_of
from roster_freshness import MATCH_CLUB_SOURCE, compare_catalog_match_evidence, current_membership_review
from scouting_export import registry_fingerprint
from sync_lineups import CONFIRMED_STARTS_SOURCE
from sync_pitchapi import normalize_snapshot, read_cache, team_norm
from tournaments_build import archive_competition_id

RPL = 'Russian Premier League'
BASIC_STATS = ('minutes', 'matches', 'goals', 'assists')
OVERLAP_METRICS = ('minutes', 'goals', 'assists', 'starts')


def valid_stat_value(metric, value, *, match_row):
    if type(value) not in (int, float):
        return False
    if metric == 'minutes':
        return (type(value) is int or isfinite(value)) and value >= 0 and (
            not match_row or value <= 130
        )
    if metric == 'starts':
        return type(value) is int and value in (0, 1)
    return value >= 0 and (type(value) is int or value.is_integer())


def validated_basic_stats(values, invalid_counts):
    if values is None:
        return {}
    if not isinstance(values,dict):
        raise ValueError('Invalid RPL match statistics object')
    verified = {}
    for metric in (*BASIC_STATS, 'starts'):
        value = values.get(metric)
        if value is None:
            continue
        if (type(value) is not int or value < 0
                or (metric == 'minutes' and value > 130)
                or (metric in ('matches', 'starts') and value > 1)):
            invalid_counts[metric] += 1
            continue
        verified[metric] = value
    return verified


def matches_both_teams(pilot_teams, cached_teams, shared_players):
    pairs = {(pilot_teams[pid], team) for pid in shared_players
             if pilot_teams[pid] for team in cached_teams[pid] if team}
    # A bijection between the two observed sides is required. Mismatched
    # assignments can leave two teams on each side but create extra pairs.
    return (len(pairs) == 2 and len({a for a, _ in pairs}) == 2
            and len({b for _, b in pairs}) == 2)


def reject_duplicate_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('Duplicate fields in the RPL pilot')
    return result


def covered_metric_match_day(record, metric):
    # The latest match dates this metric only when all loaded matches measured it.
    loaded = record.get('matches_loaded')
    coverage = (record.get('basic_metric_match_coverage') or {}).get(metric)
    if record.get('source') != 'pitchapi_partial' or not loaded or coverage != loaded:
        return ''
    return (record.get('last_match_date') or '')[:10]


def compare_squad_with_match_evidence(evidence, squad, club, league, catalog_day):
    if not evidence:
        return 'no_recent_match_evidence'
    if catalog_day > evidence['last_match']:
        return 'predates_catalog_evidence'
    observed = (team_norm(evidence['team']), evidence['league'])
    if observed == (squad, RPL):
        return 'supports_squad'
    if observed == (club, league):
        return 'supports_catalog'
    return 'supports_other_club'


def audit(site, pilot, cached_matches):
    if (pilot.get('schema_version'), pilot.get('source'), pilot.get('scope')) != (
        1, 'soccer_data', 'sampled_rpl_fixtures_and_team_squads'
    ):
        raise ValueError('Unexpected RPL pilot format')

    players = site['players']
    catalog = {str(player['id']): player for player in players}
    if len(catalog) != len(players):
        raise ValueError('Duplicate player IDs in the catalog')
    # The provider IDs in the pilot were resolved against this identity registry.
    if pilot.get('registry_sha256') != registry_fingerprint(players):
        raise ValueError('RPL pilot identity registry differs from the catalog; revalidate player bindings')
    provider_ids = {}
    for pid, entry in pilot['players'].items():
        provider_id = entry.get('provider_player_id')
        if isinstance(provider_id, str) and provider_id.strip():
            provider_ids[pid] = provider_id.strip()
    bindings = Counter(provider_ids.values())
    tournament_stats = site.get('liveTournamentStats') or {}
    pilot_day = datetime.fromisoformat(pilot['as_of']).date()
    build_stamp = site.get('clubEvidenceAsOf') or site.get('siteBuiltAtUTC')
    club_review_day = datetime.fromisoformat(build_stamp).date() if build_stamp else pilot_day
    membership, rejected_membership = current_membership_review(cached_matches, as_of=club_review_day)
    pilot_membership = (
        current_membership_review(cached_matches, as_of=pilot_day)[0]
        if club_review_day != pilot_day else membership
    )
    cached_fixture_players = defaultdict(list)
    for match in cached_matches.values():
        if match.get('league') != RPL or not match.get('season') or not match.get('date'):
            continue
        players_on_match = defaultdict(set)
        stats_on_match = defaultdict(list)
        for row in match.get('players') or []:
            if row.get('player_id'):
                pid = str(row['player_id'])
                players_on_match[pid].add(team_norm(row.get('team')))
                stats = row.get('stats') or {}
                comparison = {metric: stats.get(metric) for metric in OVERLAP_METRICS
                              if metric != 'starts'}
                starts = stats.get('starts')
                if (match.get('lineup_confirmed') is True
                        and row.get('starts_source') == CONFIRMED_STARTS_SOURCE):
                    comparison['starts'] = starts
                stats_on_match[pid].append(comparison)
        cached_fixture_players[(match['season'], match['date'][:10])].append(
            (players_on_match, stats_on_match)
        )
    report = Counter(matched_profiles=0, unmatched_profiles=0, duplicate_rows=0,
                     profiles_without_provider_id=0, profiles_with_conflicting_provider_id=0,
                     possible_cached_overlaps=0, additional_rows_on_overlapping_fixtures=0,
                     squad_club_matches=0,
                     squad_clubs_to_review=0, squad_clubs_unavailable=0)
    fixtures = {}
    pilot_fixture_players = defaultdict(dict)
    pending_rows = []
    invalid_base_metrics = Counter()
    retained_fixtures = set()
    rows_by_season = Counter()
    retained_metric_rows = defaultdict(Counter)
    latest_retained_match = defaultdict(dict)
    retained_profile_metrics = defaultdict(lambda: defaultdict(dict))
    overlap_metrics = {
        key: Counter(agree=0, disagree=0, missing=0, ambiguous_cache=0, invalid_cache=0,
                     missing_pilot_only=0, missing_cache_only=0, missing_both=0)
        for key in OVERLAP_METRICS
    }
    minute_differences = Counter()
    club_review = Counter(
        supports_squad=0, supports_catalog=0, supports_other_club=0,
        no_recent_match_evidence=0, predates_catalog_evidence=0,
    )
    pilot_club_review = club_review.copy()
    pilot_club_review['catalog_evidence_postdates_pilot'] = 0
    pilot_day_iso = pilot_day.isoformat()
    unavailable_match_evidence = Counter()
    catalog_match_evidence_replay = Counter(
        agrees=0, no_qualifying_cached_matches=0, club_or_league_differs=0,
        previous_match_date_missing=0, match_dates_differ=0,
    )
    expired_since_pilot = 0
    for pid, entry in pilot['players'].items():
        provider_id = provider_ids.get(pid)
        if provider_id is None:
            report['profiles_without_provider_id'] += 1
            continue
        if bindings[provider_id] > 1:
            report['profiles_with_conflicting_provider_id'] += 1
            continue
        if pid not in catalog:
            report['unmatched_profiles'] += 1
            continue
        report['matched_profiles'] += 1
        profile = catalog[pid]
        evidence = membership.get(pid)
        if profile.get('clubSource') == MATCH_CLUB_SOURCE:
            catalog_match_evidence_replay[compare_catalog_match_evidence(profile,evidence)] += 1
        squad = team_norm((entry.get('squad') or {}).get('club'))
        club = team_norm(profile.get('team'))
        if not squad or not club:
            report['squad_clubs_unavailable'] += 1
        elif squad == club and profile.get('league') == RPL:
            report['squad_club_matches'] += 1
        else:
            report['squad_clubs_to_review'] += 1
            catalog_date = str(profile.get('clubSourceAsOf') or '')[:10]
            league = profile.get('league')
            current_status = compare_squad_with_match_evidence(
                evidence, squad, club, league, catalog_date
            )
            club_review[current_status] += 1
            if catalog_date > pilot_day_iso:
                pilot_club_review['catalog_evidence_postdates_pilot'] += 1
            else:
                pilot_status = compare_squad_with_match_evidence(
                    pilot_membership.get(pid), squad, club, league, catalog_date
                )
                pilot_club_review[pilot_status] += 1
            if current_status == 'no_recent_match_evidence':
                reason = rejected_membership.get(pid, 'no_eligible_match')
                unavailable_match_evidence[reason] += 1
                if (club_review_day > pilot_day and pid in pilot_membership
                        and reason == 'latest_match_too_old'):
                    expired_since_pilot += 1

        appearances = {}
        for row in entry.get('appearances') or []:
            fixture = row['fixture_id']
            season = row['season']
            played_on = date.fromisoformat(row['played_on'])
            if played_on > pilot_day or season_of(played_on,'RU1') != season:
                raise ValueError('RPL match date is outside its season or after the pilot snapshot')
            day = played_on.isoformat()
            if not fixture or fixtures.setdefault(fixture, (season, day)) != (season, day):
                raise ValueError('Missing fixture ID or conflicting fixture metadata')
            if fixture in appearances:
                if appearances[fixture] != row:
                    raise ValueError('Conflicting player rows for the same fixture')
                report['duplicate_rows'] += 1
                continue
            appearances[fixture] = row
            pilot_fixture_players[fixture][pid] = row.get('team_id')
            values = validated_basic_stats(row.get('values'), invalid_base_metrics)
            pending_rows.append((fixture, pid, values))

    # A sparse cached lineup may share only one player ID. Keep the entire
    # possible overlap out of the independent coverage sample in that case too.
    overlapping_fixtures = set()
    overlaps_without_multiple_shared_players = 0
    confirmed_overlaps = {}
    confirmed_fixture_coverage = defaultdict(Counter)
    same_day_players = {}
    for fixture, players in pilot_fixture_players.items():
        candidates = []
        same_day_players[fixture] = set()
        for candidate, stats in cached_fixture_players.get(fixtures[fixture], ()):
            shared = players.keys() & candidate.keys()
            same_day_players[fixture].update(shared)
            if len(shared) >= 2:
                candidates.append((candidate, stats, shared))
        if not same_day_players[fixture]:
            continue
        overlapping_fixtures.add(fixture)
        if not candidates:
            overlaps_without_multiple_shared_players += 1
        if len(candidates) == 1:
            candidate, stats, shared = candidates[0]
            if matches_both_teams(players, candidate, shared):
                confirmed_overlaps[fixture] = stats
                season, _ = fixtures[fixture]
                counts = confirmed_fixture_coverage[season]
                cache_only = candidate.keys() - players.keys()
                # Count fixture-player pairs so repeat appearances remain distinct.
                counts.update({
                    'matched_fixtures': 1,
                    'player_rows_in_both': len(shared),
                    'player_rows_only_in_pilot': len(players.keys() - candidate.keys()),
                    'player_rows_only_in_cache_with_catalog_profile': len(cache_only & catalog.keys()),
                    'player_rows_only_in_cache_without_catalog_profile': len(cache_only - catalog.keys()),
                })
    for fixture, pid, values in pending_rows:
        # Same-day player overlap is sufficient for exclusion. Comparing stats
        # requires a unique fixture with evidence from both sides.
        if pid in same_day_players[fixture]:
            report['possible_cached_overlaps'] += 1
            cached_rows = confirmed_overlaps.get(fixture, {}).get(pid)
            if cached_rows:
                for key, counts in overlap_metrics.items():
                    cached_values = [stats[key] for stats in cached_rows
                                     if stats.get(key) is not None]
                    if any(not valid_stat_value(key, value, match_row=True) for value in cached_values):
                        counts['invalid_cache'] += 1
                    elif values.get(key) is None or not cached_values:
                        counts['missing'] += 1
                        if values.get(key) is None:
                            counts['missing_pilot_only' if cached_values else 'missing_both'] += 1
                        else:
                            counts['missing_cache_only'] += 1
                    elif len(set(cached_values)) > 1:
                        counts['ambiguous_cache'] += 1
                    elif values[key] in cached_values:
                        counts['agree'] += 1
                    else:
                        counts['disagree'] += 1
                        if key == 'minutes':
                            difference = values[key] - cached_values[0]
                            minute_differences[difference] += 1
            continue
        if fixture in overlapping_fixtures:
            report['additional_rows_on_overlapping_fixtures'] += 1
            continue
        season,day = fixtures[fixture]
        retained_fixtures.add(fixture)
        rows_by_season[season] += 1
        retained_metric_rows[season].update(values.keys())
        observed_metrics = values.keys() & set(BASIC_STATS)
        if observed_metrics:
            metric_days = retained_profile_metrics[season][pid]
            for metric in observed_metrics:
                metric_days[metric] = max(day, metric_days.get(metric, day))
            latest = latest_retained_match[season]
            latest[pid] = max(day, latest.get(pid, day))

    coverage = {}
    for season in sorted(rows_by_season):
        site_season = tournament_stats.get(season) or {}
        profiles = latest_retained_match[season]
        dates = Counter(catalog_earlier=0, catalog_same_day_or_later=0,
                        catalog_match_date_missing=0)
        metric_coverage = {
            metric: Counter(sampled_profiles=0, with_catalog_value=0, without_catalog_value=0,
                            profiles_with_invalid_catalog_value=0,
                            catalog_metric_date_missing=0, catalog_metric_earlier=0,
                            catalog_metric_same_day_or_later=0)
            for metric in BASIC_STATS
        }
        for pid, retained_day in profiles.items():
            records = [
                record for record in site_season.get(pid) or []
                if archive_competition_id(record.get('id')) == 'tm-RU1'
                and record.get('stats')
            ]
            # A profile can have league stats while missing a particular metric.
            for metric, sample_day in retained_profile_metrics[season][pid].items():
                counts = metric_coverage[metric]
                counts['sampled_profiles'] += 1
                reported = [record for record in records if record['stats'].get(metric) is not None]
                metric_records = [record for record in reported if
                                  valid_stat_value(metric, record['stats'][metric], match_row=False)]
                if len(metric_records) < len(reported):
                    counts['profiles_with_invalid_catalog_value'] += 1
                if not metric_records:
                    counts['without_catalog_value'] += 1
                    continue
                counts['with_catalog_value'] += 1
                metric_day = max(covered_metric_match_day(record, metric)
                                 for record in metric_records)
                if not metric_day:
                    counts['catalog_metric_date_missing'] += 1
                elif metric_day < sample_day:
                    counts['catalog_metric_earlier'] += 1
                else:
                    counts['catalog_metric_same_day_or_later'] += 1
            valid_records = [record for record in records if any(
                valid_stat_value(metric, record['stats'].get(metric), match_row=False)
                for metric in BASIC_STATS
            )]
            if not valid_records:
                continue
            # A snapshot date or an advanced-stat date does not date the basic stats.
            last_match = max((record.get('last_match_date') or '' for record in valid_records))
            if not last_match:
                dates['catalog_match_date_missing'] += 1
            elif last_match[:10] < retained_day:
                dates['catalog_earlier'] += 1
            else:
                dates['catalog_same_day_or_later'] += 1
        covered = dates.total()
        coverage[season] = {
            'sampled_profiles_with_basic_stats': len(profiles),
            'with_catalog_rpl_stats': covered,
            'without_catalog_rpl_stats': len(profiles) - covered,
            'catalog_value_coverage_by_metric': {
                metric: dict(counts) for metric, counts in metric_coverage.items()
            },
            'catalog_last_match_comparison': dict(dates),
        }

    return {
        'pilot_as_of': pilot['as_of'],
        'registry_identity_verified': True,
        'club_evidence_review_date': club_review_day.isoformat(),
        'catalog_match_evidence_replay': dict(catalog_match_evidence_replay),
        'squad_club_discrepancies_with_match_evidence_expired_since_pilot': expired_since_pilot,
        **report,
        'invalid_pilot_base_metrics': dict(sorted(invalid_base_metrics.items())),
        'possible_cached_fixture_overlaps': len(overlapping_fixtures),
        'possible_fixture_overlaps_without_multiple_shared_players': overlaps_without_multiple_shared_players,
        'unique_fixture_overlaps_matching_both_teams': len(confirmed_overlaps),
        'confirmed_fixture_player_coverage_by_season': {
            season: dict(counts) for season, counts in confirmed_fixture_coverage.items()
        },
        'confirmed_fixture_overlap_metric_comparison': {
            key: dict(counts) for key, counts in overlap_metrics.items()
        },
        'confirmed_fixture_minutes_difference_pilot_minus_cache': dict(minute_differences),
        'squad_club_review_by_recent_match_evidence': dict(club_review),
        'squad_club_review_by_match_evidence_at_pilot_date': dict(pilot_club_review),
        'squad_club_review_without_recent_match_evidence_by_reason': dict(unavailable_match_evidence),
        'sampled_fixtures_by_season': dict(Counter(season for season, _ in fixtures.values())),
        'retained_fixtures_by_season': dict(Counter(fixtures[key][0] for key in retained_fixtures)),
        'retained_rows_by_season': dict(rows_by_season),
        'retained_player_row_metric_coverage_by_season': {
            season: {
                metric: {
                    'rows_with_valid_value': retained_metric_rows[season][metric],
                    'rows_without_valid_value': total - retained_metric_rows[season][metric],
                }
                for metric in (*BASIC_STATS, 'starts')
            }
            for season, total in rows_by_season.items()
        },
        'retained_profile_coverage_by_season': coverage,
        'season_totals_supported': False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pilot', type=Path)
    parser.add_argument('--site', type=Path, default=Path('_site/index.html'))
    args = parser.parse_args()
    pilot = json.loads(args.pilot.read_text(encoding='utf-8-sig'),
                       object_pairs_hook=reject_duplicate_keys)
    cache = normalize_snapshot(read_cache())
    print(json.dumps(audit(load_site(args.site), pilot, cache.get('matches') or {}),
                     indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
