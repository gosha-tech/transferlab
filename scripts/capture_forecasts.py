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
import threading
from snapshot_storage import read_snapshot, write_snapshot

ROOT=pathlib.Path(__file__).resolve().parents[1]
OUTPUT=ROOT/'data'/'valuation_forecast_snapshots.json'
SITE=ROOT/'_site'

class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self,*args):pass

def record(value,archive):
    day=str(value.get('as_of') or '')
    if not re.fullmatch(r'20\d{2}-\d{2}-\d{2}',day):
        raise RuntimeError('Model did not return a dated forecast')
    if day!=dt.datetime.now(dt.timezone.utc).date().isoformat():
        raise RuntimeError('Cannot archive forecasts under a different date')
    snapshots=list(archive.get('snapshots') or [])
    if any(snapshot.get('as_of')==day for snapshot in snapshots):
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
        for field in ('coverage','evidence_as_of','index_confidence','role','league','age'):
            if entry.get(field) is not None:
                clean[str(pid)][field]=entry[field]
    if len(clean)<300:raise RuntimeError('Too few validated forecasts')
    one={'as_of':day,'model_version':str(value.get('model_version') or ''),
         'model_commit':os.getenv('GITHUB_SHA','')[:12],
         'forecasts':clean}
    snapshots.append(one)
    snapshots.sort(key=lambda s:str(s.get('as_of') or ''))
    return {'schema_version':1,'snapshots':snapshots}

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
        browser.close()
    server.shutdown()
    try:old=read_snapshot(OUTPUT)
    except FileNotFoundError:old={}
    saved=record(result,old)
    publish_coverage(result)
    if saved!=old:
        write_snapshot(saved,OUTPUT)
    print('Archived live model forecasts:',len(saved['snapshots']),
          'days,',len(saved['snapshots'][-1]['forecasts']),'player quotes; version',
          saved['snapshots'][-1]['model_version'])

def publish_coverage(result, destination=SITE/'data'):
    """Publish a full census, including profiles without defensible estimates."""
    rows=result.get('census') or []
    if not rows or len({str(r['id']) for r in rows})!=len(rows):
        raise RuntimeError('Model census missing or contains duplicate player IDs')
    counts=Counter(r['status'] for r in rows)
    leagues=defaultdict(lambda: {'players':0,'with_index':0,'with_valuation':0})
    for r in rows:
        group=leagues[r.get('league') or 'Unknown']
        group['players']+=1
        group['with_index']+=int(r.get('index') is not None)
        group['with_valuation']+=int(r.get('eur_m') is not None)
    summary={'as_of':result.get('as_of'),'model_version':result.get('model_version'),
        'players':len(rows),'with_index':sum(r.get('index') is not None for r in rows),
        'with_valuation':sum(r.get('eur_m') is not None for r in rows),
        'missing_index':sum(r.get('index') is None for r in rows),
        'missing_valuation':sum(r.get('eur_m') is None for r in rows),
        'statuses':dict(counts),'leagues':dict(sorted(leagues.items())),
        'missing_reasons':dict(Counter(r['missing_reason'] for r in rows if r.get('missing_reason'))),
        'with_dated_current_evidence':sum(bool(r.get('evidence_as_of')) for r in rows)}
    destination.mkdir(parents=True,exist_ok=True)
    (destination/'model_coverage.json').write_text(
        json.dumps(summary,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    with (destination/'player_model_coverage.csv').open('w',encoding='utf-8',newline='') as f:
        fields=['id','name','club','league','index','eur_m','coverage','weighted_minutes',
                'current_evidence_minutes','evidence_as_of','index_confidence','status','missing_reason']
        writer=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore')
        writer.writeheader()
        for row in rows:
            # Spreadsheet-safe text fields from external provider records.
            safe=dict(row)
            for k in ('id','name','club','league'):
                v=str(safe.get(k) or '')
                safe[k]="'"+v if v.startswith(('=','+','-','@','\t','\r','\n')) else v
            writer.writerow(safe)
    print('Model coverage:',summary['with_index'],'indices,',summary['with_valuation'],
          'valuations /',summary['players'],'profiles')
    return summary

def selftest():
    today=dt.datetime.now(dt.timezone.utc).date().isoformat()
    rows={str(i):{'eur_m':30+i*.01,'club':'West Ham United','index':70}
          for i in range(350)}
    one=record({'as_of':today,'forecasts':rows,'errors':0,'model_version':'beta'},
               {'snapshots':[]})
    assert len(one['snapshots'])==1
    twice=record({'as_of':today,'forecasts':rows,'errors':0,'model_version':'later-run'},
                 one)
    assert twice==one
    from tempfile import TemporaryDirectory
    with TemporaryDirectory() as folder:
        report=publish_coverage({'as_of':today,'census':[
            {'id':'1','name':'A','league':'L','index':75,'eur_m':12,'status':'model'},
            {'id':'2','name':'B','league':'L','index':None,'eur_m':None,
             'status':'insufficient_evidence'}]},pathlib.Path(folder))
        assert report['players']==2 and report['with_index']==1
        assert report['with_valuation']==1
        assert report['leagues']['L']['players']==2
    print('Dated model forecast capture: no invented historical values PASS')

if __name__=='__main__':
    import sys
    if '--self-test' in sys.argv:selftest()
    else:capture()
