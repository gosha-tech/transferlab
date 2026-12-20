"""Compare provider snapshots by the identity and content of observations."""
from __future__ import annotations

from datetime import date, timedelta
from hashlib import sha256
import json
from math import isfinite


class ObservationLoss(ValueError):
    """A candidate would replace confirmed evidence without comparable evidence."""


def require_subset(old, new, label):
    if missing := set(old) - set(new):
        raise ObservationLoss(f'{label}: missing {len(missing)} confirmed ID(s), first {min(missing, key=str)}')


def counters(row, field):
    return {key: value for key, value in (row.get(field) or {}).items()
            if type(value) in (int, float) and isfinite(value) and value >= 0}


def compare_rows(old, new, label, field='stats'):
    """Require each confirmed metric, with its original identity, to survive."""
    changed = set()
    for key in old.keys() | new.keys():
        previous, candidate = old.get(key, {}), new.get(key, {})
        before, after = counters(previous, field), counters(candidate, field)
        for metric, value in before.items():
            replacement = after.get(metric, after.get(metric.removesuffix('_min')))
            if replacement is None or replacement + 0.000001 < value:
                raise ObservationLoss(f'{label} {key}: would lose confirmed {metric}')
        prior_ids = set(previous.get('fixture_ids') or ())
        current_ids = set(candidate.get('fixture_ids') or ())
        require_subset(prior_ids, current_ids, f'{label} {key} appearances')
        if after != before or prior_ids and prior_ids != current_ids:
            changed.add(key)
    return changed


def fixture_signature(catalog):
    triples = [(gid, *timestamps) for gid, timestamps in catalog.items()]
    return sha256(json.dumps(sorted(triples), separators=(',', ':')).encode()).hexdigest()


def asa_fixture_catalog(fixtures):
    return {gid: [row['date_time_utc'], row.get('last_updated_utc')] for gid, row in fixtures.items()}


def asa_confirmed_ids(previous, catalog):
    """Recover the legacy ID set only if the old digest proves it."""
    if 'fixture_catalog' in previous:
        return set(previous['fixture_catalog']), set(previous['observed_fixture_ids'])
    count = previous.get('fixtures', 0)
    if not count:
        return set(), set()
    ordered = sorted(catalog, key=lambda gid: (catalog[gid][0], gid))
    prefix = {gid: catalog[gid] for gid in ordered[:count]}
    if (len(prefix) != count or previous.get('fixtures_with_player_rows') != count
            or fixture_signature(prefix) != previous.get('fixture_revision')):
        raise ObservationLoss('ASA legacy fixture identities could not be proven from the stored revision')
    return set(prefix), set(prefix)


def asa_season_changes(old, new, year):
    if old == new:
        return set(), set(), set()
    catalog = new.get('fixture_catalog') or {}
    observed = set(new.get('observed_fixture_ids') or ())
    if (len(catalog) != new.get('fixtures') or len(observed) != new.get('fixtures_with_player_rows')
            or not observed <= catalog.keys() or fixture_signature(catalog) != new.get('fixture_revision')):
        raise ObservationLoss(f'ASA {year}: invalid candidate fixture ledger')
    prior, prior_observed = asa_confirmed_ids(old, catalog)
    require_subset(prior, catalog, f'ASA {year} fixtures')
    require_subset(prior_observed, observed, f'ASA {year} fixtures with observed statistics')
    changed = compare_rows(old.get('players') or {}, new.get('players') or {}, f'ASA {year}')
    return set(catalog) - prior, observed - prior_observed, changed


def recent_day(value, today):
    try:
        played = date.fromisoformat(str(value)[:10])
    except ValueError:
        return False
    return today - timedelta(days=28) <= played <= today


def pitch_players(fixture, label):
    players = {}
    for row in fixture.get('players') or ():
        if not counters(row, 'stats'):
            continue
        external = str(row.get('pitch_id') or row.get('player_id') or '')
        if not external or external in players:
            raise ObservationLoss(f'{label}: missing or duplicate player ID')
        players[external] = row
    return players


def pitch_changes(before, after, today, seasons):
    old, new = before.get('matches') or {}, after['matches']
    require_subset(old, new, 'PitchAPI matches')
    added, changed, total, current = set(new) - old.keys(), set(), 0, 0
    for mid, fixture in new.items():
        previous = old.get(mid, {})
        if fixture.get('id', mid) != mid:
            raise ObservationLoss(f'PitchAPI {mid}: inconsistent match ID')
        if previous.get('players') == fixture.get('players'):
            continue
        old_rows = pitch_players(previous, mid)
        new_rows = pitch_players(fixture, mid)
        for identifier, row in old_rows.items():
            if row.get('player_id') and row.get('player_id') != new_rows.get(identifier, {}).get('player_id'):
                raise ObservationLoss(f'PitchAPI {mid}: would lose the confirmed player link {identifier}')
        player_changes = compare_rows(old_rows, new_rows, f'PitchAPI {mid}')
        if player_changes:
            changed.add(mid)
            total += len(player_changes)
            if fixture.get('season') in seasons and recent_day(fixture.get('date'), today):
                current += len(player_changes)
    return added, changed, total, current


def compare_provider(provider, before, after, today):
    """Return the concrete fixture IDs and count changed player observations."""
    start = today.year - (today.month < 7)
    season = f'{start}/{(start + 1) % 100:02d}'
    added, changed = set(), set()
    count = current = 0
    if provider in ('pitch', 'lineups'):
        added, changed, count, current = pitch_changes(before, after, today, (season, str(today.year)))
    elif provider == 'asa':
        before_seasons, after_seasons = before.get('seasons') or {}, after['seasons']
        for year, record in after_seasons.items():
            new_ids, observed_ids, players = asa_season_changes(before_seasons.get(year) or {}, record, year)
            added.update(new_ids)
            changed.update(observed_ids)
            count += len(players)
            if year == str(today.year):
                current += sum(recent_day(record['players'][pid].get('last_match_date'), today) for pid in players)
    elif provider == 'pl':
        old_fixtures, new_fixtures = before.get('fixtures') or {}, after.get('fixtures') or {}
        require_subset(old_fixtures, new_fixtures, 'Premier League fixtures')
        added = new_fixtures.keys() - old_fixtures.keys()
        old, new = before.get('players') or {}, after['players']
        rows = compare_rows(old, new, 'Premier League')
        for pid in rows:
            prior_ids = set((old.get(pid) or {}).get('fixture_ids') or ())
            changed.update(set(new[pid].get('fixture_ids') or ()) - prior_ids)
        count = len(rows)
        current = sum(new[pid].get('season') == season for pid in rows)
    elif provider == 'api':
        def as_rows(records):
            return {tuple(row.get(key) for key in ('api_id', 'competition_id', 'season_year', 'team_id')): row
                    for row in records}

        changed_rows = compare_rows(as_rows(before.get('records') or []), as_rows(after['records']),
                                    'API-Football', field='games')
        count = len(changed_rows)
        current = sum(year == start for _, _, year, _ in changed_rows)
    return {'new_fixture_ids': sorted(added), 'changed_fixture_ids': sorted(changed),
            'changed_player_records': count, 'changed_current_player_records': current}
