#!/usr/bin/env python3
"""Bind publication eligibility to the actual validated input and Pages bytes."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

from audit_coverage import load_site
from commons_photos import is_media_url, licence_ok

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOTS = (
    'pitchapi.json.gz', 'pitchapi.json', 'pl_current.json', 'live.json', 'asa_mls.json',
    'free_sources.json', 'commons_photos.json', 'verified_commons_photos.json',
    'verified_commons_rights.json', 'contract_enrichment.json', 'verified_current_contracts.json',
    'verified_roster.json',
)
PUBLIC_SNAPSHOTS = ('commons_photos.json', 'free_sources.json', 'live.json', 'pl_current.json')
RECEIPT = 'data/refresh_status.json'
MANIFEST = 'data/refresh_manifest.json'


def hash_file(path):
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


def snapshot_digests(data=ROOT/'data'):
    return {name: hash_file(data/name) for name in SNAPSHOTS if (data/name).is_file()}


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')) + '\n').encode()


def read_json(path, default=None):
    return json.loads(path.read_bytes()) if path.is_file() else default


def candidate_fingerprint(site, data=ROOT/'data'):
    # Freeze inputs and the site files covered by roster, content and browser
    # checks. Audits add their own data files before the release is sealed.
    core = [site/'index.html', *sorted((site/'assets').glob('*')), site/'bughunt.html']
    core.extend(site/'data'/name for name in PUBLIC_SNAPSHOTS)
    return {'snapshot_sha256': snapshot_digests(data),
            'tested_files': {path.relative_to(site).as_posix(): hash_file(path) for path in core if path.is_file()}}


def site_manifest(site):
    result = {}
    for path in sorted(site.rglob('*')):
        if not path.is_file():
            continue
        relative = path.relative_to(site).as_posix()
        if relative in (RECEIPT, MANIFEST):
            continue
        result[relative] = hash_file(path)
    return result


def portrait(profile):
    url, page = profile.get('commonsPhoto'), profile.get('commonsSourcePage')
    licence_url = urlsplit(profile.get('commonsLicenseUrl') or '')
    if (licence_url.netloc != 'creativecommons.org' or not licence_url.path.startswith(
            ('/licenses/by/', '/licenses/by-sa/', '/publicdomain/zero/'))):
        return None
    rights = licence_ok({key: {'value': profile.get(field)} for key, field in (
        ('LicenseShortName', 'commonsLicense'), ('LicenseUrl', 'commonsLicenseUrl'), ('Artist', 'commonsArtist'),
    )})
    if rights and is_media_url(url) and str(page or '').startswith('https://commons.wikimedia.org/wiki/File:'):
        return page, urlsplit(url).path, rights['licence_url'].rstrip('/'), rights['artist']
    return None


def contract(profile):
    expiry = profile.get('contractUntilCurrent') or profile.get('contractThroughYear')
    if expiry and profile.get('contractSource') and profile.get('contractSourceAsOf') and profile.get('team'):
        return expiry, profile['team'], profile.get('contractPrecision')
    return None


def rendered_profile_changes(before, after, trusted):
    old = {str(player['id']): player for player in before['players']}
    changes = {}
    for source, feature, eligible in (
        ('photos', portrait, {'photos'}),
        ('contracts', contract, {'contracts', 'premier_league'}),
    ):
        if not eligible.intersection(trusted):
            continue
        count = sum(bool(value := feature(player)) and value != feature(old.get(str(player['id']), {}))
                    for player in after['players'])
        if count:
            changes[source] = count
    return changes


def seal(site, checked, draft, baseline=None, data=ROOT/'data'):
    fingerprint = candidate_fingerprint(site, data)
    if fingerprint != checked:
        raise ValueError('Candidate bytes changed after validation started. Rerun the validation.')
    if draft and draft['snapshot_sha256'] != fingerprint['snapshot_sha256']:
        raise ValueError('Provider snapshot changed after its receipt was issued')
    snapshot_hash = sha256(json_bytes(fingerprint['snapshot_sha256'])).hexdigest()
    recovery = (draft or {}).get('publication_recovery')
    if recovery is not None:
        prior = read_json(data/Path(RECEIPT).name)
        binding = release_binding(prior) if isinstance(prior, dict) else None
        if (not isinstance(recovery, dict) or not binding
                or prior['snapshot_sha256'] != fingerprint['snapshot_sha256']
                or recovery.get('snapshot_sha256') != snapshot_hash
                or any(recovery.get(field) != prior.get(field) for field in ('run_id', 'run_attempt'))):
            raise ValueError('Recovery inputs differ from the previously validated snapshot')
    report = dict(draft or {'status': 'build', 'as_of': datetime.now(timezone.utc).isoformat()})
    if draft and baseline:
        changes = rendered_profile_changes(load_site(baseline), load_site(site/'index.html'),
                                           draft.get('verified_snapshot_sources') or ())
        if changes:
            report['updated_profile_sources'] = {**report.get('updated_profile_sources', {}), **changes}
            if report['status'] in ('failed', 'unchanged'):
                report['status'] = 'partial'
    report['snapshot_sha256'] = fingerprint['snapshot_sha256']
    report['schema_version'] = 3
    files = site_manifest(site)
    for relative in files:
        if relative.endswith('.json'):
            json.loads((site/relative).read_bytes())
    payload = json_bytes(files)
    report['publication'] = {'snapshot_sha256': snapshot_hash,
                             'payload_sha256': sha256(payload).hexdigest()}
    (site/MANIFEST).parent.mkdir(parents=True, exist_ok=True)
    (site/MANIFEST).write_bytes(payload)
    (site/RECEIPT).write_bytes(json_bytes(report))
    return report


def release_binding(report):
    binding = report.get('publication')
    snapshots = report.get('snapshot_sha256')
    if (report.get('schema_version') != 3 or not isinstance(binding, dict) or not isinstance(snapshots, dict)
            or not snapshots or binding.get('snapshot_sha256') != sha256(json_bytes(snapshots)).hexdigest()):
        return None
    digest = binding.get('payload_sha256')
    return binding if isinstance(digest, str) and len(digest) == 64 and all(c in '0123456789abcdef' for c in digest) else None


def verify_seal(site, report_path, data=ROOT/'data'):
    report = read_json(report_path)
    if report != read_json(site/RECEIPT) or not isinstance(report, dict) or not release_binding(report):
        raise ValueError('Missing or changed validation receipt')
    expected = {'snapshot_sha256': sha256(json_bytes(snapshot_digests(data))).hexdigest(),
                'payload_sha256': sha256(json_bytes(site_manifest(site))).hexdigest()}
    if report['publication'] != expected or hash_file(site/MANIFEST) != expected['payload_sha256']:
        raise ValueError('Validated input or Pages payload changed. Rerun the validation.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=('capture', 'seal', 'verify'))
    parser.add_argument('--site', type=Path, default=ROOT/'_site')
    parser.add_argument('--checked', type=Path)
    parser.add_argument('--draft', type=Path)
    parser.add_argument('--require-draft', action='store_true')
    parser.add_argument('--baseline-site', type=Path)
    parser.add_argument('--receipt', type=Path)
    args = parser.parse_args()
    if args.operation == 'verify':
        verify_seal(args.site, args.receipt)
        return
    if args.operation == 'capture':
        current = candidate_fingerprint(args.site)
        args.checked.parent.mkdir(parents=True, exist_ok=True)
        args.checked.write_bytes(json_bytes(current))
        return
    draft = read_json(args.draft) if args.draft else None
    if args.require_draft and not isinstance(draft, dict):
        parser.error('The daily candidate requires its import evidence')
    baseline = args.baseline_site if args.baseline_site and args.baseline_site.is_file() else None
    report = seal(args.site, read_json(args.checked), draft, baseline)
    args.receipt.write_bytes(json_bytes(report))
    verify_seal(args.site, args.receipt)
    publish = draft is None or report['status'] in ('full', 'partial')
    if output := os.getenv('GITHUB_OUTPUT'):
        with Path(output).open('a', encoding='utf-8') as stream:
            stream.write(f"publish={'true' if publish else 'false'}\n")
    print(json.dumps({'status':report['status'], 'publish':publish, 'binding':report['publication'],
                      'updated_profile_sources':report.get('updated_profile_sources',{})}, sort_keys=True))


if __name__ == '__main__':
    main()
