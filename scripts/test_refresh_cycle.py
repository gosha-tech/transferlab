#!/usr/bin/env python3
"""Exercise daily refresh, content validation and Pages recovery offline."""
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import tarfile
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from refresh_guard import guarded_update
from refresh_release import (MANIFEST, RECEIPT, candidate_fingerprint, hash_file, json_bytes, restore_artifact,
                             read_json, seal, snapshot_digests, verify_seal)
from sync_contracts import store_lookup
import verify_current_sync as verification
from verify_current_sync import published_today, scheduled_plan

SCRIPTS = Path(__file__).resolve().parent


def write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(json_bytes(payload))


def registry(path, player):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('<script id="embeddedData" type="application/json">'
                    + json.dumps({'players': [player]}) + '</script>', encoding='utf-8')


def import_mls(folder, site, data):
    source = folder/'asa-input'
    target = data/'asa_mls.json'
    write(source/'players.json',[{'player_id':'asa-p','player_name':'Sample Player','birth_date':'2000-04-05'}])
    write(source/'teams.json',[{'team_id':'home','team_name':'Sample FC'}])

    def provide(ids):
        fixtures = [{'game_id':mid,'status':'FullTime','season_name':2025,
                     'date_time_utc':'2025-05-01T19:00:00Z','home_team_id':'home','away_team_id':'away'} for mid in ids]
        write(source/'games.json',fixtures)
        write(source/'player-games-2025-05-01_2025-05-01.json',[
            {'game_id':mid,'player_id':'asa-p','team_id':'home','minutes_played':90,'goals':1,'primary_assists':0}
            for mid in ids
        ])

    def guarded_import():
        cmd = [sys.executable,str(SCRIPTS/'sync_asa_mls.py'),'--source',str(source),'--site',str(site),
               '--output',str(target),'--year','2025']
        return guarded_update(target,target,cmd,folder,20,'seasons',dict,'asa')

    provide(['game-1'])
    first, _, _, _ = guarded_import()
    assert first == 'updated'
    old = read_json(target)
    assert target.read_bytes().endswith(bytes([10]))
    provide(['game-1','game-2'])
    second, _, _, proof = guarded_import()
    assert second == 'updated' and proof['snapshot']['sha256'] == hash_file(target)
    saved = target.read_bytes()
    season = read_json(target)['seasons']['2025']
    assert season['observed_fixture_ids'] == ['game-1','game-2']
    assert season['players']['p']['stats'] == {'matches':2,'minutes':180,'goals':2,'assists':0}
    assert old['seasons']['2025']['players']['p']['stats']['goals'] == 1
    provide(['game-1','replacement'])
    result, _, _, _ = guarded_import()
    assert result == 'retained_after_error' and target.read_bytes() == saved


def assert_rejected(action):
    try:
        action()
    except ValueError:
        return
    raise AssertionError('Modified candidate accepted')


def run_import(root, data, baseline_hashes, reserve):
    """Exercise the same CLI that authorizes the candidate in GitHub Actions."""
    baseline_file = root/'starting-digests.json'
    draft_file = root/'reserve-draft.json'
    write(baseline_file, baseline_hashes)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return (reserve + timedelta(minutes=5)).astimezone(tz)

    command = ['verify_current_sync.py', '--provider-reports', str(root/'reports'),
               '--baseline-snapshot', str(baseline_file), '--output', str(draft_file)]
    environment = {'REFRESH_STARTED_AT': reserve.isoformat(), 'GITHUB_RUN_ID':'456', 'GITHUB_RUN_ATTEMPT':'1'}
    with (patch.dict(os.environ, environment, clear=True), patch.object(sys, 'argv', command),
          patch.object(verification, 'datetime', Clock), patch.object(verification, 'DATA', data),
          patch.object(verification, 'snapshot_digests', lambda: snapshot_digests(data)),
          redirect_stdout(StringIO())):
        verification.main()
    return read_json(draft_file)


def publication_cycle(root):
    site, data = root/'site', root/'data'
    data.mkdir()
    baseline = root/'baseline.html'
    person = {'id':'p','name':'Sample Player','birth':'2000-04-05','team':'Sample FC'}
    registry(baseline, person)
    import_mls(root, baseline, data)

    approved = {**person,
        'commonsPhoto':'https://upload.wikimedia.org/wikipedia/commons/1/12/Football.jpg',
        'commonsSourcePage':'https://commons.wikimedia.org/wiki/File:Football.jpg',
        'commonsLicense':'CC BY 4.0','commonsLicenseUrl':'https://creativecommons.org/licenses/by/4.0/',
        'commonsArtist':'Example Photographer','contractSource':'https://www.thesportsdb.com/example',
        'contractSourceAsOf':'2026-12-17','contractThroughYear':'2029','contractPrecision':'year_only'}
    write(data/'commons_photos.json', {'photos':{'p':{'url':approved['commonsPhoto']}}})
    write(data/'contract_enrichment.json', {'profiles':{'p':{'contractThroughYear':'2029'}}})
    registry(site/'index.html', approved)
    checked = candidate_fingerprint(site,data)
    proof_hashes = snapshot_digests(data)
    day = datetime(2026,12,17,4,10,tzinfo=timezone.utc)
    draft = {'status':'failed','run_id':123,'run_attempt':1,'as_of':day.isoformat(),
             'snapshot_sha256':proof_hashes,'updated_current_sources':[],'providers':{},
             'verified_snapshot_sources':['photos','contracts']}

    assert seal(site,checked,{**draft,'verified_snapshot_sources':[]},baseline,data)['status'] == 'failed'
    changed = {**approved, 'commonsArtist':'Changed after checks'}
    registry(site/'index.html', changed)
    assert_rejected(lambda: seal(site,checked,draft,baseline,data))
    registry(site/'index.html', approved)
    receipt = seal(site,checked,draft,baseline,data)
    assert receipt['status'] == 'partial' and not receipt['updated_current_sources']
    assert receipt['updated_profile_sources'] == {'photos':1,'contracts':1}
    write(data/'refresh_status.json',receipt)
    verify_seal(site,data/'refresh_status.json',data)
    payload = root/'pages.tar'
    with tarfile.open(payload,'w') as archive:
        archive.add(site,arcname='.')
    with tarfile.open(payload) as archive:
        archive.extractall(root/'downloaded',filter='data')
    verify_seal(root/'downloaded',data/'refresh_status.json',data)

    json_file = site/'data'/'public-fixtures.json'
    write(json_file, {'edited_after_validation':True})
    assert_rejected(lambda: verify_seal(site,data/'refresh_status.json',data))
    json_file.unlink()
    write(data/'contract_enrichment.json', {'profiles': {'p':{'contractThroughYear':'2030'}}})
    assert_rejected(lambda: verify_seal(site,data/'refresh_status.json',data))
    write(data/'contract_enrichment.json', {'profiles': {'p':{'contractThroughYear':'2029'}}})
    verify_seal(site,data/'refresh_status.json',data)

    reserve = day + timedelta(minutes=87)
    manifest = hash_file(site/MANIFEST)

    def lookup(path):
        run_id = int(path.split('/')[1])
        assert run_id in (123,456)
        attempt = f'runs/{run_id}/attempts/1'
        if path == attempt:
            return {'id':run_id,'run_attempt':1,'head_branch':'main','path':'.github/workflows/pages.yml'}
        assert path == attempt+'/jobs?per_page=100'
        when = day if run_id == 123 else reserve
        names = ('Seal the validated Pages payload','Persist the complete verified data update') if run_id == 123 else (
            'Verify the saved Pages artifact',)
        steps = [{'name':name,'conclusion':'success','completed_at':when.isoformat()} for name in names]
        result = 'failure' if run_id == 123 else 'success'
        return {'jobs': [
            {'name':'build' if run_id == 123 else 'restore','run_id':run_id,
             'conclusion':'success','steps':steps},
            {'name':'deploy','run_id':run_id,'conclusion':result,'steps':[
                {'name':'Publish site','conclusion':result,'completed_at':when.isoformat()}]},
        ]}

    assert scheduled_plan(receipt,None,None,reserve,lookup) == ('restore',(123,1))
    # Dot's regression. A later timestamp does not alter the saved HTML.
    snapshot = data/'asa_mls.json'
    snapshot_before = snapshot.read_bytes()
    changed = read_json(snapshot)
    changed['updated_at'] = reserve.isoformat()
    write(snapshot,changed)
    assert snapshot_digests(data) != proof_hashes
    report = restore_artifact(payload,root/'restored',receipt,(123,1),(456,1))
    assert (root/'restored'/'index.html').read_bytes() == (site/'index.html').read_bytes()
    assert hash_file(root/'restored'/MANIFEST) == manifest
    assert snapshot.read_bytes() != snapshot_before
    assert report['publication'] == receipt['publication']
    assert read_json(root/'restored'/RECEIPT) == report
    assert published_today(report,reserve,lookup,expected=receipt,manifest_digest=manifest)
    assert scheduled_plan(receipt,report,manifest,reserve,lookup) == ('skip',None)
    assert scheduled_plan(receipt,report,manifest,reserve,lookup,can_skip=False) == ('import',None)
    assert scheduled_plan(receipt,report,manifest,reserve+timedelta(days=1),lookup) == ('import',None)
    assert not published_today(dict(report,as_of=reserve.isoformat()),reserve,lookup,
                               expected=receipt,manifest_digest=manifest)
    assert not published_today(report,reserve,lookup,expected=receipt,manifest_digest='bad digest')
    assert_rejected(lambda: restore_artifact(payload,root/'wrong-attempt',receipt,(123,2),(456,1)))

    # A changed archive must fail even when its receipt and manifest are intact.
    changed_artifact = root/'tampered.tar'
    registry(site/'index.html',{**approved,'contractThroughYear':'2050'})
    with tarfile.open(changed_artifact,'w') as archive:
        archive.add(site,arcname='.')
    assert_rejected(lambda: restore_artifact(changed_artifact,root/'not-restored',receipt,(123,1),(456,1)))
    assert not (root/'not-restored').exists()
    registry(site/'index.html',approved)

    # A structurally valid new data snapshot must earn its own freshness receipt.
    changed['seasons']['2025']['players']['p']['stats']['goals'] += 1
    write(snapshot,changed)
    current_hashes = snapshot_digests(data)
    write(root/'reports/asa.json', {
        'provider':'asa','attempted_at':reserve.isoformat(),'result':'updated',
        'snapshot':{'file':'asa_mls.json','sha256':current_hashes['asa_mls.json']},
        'validated_changes':{'changed_current_player_records':1},
    })
    rejected = run_import(root,data,proof_hashes,reserve)
    assert rejected['provider_results']['asa_mls'] == 'updated'
    assert rejected['status'] == 'failed' and not rejected['updated_current_sources']
    assert 'publication_recovery' not in rejected and rejected['snapshot_sha256'] == current_hashes
    registry(baseline,approved)
    assert seal(site,candidate_fingerprint(site,data),rejected,baseline,data)['status'] == 'failed'
    forged = {**report,'snapshot_sha256':current_hashes}
    assert_rejected(lambda: seal(site,candidate_fingerprint(site,data),forged,baseline,data))
    snapshot.write_bytes(snapshot_before)


def main():
    with TemporaryDirectory(prefix='transferlab-cycle-') as tmp:
        publication_cycle(Path(tmp))
    known = {'p':{'contractThroughYear':'2029','as_of':'2026-12-16','checked_at':'2026-12-16'}}
    store_lookup(known,'p',{'checked_at':'2026-12-17','status':'provider_error'})
    assert known['p']['contractThroughYear']=='2029' and known['p']['as_of']=='2026-12-16'
    print('MLS round trip, profile-only publication, immutable Pages restore before import, bound bytes and freshness PASS')


if __name__ == '__main__':
    main()
