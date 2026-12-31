"""Regression checks for Mobile V8, independent of network access."""
from copy import deepcopy
from datetime import date
import unittest

from mobile_v8 import merge_cups, pl_log, profile_update, season_update, unique
from tournaments_build import competition_totals


def event(code, minutes, goals=0, assists=0):
    return {'id': code, 'source': 'official_club_match_report', 'name': str(code),
            'last_match_date': '2026-12-01', 'stats': {
                'matches': 1, 'minutes': minutes, 'goals': goals, 'assists': assists}}


class MobileTests(unittest.TestCase):
    def test_duplicated_ids(self):
        with self.assertRaises(ValueError):
            unique([{'id': 1}, {'id': '1'}], lambda row: row['id'])
        with self.assertRaises(ValueError):
            merge_cups([], [event(39, 40), event('39', 40)], 'duplicate')
        with self.assertRaises(ValueError):
            merge_cups([event(39, 50)], [dict(event(40, 2), name='39')], 'alias')

    def test_adjacent_tournaments_and_partial_minutes(self):
        league = event(39, 90, 1)
        shield = dict(event('shield', 31), minutes_url='https://example.org/log')
        cup = dict(event('league-cup', 47, 1), source='fbref_match_log')
        old = [league, shield, cup]
        current = event(39, 149, 2)
        current['stats'].update(matches=2, xg=0.75)
        incoming = [current, event('shield', None)]
        merged = merge_cups(old, incoming, 'season')
        self.assertEqual(merge_cups(merged, incoming, 'season'), merged)
        stats = season_update(competition_totals(old), merged, old)
        self.assertEqual((stats['matches'], stats['minutes'], stats['goals']), (4, 227, 3))
        self.assertEqual(stats['metricMinutes']['xg'], 149)
        self.assertEqual(stats['metricMinutes']['goals'], 227)
        self.assertEqual(incoming[1]['stats']['minutes'], None)
        bad = dict(incoming[1], last_match_date='2026-12-02')
        with self.assertRaises(ValueError):
            merge_cups(old, [bad], 'different fixture')

    def test_partial_data_never_destroys_observed_goals(self):
        absolute = season_update(None, [event(1, None, 1, 1), event(2, 45)], [])
        self.assertEqual(absolute['goals'], 1)
        self.assertEqual(absolute['assists'], 1)
        self.assertEqual(absolute['metricMinutes']['goals'], 0)
        self.assertEqual(absolute['metricMinutes']['assists'], 0)
        with self.assertRaises(ValueError):
            merge_cups([event(1, 80, 2)], [event(1, 81, 1)], 'goals')
        with self.assertRaises(ValueError):
            merge_cups([event(1, 80)], [event(1, 79)], 'minutes')

    def test_profile_evidence(self):
        person = dict(id='a', name='Same', birth='2000-01-01', clubSource='transfer',
                      clubSourceAsOf='2026-12-15', team='A', league='League',
                      contractThroughYear=2029, contractSource='club', contractSourceAsOf='2026-12-15')
        d = {'p': deepcopy(person), 'item': ['a', 'Same', 'A', 'League']}
        today = date(2026, 12, 31)
        profile_update(d, dict(person, team='B', clubSourceAsOf='2026-11-01'), today)
        self.assertEqual(d['p'], person)
        with self.assertRaises(ValueError):
            profile_update(d, dict(person, birth='2000-01-02'), today)
        with self.assertRaises(ValueError):
            profile_update(d, dict(person, commonsPhoto='https://example.org/no-licence'), today)
        profile_update(d, dict(person, team='B', clubSourceAsOf='2026-12-29',
                               contractThroughYear=None), today)
        self.assertEqual(d['item'][2], 'B')
        self.assertNotIn('contractThroughYear', d['p'])

    def test_unique_fixture_minutes_and_opponents(self):
        c = dict(event(39, 63), source='pl_catalogue',
                 log=[['2026-12-01', 'First', 32, 1, 0, None]])
        c['stats'].update(matches=2)
        player = dict(player_id='x', team='Home', match_coverage='complete_fixture_logs',
                      season='2026/27', fixture_minutes={'a': 31, 'b': 32})
        source = {'players': {'x': player}, 'fixtures': {
            'a': dict(kickoff='2026-12-01', home='Home', away='First'),
            'b': dict(kickoff='2026-12-07', away='Home', home='Second')}}
        for _ in range(2):
            pl_log('x', '2026/27', [c], source)
        self.assertEqual(c['log'], [['2026-12-07', 'Second', 32, None, None, None],
                                    ['2026-12-01', 'First', 31, 1, 0, None]])
        source['fixtures']['b']['kickoff'] = '2026-12-01'
        with self.assertRaises(ValueError):
            pl_log('x', '2026/27', [c], source)


if __name__ == '__main__':
    unittest.main()
