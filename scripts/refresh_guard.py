#!/usr/bin/env python3
"""Keep the previous valid provider snapshot until its replacement passes checks."""
from __future__ import annotations

import argparse
import datetime as dt
import gzip
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from audit_coverage import load_site
from audit_match_consistency import audit as audit_match_consistency

ROOT = Path(__file__).resolve().parents[1]
PROVIDERS = {
    'api': ('sync_api.py', 'live.json', 'records', list, 420),
    'asa': ('sync_asa_mls.py', 'asa_mls.json', 'seasons', dict, 280),
    'pitch': ('sync_pitchapi.py', 'pitchapi.json.gz', 'matches', dict, 1420),
    'lineups': ('sync_lineups.py', 'pitchapi.json.gz', 'matches', dict, 520),
    'free': ('sync_free.py', 'free_sources.json', 'matches', dict, 240),
    'pl': ('sync_pl.py', 'pl_current.json', 'players', dict, 180),
    'contracts': ('sync_contracts.py', 'contract_enrichment.json', 'profiles', dict, 180),
    'photos': ('commons_photos.py', 'commons_photos.json', 'photos', dict, 160),
}


def load_json(path):
    if path.suffix == '.gz':
        with gzip.open(path, 'rt', encoding='utf-8') as stream:
            return json.load(stream)
    return json.loads(path.read_bytes())


def ensure_snapshot(before, after, field, expected_type, append_only=False):
    if not isinstance(after, dict) or not isinstance(after.get(field), expected_type):
        raise ValueError('provider output has an invalid schema')
    old = before.get(field)
    new = after[field]
    if old and not new:
        raise ValueError('provider output would erase confirmed observations')
    if append_only and old and old.keys()-new.keys():
        raise ValueError('provider output would lose cached match IDs')


def guarded_update(target, previous, command, cwd, timeout, field, field_type):
    before = load_json(previous) if previous.is_file() else {}
    with TemporaryDirectory(prefix='transferlab-snapshot-') as scratch:
        backup = Path(scratch)/'prior'
        if target.exists():
            shutil.copyfile(target, backup)
        try:
            subprocess.run(command, check=True, cwd=cwd, timeout=timeout)
            if backup.exists() and not target.is_file():
                raise ValueError('provider removed the previous snapshot')
            if target.is_file():
                after = load_json(target)
                ensure_snapshot(before, after, field, field_type, append_only=field=='matches'
                                and target.name=='pitchapi.json.gz')
            else:
                after = before
        except (OSError, ValueError, EOFError, subprocess.SubprocessError) as error:
            if backup.exists():
                # Restore by rename in the same repository directory.
                restoration = target.with_suffix('.restore')
                shutil.copyfile(backup, restoration)
                restoration.replace(target)
            elif target.exists():
                target.unlink()
            return 'retained_after_error', type(error).__name__, before
    return ('updated' if after!=before else 'unchanged'), None, after


def run_provider(provider, registry, report_path):
    script, filename, field, field_type, timeout = PROVIDERS[provider]
    target = ROOT/'data'/filename
    previous = target if target.exists() or target.suffix!='.gz' else target.with_suffix('')
    command = [sys.executable, str(ROOT/'scripts'/script)]
    if provider=='pitch' and registry:
        command.extend(('--registry',str(registry.resolve())))
    if provider=='asa' and registry:
        command.extend(('--site',str(registry.resolve())))
    result, error, snapshot = guarded_update(target, previous, command, ROOT, timeout, field, field_type)
    report = {'provider': provider, 'result': result, 'records': len(snapshot.get(field) or ()),
              'as_of': snapshot.get('lineup_sync_at') if provider=='lineups' else
                        snapshot.get('updated_at') or snapshot.get('last_success_at')
                        or snapshot.get('published_at') or snapshot.get('last_check')
                        or snapshot.get('checked_at'),
              'attempted_at': dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')}
    if error:
        report['error'] = error
        print(f'::warning::{provider} refresh failed ({error}). Retained the previous valid snapshot.')
    if provider=='pitch':
        report['matches_changed_by_season'] = snapshot.get('matches_changed_by_season') or {}
        report['provider_quota'] = snapshot.get('provider_quota') or {}
        report['requests_attempted'] = snapshot.get('requests_used')
    if provider=='lineups':
        report['confirmed_matches'] = (snapshot.get('lineup_refresh_stats') or {}).get('confirmed_matches')
    if provider=='asa':
        report['profiles_by_season']={year:len(data.get('players') or {}) for year,data in
                                      (snapshot.get('seasons') or {}).items()}
    report_path.parent.mkdir(exist_ok=True,parents=True)
    report_path.write_text(json.dumps(report,sort_keys=True)+'\n',encoding='utf-8')
    print(json.dumps(report,sort_keys=True))


def verify_build(site, baseline=None):
    root = load_site(site)
    ids = [str(p['id']) for p in root['players']]
    if len(ids)<10000 or len(ids)!=len(set(ids)):
        raise RuntimeError('Missing or duplicate player IDs')
    if baseline and ids and set(ids)!={str(p['id']) for p in load_site(baseline)['players']}:
        raise RuntimeError('The refresh changed membership of the existing player registry')
    report = audit_match_consistency(root)
    if report['inconsistent_rows']:
        raise RuntimeError(f'{report["inconsistent_rows"]} player-statistic rows failed match validation')
    print('Verified',len(ids),'unique profiles and',report['tournament_rows_checked'],'tournament rows')


def selftest():
    with TemporaryDirectory() as scratch:
        root = Path(scratch)
        target = root/'source.json'
        target.write_text('{"players":{"one":42}}',encoding='utf-8')
        invalid = [sys.executable, '-c', 'from pathlib import Path; Path("source.json").write_text("{}")']
        status, _, data = guarded_update(target, target, invalid, root, 10, 'players', dict)
        assert status=='retained_after_error' and data['players']=={'one':42}
        assert load_json(target)==data
        good = [sys.executable, '-c', 'from pathlib import Path; Path("source.json").write_text(\'{"players":{"one":42,"two":99}}\')']
        status, _, data = guarded_update(target, target, good, root, 10, 'players', dict)
        assert status=='updated' and len(data['players'])==2
    print('Valid replacements and last-good snapshot rollback PASS')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--provider',choices=PROVIDERS)
    parser.add_argument('--registry',type=Path)
    parser.add_argument('--report',type=Path)
    parser.add_argument('--verify-site',type=Path)
    parser.add_argument('--baseline-site',type=Path)
    parser.add_argument('--self-test',action='store_true')
    args = parser.parse_args()
    if args.self_test:
        selftest()
    elif args.verify_site:
        verify_build(args.verify_site,args.baseline_site)
    elif args.provider and args.report:
        run_provider(args.provider,args.registry,args.report)
    else:
        parser.error('Specify a provider and a report file, or a built site to verify')


if __name__ == '__main__':
    main()
