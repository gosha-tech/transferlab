"""Carry verified production match observations into the draft cache."""
from collections import defaultdict
import json
from pathlib import Path
import sys


def main():
    site = Path(sys.argv[1]).resolve()
    assert (site/'scripts'/'snapshot_storage.py').is_file()
    sys.path.insert(0,str(site/'scripts'))
    from sync_pitchapi import fixture_team_names, merge_fixture_players, read_cache, write_cache

    destination = site/'data'/'pitchapi.json'
    draft=read_cache(destination)
    published=json.loads(destination.read_bytes())
    prior_stamp=draft.get('updated_at') or ''
    published_stamp=published.get('updated_at') or ''
    if published_stamp<=prior_stamp:
        print(json.dumps({'changed_player_reports':0,'result':'already_present'}))
        return
    gate=site/'data'/'refresh_status.json'
    if not gate.is_file():
        print(json.dumps({'changed_player_reports':0,'result':'no_production_evidence'}))
        return
    proof=json.loads(gate.read_bytes())
    if (published.get('provider')!='PitchAPI' or
            'pitchapi' not in proof.get('verified_current_sources',()) or
            proof.get('providers',{}).get('pitchapi',{}).get('snapshot_as_of')!=published_stamp):
        print(json.dumps({'changed_player_reports':0,'result':'production_evidence_mismatch'}))
        return
    initial=draft['matches']
    observations=published['matches']
    identities={**published.get('pitch_id_matches',{}),**draft.get('pitch_id_matches',{})}
    combined=dict(initial)
    rejected=values_changed=0
    for fixture_id, new in observations.items():
        previous=initial.get(fixture_id) or {}
        old_teams=fixture_team_names(previous)
        new_teams=fixture_team_names(new)
        if (previous.get('league_id') and new.get('league_id') and
            previous['league_id']!=new['league_id'] or
            previous.get('date') and new.get('date') and previous['date'][:10]!=new['date'][:10] or
            len(old_teams)==2 and len(new_teams)==2 and old_teams!=new_teams):
            rejected+=1
            continue
        verified=[row for row in new.get('players') or [] if row.get('pitch_id') and row.get('player_id')
                  and identities.get(row['pitch_id'],row['player_id'])==row['player_id']]
        recent=str(new.get('checked_at') or '')>=str(previous.get('checked_at') or '')
        old_rows=previous.get('players') or []
        if not recent:
            previous_stats={row['player_id']:row['stats'] for row in old_rows}
            verified=[{**row,'stats':{metric:value for metric,value in row['stats'].items()
                                      if metric not in previous_stats.get(row['player_id'],{})}}
                      for row in verified]
        merged=merge_fixture_players(old_rows,verified)
        # Only authenticated lineups may supply start flags.
        current={**previous,**new} if recent else {**new,**previous}
        combined[fixture_id]={**current,'players':merged}
        values_changed+=merged!=old_rows

    coverage=defaultdict(set)
    for match in combined.values():
        for row in match.get('players') or []:
            if row.get('player_id'):
                coverage[match['season']].add(str(row['player_id']))
    assert initial.keys()<=combined.keys()
    assert all(len(combined[k].get('players') or [])>=len(v.get('players') or [])
               for k,v in initial.items())
    catalogue={(row['name'],row['season'])
               for snapshot in (draft,published) for row in snapshot.get('catalogue_seasons') or []}
    payload={**draft,'matches':combined,'pitch_id_matches':identities,
             'player_details':{**published.get('player_details',{}),**draft.get('player_details',{})},
             'catalogue_seasons':[{'name':name,'season':season} for name,season in sorted(catalogue)],
             'season_player_coverage':{season:len(ids) for season,ids in sorted(coverage.items())},
             'updated_at':max(str(s.get('updated_at') or '') for s in (draft,published)),
             'latest_verified_match':max(str(s.get('latest_verified_match') or '') for s in (draft,published)) or None}
    for field in ('lineup_attempt_at','lineup_sync_at'):
        if (stamp:=published.get(field)) and str(stamp)>str(draft.get(field) or ''):
            payload[field]=stamp
            if field=='lineup_sync_at' and published.get('lineup_refresh_stats'):
                payload['lineup_refresh_stats']=published['lineup_refresh_stats']
    write_cache(payload,destination)
    verified_cache=read_cache(destination)
    assert len(verified_cache['matches'])==len(combined)
    print(json.dumps({'result':'merged','prior_fixtures':len(initial),'merged_fixtures':len(combined),
                      'changed_player_reports':values_changed,'rejected_fixture_collisions':rejected,
                      'current_players':len(coverage.get('2026/27',set()))}))


if __name__ == '__main__':
    main()
