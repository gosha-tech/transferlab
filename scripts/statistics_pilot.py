#!/usr/bin/env python3
"""Measure current-stat gains from two builds of the same TransferLab roster."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path

from audit_coverage import load_site
from audit_player_stats import categorize
from sync_pitchapi import read_cache


def measured(root):
    live = root.get('liveIndexStats') or {}
    records = {}
    for player in root['players']:
        player_id = str(player['id'])
        if player_id in records:
            raise ValueError(f'Repeated player ID {player_id}')
        season, status, _ = categorize(player, live)
        row = (live.get(season) or {}).get(player_id) or {}
        records[player_id] = (player.get('league'), status, row)
    return records


def summarize(before, after):
    current = 'current_basics'
    totals_before = Counter(row[1] for row in before.values())
    totals_after = Counter(row[1] for row in after.values())
    newly_complete = [pid for pid in before if before[pid][1] != current and after[pid][1] == current]
    no_longer_complete = [pid for pid in before if before[pid][1] == current and after[pid][1] != current]
    changed = Counter()
    for pid, (_, _, previous) in before.items():
        _, _, next_row = after[pid]
        for field in ('matches', 'minutes', 'goals', 'assists', 'xg', 'xa'):
            changed[field] += previous.get(field) != next_row.get(field)
    return {'players': len(before), 'before': dict(totals_before), 'after': dict(totals_after),
            'newly_complete': sorted(newly_complete), 'no_longer_complete': sorted(no_longer_complete),
            'changed_fields': dict(changed)}


def compare(before, after, leagues):
    old, new = measured(before), measured(after)
    if old.keys() != new.keys():
        raise ValueError('Pilot changed the set of canonical player IDs')
    report = {'all_roster': summarize(old, new), 'selected_leagues': {}}
    for league in leagues:
        cohort = {pid: row for pid, row in old.items() if row[0] == league}
        report['selected_leagues'][league] = summarize(cohort, {pid: new[pid] for pid in cohort})
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('before', type=Path)
    parser.add_argument('after', type=Path)
    parser.add_argument('--league', action='append', required=True)
    parser.add_argument('--pitch-cache', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    report = compare(load_site(args.before), load_site(args.after), args.league)
    if args.pitch_cache:
        snapshot = read_cache(args.pitch_cache)
        report['pitchapi'] = {key: snapshot.get(key) for key in (
            'pilot_scope', 'requests_used', 'matches_changed_by_season', 'last_attempt_at',
            'current_competitions_verified', 'current_reports_verified',
            'current_reports_changed', 'latest_current_match', 'errors',
        )}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    whole = report['all_roster']
    print('Current basics before/after:', whole['before'].get('current_basics', 0),
          whole['after'].get('current_basics', 0), 'of', whole['players'])


if __name__ == '__main__':
    main()
