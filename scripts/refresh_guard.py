#!/usr/bin/env python3
"""Keep the previous valid provider snapshot until its replacement passes checks."""
from __future__ import annotations

import argparse
from collections import defaultdict
import datetime as dt
import gzip
from hashlib import sha256
import json
from pathlib import Path
from math import isfinite
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from audit_coverage import club_evidence_status, load_site
from audit_match_consistency import audit as audit_match_consistency
from audit_match_consistency import INDEX_ADVANCED_METRICS, numeric
from pitch_identity import apply_premier_league_identity, reconcile_pitch
from player_competitions import archive_competition_id, domestic_season_contains_day
from refresh_observations import ObservationLoss, compare_provider
from roster_freshness import (LEAGUE_NAMES, MATCH_CLUB_LOOKBACK_DAYS, MATCH_CLUB_SOURCE,
                              compare_catalog_match_evidence, reliable_current_membership)
from sync_pitchapi import (LEAGUE_IDS, VERIFIED_LEAGUE_IDS, fixture_team_names, normalize_snapshot,
                           read_cache, team_norm)

ROOT = Path(__file__).resolve().parents[1]
HISTORY_METRICS = ('matches','minutes','goals','assists')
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


def parse_snapshot(path):
    body = path.read_bytes()
    parsed = json.loads(gzip.decompress(body) if path.suffix == '.gz' else body)
    return parsed, sha256(body).hexdigest()


def ensure_snapshot(before, after, field, expected_type, append_only=False):
    if not isinstance(after, dict) or not isinstance(after.get(field), expected_type):
        raise ValueError('provider output has an invalid schema')
    old = before.get(field)
    new = after[field]
    if old and not new:
        raise ValueError('provider output would erase confirmed observations')
    if append_only and old and old.keys()-new.keys():
        raise ValueError(f'provider output would lose cached {field} keys')


def guarded_update(target, previous, command, cwd, timeout, field, field_type, provider=None, today=None):
    if provider is None:
        provider = next((name for name, spec in PROVIDERS.items() if spec[1] == target.name), None)
    before, previous_digest = parse_snapshot(previous) if previous.is_file() else ({}, None)
    with TemporaryDirectory(prefix='transferlab-snapshot-') as scratch:
        backup = Path(scratch)/'prior'
        if target.exists():
            shutil.copyfile(target, backup)
        try:
            subprocess.run(command, check=True, cwd=cwd, timeout=timeout)
            if not target.is_file():
                raise ValueError('provider did not produce a snapshot')
            after, checked_digest = parse_snapshot(target)
            append_only = target.name in ('pitchapi.json.gz', 'asa_mls.json')
            ensure_snapshot(before, after, field, field_type, append_only=append_only)
            if provider in ('pitch', 'lineups', 'asa', 'pl', 'api'):
                changes = compare_provider(provider, before, after, today or dt.datetime.now(dt.timezone.utc).date())
                updated = changes['changed_player_records'] > 0
            else:
                changes = {}
                updated = after[field] != before.get(field)
            changes['snapshot'] = {'file': target.name, 'sha256': checked_digest, 'previous_sha256': previous_digest}
        except (OSError, ValueError, TypeError, KeyError, AttributeError, EOFError, subprocess.SubprocessError) as error:
            if backup.exists():
                # Restore by rename in the same repository directory.
                restoration = target.with_suffix('.restore')
                shutil.copyfile(backup, restoration)
                restoration.replace(target)
            elif target.exists():
                target.unlink()
            reason = str(error) if isinstance(error, ObservationLoss) else type(error).__name__
            return 'retained_after_error', reason, before, {}
    return ('updated' if updated else 'unchanged'), None, after, changes


def run_provider(provider, registry, report_path):
    script, filename, field, field_type, timeout = PROVIDERS[provider]
    target = ROOT/'data'/filename
    previous = target if target.exists() or target.suffix!='.gz' else target.with_suffix('')
    command = [sys.executable, str(ROOT/'scripts'/script)]
    if provider=='pitch' and registry:
        command.extend(('--registry',str(registry.resolve())))
    if provider=='asa' and registry:
        command.extend(('--site',str(registry.resolve())))
    result, error, snapshot, changes = guarded_update(
        target, previous, command, ROOT, timeout, field, field_type, provider)
    report = {'provider': provider, 'result': result, 'records': len(snapshot.get(field) or ()),
              'as_of': snapshot.get('lineup_sync_at') if provider=='lineups' else
                        snapshot.get('updated_at') or snapshot.get('last_success_at')
                        or snapshot.get('published_at') or snapshot.get('last_check')
                        or snapshot.get('checked_at'),
              'attempted_at': dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds'),
              'snapshot': changes.pop('snapshot', None), 'validated_changes': changes}
    if error:
        report['error'] = error = ' '.join(error.split())[:240]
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
    print(json.dumps({**report, 'validated_changes': {key: len(value) if isinstance(value, list) else value
                                                    for key, value in changes.items()}}, sort_keys=True))


def verify_match_club_evidence(root, matches=None):
    match_profiles=[p for p in root['players'] if p.get('clubSource')==MATCH_CLUB_SOURCE]
    if not match_profiles:
        return 0
    stamp=root.get('clubEvidenceAsOf') or root.get('siteBuiltAtUTC') or ''
    try:
        as_of=dt.date.fromisoformat(stamp[:10])
    except (TypeError,ValueError) as exc:
        raise RuntimeError('Missing or invalid club evidence review date') from exc
    invalid=sum(club_evidence_status(p,as_of)!='recent' for p in match_profiles)
    if invalid:
        raise RuntimeError(f'{invalid} profiles have invalid or expired match-based club evidence')
    if root.get('clubMatchEvidenceIncludesPreviousDate'):
        earliest=as_of-dt.timedelta(days=MATCH_CLUB_LOOKBACK_DAYS)
        invalid=0
        for profile in match_profiles:
            try:
                before=dt.date.fromisoformat(profile.get('clubMatchPreviousDate') or '')
                latest=dt.date.fromisoformat(profile['clubSourceAsOf'])
            except (TypeError,ValueError):
                invalid+=1
                continue
            invalid+=not earliest<=before<latest
        if invalid:
            raise RuntimeError(f'{invalid} profiles lack two distinct qualifying club match dates')
    if matches is not None:
        replay=reliable_current_membership(matches,as_of)
        mismatches=sum(compare_catalog_match_evidence(p,replay.get(str(p['id'])))!='agrees'
                       for p in match_profiles)
        if mismatches:
            raise RuntimeError(f'{mismatches} profiles disagree with the local match cache')
    return len(match_profiles)


def verify_opponent_strength_dates(root, ids):
    if 'opponentStrengthAsOf' not in root:
        return None
    try:
        as_of=dt.date.fromisoformat(root['opponentStrengthAsOf'])
    except (TypeError,ValueError) as exc:
        raise RuntimeError('Invalid opponent strength review date') from exc
    records=root.get('opponentStrengthByPlayer')
    if not isinstance(records,dict) or root.get('opponentStrengthCoverage')!=len(records):
        raise RuntimeError('Opponent strength coverage count disagrees with the profile records')
    invalid=0
    for pid,record in records.items():
        try:
            rank,first,last=(dt.date.fromisoformat(record[key])
                             for key in ('rank_as_of','first_match_date','last_match_date'))
        except (KeyError,TypeError,ValueError):
            invalid+=1
            continue
        invalid+=pid not in ids or not rank<=first<=last<=as_of
    if invalid:
        raise RuntimeError(f'{invalid} opponent strength profiles have invalid match evidence dates or IDs')
    return len(records)


def replay_prior_club_stats(matches, pid, season, competition, evidence):
    club=team_norm(evidence['club'])
    appearances=set()
    for match in matches.values():
        if match.get('season')!=season:continue
        cid=match.get('competition_id') or LEAGUE_IDS.get(match.get('league'))
        if archive_competition_id(cid)!=competition:continue
        day=str(match.get('date') or '')[:10]
        if not evidence['first_match_date']<=day<=evidence['last_match_date']:continue
        sides=fixture_team_names(match)
        mid=str(match.get('id') or '')
        if len(sides)!=2 or club not in sides or not mid.startswith('m_'):continue
        for row in match.get('players') or []:
            if str(row.get('player_id'))!=pid or team_norm(row.get('team'))!=club:continue
            stats=row.get('stats') or {}
            minutes=stats.get('minutes')
            if type(minutes) in (int,float) and 0<minutes<=130:
                scoring=tuple(stats.get(key) for key in ('goals','assists'))
                scoring=tuple(value if type(value) in (int,float) and isfinite(value)
                              and value>=0 else None for value in scoring)
                appearances.add((mid,day,minutes,*scoring))
    totals={'matches':len(appearances),'minutes':round(sum(row[2] for row in appearances),3)}
    for index,key in enumerate(('goals','assists'),3):
        values=[row[index] for row in appearances]
        totals[key]=sum(values) if values and None not in values else None
    return totals


def verify_prior_domestic_counts(root, matches=None):
    if not root.get('pitchPriorRplCountsByProfile'):
        return None
    reported=root.get('pitchRecoveredPriorDomesticAppearances')
    grouped={}
    seen=set()
    players={str(player['id']):player for player in root.get('players',[])}
    for season,pool in (root.get('liveTournamentStats') or {}).items():
        for pid,rows in pool.items():
            for row in rows:
                if 'prior_club_matches_loaded' not in row:
                    continue
                prior=row['prior_club_matches_loaded']
                loaded=row.get('matches_loaded')
                cid=archive_competition_id(row.get('id'))
                key=season,cid,pid
                if (season not in ('2026','2026/27') or row.get('source')!='pitchapi_partial'
                        or key in seen or type(prior) is not int or type(loaded) is not int
                        or not 2<=prior<=loaded-2 or loaded!=(row.get('stats') or {}).get('matches')):
                    raise RuntimeError('Invalid prior-club domestic match count in a profile')
                if 'prior_club_evidence' in row:
                    evidence=row['prior_club_evidence']
                    profile=players.get(pid,{})
                    try:
                        first=dt.date.fromisoformat(evidence['first_match_date'])
                        last=dt.date.fromisoformat(evidence['last_match_date'])
                        current=dt.date.fromisoformat(profile['clubMatchPreviousDate'])
                        previous_club=team_norm(evidence['club'])
                    except (KeyError,TypeError,ValueError) as exc:
                        raise RuntimeError('Incomplete prior-club match evidence') from exc
                    if (not previous_club or previous_club==team_norm(profile.get('team'))
                            or not first<last<current
                            or not all(domestic_season_contains_day(season,day) for day in (first,last))):
                        raise RuntimeError('Invalid prior-club match evidence')
                    stats=row.get('stats') or {}
                    for metric in ('goals','assists'):
                        value=evidence.get(metric)
                        if value is None:
                            continue
                        total=stats.get(metric)
                        if (type(value) not in (int,float) or type(total) not in (int,float)
                                or not isfinite(value) or not isfinite(total) or not 0<=value<=total):
                            raise RuntimeError(f'Invalid prior-club {metric}')
                    if 'minutes' in evidence:
                        minutes=evidence['minutes']
                        total=stats.get('minutes')
                        if (type(minutes) not in (int,float) or type(total) not in (int,float)
                                or not (0<minutes<=130*prior and minutes<=total)):
                            raise RuntimeError('Invalid prior-club minutes')
                        if matches is not None:
                            totals=replay_prior_club_stats(matches,pid,season,cid,evidence)
                            expected={'matches':prior,'minutes':minutes}
                            expected.update({key:evidence[key] for key in ('goals','assists') if key in evidence})
                            if any(totals[key]!=value for key,value in expected.items()):
                                raise RuntimeError('Prior-club statistics disagree with the match cache')
                seen.add(key)
                counts=grouped.setdefault(season,{}).setdefault(cid,{'profiles':0,'appearances':0})
                counts['profiles']+=1
                counts['appearances']+=prior
    rpl=grouped.get('2026/27',{}).get('tm-RU1',{'profiles':0,'appearances':0})
    if root.get('pitchRecoveredPriorRplAppearances')!=rpl:
        raise RuntimeError('Prior-club RPL summary disagrees with the profile counts')
    if reported is None:
        reported={'2026/27':{'tm-RU1':rpl}} if rpl['appearances'] else {}
    if reported!=grouped:
        raise RuntimeError('Prior-club domestic summary disagrees with the profile counts')
    return sum(c['appearances'] for comps in grouped.values() for c in comps.values())


def verify_pitch_tournament_dates(root):
    if 'pitchRejectedFixtureDates' not in root:
        return None
    as_of=dt.date.fromisoformat(root['clubEvidenceAsOf'])
    checked=0
    for season,pool in (root.get('liveTournamentStats') or {}).items():
        for rows in pool.values():
            for row in rows:
                if row.get('source') in ('pitchapi_partial','pl_catalogue_plus_pitch','pl_catalogue_plus_official'):
                    date_field='last_match_date'
                elif row.get('advanced_partial_source')=='pitchapi_partial':
                    date_field='advanced_last_match_date'
                    loaded=row.get('advanced_matches_loaded')
                    coverage=row.get('advanced_metric_coverage')
                    if (type(loaded) is not int or loaded<=0 or not isinstance(coverage,dict)
                            or not coverage or any(type(count) is not int or not 0<count<=loaded
                                                   for count in coverage.values())):
                        raise RuntimeError('Invalid PitchAPI advanced metric match coverage')
                    denominators=row.get('advanced_metric_minutes')
                    if not isinstance(denominators,dict) or denominators.keys()!=coverage.keys():
                        raise RuntimeError('Missing PitchAPI advanced metric minute coverage')
                    for metric,minutes in denominators.items():
                        if minutes is not None and (
                            type(minutes) not in (int,float) or not 0<minutes<=130*coverage[metric]
                        ):
                            raise RuntimeError('Invalid PitchAPI advanced metric minutes')
                else:
                    continue
                try:
                    last_match=dt.date.fromisoformat(row[date_field])
                except (KeyError,TypeError,ValueError) as exc:
                    raise RuntimeError('Missing or invalid PitchAPI tournament match date') from exc
                if last_match>as_of:
                    raise RuntimeError('PitchAPI tournament match date is after the build cutoff')
                if row.get('name') in LEAGUE_NAMES and not domestic_season_contains_day(season,last_match):
                    raise RuntimeError('PitchAPI domestic tournament match date is outside its season')
                checked+=1
    return checked


def verify_index_metric_minutes(root):
    if not root.get('indexAdvancedMetricMinutesRequired'):
        return None
    checked=0
    for pool in root['liveIndexStats'].values():
        for row in pool.values():
            denominators=row.get('metricMinutes') or {}
            for metric in INDEX_ADVANCED_METRICS:
                if row.get(metric) is None:
                    continue
                minutes=denominators.get(metric)
                if type(minutes) not in (int,float) or not isfinite(minutes) or minutes<=0:
                    raise RuntimeError(f'Index metric {metric} lacks verified minutes')
                total=row.get('minutes')
                # Metric denominators are rounded to three decimal places.
                if (type(total) not in (int,float) or not isfinite(total)
                        or total<=0 or minutes>total+0.001):
                    raise RuntimeError(f'Index metric {metric} exceeds recorded player minutes')
                checked+=1
    return checked


def verify_card_competitions(root):
    from player_competitions import choices_for
    from tournaments_build import dated_league_minutes
    from verified_competitions import CUP_IDS

    cards = root.get('currentCompetitionByPlayer') or {}
    seasons = root.get('liveTournamentStats') or {}
    checked = set()
    for player in root['players']:
        pid = str(player['id'])
        expected = {str(c['id']) for c in choices_for(player)}
        observed = {str(row['id']) for season in ('2026/27', '2026')
                    for row in seasons.get(season, {}).get(pid, [])}
        for choice in cards.get(pid, []):
            if choice.get('data_available') and str(choice['id']) not in observed:
                raise RuntimeError('Available card competition lacks player observations')
        for season in ('2026/27', '2026'):
            for row in seasons.get(season, {}).get(pid, []):
                code = str(row['id'])
                source = row.get('source')
                cup = code in CUP_IDS
                if not cup and code not in expected:
                    continue
                appearance = (
                    row.get('team_verified') is True
                    and ((row.get('stats') or {}).get('matches') or 0) > 0
                    and (source == 'pitchapi_partial' or
                         (cup and source in ('externally_verified_competition_total',
                                             'official_club_match_report')))
                )
                if not appearance and not dated_league_minutes(season, row):
                    continue
                choices = [c for c in cards.get(pid, []) if str(c['id']) == code]
                if len(choices) != 1 or choices[0].get('data_available') is not True:
                    raise RuntimeError(f'Missing, duplicate or unavailable card competition {code} in {season}')
                checked.add(pid)
    return checked


def historical_competition_code(code, league=None):
    code=str(code)
    if code.startswith('pitch-'):
        league=VERIFIED_LEAGUE_IDS.get(code.removeprefix('pitch-'),league)
        code=LEAGUE_IDS.get(league,code)
    return archive_competition_id(code)


def index_tournament_history(root):
    """Index measured player-season totals without summing provider aliases."""
    result=defaultdict(dict)
    for season,pool in (root.get('liveTournamentStats') or {}).items():
        for pid,rows in pool.items():
            for row in rows:
                if row.get('source') in (None,'thesportsdb_sample'):
                    continue
                stats=row.get('stats') or {}
                values={k:numeric(stats.get(k)) for k in HISTORY_METRICS}
                if values['matches'] is None:
                    values['matches']=numeric(stats.get('matches_min'))
                if not any(v is not None and v>0 for v in values.values()):
                    continue
                merged=result[season,str(pid),historical_competition_code(row['id'],row.get('name'))]
                for name,value in values.items():
                    if value is not None:
                        merged[name]=max(value,merged.get(name,0))
    return result


def compare_tournament_history(before, after):
    prior=index_tournament_history(before)
    current=index_tournament_history(after)
    checked=defaultdict(int)
    losses={}
    for key,old in prior.items():
        checked[key[0]]+=1
        new=current.get(key,{})
        decrease={metric:(value,new.get(metric)) for metric,value in old.items()
                  if metric not in new or new[metric]<value}
        if decrease:
            losses[key]=decrease
    return dict(sorted(checked.items())),losses


def tournament_history_report(before, after):
    from verified_pl_fixtures import verified_minute_handover

    checked, losses = compare_tournament_history(before, after)
    previous = index_tournament_history(before)
    candidate = index_tournament_history(after)
    changes = []
    for (season, pid, competition), decrease in sorted(losses.items()):
        key = season, pid, competition
        old = previous[key]
        new = candidate.get(key, {})
        fixtures = {}
        if competition == 'tm-GB1' and set(decrease) == {'minutes'}:
            fixtures = verified_minute_handover(before.get('plMinuteEvidence') or {},
                                               after.get('plMinuteEvidence') or {},
                                               pid, season, old, new)
            official = (before.get('verifiedPremierLeagueFixtureCoverage') or {}).get(pid) or {}
            if str(official.get('fixture_id')).removeprefix('pl:') in fixtures:
                fixtures = {}
        changes.append({'season': season, 'player_id': pid, 'competition_id': competition,
                        'decreases': decrease, 'before': old, 'after': new,
                        'classification': 'verified_source_handover' if fixtures else 'unexplained_loss',
                        'fixture_minutes_before_after': fixtures})
    return {'checked_rows_by_season': checked, 'declines': changes}


def verify_archived_appearances(root):
    """Check the frozen source records even in CI runs without an earlier build."""
    from tournaments_build import load_historical_appearances

    players=root['players']
    ids={str(p['id']) for p in players}
    frozen={
        season:{pid:[row for row in rows if row['source']=='historical_appearances']
                for pid,rows in pool.items() if pid in ids}
        for season,pool in load_historical_appearances(players)['by_season'].items()
    }
    checked,losses=compare_tournament_history({'liveTournamentStats':frozen},root)
    if losses:
        examples=list(sorted(losses.items()))[:5]
        raise RuntimeError(f'Frozen historical observations lost in {len(losses)} rows: {examples}')
    return checked


def verify_dated_match_history(root,matches,dated_prior):
    """Independently ensure the published totals still cover verified past fixtures."""
    from tournaments_build import pitch_totals

    grouped=defaultdict(list)
    for (pid,mid) in dated_prior:
        match=matches[mid]
        cid=match.get('competition_id') or LEAGUE_IDS.get(match.get('league'))
        cid=historical_competition_code(cid or 'pitch-'+str(match.get('league_id') or ''),match.get('league'))
        for row in match['players']:
            if str(row['player_id'])==pid:
                grouped[match['season'],pid,cid].append((mid,row['stats'],match['date'][:10]))
    published=index_tournament_history(root)
    covered=defaultdict(int)
    for key,events in grouped.items():
        stats,*_=pitch_totals(events)
        if not stats:
            continue
        expected=stats['matches']
        shown=published.get(key,{})
        actual=shown.get('matches')
        if actual is None or actual<expected:
            raise RuntimeError(f'Confirmed past matches missing for {key}: {expected} verified, {actual} published')
        season,pid,cid=key
        totals=root['liveTournamentStats'][season].get(pid,())
        if any(row.get('source')=='pitchapi_partial'
               and historical_competition_code(row['id'],row.get('name'))==cid for row in totals):
            for metric in HISTORY_METRICS[1:]:
                value=numeric(stats.get(metric))
                if value is not None and (metric not in shown or shown[metric]<value):
                    raise RuntimeError(f'Confirmed historical {metric} lost for {key}')
        covered[key[0]]+=expected
    return dict(sorted(covered.items()))


def replay_verified_match_cache(as_of, include_history=False):
    # Rebuild the pre-reconciliation registry to avoid using the output club
    # as evidence for accepting the same fixture during verification.
    archive='TransferLab_RESTORED_2026-11-16.zip'
    with TemporaryDirectory() as tmp:
        folder=Path(tmp)
        page=folder/'_site/index.html'
        shutil.copyfile(ROOT/archive,folder/archive)
        for script,args in (('prepare.py',()),('catalog_expansion.py',('--embed',str(page))),
                            ('enrich_profiles.py',('--source-html',str(page)))):
            subprocess.run([sys.executable,str(ROOT/'scripts'/script),*args],cwd=folder,check=True,
                           stdout=subprocess.DEVNULL)
        players=load_site(page)['players']
    snapshot=load_json(ROOT/'data'/'pl_current.json')
    config=load_json(ROOT/'data'/'verified_roster.json')
    pl=apply_premier_league_identity(players,snapshot.get('players') or {},config.get('verified_pl_birth_corrections'))
    matches,_,dated_prior,_,_=reconcile_pitch(
        normalize_snapshot(read_cache()),players,pl,config,as_of,snapshot.get('fixtures'))
    return (matches,dated_prior) if include_history else matches


def verify_build(site, baseline=None, verify_club_cache=False, history_report=None):
    root = load_site(site)
    ids = [str(p['id']) for p in root['players']]
    if len(ids)<10000 or len(ids)!=len(set(ids)):
        raise RuntimeError('Missing or duplicate player IDs')
    print('Retained archived appearance totals by season:',verify_archived_appearances(root))
    if baseline:
        prior=load_site(baseline)
        if set(ids)!={str(p['id']) for p in prior['players']}:
            raise RuntimeError('The refresh changed membership of the existing player registry')
        history = tournament_history_report(prior,root)
        if history_report:
            history_report.write_text(json.dumps(history,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        unexplained = [row for row in history['declines'] if row['classification']=='unexplained_loss']
        if unexplained:
            raise RuntimeError(f'Tournament history declined in {len(unexplained)} unexplained rows: {unexplained[:5]}')
        print('Retained tournament history across all published seasons:',history['checked_rows_by_season'])
        print('Verified Premier League minute source changes:',len(history['declines']))
    matches=None
    if verify_club_cache:
        matches,dated_prior=replay_verified_match_cache(
            dt.date.fromisoformat(root['clubEvidenceAsOf']),include_history=True)
        print('Retained confirmed past matches by season:',verify_dated_match_history(root,matches,dated_prior))
    club_profiles=verify_match_club_evidence(root,matches)
    opponent_profiles=verify_opponent_strength_dates(root,set(ids))
    prior_domestic_matches=verify_prior_domestic_counts(root,matches)
    pitch_dates=verify_pitch_tournament_dates(root)
    from beta_readiness import read_priority_cohort
    from verified_club_fixtures import verify_shield_lineups
    verify_shield_lineups(root)
    checked = verify_card_competitions(root)
    cohort = read_priority_cohort()
    print('Verified competition choices for', len(checked), 'profiles, priority cohort',
          len(checked.intersection(cohort)) if cohort is not None else 'unavailable')
    index_metrics=verify_index_metric_minutes(root)
    report = audit_match_consistency(root)
    if report['inconsistent_rows']:
        raise RuntimeError(f'{report["inconsistent_rows"]} player-statistic rows failed match validation')
    if report['index_finishing_mismatches']:
        raise RuntimeError(f'{report["index_finishing_mismatches"]} index samples disagree with tournament finishing data')
    print('Verified',len(ids),'unique profiles and',report['tournament_rows_checked'],'tournament rows')
    print('Verified match-based club evidence dates for',club_profiles,'profiles')
    if opponent_profiles is not None:
        print('Verified opponent strength evidence dates for',opponent_profiles,'profiles')
    if prior_domestic_matches is not None:
        print('Verified',prior_domestic_matches,'prior-club league appearances against profile totals')
    if pitch_dates is not None:
        print('Verified last-match dates for',pitch_dates,'tournament rows with PitchAPI evidence')
    if index_metrics is not None:
        print('Verified minutes for',index_metrics,'advanced index metric values')
    if verify_club_cache:
        print('Reproduced club, league and match dates from the local cache for',club_profiles,'profiles')


def selftest():
    row = {'id':39, 'source':'pitchapi_partial', 'team_verified':True, 'stats':{'matches':1}}
    choice = {'id':'39', 'data_available':True}
    cards = {'p':[choice]}
    sample = {'players':[{'id':'p', 'league':'Premier League', 'team':'Arsenal'}],
              'liveTournamentStats':{'2026/27':{'p':[row, dict(row, id=78)]}},
              'currentCompetitionByPlayer':cards}
    assert verify_card_competitions(sample) == {'p'}
    fixtures={
        season:{'p':[{'id':code,'name':league,'source':'pitchapi_partial',
                     'stats':{'matches':2,'minutes':150,'goals':1,'assists':0}}]}
        for season,code,league in (
            ('2023/24',39,'Premier League'),('2024','pitch-l_1XsMdH','Allsvenskan'),
            ('2025','no-league','Eliteserien'),('2026',253,'MLS'),('2026/27',144,'Belgian Pro League'))
    }
    prior={'liveTournamentStats':fixtures}
    after=json.loads(json.dumps(prior))
    after['liveTournamentStats']['2024']['p'][0]['id']='se-league'
    checked,losses=compare_tournament_history(prior,after)
    assert checked==dict.fromkeys(fixtures,1) and not losses
    after['liveTournamentStats']['2025']['p'][0]['stats'].pop('assists')
    after['liveTournamentStats'].pop('2026')
    _,losses=compare_tournament_history(prior,after)
    assert losses['2025','p','no-league']=={'assists':(0,None)}
    assert losses['2026','p','tm-MLS1']['matches']==(2,None)
    test_epl_minute_handover()
    cards['p'].append({'id':'fr-super-cup', 'club_fixture_completed':True, 'data_available':False})
    assert verify_card_competitions(sample) == {'p'}
    cards['p'][-1]['data_available'] = True
    try:
        verify_card_competitions(sample)
    except RuntimeError as error:
        assert 'lacks player observations' in str(error)
    else:
        raise AssertionError('Club fixture mistaken for player statistics')
    for broken in ([], [choice, choice], [dict(choice, data_available=False)]):
        cards['p'] = broken
        try:
            verify_card_competitions(sample)
        except RuntimeError as error:
            assert 'card competition 39' in str(error)
        else:
            raise AssertionError('Broken competition choice accepted')
    with TemporaryDirectory() as scratch:
        root = Path(scratch)
        target = root/'source.json'
        target.write_text('{"players":{"one":42}}',encoding='utf-8')
        invalid = [sys.executable, '-c', 'from pathlib import Path; Path("source.json").write_text("{}")']
        status, _, data, _ = guarded_update(target, target, invalid, root, 10, 'players', dict)
        assert status=='retained_after_error' and data['players']=={'one':42}
        assert load_json(target)==data
        good = [sys.executable, '-c', 'from pathlib import Path; Path("source.json").write_text(\'{"players":{"one":42,"two":99}}\')']
        status, _, data, _ = guarded_update(target, target, good, root, 10, 'players', dict)
        assert status=='updated' and len(data['players'])==2
    with TemporaryDirectory() as scratch:
        root = Path(scratch)
        prior = root/'legacy.json'
        prior.write_text('{"matches":{"one":42}}', encoding='utf-8')
        target = root/'snapshot.json'
        noop = [sys.executable, '-c', 'pass']
        status, _, data, _ = guarded_update(target, prior, noop, root, 10, 'matches', dict)
        assert status == 'retained_after_error' and data == load_json(prior) and not target.exists()
        target = root/'asa_mls.json'
        target.write_text('{"seasons":{"2025":{},"2026":{}}}', encoding='utf-8')
        incomplete = [sys.executable, '-c',
                      'from pathlib import Path; Path("asa_mls.json").write_text(\'{"seasons":{"2026":{}}}\')']
        status, _, data, _ = guarded_update(target, target, incomplete, root, 10, 'seasons', dict)
        assert status == 'retained_after_error' and set(data['seasons']) == {'2025', '2026'}
        assert load_json(target) == data
    test_observation_rollback()
    print('Valid replacements, exact fixture IDs, retained metrics and last-good snapshot rollback PASS')


def test_observation_rollback():
    from copy import deepcopy
    from refresh_observations import fixture_signature

    today = dt.date(2026, 12, 17)
    match = {'id': 'm_one', 'season': '2026/27', 'date': str(today), 'checked_at': 'old',
             'players': [{'pitch_id': 'p1', 'player_id': '1', 'stats': {'minutes': 90, 'goals': 1, 'assists': 0}}]}
    prior = {'matches': {'m_one': match}, 'updated_at': 'old'}
    with TemporaryDirectory() as scratch:
        root = Path(scratch)
        target = root/'pitchapi.json.gz'

        def update(candidate):
            with gzip.open(target,'wt',encoding='utf-8') as stream:
                json.dump(prior, stream)
            original = target.read_bytes()
            command = [sys.executable, '-c',
                       'import gzip; gzip.open("pitchapi.json.gz","wt",encoding="utf-8").write('+repr(json.dumps(candidate))+')']
            outcome, why, snapshot, changes = guarded_update(
                target, target, command, root, 10, 'matches', dict, 'pitch', today)
            if outcome == 'retained_after_error':
                assert target.read_bytes() == original and snapshot == prior and why
            return outcome, changes

        service_dates = {'matches': {'m_one': dict(match, checked_at='new')}, 'updated_at': 'new'}
        assert update(service_dates)[0] == 'unchanged'
        assert update({'matches': {'m_two': dict(match, id='m_two')}})[0] == 'retained_after_error'
        wrong_id = {'matches': {'m_one': dict(match, id='m_other')}}
        assert update(wrong_id)[0] == 'retained_after_error'
        diminished = deepcopy(prior)
        del diminished['matches']['m_one']['players'][0]['stats']['assists']
        assert update(diminished)[0] == 'retained_after_error'
        diminished['matches']['m_one']['players'][0]['stats'].update(goals=0, assists=0)
        assert update(diminished)[0] == 'retained_after_error'
        wrong_player = deepcopy(prior)
        wrong_player['matches']['m_one']['players'][0]['player_id'] = 'another-player'
        assert update(wrong_player)[0] == 'retained_after_error'
        added_stats = deepcopy(prior)
        added_stats['matches']['m_one']['players'][0]['stats']['assists'] = 1
        outcome, changes = update(added_stats)
        assert outcome == 'updated' and changes['changed_fixture_ids'] == ['m_one']
        assert changes['changed_current_player_records'] == 1
        new_game = {'matches': {**prior['matches'], 'm_two': dict(match, id='m_two', season='2025/26')}}
        outcome, changes = update(new_game)
        assert outcome == 'updated' and changes['new_fixture_ids'] == ['m_two']
        assert changes['changed_current_player_records'] == 0

    catalog = {'mls-old': ['2026-11-10T12:00:00Z', None]}
    previous = {'fixtures': 1, 'fixtures_with_player_rows': 1, 'fixture_revision': fixture_signature(catalog),
                'players': {'p': {'stats': {'matches': 1, 'assists': 0}, 'last_match_date': '2026-11-10'}}}
    ledger = {**previous, 'fixture_catalog': catalog, 'observed_fixture_ids': list(catalog)}
    migrate = compare_provider('asa', {'seasons': {'2026': previous}}, {'seasons': {'2026': ledger}}, today)
    assert not migrate['new_fixture_ids'] and not migrate['changed_player_records']
    reshuffled = {'mls-wrong': ['2026-11-10T12:00:00Z', None]}
    wrong = {**ledger, 'fixture_catalog': reshuffled, 'observed_fixture_ids': list(reshuffled),
             'fixture_revision': fixture_signature(reshuffled)}
    for baseline in (previous, ledger):
        try:
            compare_provider('asa', {'seasons': {'2026': baseline}}, {'seasons': {'2026': wrong}}, today)
        except ObservationLoss:
            pass
        else:
            raise AssertionError('Identical ASA counts masked a different match ID')
    upcoming = {**catalog, 'mls-new': ['2026-12-15T15:00:00Z', None]}
    extra_game = {**ledger, 'fixture_catalog': upcoming, 'observed_fixture_ids': list(upcoming), 'fixtures': 2,
                  'fixtures_with_player_rows': 2, 'fixture_revision': fixture_signature(upcoming),
                  'players': {'p': {'stats': {'matches': 2, 'assists': 1}, 'last_match_date': '2026-12-15'}}}
    changes = compare_provider('asa', {'seasons': {'2026': previous}}, {'seasons': {'2026': extra_game}}, today)
    assert changes['changed_current_player_records'] == 1 and changes['new_fixture_ids'] == ['mls-new']

    pl = {'fixtures': {'101': {}, '102': {}}, 'players': {
        'p': {'season': '2026/27', 'stats': {'matches': 1, 'goals': 1}, 'fixture_ids': ['101']},
    }}
    wrong_proof = deepcopy(pl)
    wrong_proof['players']['p']['fixture_ids'] = ['102']
    try:
        compare_provider('pl', pl, wrong_proof, today)
    except ObservationLoss:
        pass
    else:
        raise AssertionError('Different Premier League appearance accepted at the same count')

    api = {'updated_at': 'old', 'records': [{'api_id': 1, 'competition_id': 39, 'season_year': 2026,
                                            'team_id': 36, 'games': {'matches': 2, 'assists': 0}}]}
    assert not compare_provider('api', api, dict(api, updated_at='new'), today)['changed_player_records']
    api_new = deepcopy(api)
    api_new['records'][0]['games'].update(matches=3, assists=1)
    assert compare_provider('api', api, api_new, today)['changed_current_player_records'] == 1


def test_epl_minute_handover():
    from copy import deepcopy
    from verified_pl_fixtures import PremierLeagueFixtures

    fixtures = PremierLeagueFixtures({
        '1': {'kickoff':'2026-12-06T14:00:00+00:00','home':'Manchester City','away':'Arsenal'},
        '2': {'kickoff':'2026-12-13T14:00:00+00:00','home':'Brighton','away':'Everton'},
        '3': {'kickoff':'2026-12-14T14:00:00+00:00','home':'Everton','away':'Fulham'},
    })
    pid, season = '114283', '2026/27'
    before = {'pl_code':pid, 'team':'Everton', 'season':season, 'match_coverage':'complete_fixture_logs',
              'as_of':'2026-12-12T03:00:46', 'fixture_ids':['1'], 'stats':{'minutes':30,'matches':1}}
    after = {**before, 'as_of':'2026-12-16T11:39:33','fixture_ids':['1','2'],
             'fixture_minutes':{'1':30,'2':62}, 'stats':{'minutes':92,'matches':2}}

    def snapshot(entry, totals, parts):
        stats = {season:{pid:[{'id':39,'source':'pl_catalogue','stats':totals}]}}
        return {'liveTournamentStats':stats,'plMinuteEvidence':fixtures.minute_evidence({pid:entry},parts)}

    metrics = {'matches':2,'goals':1,'assists':1}
    old = snapshot(before,{**metrics,'minutes':93},{pid:{'2':63}})
    new = snapshot(after,{**metrics,'minutes':92},{})

    def classification(previous, candidate):
        changes = tournament_history_report(previous, candidate)['declines']
        assert len(changes) == 1, changes
        return changes[0]['classification'],changes[0]['fixture_minutes_before_after']

    assert classification(old,new) == ('verified_source_handover',{'2':[63,62]})
    prior_ledger = deepcopy(old)
    prior_ledger['plMinuteEvidence']['players'][pid]['fixture_minutes'] = {'1':30}
    assert classification(prior_ledger,new) == ('verified_source_handover',{'2':[63,62]})

    missing_fixture = {**after,'fixture_ids':['1','3'],'fixture_minutes':{'1':30,'3':62}}
    assert classification(old,snapshot(missing_fixture,{**metrics,'minutes':92},{}))[0]=='unexplained_loss'
    lost_prior_minute = {**after,'fixture_minutes':{'1':29,'2':63}}
    assert classification(old,snapshot(lost_prior_minute,{**metrics,'minutes':92},{}))[0]=='unexplained_loss'
    inconsistent = {**after,'fixture_minutes':{'1':30,'2':61}}
    assert classification(old,snapshot(inconsistent,{**metrics,'minutes':92},{}))[0]=='unexplained_loss'
    retimed = deepcopy(new)
    retimed['plMinuteEvidence']['fixtures']['2'][0]='2026-12-14T14:00:00+00:00'
    assert classification(old,retimed)[0]=='unexplained_loss'
    wrong_club = deepcopy(new)
    wrong_club['plMinuteEvidence']['fixtures']['2'][2]='chelsea'
    assert classification(old,wrong_club)[0]=='unexplained_loss'
    assert classification(old,snapshot(after,{**metrics,'minutes':92,'assists':0},{}))[0]=='unexplained_loss'
    old['verifiedPremierLeagueFixtureCoverage']={pid:{'fixture_id':'pl:2'}}
    assert classification(old,new)[0]=='unexplained_loss'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--provider',choices=PROVIDERS)
    parser.add_argument('--registry',type=Path)
    parser.add_argument('--report',type=Path)
    parser.add_argument('--verify-site',type=Path)
    parser.add_argument('--baseline-site',type=Path)
    parser.add_argument('--verify-club-cache',action='store_true',
                        help='Replay match-based club evidence from the local PitchAPI cache')
    parser.add_argument('--self-test',action='store_true')
    args = parser.parse_args()
    if args.self_test:
        selftest()
    elif args.verify_site:
        verify_build(args.verify_site,args.baseline_site,args.verify_club_cache,args.report)
    elif args.provider and args.report:
        run_provider(args.provider,args.registry,args.report)
    else:
        parser.error('Specify a provider and a report file, or a built site to verify')


if __name__ == '__main__':
    main()
