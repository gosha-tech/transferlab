#!/usr/bin/env python3
"""Auditable season/competition coherence checks across the whole player registry.

Some providers have partial fixture coverage. Their matches and minutes must
not be presented as exact if the numbers are incompatible. This audit flags
source coverage and never fabricates missing appearances or actions.
"""
import json
import math
import pathlib
import re
from collections import Counter,defaultdict

ROOT=pathlib.Path(__file__).resolve().parents[1]
SITE=ROOT/'_site'/'index.html'
OUT=ROOT/'_site'/'data'/'match_consistency.json'
MATCH_COVERAGE_METRICS=('minutes','goals','assists')
INDEX_ADVANCED_METRICS=(
    'xg','xa','npxg','shots','shots_on_target','key_passes','passes','tackles',
    'interceptions','dribbles','recoveries','clearances','blocks',
    'progressive_passes','progressive_carries','clean_sheets',
)
FINISHING_METRICS=('goals','xg','minutes')

def numeric(value):
    if isinstance(value,bool) or value is None:return None
    try:
        v=float(value)
        return v if math.isfinite(v) and v>=0 else None
    except (ValueError,TypeError):
        return None

def valid_match_coverage(coverage, stats, appearances):
    if not isinstance(coverage,dict) or coverage.keys()!=set(MATCH_COVERAGE_METRICS):
        return False
    if appearances is None or not appearances.is_integer():
        return False
    return all(
        type(count) is int and 0<=count<=appearances
        and ((count>0)==(numeric(stats.get(metric)) is not None))
        for metric,count in coverage.items()
    )

def valid_basic_metric_minutes(denominators, coverage, minutes):
    if not isinstance(denominators,dict) or denominators.keys()!={'goals','assists'}:
        return False
    return all(
        value is None or (
            type(value) in (int,float) and minutes is not None
            and 0<value<=min(minutes,130*min(coverage[metric],coverage['minutes']))
        )
        for metric,value in denominators.items()
    )

def valid_start_coverage(stats, appearances):
    values={}
    for key in ('starts','starts_min','starts_verified_matches'):
        raw=stats.get(key)
        if raw is None:
            continue
        count=numeric(raw)
        if count is None or not count.is_integer():
            return False
        values[key]=count
    if 'starts' in values and 'starts_min' in values:
        return False
    if appearances is not None and any(count>appearances for count in values.values()):
        return False
    verified=values.get('starts_verified_matches')
    return verified is None or max(values.get('starts',0),values.get('starts_min',0))<=verified

def audit_index_finishing(index, tournament_rows):
    checked=0
    mismatches=0
    for season,profiles in index.items():
        season_rows=tournament_rows.get(season) or {}
        for pid,stats in profiles.items():
            if not isinstance(stats,dict):
                continue
            paired=[row['paired_finishing'] for row in (season_rows.get(pid) or [])
                    if isinstance(row,dict) and 'paired_finishing' in row]
            if not paired and 'pairedFinishing' not in stats:
                continue
            checked+=1
            actual=stats.get('pairedFinishing')
            if not paired or not all(valid_finishing_sample(row) for row in [*paired,actual]):
                mismatches+=1
                continue
            expected={key:round(sum(row[key] for row in paired),3) for key in FINISHING_METRICS}
            mismatches+=actual!=expected
    return checked,mismatches

def valid_finishing_sample(sample):
    return (
        isinstance(sample,dict) and sample.keys()==set(FINISHING_METRICS)
        and all(type(value) in (int,float) and numeric(value) is not None
                for value in sample.values())
        and (sample['minutes']>0 or not (sample['goals'] or sample['xg']))
    )

def audit(data):
    players=data.get('players') or []
    valid={str(p['id']):p for p in players}
    rows=(data.get('liveTournamentStats') or {})
    inconsistent=[]
    per_source=Counter()
    checked=0
    missing=0
    coverage_checked=0
    denominators_checked=0
    starts_coverage_checked=0
    for season,pool in rows.items():
        if not isinstance(pool,dict):continue
        for pid,entries in pool.items():
            if str(pid) not in valid or not isinstance(entries,list):continue
            for row in entries:
                if not isinstance(row,dict):continue
                stats=row.get('stats')
                if not isinstance(stats,dict):continue
                minutes=numeric(stats.get('minutes'))
                appearances=numeric(stats.get('matches'))
                starts=numeric(stats.get('starts'))
                checked+=1
                source=str(row.get('source') or 'unknown')
                reason=None
                coverage=row.get('basic_metric_match_coverage')
                if 'basic_metric_match_coverage' in row:
                    coverage_checked+=1
                    if not valid_match_coverage(coverage,stats,appearances):
                        reason='invalid_basic_metric_match_coverage'
                if 'basic_metric_minutes' in row:
                    denominators_checked+=1
                    if reason is None and (coverage is None or not valid_basic_metric_minutes(
                        row['basic_metric_minutes'],coverage,minutes
                    )):
                        reason='invalid_basic_metric_minutes'
                if 'basic_aggregate_metric_minutes' in row:
                    denominators_checked+=1
                    evidence=row['basic_aggregate_metric_minutes']
                    supported_source = (source in ('api_football_authenticated','pl_catalogue_plus_pitch',
                                                    'pl_catalogue_plus_official')
                                        or source=='asa_mls' and bool(row.get('basic_metric_provenance')))
                    if (not supported_source or not isinstance(evidence,dict) or not evidence.keys()<=set(('goals','assists'))
                            or any(numeric(stats.get(metric)) is None or (value is not None and
                                   (type(value) not in (int,float) or minutes is None or not 0<value<=minutes+0.001))
                                   for metric,value in evidence.items())):
                        reason=reason or 'invalid_basic_aggregate_metric_minutes'
                if stats.get('starts_min') is not None or stats.get('starts_verified_matches') is not None:
                    starts_coverage_checked+=1
                    if not valid_start_coverage(stats,appearances):
                        reason=reason or 'invalid_starts_match_coverage'
                if minutes is None or appearances is None:
                    missing+=1
                    per_source[source]+=1
                elif minutes>appearances*130+1e-6:
                    reason=reason or 'minutes_exceed_match_cap'
                elif starts is not None and starts>appearances:
                    reason=reason or 'starts_exceed_matches'
                if reason:
                    if len(inconsistent)<1000:
                        inconsistent.append({
                           'id':str(pid),'player':valid[str(pid)].get('name'),
                           'season':season,'competition':str(row.get('name') or row.get('id')),
                           'source':source,'matches_reported':appearances,
                           'minutes_reported':minutes,'starts_reported':starts,
                           'min_by_minutes':math.ceil(minutes/130) if minutes is not None else None,
                           'why':reason})
    finishing_checked,finishing_mismatches=audit_index_finishing(
        data.get('liveIndexStats') or {},rows)
    return {'schema_version':1,'registry':len(valid),
        'tournament_rows_checked':checked,'rows_missing_match_or_minutes_count':missing,
        'rows_with_basic_metric_match_coverage_checked':coverage_checked,
        'rows_with_basic_metric_minutes_checked':denominators_checked,
        'rows_with_starts_match_coverage_checked':starts_coverage_checked,
        'inconsistent_rows':len(inconsistent),
        'index_finishing_samples_checked':finishing_checked,
        'index_finishing_mismatches':finishing_mismatches,
        'sample_inconsistencies':inconsistent,
        'source_missing_count':dict(per_source),
        'interpretation':'A reported source is incomplete if games and minutes disagree. Show an appearance lower bound; do not invent exact games.'}

def selftest():
    base={'players':[{'id':'1','name':'Example AM','pos':'Midfielder','displayPosition':'AM'}],
        'liveTournamentStats':{'2026/27':{'1':[
           {'name':'Premier League','source':'official',
            'stats':{'matches':4,'minutes':1040,'starts':3}},
           {'name':'UEFA Champions League','source':'partial',
            'stats':{'matches':None,'minutes':249}}]}}}
    r=audit(base)
    assert r['inconsistent_rows']==1 and r['rows_missing_match_or_minutes_count']==1
    assert r['sample_inconsistencies'][0]['min_by_minutes']==8
    base['liveTournamentStats']['2026/27']['1'][0]['stats']['matches']=14
    assert audit(base)['inconsistent_rows']==0
    row=base['liveTournamentStats']['2026/27']['1'][1]
    row['stats']={'matches':2,'goals':0}
    row['basic_metric_match_coverage']={'minutes':0,'goals':1,'assists':0}
    assert audit(base)['inconsistent_rows']==0
    for invalid in ({'minutes':0,'goals':3,'assists':0},
                    {'minutes':0,'goals':0,'assists':0},
                    {'minutes':False,'goals':1,'assists':0},
                    {'minutes':0,'goals':1}):
        row['basic_metric_match_coverage']=invalid
        report=audit(base)
        assert report['rows_with_basic_metric_match_coverage_checked']==1
        assert report['inconsistent_rows']==1
        assert report['sample_inconsistencies'][0]['why']=='invalid_basic_metric_match_coverage'
    row['stats']={'matches':2,'minutes':150,'goals':0}
    row['basic_metric_match_coverage']={'minutes':2,'goals':1,'assists':0}
    row['basic_metric_minutes']={'goals':90,'assists':None}
    assert audit(base)['inconsistent_rows']==0
    for invalid in ({'goals':131,'assists':None}, {'goals':0,'assists':None},
                    {'goals':90,'assists':1}, {'goals':True,'assists':None}):
        row['basic_metric_minutes']=invalid
        report=audit(base)
        assert report['rows_with_basic_metric_minutes_checked']==1
        assert report['inconsistent_rows']==1
        assert report['sample_inconsistencies'][0]['why']=='invalid_basic_metric_minutes'
    sample={'goals':1,'xg':0.75,'minutes':90}
    tournament_rows={'2026/27':{'1':[{'paired_finishing':sample}]}}
    index={'2026/27':{'1':{'pairedFinishing':dict(sample)}}}
    assert audit_index_finishing(index,tournament_rows)==(1,0)
    index['2026/27']['1']['pairedFinishing']['goals']=2
    assert audit_index_finishing(index,tournament_rows)==(1,1)
    index['2026/27']['1'].pop('pairedFinishing')
    assert audit_index_finishing(index,tournament_rows)==(1,1)
    index['2026/27']['1']['pairedFinishing']=sample
    assert audit_index_finishing(index,{})==(1,1)
    row.pop('basic_metric_minutes')
    row.pop('basic_metric_match_coverage')
    row['stats']={'matches':3,'starts_min':0,'starts_verified_matches':1}
    assert audit(base)['inconsistent_rows']==0
    for invalid in ({'starts_min':2}, {'starts_verified_matches':4},
                    {'starts_min':True}, {'starts':0}):
        row['stats']={'matches':3,'starts_min':0,'starts_verified_matches':1,**invalid}
        report=audit(base)
        assert report['rows_with_starts_match_coverage_checked']==1
        assert report['inconsistent_rows']==1
        assert report['sample_inconsistencies'][0]['why']=='invalid_starts_match_coverage'
    print('Match/fixture coherence audit PASS')

if __name__=='__main__':
    import sys
    if '--self-test' in sys.argv:
        selftest()
    else:
        text=SITE.read_text(encoding='utf-8')
        found=re.search(r'<script id="embeddedData" type="application/json">(.*?)</script>',text,re.S)
        if not found:raise RuntimeError('Missing embedded registry')
        report=audit(json.loads(found.group(1)))
        OUT.parent.mkdir(parents=True,exist_ok=True)
        OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        print('Match coherence: checked',report['tournament_rows_checked'],
              'sourced tournament rows;',report['inconsistent_rows'],
              'rows with contradictory games and minutes;',
              report['rows_missing_match_or_minutes_count'],
              'rows lacking complete appearance count or minutes')
