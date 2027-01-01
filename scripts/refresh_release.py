#!/usr/bin/env python3
"""Bind publication eligibility to the actual validated input and Pages bytes."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path, PurePosixPath
import tarfile
from tempfile import TemporaryDirectory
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


def candidate_fingerprint(site, data=ROOT/'data', *, mobile=False):
    # Freeze inputs and the site files covered by roster, content and browser
    # checks. Audits add their own data files before the release is sealed.
    core = [site/'index.html', *sorted((site/'assets').glob('*')), site/'bughunt.html']
    core.extend(site/'data'/name for name in PUBLIC_SNAPSHOTS)
    result = {'snapshot_sha256': snapshot_digests(data),
              'tested_files': {path.relative_to(site).as_posix(): hash_file(path) for path in core if path.is_file()}}
    if mobile:
        from mobile_v8 import source_digests
        result['mobile_sources'] = source_digests()
    return result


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


def seal(site, checked, draft, baseline=None, data=ROOT/'data', *, mobile=False):
    fingerprint = candidate_fingerprint(site, data, mobile=mobile)
    if fingerprint != checked:
        raise ValueError('Candidate bytes changed after validation started. Rerun the validation.')
    if draft and draft['snapshot_sha256'] != fingerprint['snapshot_sha256']:
        raise ValueError('Provider snapshot changed after its receipt was issued')
    snapshot_hash = sha256(json_bytes(fingerprint['snapshot_sha256'])).hexdigest()
    if draft and 'publication_recovery' in draft:
        raise ValueError('A new candidate cannot inherit a recovery receipt')
    report = dict(draft or {
        'status': 'build',
        'as_of': datetime.now(timezone.utc).isoformat(),
        'run_id': positive_int(os.getenv('GITHUB_RUN_ID')),
        'run_attempt': positive_int(os.getenv('GITHUB_RUN_ATTEMPT')),
    })
    if draft and baseline:
        changes = rendered_profile_changes(load_site(baseline), load_site(site/'index.html'),
                                           draft.get('verified_snapshot_sources') or ())
        if changes:
            report['updated_profile_sources'] = {**report.get('updated_profile_sources', {}), **changes}
            if report['status'] in ('failed', 'unchanged'):
                report['status'] = 'partial'
    report['snapshot_sha256'] = fingerprint['snapshot_sha256']
    report['schema_version'] = 3
    if mobile:
        # Complete all legacy checks *before* replacing its renderer. The
        # recovery path above never imports or rebuilds a Mobile snapshot.
        from mobile_v8 import publish_candidate
        def stable():
            return candidate_fingerprint(site, data, mobile=True) == checked
        publish_candidate(site, data, stable)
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


def positive_int(value):
    if isinstance(value, str) and value.isascii() and value.isdigit():
        value = int(value)
    return value if type(value) is int and value > 0 else None


def verify_payload(site, report):
    if not isinstance(report, dict) or not release_binding(report):
        raise ValueError('Missing validation receipt')
    if (site/RECEIPT).read_bytes() != json_bytes(report):
        raise ValueError('The saved release receipt differs from the verified receipt')
    digest = report['publication']['payload_sha256']
    actual = json_bytes(site_manifest(site))
    if sha256(actual).hexdigest() != digest or (site/MANIFEST).read_bytes() != actual:
        raise ValueError('Validated Pages payload changed. Rerun the validation.')


def verify_seal(site, report_path, data=ROOT/'data'):
    report = read_json(report_path)
    verify_payload(site, report)
    if report['snapshot_sha256'] != snapshot_digests(data):
        raise ValueError('Validated input changed. Rerun the validation.')


def recovery_receipt(original, run_id, attempt):
    if not positive_int(run_id) or not positive_int(attempt):
        raise ValueError('Missing recovery run identity')
    return {**original, 'run_id': run_id, 'run_attempt': attempt,
            'publication_recovery': {
                'run_id': original['run_id'], 'run_attempt': original['run_attempt'],
                'payload_sha256': original['publication']['payload_sha256'],
            }}


def restore_artifact(archive, site, original, origin, destination):
    """Restore the checked package; only the publication receipt gets a new run ID."""
    if (not isinstance(original, dict) or not release_binding(original)
            or original.get('status') not in ('build', 'full', 'partial')
            or original.get('publication_recovery') is not None
            or tuple(original.get(k) for k in ('run_id', 'run_attempt')) != origin
            or not all(positive_int(value) for value in origin)):
        raise ValueError('Saved receipt does not authorize this artifact')
    if site.exists():
        raise ValueError('Restore destination must be empty')
    with TemporaryDirectory(dir=site.parent) as staging:
        candidate = Path(staging)/'site'
        with tarfile.open(archive, 'r:') as payload:
            paths = set()
            for member in payload.getmembers():
                name = PurePosixPath(member.name)
                if (name.is_absolute() or '..' in name.parts or '\\' in member.name
                        or name in paths or not (member.isfile() or member.isdir())):
                    raise ValueError('Unsafe or duplicate path in saved Pages artifact')
                paths.add(name)
            payload.extractall(candidate, filter='data')
        verify_payload(candidate, original)
        report = recovery_receipt(original, *destination)
        (candidate/RECEIPT).write_bytes(json_bytes(report))
        verify_payload(candidate, report)
        candidate.rename(site)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=('capture', 'seal', 'verify', 'restore'))
    parser.add_argument('--site', type=Path, default=ROOT/'_site')
    parser.add_argument('--checked', type=Path)
    parser.add_argument('--draft', type=Path)
    parser.add_argument('--require-draft', action='store_true')
    parser.add_argument('--baseline-site', type=Path)
    parser.add_argument('--receipt', type=Path)
    parser.add_argument('--archive', type=Path)
    parser.add_argument('--origin-run', type=int)
    parser.add_argument('--origin-attempt', type=int)
    args = parser.parse_args()
    if args.operation == 'restore':
        report = restore_artifact(
            args.archive, args.site, read_json(args.receipt),
            (args.origin_run, args.origin_attempt),
            (positive_int(os.getenv('GITHUB_RUN_ID')), positive_int(os.getenv('GITHUB_RUN_ATTEMPT'))),
        )
        print('Restored checked Pages payload ' + report['publication']['payload_sha256'])
        return
    if args.operation == 'verify':
        verify_seal(args.site, args.receipt)
        return
    if args.operation == 'capture':
        current = candidate_fingerprint(args.site, mobile=True)
        args.checked.parent.mkdir(parents=True, exist_ok=True)
        args.checked.write_bytes(json_bytes(current))
        return
    draft = read_json(args.draft) if args.draft else None
    if args.require_draft and not isinstance(draft, dict):
        parser.error('The daily candidate requires its import evidence')
    baseline = args.baseline_site if args.baseline_site and args.baseline_site.is_file() else None
    report = seal(args.site, read_json(args.checked), draft, baseline, mobile=True)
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
