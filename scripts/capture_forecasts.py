#!/usr/bin/env python3
"""Archive *actual* TransferLab browser model forecasts, never future realized fees.

Only run on scheduled/manual builds after `tournaments_build.py`. Each capture
contains the UTC day, model version, revision and observed player club; values
are generated from the same pricedPlayer() function visitors see.
"""
import datetime as dt
import csv
from collections import Counter, defaultdict
import functools
import http.server
import json
import os
import pathlib
import re
import shutil
import subprocess
import threading
from beta_readiness import read_priority_cohort
from snapshot_storage import read_snapshot, write_snapshot
from forecast_provenance import REPOSITORY, canonical_json, capture_context, seal, valid_snapshot

ROOT=pathlib.Path(__file__).resolve().parents[1]
OUTPUT=ROOT/'data'/'valuation_forecast_snapshots.json'
SITE=ROOT/'_site'

class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self,*args):pass


def validated_evidence_day(value, forecast_day):
    if not isinstance(value, str) or not isinstance(forecast_day, str):
        return None
    try:
        observed = dt.date.fromisoformat(value)
        forecast = dt.date.fromisoformat(forecast_day)
    except ValueError:
        return None
    return value if observed.isoformat() == value and observed <= forecast else None


def record(value,archive,context=None):
    day=str(value.get('as_of') or '')
    if not re.fullmatch(r'20\d{2}-\d{2}-\d{2}',day):
        raise RuntimeError('Model did not return a dated forecast')
    if day!=dt.datetime.now(dt.timezone.utc).date().isoformat():
        raise RuntimeError('Cannot archive forecasts under a different date')
    snapshots=list(archive.get('snapshots') or [])
    if context is None and any(snapshot.get('as_of')==day for snapshot in snapshots):
        return archive
    rows=value.get('forecasts') or {}
    if len(rows)<300:
        raise RuntimeError('Suspiciously few model forecasts; refusing to save')
    if int(value.get('errors') or 0)>25:
        raise RuntimeError('Many player pricing errors; refusing snapshot')
    clean={}
    for pid,entry in rows.items():
        if not isinstance(entry,dict):continue
        amount=entry.get('eur_m')
        if not isinstance(amount,(int,float)) or isinstance(amount,bool) or not 0<float(amount)<=500:
            continue
        if not entry.get('club'):continue
        clean[str(pid)]={'eur_m':round(float(amount),2),
            'index':entry.get('index'),
            'club':str(entry['club'])}
        evidence_day = validated_evidence_day(entry.get('evidence_as_of'), day)
        if evidence_day is not None:
            clean[str(pid)]['evidence_as_of'] = evidence_day
        for field in ('coverage','index_confidence','role','league','age','market_prior_used','club_id'):
            if entry.get(field) is not None:
                clean[str(pid)][field]=entry[field]
    if len(clean)<300:raise RuntimeError('Too few validated forecasts')
    one={'as_of':day,'model_version':str(value.get('model_version') or ''),
         'model_commit':os.getenv('GITHUB_SHA','')[:12],
         'forecasts':clean}
    if context is not None:
        one=seal(one,context)
        if not valid_snapshot(one):
            raise RuntimeError('Invalid forecast input manifest or capture metadata')
        if any(snapshot.get('snapshot_id')==one['snapshot_id'] for snapshot in snapshots):
            return archive
    snapshots.append(one)
    snapshots.sort(key=lambda s:(s.get('as_of') or '',s.get('generated_at') or ''))
    return {**archive,'schema_version':archive.get('schema_version',1),'snapshots':snapshots}

def capture():
    from playwright.sync_api import sync_playwright
    if not (SITE/'index.html').exists():raise RuntimeError('Built site missing')
    handler=functools.partial(QuietHandler,directory=str(SITE))
    server=http.server.ThreadingHTTPServer(('127.0.0.1',0),handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    with sync_playwright() as playwright:
        chrome=(os.getenv('TRANSFERLAB_CHROMIUM') or shutil.which('google-chrome')
                or shutil.which('chromium') or shutil.which('chromium-browser'))
        launch={'headless':True,'args':['--no-sandbox','--disable-dev-shm-usage']}
        if chrome:launch['executable_path']=chrome
        browser=playwright.chromium.launch(**launch)
        page=browser.new_page()
        page.route('**/*',lambda route:route.abort()
            if route.request.url.startswith(('http://','https://'))
            and '127.0.0.1' not in route.request.url else route.continue_())
        page.goto('http://127.0.0.1:'+str(server.server_port),wait_until='domcontentloaded',timeout=30000)
        page.wait_for_function('typeof window.transferLabForecastExport==="function"',timeout=15000)
        result=page.evaluate('window.transferLabForecastExport(true)')
        generated=dt.datetime.now(dt.timezone.utc)
        browser.close()
    server.shutdown()
    try:old=read_snapshot(OUTPUT)
    except FileNotFoundError:old={}
    context=None
    if os.getenv('GITHUB_ACTIONS')=='true':
        if os.getenv('GITHUB_REPOSITORY')!=REPOSITORY or os.getenv('GITHUB_REF')!='refs/heads/main':
            raise RuntimeError('Only the production TransferLab workflow can seal real forecasts')
        revision=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
        context=capture_context(ROOT,SITE,generated,revision,os.environ['GITHUB_RUN_ID'],
                                os.environ['GITHUB_RUN_ATTEMPT'])
    saved=record(result,old,context)
    publish_coverage(result)
    if saved!=old:
        write_snapshot(saved,OUTPUT)
    if context:
        archived=next(s for s in reversed(saved['snapshots']) if
                      s.get('run_id')==context['run_id'] and s.get('run_attempt')==context['run_attempt']
                      and s.get('input_manifest_sha256')==context['input_manifest_sha256'])
        # The existing Pages job uploads the contents of this directory as an
        # immutable Actions artifact. The evaluation reads its server timestamp.
        proofs=pathlib.Path(os.environ['RUNNER_TEMP'])/'refresh'
        proofs.mkdir(exist_ok=True,parents=True)
        proof=proofs/('forecast-proof-'+archived['snapshot_id']+'.json')
        proof.write_bytes(canonical_json(archived))
    print('Archived live model forecasts:',len(saved['snapshots']),
          'days,',len(saved['snapshots'][-1]['forecasts']),'player quotes; version',
          saved['snapshots'][-1]['model_version'])

def coverage_totals(rows, evidence_days):
    return {
        'players':len(rows), 'with_index':sum(r.get('index') is not None for r in rows),
        'with_valuation':sum(r.get('eur_m') is not None for r in rows),
        'missing_index':sum(r.get('index') is None for r in rows),
        'missing_valuation':sum(r.get('eur_m') is None for r in rows),
        'index_without_valuation':sum(r.get('index') is not None and r.get('eur_m') is None for r in rows),
        'statuses':dict(Counter(r['status'] for r in rows)),
        'missing_reasons':dict(Counter(r['missing_reason'] for r in rows if r.get('missing_reason'))),
        'with_dated_current_evidence':sum(day is not None for day in evidence_days),
    }


def publish_coverage(result, destination=SITE/'data'):
    """Publish a full census, including profiles without defensible estimates."""
    rows=result.get('census') or []
    if not rows or len({str(r['id']) for r in rows})!=len(rows):
        raise RuntimeError('Model census missing or contains duplicate player IDs')
    forecast_day = result.get('as_of')
    evidence_days = [validated_evidence_day(row.get('evidence_as_of'), forecast_day) for row in rows]
    cohort = read_priority_cohort()
    priority = None
    if cohort is not None:
        priority_ids = set(cohort)
        priority_rows = [row for row in rows if str(row['id']) in priority_ids]
        priority_days = [day for row, day in zip(rows, evidence_days) if str(row['id']) in priority_ids]
        if len(priority_rows) == len(cohort):
            priority = coverage_totals(priority_rows, priority_days)
    leagues=defaultdict(lambda: {'players':0,'with_index':0,'with_valuation':0})
    for r in rows:
        group=leagues[r.get('league') or 'Unknown']
        group['players']+=1
        group['with_index']+=int(r.get('index') is not None)
        group['with_valuation']+=int(r.get('eur_m') is not None)
    summary={'as_of':result.get('as_of'),'model_version':result.get('model_version'),
        **coverage_totals(rows, evidence_days), 'fixed_priority':priority,
        'leagues':dict(sorted(leagues.items()))}
    destination.mkdir(parents=True,exist_ok=True)
    (destination/'model_coverage.json').write_text(
        json.dumps(summary,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    with (destination/'player_model_coverage.csv').open('w',encoding='utf-8',newline='') as f:
        fields=['id','name','club','league','index','eur_m','coverage','weighted_minutes',
                'current_evidence_minutes','evidence_as_of','index_confidence','status','missing_reason']
        writer=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore')
        writer.writeheader()
        for row, evidence_day in zip(rows, evidence_days):
            # Spreadsheet-safe text fields from external provider records.
            safe=dict(row)
            safe['evidence_as_of'] = evidence_day
            for k in ('id','name','club','league'):
                v=str(safe.get(k) or '')
                safe[k]="'"+v if v.startswith(('=','+','-','@','\t','\r','\n')) else v
            writer.writerow(safe)
    print('Model coverage:',summary['with_index'],'indices,',summary['with_valuation'],
          'valuations /',summary['players'],'profiles')
    return summary

def selftest():
    now=dt.datetime.now(dt.timezone.utc).date()
    today=now.isoformat()
    tomorrow=(now+dt.timedelta(days=1)).isoformat()
    rows={str(i):{'eur_m':30+i*.01,'club':'West Ham United','index':70}
          for i in range(350)}
    rows['0']['evidence_as_of']=today
    rows['1']['evidence_as_of']=tomorrow
    rows['2']['evidence_as_of']='2026-02-30'
    one=record({'as_of':today,'forecasts':rows,'errors':0,'model_version':'beta'},
               {'snapshots':[]})
    assert len(one['snapshots'])==1
    saved=one['snapshots'][0]['forecasts']
    assert saved['0']['evidence_as_of']==today
    assert all('evidence_as_of' not in saved[pid] for pid in ('1','2','3'))
    twice=record({'as_of':today,'forecasts':rows,'errors':0,'model_version':'later-run'},
                 one)
    assert twice==one
    generated=dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    with __import__('tempfile').TemporaryDirectory() as folder:
        root=pathlib.Path(folder)
        (root/'data').mkdir()
        site=root/'_site'
        site.mkdir()
        page=site/'index.html'
        page.write_bytes(b'first set of model inputs')
        a=capture_context(root,site,generated,'a'*40,12,1)
        page.write_bytes(b'second set of model inputs')
        b=capture_context(root,site,generated,'a'*40,12,1)
        value={'as_of':today,'forecasts':rows,'errors':0,'model_version':'beta'}
        first=record(value,{'snapshots':[]},a)
        second=record(value,first,b)
        assert len(second['snapshots'])==2 and record(value,second,a)==second
        assert second['snapshots'][0]==first['snapshots'][0]
        assert a['input_manifest_sha256']!=b['input_manifest_sha256']
    from tempfile import TemporaryDirectory
    from unittest.mock import patch
    with TemporaryDirectory() as folder:
        census={'as_of':today,'census':[
            {'id':'1','name':'A','league':'L','index':75,'eur_m':12,'status':'model','evidence_as_of':today},
            {'id':'2','name':'B','league':'L','index':None,'eur_m':None,
             'status':'insufficient_evidence','evidence_as_of':tomorrow},
            {'id':'3','league':'L','index':0,'eur_m':None,'status':'index_only',
             'missing_reason':'valuation_inputs_incomplete'}]}
        with patch(f'{__name__}.read_priority_cohort', return_value=['2','3']):
            report=publish_coverage(census,pathlib.Path(folder))
        assert report['players']==3 and report['with_index']==2
        assert report['with_valuation']==1
        assert report['leagues']['L']['players']==3
        assert report['with_dated_current_evidence']==1
        assert report['fixed_priority']['players']==2
        assert report['fixed_priority']['missing_index']==1
        assert report['fixed_priority']['missing_valuation']==2
        assert report['fixed_priority']['index_without_valuation']==1
        assert report['fixed_priority']['missing_reasons']=={'valuation_inputs_incomplete':1}
        with (pathlib.Path(folder)/'player_model_coverage.csv').open(encoding='utf-8',newline='') as f:
            assert [row['evidence_as_of'] for row in csv.DictReader(f)]==[today,'','']
        with patch(f'{__name__}.read_priority_cohort', return_value=['2','missing']):
            assert publish_coverage(census,pathlib.Path(folder))['fixed_priority'] is None
    print('Dated model forecast capture: no invented historical values PASS')

if __name__=='__main__':
    import sys
    if '--self-test' in sys.argv:selftest()
    else:capture()
