"""Prepare Mobile V8 from the reviewed snapshot and the guarded legacy build.

The sporting model is a dated input. Never turn fresh statistics into a new
TL Index by running a different model. January's predictions are immutable.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory

from audit_coverage import load_site
from player_competitions import ADDITIONAL_DOMESTIC, CALENDAR_LEAGUES, DOMESTIC
from refresh_release import hash_file, portrait
from tournaments_build import competition_totals, tournament_sources

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'mobile-v8'
MANIFEST = '2612aa859eae86757c349fed34a7cf856d8909cb1a30b45cef7e53c7f24d7857'
PACK = '8150976562c0295283d204a09d19e7d19dbcf3320fefb7fb942396a649f87aa4'
WINDOW = 'c1463f3ed6aab20fd73863326867b7f6ecb2c19dd1af896bf1a86c3b7932d92e'
OFFLINE = 'TransferLab-Android.zip'
CORE = ('matches', 'minutes', 'goals', 'assists', 'starts')
CLUB = ('clubId', 'team', 'league', 'clubSource', 'clubSourceAsOf', 'clubLeagueEvidence',
        'clubMatchPreviousDate', 'clubMatchPreviousTeam', 'clubSourceUrl', 'clubEvidenceType',
        'clubVerifiedAsOf', 'teamcode')
CONTRACT = ('contractUntilCurrent', 'contractThroughYear', 'contractSource', 'contractSourceAsOf',
            'contractPrecision', 'contractSourceUrl', 'contractClub', 'contractEvidence',
            'contractTermLabel', 'contractTermSource', 'contractSourcePublishedOn')
MODEL = ('score', 'adjustment', 'projection', 'valuation', 'estimate', 'weighted', 'gem', 'forecast')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read(file):
    return json.loads(file.read_bytes())


def write(file, value):
    file.write_bytes(json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode())


def model_digest(profile):
    obj = [profile.get(field) for field in MODEL]
    return sha256(json.dumps(obj, sort_keys=True, separators=(',', ':')).encode()).digest()


def source_digests():
    files = [p for p in SOURCE.rglob('*') if p.is_file() and '__pycache__' not in p.parts]
    files += [ROOT / 'scripts' / name for name in ('mobile_v8.py', 'mobile_v8_browser.py',
                                                   'tournaments_build.py')]
    return {p.relative_to(ROOT).as_posix(): hash_file(p) for p in sorted(files)}


def verify_manifest(dist, original=False):
    if original:
        require(hash_file(dist/'manifest.json') == MANIFEST, 'V8 source manifest changed')
    hashes = read(dist/'manifest.json')['manifest']
    require({p.name for p in dist.iterdir()} == set(hashes) | {'manifest.json'}, 'Invalid V8 file set')
    for name, expected in hashes.items():
        if name == OFFLINE and original:
            continue  # generated offline copy, never an input
        require(hash_file(dist/name) == expected, f'Invalid V8 asset: {name}')
    require(hash_file(dist/'window.json') == WINDOW, 'Frozen TL-2027-01-A changed')
    archive = read(dist/'window.json')
    require(archive['version'] == 'TL-2027-01-A' and len(archive['players']) == 11161
            and sum(x['basis'] == 'model' for x in archive['players'].values()) == 8367,
            'Invalid winter archive')


def unpack(base):
    dist = base/'dist'
    require(hash_file(SOURCE/'snapshot.tar.xz') == PACK, 'V8 snapshot changed')
    shutil.copytree(SOURCE/'ui', dist)
    shutil.copytree(SOURCE/'scripts', base/'scripts', ignore=shutil.ignore_patterns('__pycache__'))
    # Only plain, flat JSON shards and images in this archive. No symlinks,
    # subdirectories, replacement of UI files or arbitrary extraction.
    with tarfile.open(SOURCE/'snapshot.tar.xz', 'r:xz') as tar:
        for member in tar:
            require(member.isfile() and re.fullmatch(r'[\w-]+\.(?:json|webp|png)', member.name)
                    and member.size <= 4_000_000, 'Invalid V8 snapshot member')
            with (dist/member.name).open('xb') as out:
                shutil.copyfileobj(tar.extractfile(member), out)
    (dist/OFFLINE).touch()
    verify_manifest(dist, original=True)
    return dist


def source_checks(base):
    for check in ('check-value.cjs', 'check-window.cjs'):
        subprocess.run(['node', 'scripts/' + check], cwd=base, check=True)


def unique(rows, key):
    result = {str(key(row)): row for row in rows}
    require(len(rows) == len(result), 'Duplicate player or competition ID')
    return result


def shard(pid):
    n = 0
    for ch in pid:
        n = (31*n + ord(ch)) % 512
    return n


def day(value):
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return date.min


def registration_expired(record, today):
    if record.get('status') != 'on_loan':
        return False
    if record.get('through'):
        return today > date.fromisoformat(record['through'])
    if record.get('through_month'):
        return today.isoformat()[:7] > record['through_month']
    season = str(record.get('through_season') or '')
    return bool(re.fullmatch(r'\d{4}/\d{2}', season)) and today > date(int(season[:4]) + 1, 6, 30)


def profile_update(d, fresh, today):
    """Only copy data attached to an existing, unambiguous legacy ID."""
    p, row = d['p'], d['item']
    for field in ('id', 'name', 'birth', 'tmId', 'mlsId', 'transfermarktId', 'pitchId'):
        if field in ('id', 'name') or p.get(field) and fresh.get(field):
            require(str(p.get(field)) == str(fresh.get(field)), f'{row[0]}: conflicting {field}')
    stamp = day(fresh.get('clubSourceAsOf'))
    original = day(p.get('clubSourceAsOf'))
    moved = (fresh.get('team'), fresh.get('league')) != (p.get('team'), p.get('league'))
    old_registration = p.get('registrationEvidence') or {}
    registration = fresh.get('registrationEvidence') or {}
    expired = registration_expired(old_registration, today)
    if expired:
        p.pop('registrationEvidence', None)
    registration_date = day(registration.get('as_of'))
    official = (registration.get('source') and registration.get('club') and
                date.min < registration_date <= today and not registration_expired(registration, today))
    # The provider pipeline resolves registrations and competing match evidence.
    # Don't revert a documented move on an undated archive fallback.
    verified = (fresh.get('clubSource') and date.min < stamp <= today and
                (stamp > original or stamp == original and not moved))
    recent_move = official and registration_date > max(original, day(old_registration.get('as_of')))
    if fresh.get('team') and fresh.get('league') and (verified or recent_move):
        for key in CLUB:
            p.pop(key, None)
            if key in fresh:
                p[key] = fresh[key]
        row[2:4] = [p['team'], p['league']]
        if moved:
            p.pop('registrationEvidence', None)
            for key in CONTRACT:
                p.pop(key, None)
            if p['league'] in DOMESTIC:
                code = DOMESTIC[p['league']][0][0]
            else:
                code = ADDITIONAL_DOMESTIC.get(p['league'], (None,))[0]
            d['domestic'] = int(code) if str(code).isdigit() else code
            d['season'] = '2026' if p['league'] in CALENDAR_LEAGUES else '2026/27'
            row[8] = d['seasons'].get(d['season'], {}).get('minutes')
    if (official and fresh.get('team') == p.get('team')
            and registration_date >= day(old_registration.get('as_of'))):
        p['registrationEvidence'] = registration
    if (fresh.get('team') == p.get('team') and fresh.get('contractSource')
            and (fresh.get('contractUntilCurrent') or fresh.get('contractThroughYear'))
            and day(p.get('contractSourceAsOf')) < day(fresh.get('contractSourceAsOf')) <= today):
        for key in CONTRACT:
            p.pop(key, None)
            if key in fresh:
                p[key] = fresh[key]
    if (fresh.get('position_source') and fresh.get('scoutRole') and fresh.get('pos')
            and day(p.get('positionAsOf')) < day(fresh.get('positionAsOf')) <= today):
        for key in ('position_source', 'positionAsOf', 'positionVerified', 'scoutRole', 'displayPosition', 'pos'):
            if key in fresh:
                p[key] = fresh[key]
        row[4], row[10] = p['scoutRole'], p['pos']
    if fresh.get('commonsPhoto') and fresh.get('commonsPhoto') != p.get('commonsPhoto'):
        require(portrait(fresh), f'{row[0]}: invalid portrait provenance')
        p.update({k: v for k, v in fresh.items() if k.startswith('commons')})
        if not row[12]:
            row[12] = {}
        row[12]['c'] = p['commonsPhoto']


def merge_history(d, root, pid):
    transfers = unique(d['transfers'], lambda t: t['event_id'])
    for event in root.get('verifiedTransfersByPlayer', {}).get(pid, []):
        key = str(event['event_id'])
        if key in transfers:
            for field in ('date', 'from_club', 'to_club'):
                require(transfers[key].get(field) == event.get(field), f'{pid}: conflicting transfer')
        transfers[key] = event
    d['transfers'] = list(transfers.values())
    history = dict(d['history'])
    require(len(history) == len(d['history']), f'{pid}: ambiguous market history')
    for when, value in root.get('marketHistory5Y', {}).get(pid, []):
        require(history.get(when, value) == value, f'{pid}: conflicting market value at {when}')
        history[when] = value
    d['history'] = [[when, history[when]] for when in sorted(history)]
    for season, players in root.get('curatedStats', {}).items():
        if pid in players:
            require(d['curated'].get(season, players[pid]) == players[pid],
                    f'{pid}: conflicting curated season {season}')
            d['curated'][season] = players[pid]


def merge_cups(old, incoming, label):
    """Replace competition aggregates, never add two exports of the same cup."""
    combined = unique(old, lambda c: c['id'])
    for key, new in unique(incoming, lambda c: c['id']).items():
        previous = combined.get(key)
        if previous is None:
            require(not any(c['name'].casefold() == new['name'].casefold() for c in combined.values()),
                    f'{label}: ambiguous competition alias {key}')
            combined[key] = new
            continue
        require(new['name'] == previous['name'], f'{label}: conflicting competition {key}')
        accepted = dict(new)
        for attr in ('log', 'games'):
            if attr in previous:
                require(attr not in new or new[attr] == previous[attr], f'{label}: conflicting match log')
                accepted[attr] = previous[attr]
        # V8 includes a separately sourced minute observation on an official
        # single-game report. It can only augment that exact same match.
        a, b = previous['stats'], new['stats']
        if (previous.get('minutes_url') and a.get('minutes') is not None and b.get('minutes') is None
                and previous.get('last_match_date') and previous['last_match_date'] == new.get('last_match_date')
                and previous.get('source') == new.get('source') and a.get('matches') == b.get('matches') == 1
                and previous.get('reported_clubs') == new.get('reported_clubs')):
            accepted['stats'] = {**b, 'minutes': a['minutes']}
            accepted['minutes_url'] = previous['minutes_url']
        for field in CORE:
            if a.get(field) is not None:
                value = accepted['stats'].get(field)
                require(value is not None and value >= a[field], f'{label}/{key}: regression in {field}')
        combined[key] = accepted
    return list(combined.values())


def pl_log(pid, season, cups, catalogue):
    """Enrich only unambiguous fixture appearances from the approved PL export."""
    player = catalogue.get('players', {}).get(pid, {})
    if (player.get('season') != season or player.get('match_coverage') != 'complete_fixture_logs'
            or str(player.get('player_id')) != pid):
        return
    for c in cups:
        if c['source'] != 'pl_catalogue':
            continue
        entries = {entry[0]: list(entry) for entry in c.get('log', [])}
        fixture_minutes = player.get('fixture_minutes', {})
        if not fixture_minutes:
            continue
        require(len(entries) == len(c.get('log', [])), f'{pid}: repeated PL fixture date')
        require(len(fixture_minutes) == c['stats'].get('matches')
                and sum(fixture_minutes.values()) == c['stats'].get('minutes'),
                f'{pid}: PL fixture totals do not reproduce competition minutes')
        dates = set()
        for key, minutes in fixture_minutes.items():
            fix = catalogue.get('fixtures', {}).get(key)
            require(fix and minutes > 0, f'{pid}: incomplete PL evidence')
            when = fix['kickoff'][:10]
            require(when not in dates, f'{pid}: ambiguous PL fixture {when}')
            dates.add(when)
            if when in entries:
                # V8 and the approved catalogue use different rounding for
                # substitutions. Keep the other observations from the log.
                entries[when][2] = minutes
                continue
            teams = [fix['home'], fix['away']]
            if player.get('team') not in teams:
                continue
            opponent = teams[1 - teams.index(player['team'])]
            entries[when] = [when, opponent, minutes, None, None, None]
        require(entries.keys() <= dates, f'{pid}: unexplained missing PL fixture')
        if entries:
            c['log'] = [entries[k] for k in sorted(entries, reverse=True)]


def season_update(old, cups, previous):
    if [c['stats'] for c in cups] == [c['stats'] for c in previous]:
        return old
    totals = competition_totals(cups)
    if not old and not any(totals.get(k) for k in CORE):
        return old
    # Preserve V8's additional season-only observations. Only rederive
    # measures for which the contributing competition evidence has changed.
    before = competition_totals(previous)
    result = dict(old or {})
    for key in before.keys() | totals.keys():
        if key == 'metricMinutes':
            measured = dict(result.get(key, {}))
            for k, v in totals.get(key, {}).items():
                if before.get(key, {}).get(k) != v or k not in measured:
                    measured[k] = v
            result[key] = measured
        elif key in totals and (totals[key] != before.get(key) or key not in result):
            result[key] = totals[key]
        elif key not in totals and key.endswith('_min'):
            result.pop(key, None)
    for k in CORE:
        if (old or {}).get(k) is not None:
            require(result.get(k) is not None and result[k] >= old[k], f'Season regression: {k}')
    sources = tournament_sources(cups)
    latest = max((day(c.get('as_of') or c.get('last_match_date')) for c in cups), default=date.min)
    result.update(sourceNames=sources, partial=True, advancedPartial=any(c.get('advanced_partial_source') for c in cups))
    if latest > day(result.get('as_of')):
        result['as_of'] = latest.isoformat()
    if len(sources) > 1:
        result.update(source='verified_multi_source_partial', source_url=None)
    elif not result.get('source') and sources:
        result.update(source=sources[0], source_url=cups[0].get('source_url'))
    return result


def update_facts(dist, legacy, data):
    root = load_site(legacy)
    today = day(root['siteBuiltAtUTC'])
    require(today != date.min, 'Missing verified source date')
    players = unique(root['players'], lambda p: p['id'])
    rows = read(dist/'index.json')
    index = unique(rows, lambda r: r[0])
    archive = read(dist/'window.json')
    info = read(dist/'overview.json')
    require(len(players) == 10557 and len(index) == 11161 and set(index) == set(archive['players']),
            'Unexpected registry size or winter IDs')
    standalone = index.keys() - players.keys()
    require(len(standalone) == 604 and all(i.startswith('mls26-') for i in standalone),
            'Legacy ID missing from Mobile V8')
    require(len({r[3] for r in rows}) == 37 and info['valueVersion'] == '2.0'
            and str(info['indexVersion']) == '3.1', 'Wrong Mobile snapshot')
    incoming = root['liveTournamentStats']
    for season, by_id in incoming.items():
        require(by_id.keys() <= players.keys(), f'Unbound player in {season}')
    pl = read(data/'pl_current.json')
    report = Counter(players=len(index), legacy=len(players), mls_archive=len(standalone),
                     winter_model=archive['counts']['estimates'], competitions_in=sum(
                         len(c) for rs in incoming.values() for c in rs.values()))
    pinned = {}
    # Pass one: merge observations, then propagate the new list entries to
    # every denormalised reference after the full index is known.
    for bucket in range(512):
        file = dist/f'p{bucket}.json'
        profiles = read(file)
        for pid, d in profiles.items():
            require(shard(pid) == bucket and d['item'] == index[pid] and str(d['p']['id']) == pid,
                    f'Wrong shard or mismatched row: {pid}')
            pinned[pid] = model_digest(d)
            if pid in standalone:
                require(d['p'].get('origin') == 'mls_archive', 'Unexpected standalone player')
                continue
            before_profile = dict(d['p'])
            profile_update(d, players[pid], today)
            merge_history(d, root, pid)
            if pid == info['hero'][0]:
                info['history'] = d['history']
            report['registrations'] += bool(d['p'].get('registrationEvidence'))
            report['loans'] += (d['p'].get('registrationEvidence') or {}).get('status') == 'on_loan'
            report['profiles_updated'] += before_profile != d['p']
            report['new_portraits'] += bool(d['p'].get('commonsPhoto') and not before_profile.get('commonsPhoto'))
            report['contracts_refreshed'] += before_profile.get('contractSourceAsOf') != d['p'].get('contractSourceAsOf')
            for season, by_id in incoming.items():
                if pid not in by_id:
                    continue
                old = d['cups'].get(season, [])
                cups = merge_cups(old, by_id[pid], f'{pid}/{season}')
                pl_log(pid, season, cups, pl)
                report['competition_rows_updated'] += sum(
                    j >= len(old) or c['stats'] != old[j]['stats'] for j, c in enumerate(cups))
                old_minutes = {(c['id'], e[0]): e[2] for c in old for e in c.get('log', [])}
                report['minute_reconciliations'] += sum(
                    old_minutes.get((c['id'], e[0]), e[2]) != e[2] for c in cups for e in c.get('log', []))
                report['reports_added'] += (sum(len(c.get('log', [])) for c in cups)
                                            - sum(len(c.get('log', [])) for c in old))
                d['cups'][season] = cups
                before = d['seasons'].get(season)
                result = season_update(before, cups, old)
                if result != before:
                    report['seasons_updated'] += 1
                    d['seasons'][season] = result
                    if season == d['season']:
                        d['item'][8] = result.get('minutes')
            index[pid] = d['item']
        write(file, profiles)
    require(pinned.keys() == index.keys(), 'Missing profiles')
    rows = [index[r[0]] for r in rows]
    write(dist/'index.json', rows)
    gems = [index[r[0]] for r in read(dist/'gems.json')]
    write(dist/'gems.json', gems)
    info['hero'] = index[info['hero'][0]]
    for name in ('top', 'gems'):
        info[name] = [index[r[0]] for r in info[name]]
    info['liveCoverage']['active'] = sum(bool(r[8]) and r[0] in players for r in rows)
    info['factsAsOf'] = today.isoformat()
    write(dist/'overview.json', info)
    # Refresh the clock for the club evidence label only. The model date,
    # methodology, CSS, components and list of available controls stay intact.
    script = dist/'app.js'
    source = script.read_bytes()
    require(source.count(b'Date.parse(meta.stamp)') == 2, 'Review changed freshness logic')
    script.write_bytes(source.replace(b'Date.parse(meta.stamp)', b'Date.now()'))
    for bucket in range(512):
        file = dist/f'p{bucket}.json'
        profiles = read(file)
        for pid, d in profiles.items():
            for twin in (d.get('peer') or {}).get('twins', []):
                twin[0] = index[twin[0][0]]
            report['market_observations'] += len(d['history'])
            require(d['item'] == index[pid] and model_digest(d) == pinned[pid],
                    f'Changed model snapshot for {pid}')
            require(d['item'][8] == d['seasons'].get(d['season'], {}).get('minutes'),
                    f'Inconsistent minutes for {pid}')
            require(d['item'][2:4] == [d['p']['team'], d['p']['league']], f'Inconsistent club for {pid}')
            for season, matches in d['cups'].items():
                report['competition_rows_out'] += len(matches)
                observed = unique(matches, lambda c: c['id'])
                season_facts = d['seasons'].get(season, {})
                confirmed = root['liveIndexStats'].get(season, {}).get(pid, {})
                for field in CORE:
                    if confirmed.get(field) is not None:
                        require(season_facts.get(field) is not None and season_facts[field] >= confirmed[field],
                                f'{pid}/{season}: missing confirmed {field}')
                for c in incoming.get(season, {}).get(pid, []):
                    saved = observed[str(c['id'])]
                    for k, v in c['stats'].items():
                        if v is not None:
                            require(saved['stats'].get(k) == v, f'{pid}/{season}: dropped source stat {k}')
        write(file, profiles)
    require(report['competition_rows_out'] >= report['competitions_in'], 'Missing competition rows')
    evidence = root['archiveSeedObservations']
    report['archive_rows'] = len(unique(evidence['rows'], lambda record: record['observation_id']))
    require(report['archive_rows'] == 48, 'Unexpected historical archive inventory')
    write(dist.parent/'legacy-observations.json', evidence)
    return dict(report, index_version=info['indexVersion'], value_version=info['valueVersion'],
                model_as_of=info['stamp'], facts_as_of=today.isoformat(), winter_sha256=WINDOW,
                rated=info['rated'], leagues=len({r[3] for r in rows}), active=info['liveCoverage']['active'])


def prepare(candidate, work, data, browser_output=None):
    dist = unpack(work)
    source_checks(work)
    original = work/'reference'
    if browser_output is not None:
        shutil.copytree(dist, original)
    report = update_facts(dist, candidate/'index.html', data)
    subprocess.run(['node', 'scripts/check-window.cjs'], cwd=work, check=True)
    subprocess.run([sys.executable, '-B', 'scripts/package.py'], cwd=work, check=True)
    verify_manifest(dist)
    if browser_output is not None:
        from mobile_v8_browser import compare
        compare(original, dist, browser_output)
        verify_manifest(dist)
    # Preserve old data, audits and dated forecast proofs outside the offline
    # application. No legacy HTML bundle is ever loaded by the new interface.
    for path in candidate.iterdir():
        if path.name in ('index.html', '.nojekyll'):
            continue
        require(not (dist/path.name).exists(), f'Overlapping legacy asset {path.name}')
        if path.is_dir():
            shutil.copytree(path, dist/path.name)
        else:
            shutil.copyfile(path, dist/path.name)
    (dist/'data').mkdir(exist_ok=True)
    shutil.copyfile(work/'legacy-observations.json', dist/'data'/'legacy-observations.json')
    write(dist/'data'/'mobile-v8.json', report)
    print(json.dumps(report, sort_keys=True))
    return dist


def publish_candidate(site, data, stable):
    """Only swap the local build directory, never deploy from this script."""
    with TemporaryDirectory(dir=site.parent) as temp:
        work = Path(temp)
        prepared = prepare(site, work, data, ROOT/'smoke_screenshots'/'mobile-v8')
        require(stable(), 'Mobile or legacy inputs changed while preparing the candidate')
        site.rename(work/'validated-legacy')
        try:
            prepared.rename(site)
        except BaseException:
            (work/'validated-legacy').rename(site)
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--legacy', type=Path, default=ROOT/'_site')
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--screenshots', type=Path)
    args = parser.parse_args()
    require(not args.output.exists(), 'Use an empty output path outside the legacy build')
    with TemporaryDirectory(dir=args.output.parent) as temp:
        built = prepare(args.legacy, Path(temp), ROOT/'data', args.screenshots)
        built.rename(args.output)


if __name__ == '__main__':
    main()
