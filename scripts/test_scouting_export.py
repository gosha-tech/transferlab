#!/usr/bin/env python3
"""Exercise source attribution and check the export against the built cache."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from audit_coverage import load_site
from beta_readiness import read_priority_cohort
from scouting_export import (ROOT, census, export_players, has_dated_basics, latest_forecasts, observed_row,
                             write_dataset)
from source_health import parse_day
from transfer_history import load as load_forecasts


def main():
    now = datetime(2026, 12, 2, tzinfo=timezone.utc)
    example = {
        'id': 140, 'source': 'historical_appearances', 'source_as_of': '2026-06-29',
        'advanced_partial_source': 'pitchapi_partial', 'advanced_as_of': '2026-11-29',
        'stats': {'matches': 16, 'minutes': 1400, 'goals': 0, 'xg': 0.8, 'shots': 0, 'xa': 3},
        'advanced_metric_minutes': {'xg': 45, 'shots': 45, 'xa': None},
    }
    data = observed_row(example, '2025/26', now)
    assert data['freshness'] == 'historical' and data['values']['goals'] == 0
    assert 'assists' not in data['values'] and 'npxg' not in data['values']
    assert data['advanced']['xg']['minutes_measured'] == 45
    assert data['advanced']['xg']['source'] == 'pitchapi_partial'
    assert data['advanced']['xg']['per90'] == 1.6
    assert data['advanced']['shots']['per90'] == 0 and data['advanced']['xa']['per90'] is None
    complete = dict(example, stats=dict(example['stats'], assists=0))
    assert has_dated_basics([observed_row(complete, '2025/26', now)], now)
    for metric in ('matches', 'goals', 'assists'):
        fractional = dict(complete, stats={**complete['stats'], metric: 16.5})
        assert not has_dated_basics([observed_row(fractional, '2025/26', now)], now)
    assert not has_dated_basics([observed_row(complete, '2025/26', now)], now, complete_only=True)
    provider_total = dict(complete, is_complete=True)
    assert has_dated_basics([observed_row(provider_total, '2025/26', now)], now, complete_only=True)
    inconsistent_total = dict(provider_total, stats=dict(provider_total['stats'], matches=1))
    assert not has_dated_basics([observed_row(inconsistent_total, '2025/26', now)], now, complete_only=True)
    assert not has_dated_basics([data], now)
    future = dict(complete, source_as_of='2026-12-03')
    assert not has_dated_basics([observed_row(future, '2025/26', now)], now)
    future_snapshot = dict(future, last_match_date='2026-12-01')
    assert not has_dated_basics([observed_row(future_snapshot, '2025/26', now)], now)
    stale = observed_row(dict(complete, source='pitchapi_partial'), '2026/27', now)
    recent = observed_row(dict(complete, source='pitchapi_partial', source_as_of='2026-12-01'),
                          '2026/27', now)
    recent_partial = dict(recent, values=data['values'])
    assert has_dated_basics([stale, recent_partial], now)
    assert not has_dated_basics([stale, recent_partial], now, recent_only=True)
    assert has_dated_basics([recent], now, recent_only=True)
    full_sample = dict(provider_total, basic_metric_match_coverage={'minutes': 16, 'goals': 16, 'assists': 16})
    split_sample = dict(full_sample, basic_metric_match_coverage={'minutes': 16, 'goals': 16, 'assists': 15})
    assert has_dated_basics([observed_row(full_sample, '2025/26', now)], now, complete_only=True)
    split_row = observed_row(split_sample, '2025/26', now)
    assert split_row['values']['assists'] == 0 and split_row['basic_metric_match_coverage']['assists'] == 15
    assert not split_row['season_total_complete'] and not has_dated_basics([split_row], now)
    assert has_dated_basics([observed_row(full_sample, '2025/26', now)], now, explicit_match_coverage=True)
    assert not has_dated_basics([split_row], now, explicit_match_coverage=True)
    for malformed in ([], {'minutes': True, 'goals': 1, 'assists': 1}):
        single_match = dict(full_sample, basic_metric_match_coverage=malformed,
                            stats={'matches': 1, 'minutes': 90, 'goals': 0, 'assists': 0})
        assert not has_dated_basics([observed_row(single_match, '2025/26', now)], now)
    assert not has_dated_basics([recent], now, recent_only=True, explicit_match_coverage=True)
    assert observed_row(
        {'id': 39, 'source': 'pl_catalogue', 'as_of': '2026-11-06', 'is_complete': True,
         'stats': {'starts': 12, 'minutes': 1040}}, '2026/27', now
    )['season_total_complete'] is False
    assert not latest_forecasts({'snapshots': [{
        'as_of': '2026-12-03', 'model_version': 'test', 'forecasts': {'x': {'eur_m': 5, 'club': 'Y'}}
    }]}, now)

    root = load_site(ROOT/'_site'/'index.html')
    built = parse_day(root['siteBuiltAtUTC'])
    forecasts = latest_forecasts(load_forecasts(ROOT/'data'/'valuation_forecast_snapshots.json'), built)
    players = list(export_players(root, forecasts, built))
    assert len(players) == len(root['players']) == len({p['player_id'] for p in players})
    report = census(root, players, built)
    evidence = report['two_season_evidence']
    assert evidence['catalog']['players'] == len(players)
    assert evidence['fixed_priority']['players'] == 1000
    for group in evidence.values():
        assert group['previous_dated_basics_with_explicit_match_coverage'] <= group['previous_dated_basics']
        assert group['both_seasons_explicit_match_coverage_with_recent_current_stats_and_club'] <= min(
            group['previous_dated_basics_with_explicit_match_coverage'],
            group['current_recent_explicit_coverage_with_previous_basics_and_recent_club'])
        assert group['current_recent_basics_with_explicit_match_coverage'] <= group['current_recent_basics']
        assert group['current_recent_explicit_coverage_with_previous_basics_and_recent_club'] <= min(
            group['current_recent_basics_with_explicit_match_coverage'],
            group['current_recent_basics_and_previous_dated_basics_and_recent_current_club'])
        assert group['previous_dated_complete_totals'] <= group['previous_dated_basics']
        assert group['previous_dated_complete_totals_with_recent_current_stats_and_club'] <= min(
            group['previous_dated_complete_totals'],
            group['current_recent_basics_and_previous_dated_basics_and_recent_current_club'])
        assert group['current_recent_basics'] <= group['current_dated_basics']
        assert group['current_recent_basics_and_previous_dated_basics_and_recent_current_club'] <= min(
            group['current_recent_basics'], group['both_seasons_dated_basics_and_recent_current_club'])
        assert group['both_seasons_dated_basics_and_recent_current_club'] <= min(
            group['both_seasons_dated_basics'], group['recent_current_club'])
        assert group['both_seasons_dated_basics'] <= min(
            group['current_dated_basics'], group['previous_dated_basics'])
    assert sum(report['current_status'].values()) == len(players)
    assert sum(report['current_player_freshness'].values()) == len(players)
    assert report['profile_fields']['rights_reviewed_independent_market'] == len(root['hiddenGemsMarket'])
    priority_fields = report['priority_profile_fields']
    assert priority_fields.keys() == report['profile_fields'].keys()
    assert all(count <= min(1000, report['profile_fields'][key])
               for key, count in priority_fields.items())
    priority_ids = set(read_priority_cohort())
    priority_players = [p for p in players if p['player_id'] in priority_ids]
    for fields, population in ((report['profile_fields'], players),
                               (priority_fields, priority_players)):
        saved = [p['model_valuation'] for p in population if p['model_valuation']]
        assert fields['dated_model_valuation'] == len(saved)
        assert fields['dated_model_valuation_with_index'] == sum(
            type(row['index']) in (int, float) and 0 <= row['index'] <= 100 for row in saved)
        ages_at_forecast = [(parse_day(row['as_of']).date() - day.date()).days
                            for row in saved if (day := parse_day(row['evidence_as_of']))]
        assert fields['dated_model_valuation_with_recent_evidence_at_forecast'] == sum(
            0 <= age <= 45 for age in ages_at_forecast)
        ages = []
        for player in population:
            contract = player['contract']
            day = parse_day(contract['current_as_of'])
            if contract['current_until'] and contract['current_source'] and day:
                ages.append((built.date() - day.date()).days)
        assert fields['current_contract_dated_source'] == sum(age >= 0 for age in ages)
        assert fields['current_contract_source_last_45_days'] == sum(0 <= age <= 45 for age in ages)
    for field, export_key in (
        ('licensed_photo', 'photo'), ('dated_archival_market', 'archival_market_observation'),
        ('rights_reviewed_independent_market', 'independent_market_value'),
    ):
        assert priority_fields[field] == sum(bool(p[export_key]) for p in priority_players)
    assert report['profile_fields']['club_verified_last_45_days'] <= report['profile_fields']['club_with_source']
    assert report['profile_fields']['position_verified_last_45_days'] <= report['profile_fields']['verified_position']

    actual = {p['player_id']: p for p in players}
    if (ROOT/'data'/'asa_mls.json').exists():
        rows=[row for p in players for row in p['seasons']['2026']
              if row['provenance']['source']=='asa_mls']
        assert rows and all(row['provenance']['rights']=='cc_by_sa_4_0' for row in rows)
        assert any(row['starts_lower_bound'] is not None and row['values'].get('starts') is None
                   for row in rows)
        assert any(metric['source']=='pitchapi_partial' and metric['minutes_measured']>0
                   for row in rows for metric in row['advanced'].values()
                   if metric['minutes_measured'] is not None)
        mixed = 0
        for season in ('2024', '2025', '2026'):
            for pid, original in root['liveTournamentStats'][season].items():
                for tournament, exported in zip(original, actual[pid]['seasons'][season], strict=True):
                    if tournament['source'] != 'asa_mls' or 'assists' not in exported['values']:
                        continue
                    assist_source = exported['basic_metric_provenance']['assists']
                    donor = (tournament.get('basic_metric_provenance') or {}).get('assists')
                    assert exported['values']['assists'] == tournament['stats']['assists']
                    if donor:
                        mixed += 1
                        assert assist_source['source'] == donor['source'] != 'asa_mls'
                        assert assist_source['as_of'] == donor['as_of']
                        assert assist_source['minimum_observed']
                        assert 'Primary assists' not in exported['provenance']['assists_definition']
                        assert assist_source['minutes_measured'] == tournament['basic_aggregate_metric_minutes']['assists']
                    else:
                        assert assist_source['source'] == 'asa_mls'
                        assert 'Primary assists' in assist_source['definition']
        assert mixed
        print(f'Verified actual assist provenance and preserved totals in all {mixed} hybrid MLS rows')
    sample = [actual[pid] for pid in ('seed-0001', '223094')]
    for player in sample:
        pid = player['player_id']
        original = root['liveTournamentStats'][player['current_season']][pid]
        assert original and len(original) == len(player['seasons'][player['current_season']])
        for tournament, row in zip(original, player['seasons'][player['current_season']]):
            assert row['values'].get('minutes') == tournament['stats'].get('minutes')
            assert row['values'].get('goals') == tournament['stats'].get('goals')
        assert player['model_valuation'] == forecasts.get(pid)
        assert player['independent_market_value'] == root['hiddenGemsMarket'].get(pid)
    with TemporaryDirectory() as tmp:
        location = Path(tmp)
        dataset = write_dataset(location, sample, report)
        assert write_dataset(location, sample, report) == dataset
        index = json.loads((location/'index.json').read_text(encoding='utf-8'))
        for player in sample:
            pid = player['player_id']
            prefix = sha256(pid.encode()).hexdigest()[:2]
            chunk = (location/dataset/(prefix+'.json')).read_bytes()
            assert index['shards'][prefix]['sha256'] == sha256(chunk).hexdigest()
            assert json.loads(chunk)[pid] == player
    print('Scouting export matches the built site, with separate market inputs and verified minutes')


if __name__ == '__main__':
    main()
