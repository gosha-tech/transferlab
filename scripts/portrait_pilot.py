#!/usr/bin/env python3
"""Read-only, resumable Commons pilot against a stratified published roster."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from itertools import zip_longest
import json
from pathlib import Path
import re
from unicodedata import normalize
from urllib.parse import unquote, urlsplit

from audit_coverage import load_site
from commons_photos import API_WD, Quota, commons_assets, get, is_media_url, licence_ok, lookup, transfermarkt_id

LEAGUES = (
    'Eredivisie', 'Greek Super League', 'La Liga', 'MLS', 'Premier League',
    'Primeira Liga', 'Russian Premier League', 'Serie A', 'Süper Lig',
    'Ukrainian Premier League',
)
PER_LEAGUE = 50
SEED = 'published-5094abc'
MIN_EDGE = 320
BATCH = 12


def pick_players(players, leagues=LEAGUES, per_league=PER_LEAGUE):
    groups = defaultdict(list)
    ids = set()
    for player in players:
        pid = str(player['id'])
        if pid in ids:
            raise ValueError('Duplicate player ID in the published roster')
        ids.add(pid)
        if player.get('league') in leagues:
            groups[player['league']].append(player)

    selected = []
    for league in leagues:
        if len(groups[league]) < per_league:
            raise ValueError(f'{league} has fewer than {per_league} profiles')
        ranked = sorted(groups[league], key=lambda p: sha256(
            f"{SEED}/{p['id']}".encode('utf-8')).digest())
        selected.extend(ranked[:per_league])
    return selected


def statement_values(entity, field):
    values = []
    for statement in entity.get('claims', {}).get(field, ()):
        if statement.get('rank') == 'deprecated':
            continue
        value = statement.get('mainsnak', {}).get('datavalue', {}).get('value')
        if value is not None:
            values.append(value)
    return values


def indexed_matches(people, entities):
    by_external = defaultdict(list)
    for person in people:
        by_external[transfermarkt_id(person)].append(person)
    found = defaultdict(list)
    for qid, item in entities.items():
        external = {value for value in statement_values(item, 'P2446') if isinstance(value, str)}
        for external_id in external & by_external.keys():
            found[external_id].append((qid, item))
    result = {}
    for external_id, candidates in found.items():
        if len(by_external[external_id]) != 1 or len(candidates) != 1:
            continue
        player = by_external[external_id][0]
        qid, entity = candidates[0]
        birth = str(player.get('birth') or '')[:10]
        birthdays = {value.get('time', '').lstrip('+')[:10]
                     for value in statement_values(entity, 'P569') if isinstance(value, dict)
                     and value.get('precision', 0) >= 11}
        files = {value for value in statement_values(entity, 'P18') if isinstance(value, str) and value}
        if birthdays == {birth} and birth and len(files) == 1:
            result[str(player['id'])] = (qid, next(iter(files)))
    return result


def lookup_indexed_batch(players):
    # Wikidata's indexed statement search supports OR on external IDs.
    # The index is discovery only. Check the statements on each actual item.
    ids = sorted({transfermarkt_id(p) for p in players})
    criteria = 'haswbstatement:' + '|'.join(f'P2446={value}' for value in ids)
    response = get(API_WD, {'action': 'query', 'format': 'json', 'list': 'search',
                           'srsearch': criteria, 'srnamespace': '0', 'srlimit': '50'})
    rows = (response.get('query') or {}).get('search')
    if not isinstance(rows, list) or response.get('continue'):
        raise ValueError('Incomplete Wikidata statement search')
    qids = sorted({row['title'] for row in rows if re.fullmatch(r'Q\d+', row.get('title', ''))})
    if not qids:
        return {}
    response = get(API_WD, {'action': 'wbgetentities', 'format': 'json',
                           'ids': '|'.join(qids), 'props': 'claims'})
    entities = response.get('entities')
    if not isinstance(entities, dict):
        raise ValueError('Wikidata did not return entity statements')
    matches = indexed_matches(players, entities)
    assets = commons_assets([filename for _, filename in matches.values()])
    output = {}
    for player_id, (qid, filename) in matches.items():
        candidate = assets.get(filename.replace('_', ' ').casefold())
        if candidate:
            output[player_id] = dict(candidate, wikidata_id=qid,
                                     identity_proof='Wikidata Transfermarkt ID+DOB+P18')
    return output


def baseline_photo(player):
    return all(player.get(key) for key in (
        'commonsPhoto', 'commonsSourcePage', 'commonsLicense', 'commonsLicenseUrl'
    ))


def status(photo):
    if not photo:
        return 'no_verified_commons_candidate'
    if photo.get('mime') not in {'image/jpeg', 'image/png', 'image/webp'}:
        return 'unsupported_raster'
    width, height = photo.get('width'), photo.get('height')
    if not all(type(value) is int and value >= MIN_EDGE for value in (width, height)):
        return 'insufficient_resolution'
    return 'awaiting_visual_review'


def summarize(roster, hits, reviews=None):
    reviews = reviews or {}
    groups = defaultdict(Counter)
    result = Counter()
    seen = defaultdict(set)
    for row in hits.values():
        content_hash = (row.get('photo') or {}).get('sha1')
        if content_hash:
            seen[content_hash].add(row['player_id'])
    duplicates = {pid for ids in seen.values() if len(ids) > 1 for pid in ids}
    for player in roster:
        pid = str(player['id'])
        row = hits.get(pid)
        for group in (result, groups[player['league']]):
            group['sampled'] += 1
            group['baseline_licensed'] += baseline_photo(player)
            if row is None:
                group['unresolved'] += 1
                continue
            group['checked'] += 1
            state = 'duplicate_image' if pid in duplicates else row['status']
            if state != 'awaiting_visual_review':
                group[state] += 1
                continue
            group['technical_candidates'] += 1
            if not baseline_photo(player):
                group['new_technical_candidates'] += 1
            verdict = reviews.get(pid, {}).get('approved')
            if verdict is True:
                group['visual_approved'] += 1
                group['new_usable_portraits'] += not baseline_photo(player)
            elif verdict is False:
                group['visual_rejected'] += 1
            else:
                group['awaiting_visual_review'] += 1
    return {'overall': dict(result), 'by_league': dict(groups),
            'duplicate_player_ids': sorted(duplicates)}


def save(report_path, payload, players):
    payload['summary'] = summarize(players, payload['profiles'], payload.get('visual_review'))
    payload['updated_at'] = datetime.now(timezone.utc).isoformat(timespec='seconds')
    report_path.parent.mkdir(parents=True, exist_ok=True)
    staged = report_path.with_suffix('.tmp')
    staged.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    staged.replace(report_path)


def record(player, photo, state=None):
    return {'player_id': str(player['id']), 'league': player['league'], 'name': player['name'],
            'baseline_licensed': baseline_photo(player), 'status': state or status(photo),
            'photo': photo}


def run(site, report_path):
    players = pick_players(load_site(site)['players'])
    cohort = [str(p['id']) for p in players]
    report = {'schema_version': 1, 'selection_seed': SEED, 'cohort': cohort,
              'profiles': {}, 'retry_after': None, 'last_error': None}
    if report_path.exists():
        report = json.loads(report_path.read_bytes())
        if report.get('cohort') != cohort or report.get('selection_seed') != SEED:
            raise ValueError('Pilot report belongs to a different roster or cohort')
        if (retry_at := report.get('retry_after')) and (
                datetime.fromisoformat(retry_at) > datetime.now(timezone.utc)):
            print('Portrait pilot deferred until', retry_at)
            return report['summary']
    hits = report['profiles']
    report.update(retry_after=None, last_error=None)
    pending = [p for p in players if str(p['id']) not in hits]
    identified = []
    for player in pending:
        if not player.get('birth'):
            hits[str(player['id'])] = record(player, None, 'birth_date_unavailable')
        else:
            identified.append(player)
    by_league = defaultdict(list)
    for player in identified:
        if transfermarkt_id(player):
            by_league[player['league']].append(player)
    linked = [player for wave in zip_longest(*by_league.values()) for player in wave if player is not None]
    unlinked = [p for p in identified if not transfermarkt_id(p)]
    try:
        for start in range(0, len(linked), BATCH):
            batch = linked[start:start + BATCH]
            photos = lookup_indexed_batch(batch)
            for player in batch:
                pid = str(player['id'])
                hits[pid] = record(player, photos.get(pid))
            save(report_path, report, players)
            print(f'Portrait pilot: checked {len(hits)} of {len(cohort)}', flush=True)
        for player in unlinked:
            photo = lookup(player)
            hits[str(player['id'])] = record(player, photo)
            save(report_path, report, players)
    except Quota as error:
        report['last_error'] = str(error)
        retry_after = error.retry_at or datetime.now(timezone.utc) + timedelta(hours=1)
        report['retry_after'] = retry_after.isoformat()
    except (OSError, ValueError, RuntimeError) as error:
        report['last_error'] = f'{type(error).__name__}: {error}'[:240]
    save(report_path, report, players)
    return report['summary']


def apply_reviews(site, report_path, review_path):
    players = pick_players(load_site(site)['players'])
    report = json.loads(report_path.read_bytes())
    if report.get('cohort') != [str(player['id']) for player in players]:
        raise ValueError('Review must use the original pilot roster')
    reviews = json.loads(review_path.read_bytes())
    duplicates = set(summarize(players, report['profiles'])['duplicate_player_ids'])
    for pid, verdict in reviews.items():
        candidate = report['profiles'].get(pid) or {}
        photo = candidate.get('photo') or {}
        if (pid in duplicates or candidate.get('status') != 'awaiting_visual_review'
                or not photo.get('sha1') or verdict.get('sha1') != photo['sha1']
                or type(verdict.get('approved')) is not bool or not verdict.get('reason')):
            raise ValueError(f'Review for {pid} does not match an eligible image revision')
    report['visual_review'] = {**report.get('visual_review', {}), **reviews}
    save(report_path, report, players)
    return report['summary']


def portrait_keys(asset):
    """Identify the same Commons original across thumbnails and URL spellings."""
    sha1 = str(asset.get('sha1') or '').strip().lower()
    keys = {('sha1', sha1)} if sha1 else set()
    filenames = [asset.get('file')]
    page = urlsplit(asset.get('file_page') or '')
    if page.hostname == 'commons.wikimedia.org' and page.path.startswith('/wiki/File:'):
        filenames.append(unquote(page.path).removeprefix('/wiki/File:'))
    media = asset.get('url') or ''
    if is_media_url(media):
        parts = urlsplit(media).path.split('/')
        if parts[1:3] == ['wikipedia', 'commons']:
            filenames.append(unquote(parts[-2 if 'thumb' in parts[3:4] else -1]))
    for name in filenames:
        if name:
            key = normalize('NFC', ' '.join(name.removeprefix('File:').replace('_', ' ').split())).casefold()
            if key:
                keys.add(('commons_file', key))
    return keys


def public_domain_mark(asset):
    label = ' '.join(str(asset.get('licence') or '').lower().split())
    url = urlsplit(asset.get('licence_url') or '')
    return ('public domain mark' in label or label == 'pdm'
            or url.hostname in ('creativecommons.org', 'www.creativecommons.org')
            and url.path.lower().startswith('/publicdomain/mark/'))


def generic_public_domain(asset):
    label = ' '.join(str(asset.get('licence') or '').lower().split())
    return label.startswith('public domain') or label == 'pd'


def export_rights_confirmed(asset):
    # A generic label and a link to the Commons help page give no
    # file-specific basis for reuse. CC0 is an explicit dedication.
    if public_domain_mark(asset) or generic_public_domain(asset):
        return False
    return bool(licence_ok({key: {'value': asset.get(field)} for key, field in (
        ('LicenseShortName', 'licence'), ('LicenseUrl', 'licence_url'), ('Artist', 'artist'),
    )}))


def export_cache(site, report_path, prior_path, output):
    if output.resolve() == prior_path.resolve():
        raise ValueError('Write the tested portraits to a separate candidate cache')
    report = json.loads(report_path.read_bytes())
    cache = json.loads(prior_path.read_bytes())
    assets = cache['photos']
    players = {str(player['id']): player for player in load_site(site)['players']}
    live_keys = {pid: portrait_keys({'file_page': player.get('commonsSourcePage'),
                                     'url': player.get('commonsPhoto')})
                 for pid, player in players.items() if player.get('commonsSourcePage')}
    owners = defaultdict(set)
    for pid, asset in list(assets.items()):
        keys = portrait_keys(asset)
        if public_domain_mark(asset) or (generic_public_domain(asset) and not keys & live_keys.get(pid, set())):
            del assets[pid]
            continue
        for key in keys:
            owners[key].add(pid)
    for pid, keys in live_keys.items():
        for key in keys:
            owners[key].add(pid)
    if any(len(ids) > 1 for ids in owners.values()):
        raise ValueError('Existing portrait assignments contain a duplicate Commons original')

    candidates = {}
    for pid, verdict in report.get('visual_review', {}).items():
        if not verdict.get('approved') or pid in assets or pid not in players:
            continue
        row = (report.get('profiles') or {}).get(pid) or {}
        asset = row.get('photo') or {}
        if (row.get('status') != 'awaiting_visual_review' or not asset.get('sha1')
                or verdict.get('sha1') != asset['sha1'] or row.get('baseline_licensed')
                or players[pid].get('commonsSourcePage') or not is_media_url(asset.get('url'))
                or not str(asset.get('file_page') or '').startswith('https://commons.wikimedia.org/wiki/File:')
                or status(asset) != 'awaiting_visual_review' or not export_rights_confirmed(asset)):
            continue
        keys = portrait_keys(asset)
        candidates[pid] = (asset, keys)
        for key in keys:
            owners[key].add(pid)
    accepted = {pid: asset for pid, (asset, keys) in candidates.items()
                if all(owners[key] == {pid} for key in keys)}
    assets.update(accepted)
    added = len(accepted)
    cache['matched'] = len(assets)
    output.parent.mkdir(parents=True, exist_ok=True)
    staged = output.with_suffix('.tmp')
    staged.write_text(json.dumps(cache, ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf-8')
    staged.replace(output)
    return added


def test_export_cache():
    from tempfile import TemporaryDirectory

    def asset(name, sha, **overrides):
        attrs = {'file': name, 'sha1': sha,
                 'file_page': 'https://commons.wikimedia.org/wiki/File:' + name,
                 'url': 'https://upload.wikimedia.org/wikipedia/commons/1/12/' + name,
                 'licence': 'CC BY 4.0', 'licence_url': 'https://creativecommons.org/licenses/by/4.0/',
                 'artist': 'Example Photographer', 'mime': 'image/jpeg', 'width': 720, 'height': 810}
        return {**attrs, **overrides}

    old = asset('Old.jpg', 'old-hash')
    cdn = 'https://upload.wikimedia.org/wikipedia/commons'
    stored = {
        'same_hash': asset('Renamed.jpg', 'old-hash'),
        'same_original': asset('Other.jpg', 'other-hash', url=f'{cdn}/thumb/1/12/Legacy%20Photo.jpg/250px-image.jpg'),
        'new_1': asset('A.jpg', 'shared-new'),
        'new_2': asset('B.jpg', 'shared-new'),
        'pdm': asset('Marked.jpg', 'pdm', licence='Public Domain Mark 1.0'),
        'pdm_url': asset('Marked2.jpg', 'pdm2', licence_url='https://creativecommons.org/publicdomain/mark/1.0/'),
        'no_rights_proof': asset('NoRights.jpg', 'domain', licence='Public domain',
                                 licence_url='https://commons.wikimedia.org/wiki/Commons:Licensing'),
        'cc0': asset('Allowed.jpg', 'allowed', licence='CC0',
                     licence_url='https://creativecommons.org/publicdomain/zero/1.0/'),
        'approved': asset('Person.jpg', 'unique'),
    }
    published_domain = asset('LegacyDomain.jpg', 'published-domain', licence='Public domain',
                             licence_url='https://commons.wikimedia.org/wiki/Commons:Licensing')
    players = [{'id': pid} for pid in stored] + [
        {'id': 'published_domain', 'commonsSourcePage': published_domain['file_page']},
        {'id': 'old', 'commonsSourcePage': old['file_page']},
        {'id': 'legacy', 'commonsSourcePage': 'https://commons.wikimedia.org/wiki/File:Legacy_Photo.jpg'},
    ]
    report = {
        'profiles': {pid: {'photo': image, 'status': 'awaiting_visual_review'} for pid, image in stored.items()},
        'visual_review': {pid: {'approved': True, 'sha1': image['sha1']} for pid, image in stored.items()},
    }
    with TemporaryDirectory() as directory:
        folder = Path(directory)
        site, reviews, prior, output = (folder / name for name in ('site.html', 'reviews.json', 'old.json', 'new.json'))
        site.write_text('<script id="embeddedData" type="application/json">'
                        + json.dumps({'players': players}) + '</script>', encoding='utf-8')
        reviews.write_text(json.dumps(report), encoding='utf-8')
        earlier_cache = {'old': old, 'pdm': stored['pdm'], 'no_rights_proof': stored['no_rights_proof'],
                         'published_domain': published_domain}
        prior.write_text(json.dumps({'photos': earlier_cache}), encoding='utf-8')
        assert export_cache(site, reviews, prior, output) == 2
        published = json.loads(output.read_bytes())
        assert published['photos'] == {'old': old, 'cc0': stored['cc0'], 'approved': stored['approved'],
                                       'published_domain': published_domain}
        assert json.loads(prior.read_bytes())['photos'] == earlier_cache


def selftest():
    players = [{'id': str(i), 'league': 'MLS', 'name': f'P {i}'} for i in range(12)]
    selected = pick_players(players, ('MLS',), 4)
    assert selected == pick_players(list(reversed(players)), ('MLS',), 4)
    assert len({p['id'] for p in selected}) == 4
    sample = {'width': 720, 'height': 810, 'mime': 'image/jpeg', 'sha1': 'same-image'}
    assert status(sample) == 'awaiting_visual_review'
    assert status(dict(sample, width=200)) == 'insufficient_resolution'
    hit = {p['id']: record(p, sample) for p in selected[:2]}
    counts = summarize(selected, hit)['overall']
    assert counts['duplicate_image'] == counts['unresolved'] == 2
    assert not counts.get('new_technical_candidates')
    only = {selected[0]['id']: record(selected[0], sample)}
    accepted = {selected[0]['id']: {'approved': True, 'sha1': 'same-image', 'reason': 'individual portrait'}}
    assert summarize(selected, only, accepted)['overall']['new_usable_portraits'] == 1
    subject = {'id': 'p', 'tm_player_id': '123', 'birth': '2000-02-03'}
    statement = lambda value: {'mainsnak': {'datavalue': {'value': value}}}
    claims = {'P2446': [statement('123')], 'P18': [statement('Example.jpg')],
              'P569': [statement({'time': '+2000-02-03T00:00:00Z', 'precision': 11})]}
    entities = {'Q42': {'claims': claims}}
    assert indexed_matches([subject], entities) == {'p': ('Q42', 'Example.jpg')}
    assert not indexed_matches([subject], {**entities, 'Q123': entities['Q42']})
    no_day = {**claims, 'P569': [statement({'time': '+2000-02-03T00:00:00Z', 'precision': 9})]}
    assert not indexed_matches([subject], {'Q42': {'claims': no_day}})
    test_export_cache()
    print('Deterministic cohort, exact indexed identity, final export rights and duplicate checks PASS')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--site', type=Path)
    parser.add_argument('--report', type=Path)
    parser.add_argument('--reviews', type=Path, help='Record visual checks without re-querying providers')
    parser.add_argument('--base-cache', type=Path)
    parser.add_argument('--export-cache', type=Path)
    parser.add_argument('--self-test', action='store_true')
    args = parser.parse_args()
    if args.self_test:
        selftest()
        return
    if not args.site or not args.report:
        parser.error('--site and --report are required')
    summary = (apply_reviews(args.site, args.report, args.reviews) if args.reviews
               else run(args.site, args.report))
    if args.export_cache:
        if not args.base_cache or not args.reviews:
            parser.error('--export-cache requires --base-cache and explicit --reviews')
        summary['exported_new_images'] = export_cache(args.site, args.report, args.base_cache, args.export_cache)
    print(json.dumps(summary, ensure_ascii=True, sort_keys=True))


if __name__ == '__main__':
    main()
