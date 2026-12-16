#!/usr/bin/env python3
"""Evaluate only prospective TransferLab valuations with verified publication evidence."""
from __future__ import annotations
import argparse
from collections import defaultdict
from datetime import date, timedelta
from hashlib import sha256
import io
import json
from math import isfinite, log
from random import Random
import os
from pathlib import Path
import re
from statistics import mean, median
from zipfile import BadZipFile, ZipFile
from urllib.error import URLError

from forecast_provenance import (
    PROTOCOL, GitHubForecastProofs, canonical_json, cutoff, digest, evidence_from_artifact,
    seal, timestamp, valid_snapshot,
)
from snapshot_storage import read_snapshot
from sync_pitchapi import team_norm


CONFIRMED_FEES={'club_disclosed_guaranteed_fee','audited_fixed_consideration'}
WINDOW={
    'league':'Premier League', 'association':'ENG',
    'opens_at':'2027-01-01T00:00:00Z', 'closes_at':'2027-02-01T23:00:00Z',
    'source':'https://www.premierleague.com/en/about/faq/off-the-pitch',
}


def positive(value):
    return type(value) in (int,float) and isfinite(value) and value>0


def errors_of(pairs):
    pairs=list(pairs)
    signed=[forecast-fee for forecast,fee in pairs]
    logs=[log(forecast/fee) for forecast,fee in pairs]
    return {'sample':len(pairs),
            'median_log_ratio':round(median(logs),4) if logs else None,
            'median_absolute_log_ratio':round(median(map(abs,logs)),4) if logs else None,
            'mae_eur_m':round(mean(map(abs,signed)),2) if signed else None,
            'median_absolute_error_eur_m':round(median(map(abs,signed)),2) if signed else None,
            'median_absolute_percentage_error':round(median(abs(forecast-fee)/fee*100
                for forecast,fee in pairs),2) if signed else None,
            'median_signed_error_eur_m':round(median(signed),2) if signed else None}


def paired_bootstrap(examples):
    clubs=defaultdict(list)
    for estimate,market,fee,club in examples:
        clubs[club].append(abs(estimate-fee)-abs(market-fee))
    if len(examples)<20 or len(clubs)<5:
        return None
    groups=list(clubs.values())
    rng=Random(2027)
    draws=[]
    for _ in range(1000):
        differences=[value for group in rng.choices(groups,k=len(groups)) for value in group]
        draws.append(mean(differences))
    draws.sort()
    return {'clusters':len(groups),'iterations':len(draws),
            'mae_difference_95_eur_m':[round(draws[25],2),round(draws[974],2)]}


def registration_in_cohort(event,window):
    registration=event.get('registration') or {}
    registered=timestamp(registration.get('at'))
    return (event.get('buyer_league')==window['league'] and event.get('buyer_association')==window['association']
            and registered is not None and str(registration.get('source_url') or '').startswith('https://')
            and timestamp(window['opens_at'])<=registered<=timestamp(window['closes_at']))


def fixed_eur_fee(event,instant):
    fee=event.get('guaranteed_amount')
    if not positive(fee) or not str(event.get('fee_source') or '').startswith('https://'):
        return None
    currency=event.get('original_currency')
    if currency=='EUR':
        return fee
    fx=event.get('fx') or {}
    try:
        fx_day=date.fromisoformat(fx['date'])
    except (TypeError,ValueError,KeyError):
        return None
    previous=instant.date()-timedelta(days=1)
    while previous.weekday()>4:
        previous-=timedelta(days=1)
    if (fx.get('currency')!=currency or not positive(fx.get('units_per_eur')) or fx_day>previous
            or (previous-fx_day).days>4 or not str(fx.get('source_url') or '').startswith('https://data.ecb.europa.eu/')):
        return None
    return fee/fx['units_per_eur']


def benchmark_before(benchmark,generated,prediction):
    if not isinstance(benchmark,dict) or prediction.get('market_prior_used') is not False:
        return None
    known=timestamp(benchmark.get('first_known_at'))
    observed=benchmark.get('observed_on')
    amount=benchmark.get('eur_m')
    url=benchmark.get('source_url')
    if not known or known>generated or not positive(amount) or not str(url or '').startswith('https://'):
        return None
    try:
        observed=date.fromisoformat(observed)
    except (TypeError,ValueError):
        return None
    if observed>known.date() or not 0<=(generated.date()-observed).days<=180:
        return None
    return {'date':observed.isoformat(),'eur_m':amount,'first_known_at':known.isoformat(),'source_url':url}


def evaluate(moves,archive=None,proof_source=None,window=WINDOW):
    scored=[]
    paired=[]
    seen=set()
    total=0
    excluded={key:0 for key in (
        'outside_frozen_window','invalid_amount_or_date','unknown_or_non_permanent_deal',
        'guaranteed_fee_not_confirmed','duplicate_deal','unverified_cutoff',
        'without_historical_snapshot','unverified_publication','publication_not_before_cutoff',
    )}
    funnel={'in_registration_window':0,'permanent':0,'verified_guaranteed_fee':0,'with_verified_forecast':0}
    snapshots=[]
    for row in (archive or {}).get('snapshots',[]):
        if isinstance(row,dict) and valid_snapshot(row):
            snapshots.append(row)
    proofs={}
    proof_errors=set()
    for player_id,events in (moves or {}).items():
        if not isinstance(events,list):
            continue
        for event in events:
            total+=1
            try:
                day=date.fromisoformat(event['date'])
            except (KeyError,TypeError,ValueError):
                excluded['invalid_amount_or_date']+=1
                continue
            if not registration_in_cohort(event,window):
                excluded['outside_frozen_window']+=1
                continue
            funnel['in_registration_window']+=1
            if event.get('deal_kind')!='permanent':
                excluded['unknown_or_non_permanent_deal']+=1
                continue
            funnel['permanent']+=1
            if event.get('fee_status') not in CONFIRMED_FEES:
                excluded['guaranteed_fee_not_confirmed']+=1
                continue
            key=(str(player_id),day,event.get('from_club_id') or team_norm(event.get('from_club')),
                 event.get('to_club_id') or team_norm(event.get('to_club')))
            if not all(key) or key in seen:
                excluded['duplicate_deal']+=1
                continue
            seen.add(key)
            boundary=cutoff(event)
            if boundary is None or day<boundary[1]:
                excluded['unverified_cutoff']+=1
                continue
            instant,local_day,zone,cutoff_source=boundary
            fee=fixed_eur_fee(event,instant)
            if fee is None:
                excluded['invalid_amount_or_date']+=1
                continue
            funnel['verified_guaranteed_fee']+=1
            options=[]
            for snapshot in snapshots:
                generated=timestamp(snapshot['generated_at'])
                if generated>=instant or not 1<=(local_day-generated.astimezone(zone).date()).days<=45:
                    continue
                prediction=snapshot['forecasts'].get(str(player_id))
                if not isinstance(prediction,dict) or not positive(prediction.get('eur_m')):
                    continue
                seller=event.get('from_club_id')
                if (prediction.get('club_id')!=seller if seller else team_norm(prediction.get('club'))!=key[2]):
                    continue
                options.append((generated,snapshot,prediction))
            if not options:
                excluded['without_historical_snapshot']+=1
                continue
            verified=[]
            late=False
            for generated,snapshot,prediction in options:
                ident=snapshot['snapshot_id']
                if ident not in proofs:
                    try:
                        proofs[ident]=proof_source(snapshot) if proof_source else None
                    except (OSError,URLError,ValueError,BadZipFile) as exc:
                        proofs[ident]=None
                        proof_errors.add(type(exc).__name__)
                proof=proofs[ident] or {}
                published=timestamp(proof.get('first_verified_publication'))
                if not published or published<generated:
                    continue
                if published>=instant or not 1<=(local_day-published.astimezone(zone).date()).days<=45:
                    late=True
                    continue
                verified.append((generated,published,ident,snapshot,prediction,proof))
            if not verified:
                failure='publication_not_before_cutoff' if late else 'unverified_publication'
                excluded[failure]+=1
                continue
            generated,published,ident,snapshot,prediction,proof=max(verified,key=lambda choice:choice[:3])
            forecast=prediction['eur_m']
            market=benchmark_before(event.get('market_benchmark'),generated,prediction)
            if market:
                paired.append((forecast,market['eur_m'],fee,key[3]))
            scored.append({'player_id':str(player_id),'event_id':event.get('event_id'),
                'deal_date':day.isoformat(),'forecast_cutoff':instant.isoformat(),
                'cutoff_source':cutoff_source,'forecast_date':generated.isoformat(),
                'first_verified_publication':published.isoformat(),'snapshot_id':ident,
                'input_manifest_sha256':snapshot['input_manifest_sha256'],'snapshot_commit':snapshot['model_commit'],
                'forecast_eur_m':forecast,'reported_fee_eur_m':fee,'absolute_error_eur_m':round(abs(forecast-fee),2),
                'absolute_percentage_error':round(abs(forecast-fee)/fee*100,2),
                'independent_market_before_forecast':market,'role_at_forecast':prediction.get('role'),
                'league_at_forecast':prediction.get('league'),'age_at_forecast':prediction.get('age'),
                'source':event.get('fee_source'),'publication_proof':proof})
    groups={}
    for field in ('role_at_forecast','league_at_forecast'):
        by=defaultdict(list)
        for row in scored:
            by[row[field] or 'unknown'].append((row['forecast_eur_m'],row['reported_fee_eur_m']))
        groups[field]={key:errors_of(pairs) for key,pairs in sorted(by.items())}
    funnel['with_verified_forecast']=len(scored)
    assert total==len(scored)+sum(excluded.values())
    return {'schema_version':3,'protocol':PROTOCOL,'cohort_window':window,'deals_reviewed':total,'funnel':funnel,
            'eligible_pre_deal_predictions':len(scored),
            'confidence':'not_evaluated' if not scored else 'preliminary' if len(scored)<20 else 'measured',
            **errors_of((r['forecast_eur_m'],r['reported_fee_eur_m']) for r in scored),
            'paired_same_cutoff_benchmark':{
                'transferlab':errors_of((estimate,fee) for estimate,_,fee,_ in paired),
                'independent_market':errors_of((price,fee) for _,price,fee,_ in paired),
                'buyer_club_bootstrap':paired_bootstrap(paired)},
            'model_error_by_forecast_group':groups,'exclusions':excluded,'proof_errors':sorted(proof_errors),
            'evaluated_deals':scored,
            'method':'Permanent fixed fees only. Both generation and verified publication must precede the earliest verified cutoff by 1–45 local calendar days. Paired benchmarks share the same deals and were publicly known before model generation.'}


def selftest():
    from copy import deepcopy
    generated='2027-01-04T10:00:00+00:00'
    inputs={'_site/index.html':{'sha256':'b'*64,'known_by':generated}}
    prediction={'eur_m':25,'club':'Seller','role':'ST','league':'League','market_prior_used':False}
    case={'event_id':'test','date':'2027-01-20','deal_kind':'permanent',
          'fee_status':'club_disclosed_guaranteed_fee','from_club':'Seller','to_club':'Buyer',
          'buyer_league':'Premier League','buyer_association':'ENG',
          'registration':{'at':'2027-01-20T18:30:00Z','source_url':'https://example.invalid/registration'},
          'guaranteed_amount':30,'original_currency':'EUR','fee_source':'https://example.invalid/fee',
          'cutoff_evidence':{'first_public':{
              'value':'2027-01-05','zone':'UTC','source_url':'https://example.invalid/confirmation'}},
          'market_benchmark':{'observed_on':'2027-01-03','first_known_at':'2027-01-03T12:00:00Z',
                              'eur_m':22,'source_url':'https://example.invalid/market'}}
    context={'protocol':PROTOCOL,'repository':'gosha-tech/transferlab','model_commit':'a'*40,
             'run_id':'1','run_attempt':'1','generated_at':generated,'inputs':inputs,
             'input_manifest_sha256':digest(inputs)}
    signed=seal({'as_of':'2027-01-04','forecasts':{'p':prediction}},context)
    archived={'snapshots':[signed]}
    blob=io.BytesIO()
    with ZipFile(blob,'w') as artifact:
        artifact.writestr('forecast-proof-'+signed['snapshot_id']+'.json',canonical_json(signed))
    meta={'id':42,'expired':False,'created_at':'2027-01-04T11:00:00Z',
          'digest':'sha256:'+sha256(blob.getvalue()).hexdigest()}
    good=lambda snapshot:evidence_from_artifact(snapshot,meta,blob.getvalue())
    def run(move=case,archive=archived,proof=good):
        return evaluate({'p':[move]},archive,proof)
    report=run()
    assert report['eligible_pre_deal_predictions']==1 and report['mae_eur_m']==5
    assert report['paired_same_cutoff_benchmark']['independent_market']['mae_eur_m']==8
    assert run({**case,'cutoff_evidence':None})['exclusions']['unverified_cutoff']==1
    assert run(proof=None)['exclusions']['unverified_publication']==1
    late=lambda snapshot:evidence_from_artifact(snapshot,{**meta,'created_at':'2027-01-06T11:00:00Z'},blob.getvalue())
    assert run(proof=late)['exclusions']['publication_not_before_cutoff']==1
    altered=deepcopy(signed)
    altered['forecasts']['p']['eur_m']=999
    assert run(archive={'snapshots':[altered]})['exclusions']['without_historical_snapshot']==1
    future_inputs={'_site/index.html':{'sha256':'b'*64,'known_by':'2027-01-08T10:00:00Z'}}
    future=seal({'as_of':'2027-01-04','forecasts':{'p':prediction}},
                {**context,'inputs':future_inputs,'input_manifest_sha256':digest(future_inputs)})
    assert not valid_snapshot(future)
    local_day=deepcopy(case)
    local_day['cutoff_evidence']['first_public'].update(value='2027-01-04',zone='+10:00')
    assert run(local_day)['exclusions']['without_historical_snapshot']==1
    earlier=deepcopy(case)
    earlier['cutoff_evidence']['completed']={'value':'2027-01-03T22:30:00-02:00','zone':'-02:00',
                                            'source_url':'https://example.invalid/completion'}
    assert run(earlier)['eligible_pre_deal_predictions']==0
    assert run({**case,'deal_kind':'loan'})['exclusions']['unknown_or_non_permanent_deal']==1
    assert run({**case,'registration':{'at':'2027-02-01T23:01:00Z','source_url':'https://example.invalid/registration'}})['exclusions']['outside_frozen_window']==1
    assert run({**case,'guaranteed_amount':None})['exclusions']['invalid_amount_or_date']==1
    assert run({**case,'original_currency':'GBP','fx':{'date':'2027-01-04','currency':'GBP',
        'source_url':'https://data.ecb.europa.eu/data/datasets/exr/data-information','units_per_eur':.75}})['mae_eur_m']==15
    assert run({**case,'market_benchmark':None})['paired_same_cutoff_benchmark']['transferlab']['sample']==0
    assert run(proof=None)['median_absolute_percentage_error'] is None
    print('Winter 2027 forecast protocol: cutoff, immutable inputs, publication and paired comparison PASS')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('site',nargs='?',default='_site/index.html',type=Path)
    parser.add_argument('--self-test',action='store_true')
    parser.add_argument('--verify-publications',action='store_true',help='Verify GitHub artifact bytes and server time')
    args=parser.parse_args()
    if args.self_test:
        selftest()
        return
    match=re.search(r'<script id="embeddedData" type="application/json">(.*?)</script>',
                    args.site.read_text(encoding='utf-8'),re.S)
    if not match:
        raise RuntimeError('No embedded player data')
    root=json.loads(match.group(1))
    archive_path=Path(__file__).resolve().parents[1]/'data'/'valuation_forecast_snapshots.json'
    manifest=json.loads(archive_path.with_name('verified_transfers.json').read_bytes())
    moves=defaultdict(list)
    for row in manifest.get('winter_2027_observations') or ():
        moves[str(row['player_id'])].append(row)
    archive=read_snapshot(archive_path) if args.verify_publications else {}
    proof=GitHubForecastProofs(os.getenv('GH_TOKEN') or os.getenv('GITHUB_TOKEN')) if args.verify_publications else None
    report=evaluate(moves or root.get('verifiedTransfersByPlayer') or {},archive,proof)
    outfile=args.site.parent/'data'/'forecast_backtest.json'
    outfile.parent.mkdir(parents=True,exist_ok=True)
    outfile.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print('Winter 2027 price backtest:',report['eligible_pre_deal_predictions'],'eligible deals of',report['deals_reviewed'])


if __name__=='__main__':
    main()
