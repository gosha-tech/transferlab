#!/usr/bin/env python3
"""Exercise daily refresh, content validation and Pages recovery offline."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tarfile
import sys
from tempfile import TemporaryDirectory

from refresh_guard import guarded_update
from refresh_release import (MANIFEST, RECEIPT, candidate_fingerprint, hash_file, json_bytes,
                             read_json, seal, snapshot_digests, verify_seal)
from sync_contracts import store_lookup
from verify_current_sync import published_today, recoverable_publication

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
        archive.add(site,arcname='site')
    with tarfile.open(payload) as archive:
        archive.extractall(root/'downloaded',filter='data')
    verify_seal(root/'downloaded'/'site',data/'refresh_status.json',data)

    json_file = site/'data'/'public-fixtures.json'
    write(json_file, {'edited_after_validation':True})
    assert_rejected(lambda: verify_seal(site,data/'refresh_status.json',data))
    json_file.unlink()
    write(data/'contract_enrichment.json', {'profiles': {'p':{'contractThroughYear':'2030'}}})
    assert_rejected(lambda: verify_seal(site,data/'refresh_status.json',data))
    write(data/'contract_enrichment.json', {'profiles': {'p':{'contractThroughYear':'2029'}}})
    verify_seal(site,data/'refresh_status.json',data)

    recovered = False
    def lookup(path):
        run_id = 456 if recovered else 123
        if path == f'runs/{run_id}/attempts/1':
            return {'id':run_id,'run_attempt':1,'head_branch':'main','path':'.github/workflows/pages.yml'}
        assert path == f'runs/{run_id}/attempts/1/jobs?per_page=100'
        build_steps = [{'name':name,'conclusion':'success','completed_at':day.isoformat()} for name in (
            'Seal the validated Pages payload','Persist the complete verified data update')]
        result = 'success' if recovered else 'failure'
        return {'jobs': [
            {'name':'build','run_id':run_id,'conclusion':'success','steps':build_steps},
            {'name':'deploy','run_id':run_id,'conclusion':result,'steps':[
                {'name':'Publish site','conclusion':result,'completed_at':day.isoformat()}]},
        ]}

    reserve = day + timedelta(minutes=87)
    manifest = hash_file(site/MANIFEST)
    assert not published_today(receipt,reserve,lookup,expected=receipt,manifest_digest=manifest)
    assert recoverable_publication(receipt,proof_hashes,reserve,reserve,lookup)
    # At the reserve run, the validated profile data is already in the cache.
    # A timestamp-only import must not qualify without the failed Pages proof.
    registry(baseline,approved)
    registry(site/'index.html',{**approved,'contractSourceAsOf':'2026-12-18'})
    assert seal(site,candidate_fingerprint(site,data),draft,baseline,data)['status'] == 'failed'
    recovery = {**receipt,'run_id':456,'published_from':receipt['run_id']}
    recovery_receipt = seal(site,candidate_fingerprint(site,data),recovery,baseline,data)
    assert recovery_receipt['updated_profile_sources'] == receipt['updated_profile_sources']
    write(data/'refresh_status.json',recovery_receipt)
    verify_seal(site,data/'refresh_status.json',data)
    assert recovery_receipt['publication']['payload_sha256'] != manifest
    recovered = True
    assert published_today(recovery_receipt,reserve,lookup,expected=recovery_receipt,
                           manifest_digest=hash_file(site/MANIFEST))
    assert not published_today(recovery_receipt,reserve,lookup,expected=recovery_receipt,manifest_digest=manifest)
    assert read_json(site/RECEIPT) == recovery_receipt


def main():
    with TemporaryDirectory(prefix='transferlab-cycle-') as tmp:
        publication_cycle(Path(tmp))
    known = {'p':{'contractThroughYear':'2029','as_of':'2026-12-16','checked_at':'2026-12-16'}}
    store_lookup(known,'p',{'checked_at':'2026-12-17','status':'provider_error'})
    assert known['p']['contractThroughYear']=='2029' and known['p']['as_of']=='2026-12-16'
    print('MLS round trip, profile-only publication, bound bytes, failed Pages and verified reserve recovery PASS')


if __name__ == '__main__':
    main()
