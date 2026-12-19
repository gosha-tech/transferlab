#!/usr/bin/env python3
"""Replay the production history projection against a frozen provider registry."""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import date, timedelta
from hashlib import file_digest, sha256
import json
from pathlib import Path
import re
from unittest.mock import patch

from refresh_guard import historical_competition_code, verify_archived_appearances
from roster_freshness import (MATCH_CLUB_MAX_AGE_DAYS, MATCH_CLUB_SOURCE,
                              apply_club_divisions, apply_verified)
from sync_asa_mls import attach_current_evidence
from tournaments_build import (ROOT, confirmed_tournament_row, embed,
                               publish_tournament_history)

CORE_COUNTS = ('matches', 'matches_min', 'minutes', 'goals', 'assists')
VISIBLE_SEASONS = {'2026', '2026/27'}


def sha(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def input_fingerprint():
    hashes = {}
    for path in sorted((ROOT/'data').glob('*')):
        if path.suffix in ('.json', '.gz') and path.is_file():
            with path.open('rb') as stream:
                hashes[path.name] = file_digest(stream, 'sha256').hexdigest()
    return sha(hashes)


def site_data(html):
    payload = re.search(r'<script id="embeddedData" type="application/json">(.*?)</script>', html, re.S)
    return json.loads(payload[1])


def tournament_records(tournaments, club_signatures):
    rows = {}
    for season, players in tournaments.items():
        for pid, entries in players.items():
            for entry in entries:
                if not confirmed_tournament_row(entry):
                    continue
                competition = historical_competition_code(entry['id'],entry.get('name'))
                record = [str(entry['id']), entry['source'],club_signatures.get((season,pid,competition)),
                          *(entry['stats'].get(metric) for metric in CORE_COUNTS),
                          entry.get('reported_clubs'), entry.get('club_observation'),
                          entry.get('prior_club_evidence'), entry.get('club_spell_source')]
                rows.setdefault(season, {}).setdefault(pid, []).append(record)
    return rows


def fixture_fingerprint(groups):
    observations = [(season,pid,code,mid,club,played,1,minutes,goals,assists)
                    for (season,pid,code), matches in sorted(groups.items())
                    for mid,(club,played,minutes,goals,assists) in sorted(matches.items())]
    return sha(observations), len(observations), sum(bool(row[4]) for row in observations)


def competition_club_signatures(groups):
    grouped = defaultdict(list)
    for (season,pid,code), matches in sorted(groups.items()):
        canonical = historical_competition_code(code)
        grouped[season,pid,canonical].append((code,sha(matches)))
    return {key:sha(facts) for key,facts in grouped.items()}


def replay(seed, start, days):
    if days<1:
        raise ValueError('The replay requires at least one day')
    snapshot = input_fingerprint()
    print(f'Preparing the baseline for {start}',flush=True)
    original = {}
    baseline = site_data(embed(seed, as_of=start, audit=original))
    rows = baseline['liveTournamentStats']
    verify_archived_appearances(baseline)
    club_signatures = competition_club_signatures(original['fixture_facts'])
    baseline_records = tournament_records(rows,club_signatures)
    records_hash = sha(baseline_records)
    fixture_digest, fixtures, with_clubs = fixture_fingerprint(original['fixture_facts'])
    ids = {str(p['id']) for p in baseline['players']}
    if ids != {str(p['id']) for p in original['profile_seed']} or len(ids) != len(baseline['players']):
        raise AssertionError('The build changed membership in the player registry')
    required = {(str(pid),str(row['id'])) for season in VISIBLE_SEASONS
                for pid, entries in rows.get(season, {}).items()
                for row in entries if confirmed_tournament_row(row)}

    print(f'Baseline loaded with {len(ids)} profiles and {fixtures} dated observations',flush=True)
    last = start+timedelta(days=days)
    checkpoints = {last, start+timedelta(days=MATCH_CLUB_MAX_AGE_DAYS+1)}
    output = []
    rebuild_dates = []
    membership_totals = set()
    metadata_replay_date = None
    for interval in range(1,days+1):
        today = start+timedelta(days=interval)
        players = [dict(p) for p in original['profile_seed']]
        apply_verified(players,original['match_cache'],original['roster'],today,
                       original['registrations'],original['club_changes'],original['divisions'])
        attach_current_evidence(players,original['asa'],today)
        apply_club_divisions(players,original['divisions'],today)
        current = [p for p in players if p.get('clubSource') == MATCH_CLUB_SOURCE]
        if any((today-date.fromisoformat(p['clubSourceAsOf'])).days>MATCH_CLUB_MAX_AGE_DAYS for p in current):
            raise AssertionError(f'Expired current club reported on {today}')
        membership_totals.add(len(current))
        view = {'players': players}
        publish_tournament_history(view,rows)
        visible = {(pid,str(choice['id'])) for pid, choices in view['currentCompetitionByPlayer'].items()
                   for choice in choices if choice.get('data_available')}
        if required-visible:
            raise AssertionError(f'Published tournaments disappeared on {today}: {sorted(required-visible)[:10]}')
        if {str(p['id']) for p in view['players']} != ids:
            raise AssertionError(f'Changed player registry on {today}')
        actual_hash = sha(tournament_records(view['liveTournamentStats'],club_signatures))
        if actual_hash!=records_hash:
            raise AssertionError(f'Historical observations changed on {today}')
        # Recompile from the original input at club and season boundaries.
        # The intervening days exercise the very same publication projection.
        if today in checkpoints or (today.day == 1 and today.month in (1,7)):
            evidence = {}
            fresh = site_data(embed(seed,as_of=today,audit=evidence))
            current_signatures = competition_club_signatures(evidence['fixture_facts'])
            if tournament_records(fresh['liveTournamentStats'],current_signatures) != baseline_records:
                raise AssertionError(f'Source rebuild changed historical tournaments on {today}')
            if fixture_fingerprint(evidence['fixture_facts']) != (fixture_digest,fixtures,with_clubs):
                raise AssertionError(f'Source rebuild changed dated player/club matches on {today}')
            if fresh['liveIndexStats'] != baseline['liveIndexStats']:
                raise AssertionError(f'Source rebuild changed index statistics on {today}')
            if fresh['archiveSeedObservations'] != baseline['archiveSeedObservations']:
                raise AssertionError(f'Source rebuild changed archived identity evidence on {today}')
            if today == last:
                free_source = ROOT/'data'/'free_sources.json'
                read_original = Path.read_text
                updated_stamp = f'{today.isoformat()}T00:00:00+00:00'

                def advance_free_source_stamp(path, *args, **kwargs):
                    raw = read_original(path,*args,**kwargs)
                    if path != free_source:
                        return raw
                    payload = json.loads(raw)
                    payload['last_success_at'] = updated_stamp
                    return json.dumps(payload)

                revised_evidence = {}
                with patch.object(Path,'read_text',advance_free_source_stamp):
                    revised = site_data(embed(seed,as_of=today,audit=revised_evidence))
                if revised['freeSourceSyncAt'] != updated_stamp or fresh['freeSourceSyncAt'] == updated_stamp:
                    raise AssertionError('The free source observation timestamp was not advanced')
                revised_signatures = competition_club_signatures(revised_evidence['fixture_facts'])
                if (tournament_records(revised['liveTournamentStats'],revised_signatures) != baseline_records
                        or fixture_fingerprint(revised_evidence['fixture_facts']) != (fixture_digest,fixtures,with_clubs)):
                    raise AssertionError('Updating only free_sources.last_success_at changed confirmed history')
                metadata_replay_date = today.isoformat()
                del revised, revised_evidence
            rebuild_dates.append(today.isoformat())
            del evidence, fresh
            print(f'Full snapshot rebuild passed for {today}',flush=True)
        output.append({'date':today.isoformat(),'history_sha256':actual_hash,
                       'match_clubs_sha256':fixture_digest,'current_match_based_clubs':len(current)})
        if interval%30==0 or today==last:
            print(f'{interval}/{days} dates checked, through {today}',flush=True)
    if input_fingerprint()!=snapshot:
        raise AssertionError('Checked-in source snapshots changed during the replay')
    result = {'comparison_date':start.isoformat(),'days':days,'first_day':output[0]['date'],
              'last_day':last.isoformat(),'players':len(ids),'seasons':len(baseline_records),
              'tournament_rows':sum(len(group) for pool in baseline_records.values() for group in pool.values()),
              'fixture_observations':fixtures,'fixture_observations_with_club':with_clubs,
              'historical_stats_changes':0,'input_sha256':snapshot,
              'different_current_club_counts':len(membership_totals),
              'free_source_metadata_replay_date':metadata_replay_date,
              'full_rebuild_dates':rebuild_dates,'daily':output}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('seed', type=Path)
    parser.add_argument('--days', type=int, default=365)
    parser.add_argument('--start', type=date.fromisoformat, default=date.today())
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    report = replay(args.seed.read_text(encoding='utf-8'), args.start, args.days)
    if args.report:
        args.report.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({key:value for key,value in report.items() if key!='daily'},sort_keys=True))


if __name__ == '__main__':
    main()
