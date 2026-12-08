#!/usr/bin/env python3
"""Run the confirmed-fee sample against a local archive of dated market quotes."""
from __future__ import annotations

import argparse
from collections import defaultdict
import csv
import gzip
import json
from pathlib import Path

from forecast_backtest import date_or_none, evaluate, market_before
from sync_pitchapi import team_norm
from transfer_history import ROOT, before_transfer, load


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--market-archive',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    manifest=ROOT/'data'/'historical_fee_sample.json'
    deals=json.loads(manifest.read_bytes())['deals']
    sellers={}
    for deal in deals:
        sellers.setdefault(deal['tm_player_id'],set()).add(team_norm(deal['from_club']))
    histories=defaultdict(dict)
    with gzip.open(args.market_archive,'rt',encoding='utf-8-sig',newline='') as market:
        for row in csv.DictReader(market):
            pid=row['player_id']
            club=team_norm(row['current_club_name'])
            if club not in sellers.get(pid,()):
                continue
            value=row['market_value_in_eur']
            if str(value).isdigit() and int(value)>0:
                histories[pid].setdefault(club,[]).append((row['date'],int(value)/1e6))
    profiles=load(ROOT/'data'/'profile_enrichment.json').get('profiles') or {}
    by_transfermarkt=defaultdict(set)
    for pid,profile in profiles.items():
        key=str(profile.get('tm_player_id') or '')
        if key in sellers:
            by_transfermarkt[key].add(pid)
    history=load(ROOT/'data'/'valuation_forecast_snapshots.json')
    moves={}
    market={}
    matched=[]
    for deal in deals:
        pid=deal['tm_player_id']
        club=deal['from_club']
        date=min(deal['date'],deal.get('announcement_date') or deal['date'])
        cutoff=date_or_none(date)
        if cutoff is None:
            raise ValueError('Invalid historical cutoff')
        series=histories[pid].get(team_norm(club),[])
        key=deal['event_id']
        observed=market_before(series,cutoff)
        previous=None
        if len(by_transfermarkt[pid])==1:
            previous=before_transfer(history,next(iter(by_transfermarkt[pid])),date,club)
        moves[key]=[{**deal,'pre_transfer_prediction':previous}]
        market[key]=series
        matched.append({'event_id':key,'cutoff':date,'fee_eur_m':deal['reported_fee_eur_m'],
                        'market_quote':observed,'fee_source':deal['fee_source']})
    report=evaluate(moves,market)
    report['market_source']='https://github.com/dcaribou/transfermarkt-datasets'
    report['fee_sample_is_representative']=False
    report['sample_observations']=matched
    args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'official_fee_deals':report['deals_reviewed'],
                      'market_comparables':report['market_only_benchmark'],
                      'dated_model_forecasts':report['eligible_pre_deal_predictions']},
                     ensure_ascii=False))


if __name__=='__main__':
    main()
